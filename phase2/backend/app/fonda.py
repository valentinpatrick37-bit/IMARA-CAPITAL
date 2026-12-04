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

def score_asset(asset: str, pillars: Mapping[str, int]) -> float:
    if asset not in WEIGHTS:
        raise ValueError(f"Unknown asset: {asset}")
    missing = REQUIRED[asset] - set(pillars)
    if missing:
        raise ValueError(f"Missing pillars for {asset}: {sorted(missing)}")
    # Values are ordinal -2..+2; normalize weighted result to -100..+100.
    return round(sum(WEIGHTS[asset][k] * max(-2, min(2, int(pillars[k]))) / 2 for k in WEIGHTS[asset]), 1)

def calculate_scores(pillars: Mapping[str, Mapping[str, int]]) -> dict:
    for asset in WEIGHTS:
        if asset not in pillars:
            raise ValueError(f"Missing asset: {asset}")
    usd, eur, gold, gbp, jpy = (score_asset(a, pillars[a]) for a in ("usd", "eur", "gold", "gbp", "jpy"))
    return {
        "usd":usd, "eur":eur, "gold":gold, "gbp":gbp, "jpy":jpy,
        "xauusd":gold, "eurusd":round((eur-usd)/2,1),
        "gbpusd":round((gbp-usd)/2,1), "usdjpy":round((usd-jpy)/2,1),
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
