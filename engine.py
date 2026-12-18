"""Incremental, transactional local index and dashboard data."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

from zstandard import ZstdError

from opencode_reader import discover_opencode, read_opencode
from pricing import PRICE_SOURCES, base_model, price_for
from price_updates import PriceStore
from readers import (
    GAP_MODEL, ag_client, UNKNOWN_PROJECT, db_fingerprint, discover_antigravity, discover_claude, discover_codex, discover_dsh,
    read_antigravity, read_claude, read_codex, read_dsh, titles,
)

VERSION = 5
READERS = {"codex": read_codex, "agy": read_antigravity, "claude": read_claude, "dsh": read_dsh, "opencode": read_opencode}
LEGACY_VERSIONS = (2, 3, 4)
MODEL_FAMILY = re.compile(r"^(?:(?:openai|anthropic|google|gemini|vertex_ai)/)?(?:gpt|o\d+|gemini|claude)-", re.I)
MODEL_EFFORT = re.compile(
    r"-(?:extra-(?:low|high)|x-?high|max|none|minimal|low|medium|high|(?:non-)?thinking)"
    r"(?=$|-\d{4}-\d{2}-\d{2}$|-\d{8}$)", re.I,
)
GEMINI_ROUTING = re.compile(r"^((?:(?:google|gemini|vertex_ai)/)?gemini-(?:4-[a-z]+|3\.8-flash(?:-n)?))-tiered$", re.I)


def display_model(label):
    if not MODEL_FAMILY.match(label):
        return label
    label = MODEL_EFFORT.sub("", label)
    return GEMINI_ROUTING.sub(r"\1", label)


def json_data(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def combine_rows(rows, key_columns=5):
    merged = {}
    for row in rows:
        key = tuple(row[:key_columns])
        if key not in merged:
            merged[key] = list(row)
        else:
            result = merged[key]
            for column in range(key_columns, len(row)):
                result[column] += row[column]
    return list(merged.values())


def summarize_file(source, path):
    reader = READERS[source]
    rows = []
    labels = {}
    for event in reader(path):
        if event.title:
            labels[source + ":" + event.session] = event.title
        day = datetime.fromtimestamp(event.timestamp).date().isoformat()
        project = event.project or UNKNOWN_PROJECT
        project = os.path.normcase(project) if event.project else project
        amounts = (event.fresh, event.read, event.write, event.output)
        # Preserve request size so future tiers can be applied without reading logs again.
        rows.append([
            day, source, event.model, project, source + ":" + event.session,
            event.recorded_model or event.model, sum(amounts[:3]),
            *amounts, event.reasoning, int(event.model != GAP_MODEL), sum(amounts) if event.approximate_date else 0,
        ])
    combined = combine_rows(rows, key_columns=7)
    if source == "opencode":
        for row in combined:
            row.append(labels.pop(row[4], ""))
    return combined


def inspect_source(root, discover):
    try:
        if not root.exists() or (discover is not discover_opencode and not root.is_dir()):
            return [], "missing"
        paths = sorted(discover(root), key=lambda path: path.stat().st_mtime_ns, reverse=True)
    except OSError:
        return [], "unreadable"
    return paths, "ok"


def stable_summary(source, path, fingerprint):
    for _ in range(2):
        rows = summarize_file(source, path)
        current = db_fingerprint(path)
        if current == fingerprint:
            return rows, fingerprint
        fingerprint = current
    raise OSError("source changed during scan")


def local_time():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class IncompleteRebuild(Exception):
    pass


class UsageIndex:
    def __init__(self, state_dir, codex_root, agy_root, claude_root=None, dsh_root=None, offline=False, opencode_db=None, previous_index=None):
        self.path = Path(state_dir) / "usage-index.sqlite3"
        self.codex_root = codex_root
        self.agy_root = agy_root
        self.previous_index = previous_index
        self.optional_sources = {"claude": (claude_root, discover_claude), "dsh": (dsh_root, discover_dsh),
                                 "opencode": (opencode_db, discover_opencode)}
        self.lock = threading.Lock()
        self.writer = threading.Lock()
        self.prices = PriceStore(state_dir, offline)
        self.generation = 0
        self.status = {"running": False, "done": 0, "total": 0}
        self.snapshot = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self.snapshot = self.load_snapshot(db)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""
            CREATE TABLE IF NOT EXISTS files (
                source TEXT NOT NULL, path TEXT PRIMARY KEY, stamp TEXT NOT NULL,
                rows TEXT NOT NULL
            )
        """)
        db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS codex_history (session TEXT PRIMARY KEY, rows TEXT NOT NULL)")
        return db

    @staticmethod
    def history_enabled(db):
        return db.execute("SELECT 1 FROM meta WHERE key='keep' AND value='0'").fetchone() is None

    @staticmethod
    def archive(db, batches):
        # A move to archived_sessions or conversion to zstd must not create
        # a second copy. Live data always wins on reappearance.
        live = {r[4] for raw, in db.execute("SELECT rows FROM files WHERE source='codex'") for r in json.loads(raw)}
        db.executemany("DELETE FROM codex_history WHERE session=?", [(key,) for key in live])
        if UsageIndex.history_enabled(db):
            for raw, in batches:
                sessions = defaultdict(list)
                for row in json.loads(raw):
                    if row[4] not in live and row[1] == "codex":
                        sessions[row[4]].append(row)
                for key, rows in sessions.items():
                    db.execute("INSERT OR IGNORE INTO codex_history VALUES(?,?)", (key, json_data(rows)))

    def history_action(self, action):
        with self.writer, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.version(db) != VERSION:
                raise ValueError("Wait for scan")
            if action in ("on", "off"):
                db.execute("INSERT OR REPLACE INTO meta VALUES('keep',?)", ("1" if action == "on" else "0",))
            elif action == "clear":
                db.execute("DELETE FROM codex_history")
            elif action == "import" and self.previous_index and self.history_enabled(db):
                with closing(sqlite3.connect(self.previous_index.as_uri() + "?mode=ro", uri=True)) as old:
                    old.execute("PRAGMA query_only=ON")
                    old.execute("BEGIN")
                    if self.version(old) != 5:
                        raise ValueError("Incompatible cache")
                    self.archive(db, old.execute("SELECT rows FROM files WHERE source='codex'"))
            else:
                raise ValueError("Invalid history operation")
            snapshot = self.load_snapshot(db)
            db.commit()
            with self.lock:
                self.snapshot = snapshot
                self.generation += 1

    @staticmethod
    def version(db):
        stored = db.execute("SELECT value FROM meta WHERE key='version'").fetchone()
        return int(stored[0]) if stored else 0

    def load_snapshot(self, db):
        stored = db.execute("SELECT value FROM meta WHERE key='scan'").fetchone()
        version = self.version(db)
        if not stored or version not in (*LEGACY_VERSIONS, VERSION):
            return None
        return self.make_snapshot(db, json.loads(stored[0]), version)

    def make_snapshot(self, db, metadata, version):
        plans = []
        plan_ids = {}
        breakdown = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0]))
        catalog, custom, factors = self.prices.billing()
        clients, oc_names = {}, {}
        archived = [key for key, in db.execute("SELECT session FROM codex_history")]
        metadata["history"] = {"keep": self.history_enabled(db), "sessions": archived,
                               "canImport": bool(self.previous_index and self.previous_index.is_file())}

        def display_rows():
            query = "SELECT path,rows FROM files UNION ALL SELECT NULL,rows FROM codex_history"
            for path, raw in db.execute(query):
                for row in json.loads(raw):
                    key = row[:5]
                    key[2] = display_model(key[2])
                    if key[1] == "agy":
                        clients[key[4]] = ag_client(Path(path))
                    if key[1] == "opencode" and len(row) > 14:
                        title = row.pop()
                        if title:
                            oc_names[key[4]] = title
                    if version < 4:
                        yield [*key, *row[5:]]
                        continue
                    recorded = row[5]
                    amounts = row[7:11]
                    standard = None
                    factor = 1
                    if version == 4:
                        # Keep the previous report readable until the upgrade commits.
                        price = tuple(row[6])
                        price = (price[0], tuple(price[1]), *price[2:])
                        values = row[7:]
                        overrides = None
                    else:
                        key_name = base_model(row[2])
                        price = price_for(row[2], row[0], row[6], catalog, {} if row[2] == GAP_MODEL else custom)
                        factor = factors.get(row[1] + "/" + key_name, factors.get(row[1] + "/*", 1))
                        if factor != 1 or key_name in custom:
                            standard = price_for(row[2], row[0], row[6], catalog).rates
                        if factor != 1:
                            price = price._replace(rates=tuple(None if r is None else r * factor for r in price.rates))
                        values = [*amounts, row[11], *price.estimate(amounts), *row[12:]]
                        overrides = custom.get(price.model)
                    signature = (recorded, price, base_model(row[2]), factor, standard)
                    if signature not in plan_ids:
                        plan_ids[signature] = len(plans)
                        model, rates, threshold, long_context, effective_from, effective_before = price
                        plans.append({
                            "recordedModel": recorded, "model": model, "rates": list(rates),
                            "priceKey": signature[2], "custom": overrides, "factor": factor, "standard": standard,
                            "threshold": threshold, "longContext": long_context,
                            "effectiveFrom": effective_from, "effectiveBefore": effective_before,
                        })
                    counts = breakdown[tuple(key)][plan_ids[signature]]
                    for i, amount in enumerate(amounts):
                        counts[i] += amount
                    yield [*key, *values]

        all_rows = combine_rows(display_rows())
        pricing = None
        if version >= 4:
            for row in all_rows:
                row.append([[i, *counts] for i, counts in breakdown[tuple(row[:5])].items()])
            if version == VERSION:
                metadata["pricesCheckedAt"] = catalog["updated"]
            pricing = {"plans": plans, "sources": PRICE_SOURCES, "checkedAt": metadata["pricesCheckedAt"],
                       "legacy": version != VERSION}
        identified = [Path(path) for (path,) in db.execute("SELECT path FROM files WHERE source='agy'")]
        try:
            names = titles(self.codex_root, identified)
        except OSError:
            names = {}
        names.update(oc_names)
        metadata["agyClients"] = clients
        metadata["gapModel"] = GAP_MODEL
        indexed_sessions = {row[4] for row in all_rows}
        return {
            **metadata, "rows": all_rows, "pricing": pricing,
            "titles": {key: value for key, value in names.items() if key in indexed_sessions},
            "today": datetime.now().date().isoformat(),
        }

    def start(self):
        with self.lock:
            if self.status["running"]:
                return False
            self.status = {"running": True, "done": 0, "total": 0,
                           "rebuilding": bool(self.snapshot and (self.snapshot["pricing"] or {}).get("legacy", True))}
        threading.Thread(target=self._scan, daemon=True, name="local-usage-scan").start()
        return True

    def _scan(self):
        try:
            self.scan_blocking()
        except IncompleteRebuild:
            with self.lock:
                self.status["error"] = "索引重建未完成，已保留旧报表。请检查数据源后重试。"
        except Exception:
            with self.lock:
                self.status["error"] = "刷新未完成。可重试，已完成的快照仍可查看。"
        finally:
            with self.lock:
                self.status["running"] = False

    def reprice(self):
        with self.writer, closing(self.connect()) as db:
            db.execute("BEGIN")
            snapshot = self.load_snapshot(db)
            with self.lock:
                self.snapshot = snapshot
                self.generation += 1

    def scan_blocking(self):
        with self.writer:
            return self._scan_files()

    def _scan_files(self):
        sources = {
            "codex": inspect_source(self.codex_root, discover_codex),
            "agy": inspect_source(self.agy_root, discover_antigravity),
            **{name: inspect_source(root, discover)
               for name, (root, discover) in self.optional_sources.items() if root is not None},
        }
        with self.lock:
            self.status["total"] = sum(len(paths) for paths, _ in sources.values())
        with closing(self.connect()) as db, db:
            # WAL readers keep seeing the last committed index until this scan commits.
            db.execute("BEGIN IMMEDIATE")
            version = self.version(db)
            if version > VERSION:
                raise ValueError("index was created by a newer application version")
            known = defaultdict(dict)
            for source, path, stamp in db.execute("SELECT source, path, stamp FROM files"):
                known[source][path] = stamp
            rebuilding = version != VERSION
            if rebuilding:
                db.execute("DELETE FROM files")
            done, cached = 0, 0
            diagnostics = {}
            incomplete = False
            for source, (paths, availability) in sources.items():
                previous = known[source]
                discovered = {str(path) for path in paths}
                read, errors, retained = 0, 0, 0
                revision = "074:" if source in ("codex", "agy") else ""
                for path in paths:
                    key = str(path)
                    try:
                        fingerprint = db_fingerprint(path)
                        unchanged = not rebuilding and previous.get(key) == revision + json_data(fingerprint)
                        if not unchanged:
                            rows, fingerprint = stable_summary(source, path, fingerprint)
                    except (OSError, ValueError, TypeError, sqlite3.Error, ZstdError):
                        errors += 1
                        retained += key in previous
                    else:
                        if unchanged:
                            cached += 1
                        else:
                            db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?)",
                                       (source, key, revision + json_data(fingerprint), json_data(rows)))
                        read += 1
                    done += 1
                    with self.lock:
                        self.status.update(done=done, source=source, cached=cached)
                if availability == "ok":
                    if not rebuilding:
                        gone = [(key,) for key in previous.keys() - discovered]
                        batches = []
                        if source == "codex":
                            for key in gone:
                                batches.extend(db.execute("SELECT rows FROM files WHERE path=?", key))
                        db.executemany("DELETE FROM files WHERE path=?", gone)
                        if source == "codex":
                            self.archive(db, batches)
                else:
                    retained = len(previous)
                diagnostics[source] = {"state": availability, "files": len(paths), "read": read,
                                       "errors": errors, "retained": retained, "scannedAt": local_time()}
                incomplete |= bool(errors or availability == "unreadable" or (retained and availability == "missing"))
            with self.lock:
                self.status["sources"] = diagnostics
            if version in LEGACY_VERSIONS and incomplete:
                raise IncompleteRebuild
            metadata = {"scannedAt": local_time(), "sources": diagnostics, "pricesCheckedAt": self.prices.view()[0]["updated"]}
            db.execute("INSERT OR REPLACE INTO meta VALUES ('version', ?)", (str(VERSION),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('scan',?)", (json_data(metadata),))
            snapshot = self.make_snapshot(db, metadata, VERSION)
        with self.lock:
            self.snapshot = snapshot
            self.generation += 1
        return snapshot

    def data(self):
        with self.lock:
            return self.snapshot, {**self.status, "generation": self.generation}
