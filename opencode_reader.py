"""Read local OpenCode billing metadata. No session totals or message bodies are stored."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from readers import UNKNOWN_MODEL, Usage, clean_model, db_fingerprint, local_project, object_or_empty, usage_counts


def database_path(home):
    folder = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "opencode"
    override = os.environ.get("OPENCODE_DB")
    if not override:
        return folder / "opencode.db"
    path = Path(override).expanduser()
    return path if path.is_absolute() else folder / path


def discover_opencode(path):
    return [path] if path.is_file() else []


def _messages(db, tables, modern):
    message, session = ("session_message", "session_v2") if modern else ("message", "session")
    if message not in tables:
        return
    columns = {row[1] for row in db.execute(f'PRAGMA table_info("{message}")')}
    # Identifiers are constant; avoid reading credential, part or blob tables.
    kind = 'm."type"' if "type" in columns else "NULL"
    created = "m.time_created" if "time_created" in columns else "NULL"
    meta = {row[1] for row in db.execute(f'PRAGMA table_info("{session}")')} if session in tables else set()
    join = f'LEFT JOIN "{session}" s ON s.id=m.session_id' if "id" in meta else ""
    directory = "s.directory" if join and "directory" in meta else "NULL"
    title = "s.title" if join and "title" in meta else "NULL"
    query = f'SELECT m.id,m.session_id,{kind},{created},m.data,{directory},{title} FROM "{message}" m {join}'
    for identity, sid, role, created_ms, raw, folder, name in db.execute(query):
        if not identity or not sid or not isinstance(raw, (str, bytes)):
            continue
        try:
            data = object_or_empty(json.loads(raw))
        except (ValueError, RecursionError):
            continue
        if (role or data.get("role")) != "assistant":
            continue
        tokens = object_or_empty(data.get("tokens"))
        fresh, output, reasoning = usage_counts(tokens, "input", "output", "reasoning")
        read, write = usage_counts(object_or_empty(tokens.get("cache")), "read", "write")
        # OpenCode exposes separate output and reasoning; some providers
        # report an inclusive output. Respect a matching explicit total.
        total = tokens.get("total")
        if not (reasoning <= output and total == fresh + read + write + output):
            output += reasoning
        if not (fresh or output or read or write):
            continue
        times = object_or_empty(data.get("time"))
        ms = next((t for t in (times.get("created"), created_ms, times.get("completed"))
                   if type(t) in (int, float) and 1e12 <= t < 1e14), None)
        if not ms:
            continue
        model = object_or_empty(data.get("model"))
        label = clean_model(model.get("id")) or clean_model(data.get("modelID")) or UNKNOWN_MODEL
        provider = clean_model(model.get("providerID")) or clean_model(data.get("providerID"))
        project = local_project(folder) or local_project(object_or_empty(data.get("path")).get("cwd"))
        yield str(identity), Usage(ms / 1000, label, project, str(sid)[:150], fresh, read, write, output,
                                   reasoning, recorded_model=f"{provider} / {label}" if provider else label,
                                   title=name[:200] if isinstance(name, str) else "")


def read_opencode(path):
    stamp = db_fingerprint(path)
    immutable = not path.with_name(path.name + "-wal").exists()
    uri = path.as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables.intersection({"session_message", "message"}):
            raise ValueError("Unknown OpenCode database layout")
        seen = set()
        for modern in (True, False):
            for key, event in _messages(db, tables, modern):
                if key not in seen:
                    seen.add(key)
                    yield event
    if immutable and db_fingerprint(path) != stamp:
        raise OSError("OpenCode database changed during read")
