"""Standard USD rates per million text tokens. Order: fresh, read, write, output."""

from datetime import date, datetime
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from typing import NamedTuple

PRICE_SOURCES = {
    "openai": "https://developers.openai.com/api/docs/pricing",
    "google": "https://ai.google.dev/gemini-api/docs/pricing",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
}


def valid_rates(rates):
    return (isinstance(rates, list) and len(rates) == 4 and any(x is not None for x in rates)
            and all(x is None or (type(x) in (int, float) and 0 <= x <= 1_000_000 and math.isfinite(x))
                    for x in rates))


def parse_catalog(raw):
    table = json.loads(raw)
    if (not isinstance(table, dict) or set(table) != {"schema", "revision", "updated", "models"}
            or type(table["schema"]) is not int or table["schema"] != 1
            or type(table["revision"]) is not int or not 1 <= table["revision"] <= 2**31
            or not isinstance(table["models"], dict) or not 1 <= len(table["models"]) <= 3000):
        raise ValueError("Invalid price catalog")
    date.fromisoformat(table["updated"])
    for model, rule in table["models"].items():
        if (not re.fullmatch(r"[a-z0-9][a-z0-9._:/-]{0,99}", model) or not isinstance(rule, dict)
                or set(rule) not in ({"rates"}, {"rates", "threshold", "long"}, {"rates", "change", "after"})
                or not valid_rates(rule["rates"])):
            raise ValueError("Invalid model or rates")
        if "long" in rule and (type(rule["threshold"]) is not int or not 1 <= rule["threshold"] <= 100_000_000
                               or not valid_rates(rule["long"])):
            raise ValueError("Invalid context tier")
        if "change" in rule:
            date.fromisoformat(rule["change"])
            if not valid_rates(rule["after"]):
                raise ValueError("Invalid price change")
    return table


BUILTIN = parse_catalog(Path(__file__).with_name("prices.json").read_bytes())


class Price(NamedTuple):
    model: str | None
    rates: tuple[float | None, ...]
    threshold: int | None
    long_context: bool
    effective_from: str | None
    effective_before: str | None

    def estimate(self, amounts):
        cost = sum(amount * rate for amount, rate in zip(amounts, self.rates) if rate is not None)
        unpriced = sum(amount for amount, rate in zip(amounts, self.rates) if rate is None)
        return cost / 1_000_000, unpriced


@lru_cache(maxsize=2048)
def base_model(model):
    name = model.lower().strip().replace(" ", "-")
    name = re.sub(r"^(openai|anthropic|google|gemini|vertex_ai)/", "", name)
    name = re.sub(r"-(\d{4}-\d\d-\d\d|\d{8})$", "", name)
    name = re.sub(r"(?<=\d)\.(?=\d(?:-|$))", "-", name) if name.startswith("claude-") else name
    if name.startswith(("gpt-", "gemini-", "claude-")):
        name = re.sub(r"-(?:extra-low|extra-high|x-?high|medium|high|low|max|minimal|none|(?:non-)?thinking|trial)$", "", name)
    if name.startswith("gemini-4-"):
        name = name.replace("-tiered", "").replace("-control", "").removesuffix("-preview")
    elif name.startswith("gemini-3.8-flash"):
        name = name.replace("-tiered", "")
    return {
        "gpt-5-codex": "gpt-5",
        "gpt-5.6": "gpt-5.6-sol",
        "gemini-helium": "gemini-4-helium",
    }.get(name, name)


def price_for(label, day, input_tokens, catalog=BUILTIN, custom=None):
    model = base_model(label)
    rule = catalog["models"].get(model, {})
    threshold = rule.get("threshold")
    long_context = threshold is not None and input_tokens > threshold
    cutoff = rule.get("change")
    changed = cutoff and day >= cutoff
    rates = rule.get("after" if changed else "long" if long_context else "rates", (None,) * 4)
    if custom and model in custom:
        rates = [base if override is None else override for base, override in zip(rates, custom[model])]
    elif not rule:
        model = None
    return Price(model, tuple(rates), threshold, long_context,
                 cutoff if changed else None, cutoff if not changed else None)


def estimate(event):
    day = datetime.fromtimestamp(event.timestamp).date().isoformat()
    amounts = (event.fresh, event.read, event.write, event.output)
    return price_for(event.model, day, sum(amounts[:3])).estimate(amounts)
