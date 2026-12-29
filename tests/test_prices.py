import json
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from engine import UsageIndex, display_model
from price_updates import DAY, PriceStore
from pricing import BUILTIN, price_for, parse_catalog
from readers import ag_model
from test_usage import rollout, token_count

MODEL = "gpt-6.3-astra"


def revised():
    table = deepcopy(BUILTIN)
    table["revision"] += 1
    table["models"][MODEL]["rates"][0] = 9
    return table


class UpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = PriceStore(self.root)

    def test_fable_prices_and_070_upgrade(self):
        # A v0.7.0 installation can load the new models without replacing its EXE.
        old = deepcopy(BUILTIN)
        old["revision"] = 1
        for name in ("claude-fable-5-1", "claude-fable-5-2"):
            del old["models"][name]
        self.store.catalog = old
        with patch("price_updates.download", return_value=BUILTIN):
            self.assertEqual(self.store.check(manual=True), "updated")
        catalog = parse_catalog(self.store.cache.read_bytes())
        for name, rates in (("claude-fable-5-2", (8, .2, 10, 40)), ("claude-fable-5-1", (10, .25, 12.5, 50))):
            with self.subTest(model=name):
                self.assertIsNone(price_for(name, "2026-12-12", 100, old).model)
                plan = price_for(name, "2026-12-12", 300_000, catalog)
                self.assertEqual(plan.rates, rates)
                self.assertEqual(plan.estimate((100, 100, 100, 100))[1], 0)

    def test_astra(self):
        standard = price_for("openai/gpt-6.3-astra-max", "2026-12-12", 272000)
        self.assertEqual(standard.rates, (8, .4, 10, 40))
        self.assertEqual(standard.estimate((8000, 2000, 0, 1000)), (.1048, 0))
        self.assertEqual(price_for(MODEL, "2026-12-12", 272001).rates, (16, .8, 20, 60))

    def test_gemini_helium_and_control_routing(self):
        for raw in (
            "gemini-4-helium",
            "gemini-4-helium-high",
            "gemini-4-helium-xhigh",
            "gemini-helium",
            ag_model("Gemini Helium (XHigh)", 1559),
            ag_model("", 1556),
            ag_model("", 1559),
        ):
            with self.subTest(raw=raw):
                plan = price_for(raw, "2026-12-29", 500_000)
                self.assertEqual(plan.model, "gemini-4-helium")
                self.assertEqual(plan.rates, (1.5, 0.075, None, 7.5))
                self.assertFalse(plan.long_context)
                self.assertEqual(plan.estimate((1_000_000, 1_000_000, 0, 1_000_000)), (9.075, 0))
                self.assertEqual(display_model(raw), "gemini-4-helium")
        self.assertEqual(price_for("gemini-4-hydrogen-control", "2026-12-29", 10_000).model, "gemini-4-hydrogen")
        self.assertEqual(display_model("gemini-4-hydrogen-control"), "gemini-4-hydrogen")
        self.assertEqual(display_model("gemini-4-hydrogen-tiered-high"), "gemini-4-hydrogen")
        self.assertEqual(price_for(ag_model("", 1528), "2026-12-29", 10_000).model, "gemini-4-hydrogen")
        self.assertEqual(price_for(ag_model("", 1532), "2026-12-29", 10_000).model, "gemini-4-neon")
        self.assertEqual(price_for(ag_model("", 1405), "2026-12-29", 10_000).model, "claude-sonnet-5-5")

        old = deepcopy(BUILTIN)
        old["revision"] = 2
        del old["models"]["gemini-4-helium"]
        self.store.catalog = old
        with patch("price_updates.download", return_value=BUILTIN):
            self.assertEqual(self.store.check(manual=True), "updated")
        catalog = parse_catalog(self.store.cache.read_bytes())
        self.assertEqual(price_for("gemini-4-helium", "2026-12-29", 100, catalog).rates, (1.5, 0.075, None, 7.5))

    @patch("price_updates.download", return_value=BUILTIN)
    def test_daily_interval_restart_and_opt_out(self, fetch):
        with patch("price_updates.time.time", return_value=DAY):
            self.assertEqual(self.store.check(), "current")
            self.assertEqual(PriceStore(self.root).check(), "skip")
        with patch("price_updates.time.time", return_value=DAY * 2):
            self.assertEqual(self.store.check(), "current")
        self.store.configure({"auto": False})
        self.assertEqual(PriceStore(self.root).check(), "skip")
        self.assertEqual(self.store.check(manual=True), "current")
        PriceStore(self.root, offline=True).check(manual=True)
        self.assertEqual(fetch.call_count, 3)
        fetch.assert_called_with()

    def test_offline_corrupt_cache_and_rollback(self):
        with patch("price_updates.download", return_value=revised()):
            self.assertEqual(self.store.check(), "updated")
        self.assertEqual(PriceStore(self.root).view()[0], revised())
        with patch("price_updates.download", side_effect=OSError):
            self.assertEqual(self.store.check(manual=True), "failed")
            self.assertEqual(self.store.check(), "skip")
        with patch("price_updates.download", return_value=BUILTIN):
            self.assertEqual(self.store.check(manual=True), "failed")
        self.assertEqual(PriceStore(self.root).view()[0], revised())
        self.store.cache.write_bytes(b"invalid")
        self.assertEqual(PriceStore(self.root).view()[0], BUILTIN)

    def test_untrusted_input(self):
        for bad in ([-1, 2, 3, 4], [True, 2, 3, 4], [None] * 4, ["1", 2, 3, 4],
                    [1], [1e12, 0, 0, 0], [0, 0, float("nan"), 2]):
            with self.subTest(bad=bad):
                table = revised()
                table["models"][MODEL]["rates"] = bad
                with self.assertRaises(ValueError):
                    parse_catalog(json.dumps(table))
                with self.assertRaises(ValueError):
                    self.store.configure({"model": MODEL, "rates": bad})
        partial = revised()
        del partial["models"][MODEL]
        with patch("price_updates.download", return_value=partial):
            self.assertEqual(self.store.check(), "failed")
        self.assertEqual(self.store.view(), (BUILTIN, {}))

    def test_reprice_history_without_reading_logs(self):
        codex = self.root / "codex"
        rollout(codex, "both", token_count(MODEL, 100, 0, 20), token_count(MODEL, 300000, 0, 10))
        index = UsageIndex(self.root, codex, self.root / "agy")
        original = index.scan_blocking()["rows"][0]
        self.assertEqual(len(original[14]), 2)
        index.prices.configure({"model": MODEL, "rates": [None, None, None, 0]})
        with patch("engine.summarize_file", side_effect=AssertionError("read log again")):
            with patch("price_updates.download", return_value=revised()):
                self.assertEqual(index.prices.check(), "updated")
            index.reprice()
            row = index.data()[0]["rows"][0]
            self.assertAlmostEqual(row[10], 4.8009)
            self.assertEqual(row[5:10], original[5:10])
            other = UsageIndex(self.root, codex, self.root / "agy")
            self.assertEqual(other.data()[0]["rows"][0], row)
            other.prices.configure({"model": MODEL, "rates": None})
            other.reprice()
            self.assertAlmostEqual(other.data()[0]["rows"][0][10], 4.8023)

    def test_upgrade_from_060(self):
        codex = self.root / "codex"
        source = rollout(codex, "upgrade", token_count(MODEL, 10000, 2000, 1000))
        index = UsageIndex(self.root, codex, self.root / "agy")
        plan = [None, [None] * 4, None, False, None, None]
        old = ["2026-12-12", "codex", MODEL, "demo", "codex:upgrade", MODEL, plan,
               8000, 2000, 0, 1000, 0, 0, 11000, 1, 0]
        with closing(index.connect()) as db, db:
            db.execute("INSERT INTO files VALUES(?,?,?,?)", ("codex", str(source), "old", json.dumps([old])))
            db.executemany("INSERT INTO meta VALUES (?,?)", [
                ("version", "4"), ("scan", json.dumps({"pricesCheckedAt": "2026-11-21", "sources": {}}))])
        upgraded = UsageIndex(self.root, codex, self.root / "agy")
        self.assertEqual(upgraded.data()[0]["rows"][0][11], 11000)
        self.assertEqual(upgraded.scan_blocking()["rows"][0][10:12], [.1048, 0])
