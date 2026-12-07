from datetime import datetime, timezone
from typing import Mapping

WEIGHTS = {
    "usd": {"fed":30, "inflation":20, "labor":20, "yields":20, "risk":10},
    "eur": {"ecb":30, "hicp":20, "growth":20, "spread":20, "risk":10},
    "gold": {"real":35, "usd":25, "haven":20, "flows":10, "cb":10},
    "gbp": {"policy":25, "inflation":20, "labor":15, "growth":15, "spread":15, "risk":10},
    "jpy": {"policy":25, "inflation":20, "labor":15, "growth":15, "spread":15, "risk":10},
}
REQUIRED = {k:set(v) for k,v in WEIGHTS.items()}


MANUAL_FIELDS = {
    "usd": {"fed", "risk"},
    "eur": {"ecb", "risk"},
    "gold": {"haven", "flows", "cb"},
    "gbp": {"policy", "spread", "risk"},
    "jpy": {"policy", "spread", "risk"},
}

def normalize_manual_touched(pillars: Mapping[str, Mapping[str, int]], manual_touched=None) -> list[str]:
    """Return only real manual fields; explicit zero is valid, untouched defaults are not."""
    allowed = {
        f"{asset}.{field}"
        for asset, fields in MANUAL_FIELDS.items()
        for field in fields
    }
    if isinstance(manual_touched, list):
        candidates = {str(item) for item in manual_touched}
    else:
        candidates = {
            f"{asset}.{field}"
            for asset, fields in pillars.items()
            if isinstance(fields, Mapping)
            for field, value in fields.items()
            if field in MANUAL_FIELDS.get(asset, set())
            and isinstance(value, (int, float))
            and float(value) != 0.0
        }
    valid = set()
    for item in candidates & allowed:
        asset, field = item.split(".", 1)
        values = pillars.get(asset, {})
        value = values.get(field) if isinstance(values, Mapping) else None
        if isinstance(value, (int, float)):
            valid.add(item)
    return sorted(valid)

def score_asset(asset: str, pillars: Mapping[str, int]) -> float:
    if asset not in WEIGHTS:
        raise ValueError(f"Unknown asset: {asset}")
    missing = REQUIRED[asset] - set(pillars)
    if missing:
        raise ValueError(f"Missing pillars for {asset}: {sorted(missing)}")
    # Values are ordinal -2..+2; normalize weighted result to -100..+100.
    return round(sum(WEIGHTS[asset][k] * max(-2, min(2, int(pillars[k]))) / 2 for k in WEIGHTS[asset]), 1)

def calculate_scores(pillars: Mapping[str, Mapping[str, int]]) -> dict:
    # USD/EUR/GOLD remain mandatory for legacy callers. GBP/JPY are optional:
    # absent or incomplete pillars produce unavailable pair scores, never a fake neutral.
    for asset in ("usd", "eur", "gold"):
        if asset not in pillars:
            raise ValueError(f"Missing asset: {asset}")
    usd, eur, gold = (score_asset(a, pillars[a]) for a in ("usd", "eur", "gold"))

    def optional_score(asset: str):
        values = pillars.get(asset)
        if not isinstance(values, Mapping) or REQUIRED[asset] - set(values):
            return None
        return score_asset(asset, values)

    gbp = optional_score("gbp")
    jpy = optional_score("jpy")
    return {
        "usd":usd, "eur":eur, "gold":gold, "gbp":gbp, "jpy":jpy,
        "xauusd":gold, "eurusd":round((eur-usd)/2,1),
        "gbpusd":round((gbp-usd)/2,1) if gbp is not None else None,
        "usdjpy":round((usd-jpy)/2,1) if jpy is not None else None,
    }

def build_report(pillars: Mapping[str, Mapping[str, int]], notes: str = "") -> dict:
    scores = calculate_scores(pillars)
    return {
        "report_date": datetime.now(timezone.utc).date().isoformat(),
        "slot": "morning",
        "slot_idx": 0,
        "pillars": pillars,
        "scores": scores,
        "notes": notes,
        "provenance": "manual_or_verified_provider_observations",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
