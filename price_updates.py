"""Only download public data from this repository. No local data in network requests."""

from http.client import HTTPException
import json
from pathlib import Path
import re
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pricing import BUILTIN, base_model, parse_catalog, valid_rates

REPO = "shushuyang231/agent-usage-desk"
URLS = (f"https://raw.githubusercontent.com/{REPO}/main/prices.json",
        f"https://api.github.com/repos/{REPO}/contents/prices.json?ref=main")
LIMIT = 512 * 1024
DAY = 86400


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download():
    client = build_opener(NoRedirect)
    for url in URLS:
        request = Request(url, headers={"Accept": "application/vnd.github.raw+json",
                                        "User-Agent": "AgentUsageDesk"})
        try:
            with client.open(request, timeout=8) as response:
                data = response.read(LIMIT + 1)
                if response.status == 200 and len(data) <= LIMIT:
                    return parse_catalog(data)
        except (OSError, HTTPException, ValueError, TypeError, RecursionError):
            continue
    raise OSError("No valid catalog available")


def save(path, data):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    pending.replace(path)


def valid_name(name):
    return isinstance(name, str) and re.fullmatch(r"[\w.()/:-]{1,100}", name) and name == base_model(name)


def valid_factor(key, value):
    if not isinstance(key, str):
        return False
    source, _, model = key.partition("/")
    return (source in ("codex", "agy", "claude", "dsh", "opencode") and
            (model == "*" or valid_name(model)) and type(value) in (int, float) and 0 <= value <= 1000)


class PriceStore:
    def __init__(self, root, offline=False):
        self.settings = Path(root) / "price-settings.json"
        self.cache = Path(root) / "price-cache.json"
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.offline = offline
        self.catalog = BUILTIN
        self.custom = {}
        self.factors = {}
        self.auto = True
        self.last = 0
        self.failed = False
        try:
            cached = parse_catalog(self.cache.read_bytes())
            if cached["revision"] > BUILTIN["revision"]:
                self.catalog = cached
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        try:
            config = json.loads(self.settings.read_bytes())
            self.auto = config["auto"] is True
            self.failed = config.get("failed") is True
            if type(config["last"]) is int and 0 <= config["last"] <= time.time():
                self.last = config["last"]
            if isinstance(config.get("factors"), dict):
                self.factors = {k: v for k, v in config["factors"].items() if valid_factor(k, v)}
            if isinstance(config["custom"], dict):
                self.custom = {k: v for k, v in config["custom"].items() if valid_name(k) and valid_rates(v)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            self.auto = False

    def view(self):
        # Replaced as a whole, never mutated during report generation.
        with self.lock:
            return self.catalog, self.custom

    def billing(self):
        with self.lock:
            return self.catalog, self.custom, self.factors

    def info(self):
        with self.lock:
            return {"auto": self.auto, "offline": self.offline, "last": self.last,
                    "failed": self.failed, "custom": self.custom, "factors": self.factors, "updated": self.catalog["updated"],
                    "revision": self.catalog["revision"], "cached": self.catalog is not BUILTIN,
                    "models": self.catalog["models"]}

    def persist(self, auto, custom, last, failed, factors=None):
        factors = self.factors if factors is None else factors
        save(self.settings, {"auto": auto, "custom": custom, "last": last, "failed": failed, "factors": factors})
        self.factors = factors
        self.auto, self.custom, self.last, self.failed = auto, custom, last, failed

    def configure(self, data):
        with self.lock:
            if not isinstance(data, dict):
                raise ValueError
            if set(data) == {"key", "factor"}:
                key, value = data["key"], data["factor"]
                if not valid_factor(key, 1 if value is None else value):
                    raise ValueError
                factors = self.factors.copy()
                if value is None:
                    factors.pop(key, None)
                else:
                    factors[key] = value
                self.persist(self.auto, self.custom, self.last, self.failed, factors)
                return True
            if set(data) == {"auto"} and type(data["auto"]) is bool:
                self.persist(data["auto"], self.custom, self.last, self.failed)
                return False
            if set(data) != {"model", "rates"} or not valid_name(data["model"]):
                raise ValueError
            custom = self.custom.copy()
            if data["rates"] is None:
                custom.pop(data["model"], None)
            elif valid_rates(data["rates"]):
                custom[data["model"]] = data["rates"]
            else:
                raise ValueError
            self.persist(self.auto, custom, self.last, self.failed)
            return True

    def check(self, manual=False):
        if self.offline or not self.busy.acquire(blocking=False):
            return "busy"
        try:
            with self.lock:
                if not manual and (not self.auto or 0 <= time.time() - self.last < DAY):
                    return "skip"
            try:
                candidate = download()
                with self.lock:
                    if candidate["revision"] < self.catalog["revision"]:
                        raise ValueError("Older catalog")
                    if candidate["revision"] == self.catalog["revision"]:
                        if candidate != self.catalog:
                            raise ValueError("Conflicting catalog")
                        result = "current"
                    else:
                        if not self.catalog["models"].keys() <= candidate["models"].keys():
                            raise ValueError("Incomplete catalog")
                        save(self.cache, candidate)
                        result = "updated"
                    self.persist(self.auto, self.custom, int(time.time()), False)
                    self.catalog = candidate if result == "updated" else self.catalog
                    return result
            except (OSError, ValueError, TypeError, RecursionError):
                with self.lock:
                    self.persist(self.auto, self.custom, int(time.time()), True)
                return "failed"
        finally:
            self.busy.release()

    def monitor(self, on_change):
        while True:
            try:
                if self.check() == "updated":
                    on_change()
            except OSError:
                pass  # A read-only state directory must not stop local reporting.
            time.sleep(300)
