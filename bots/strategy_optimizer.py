"""Deterministic, broker-local parameter search and robust ranking."""
from __future__ import annotations
from itertools import product
from math import isfinite
from statistics import pstdev
from typing import Callable

GRIDS = {
    "ema": {"qualityM5": [65, 70, 75], "tpM5R": [1.5, 2.0, 2.5], "pbSLBufferPips": [5.0, 8.0, 10.0]},
    "asian_reint": {"arMinSweep": [5.0, 10.0, 15.0], "arMinRatio": [1.2, 1.5, 2.0], "arMinReDepth": [15.0, 20.0, 25.0]},
    "asian_brk": {"arRetestTol": [10.0, 15.0, 20.0], "arRetestMax": [10, 15, 20], "arRetestMin": [0, 1, 2]},
    "wick": {"wk_iScoreMin": [65, 70, 75], "wk_iAtrMult": [0.2, 0.3, 0.4], "wk_iTrailR": [1.0, 1.5, 2.0]},
}
STRAT_ID = {"ema": 1, "asian_reint": 2, "asian_brk": 3, "wick": 4}

def closed_rows(rows):
    return [r for r in rows if int(r.get("stat", 0)) != 0 and int(r.get("close") or 0) > 0]

def metrics(rows):
    rows = sorted(closed_rows(rows), key=lambda r: int(r.get("close") or 0))
    rs = [float(r.get("R", 0.0)) for r in rows]
    if not rs:
        return {"trades": 0, "net_r": 0.0, "expectancy_r": 0.0, "max_dd_r": 0.0, "profit_factor": 0.0, "recovery": 0.0, "monthly_stability": 0.0}
    eq = peak = dd = gross_profit = gross_loss = 0.0
    months = {}
    for row, value in zip(rows, rs):
        eq += value
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
        gross_profit += max(0.0, value)
        gross_loss += abs(min(0.0, value))
        ts = int(row.get("close") or row.get("open") or 0)
        month = __import__("datetime").datetime.fromtimestamp(ts, __import__("datetime").timezone.utc).strftime("%Y-%m")
        months[month] = months.get(month, 0.0) + value
    net = sum(rs)
    month_values = list(months.values())
    pf = gross_profit / gross_loss if gross_loss else (99.0 if gross_profit else 0.0)
    return {"trades": len(rs), "net_r": round(net, 4), "expectancy_r": round(net / len(rs), 4),
            "max_dd_r": round(dd, 4), "profit_factor": round(pf, 4),
            "recovery": round(net / dd, 4) if dd else (99.0 if net > 0 else 0.0),
            "monthly_stability": round(pstdev(month_values), 4) if len(month_values) > 1 else 0.0}

def robustness_score(m):
    # Favor net R and recovery; penalize drawdown and month-to-month dispersion.
    return (m["net_r"] * 0.35 + m["recovery"] * 2.0 + min(m["profit_factor"], 5.0) * 1.5
            + m["expectancy_r"] * 10.0 - m["max_dd_r"] * 0.8 - m["monthly_stability"] * 0.25)

def candidate_grid(strategy, base):
    keys = GRIDS[strategy]
    names = list(keys)
    for values in product(*(keys[name] for name in names)):
        candidate = dict(base)
        candidate.update(dict(zip(names, values)))
        yield candidate

def optimize(strategy: str, base_params: dict, evaluate: Callable[[dict], list[dict]],
              *, split_time=None, min_train_trades=30, min_test_trades=10):
    """evaluate(params) returns chronological closed+open rows; only train ranks candidates."""
    if strategy not in GRIDS:
        raise ValueError(f"Unknown strategy: {strategy}")
    baseline_rows = sorted(closed_rows(evaluate(dict(base_params))), key=lambda r: int(r.get("open") or 0))
    if split_time is None:
        baseline_split = int(len(baseline_rows) * 0.70)
        baseline_train, baseline_test = baseline_rows[:baseline_split], baseline_rows[baseline_split:]
    else:
        baseline_train = [r for r in baseline_rows if int(r.get("open") or 0) < int(split_time)]
        baseline_test = [r for r in baseline_rows if int(r.get("open") or 0) >= int(split_time)]
    baseline = {"train": metrics(baseline_train), "test": metrics(baseline_test)}
    results = []
    for params in candidate_grid(strategy, base_params):
        rows = evaluate(params)
        closed = sorted(closed_rows(rows), key=lambda r: int(r.get("open") or 0))
        if len(closed) < min_train_trades + min_test_trades:
            continue
        if split_time is None:
            split = int(len(closed) * 0.70)
            train, test = closed[:split], closed[split:]
        else:
            train = [r for r in closed if int(r.get("open") or 0) < int(split_time)]
            test = [r for r in closed if int(r.get("open") or 0) >= int(split_time)]
        if len(train) < min_train_trades or len(test) < min_test_trades:
            continue
        train_m, test_m = metrics(train), metrics(test)
        score = robustness_score(train_m)
        results.append({"params": params, "train": train_m, "test": test_m, "score": round(score, 4)})
    if not results:
        return {"status": "insufficient_data", "reason": "Pas assez de trades clôturés pour une validation train/test.", "candidates": 0, "baseline": baseline}
    results.sort(key=lambda x: x["score"], reverse=True)
    best = results[0]
    # Do not publish a proposal if the untouched recent segment rejects the edge.
    if best["test"]["net_r"] <= 0 or best["test"]["expectancy_r"] <= 0:
        return {"status": "no_robust_candidate", "reason": "Le meilleur candidat d'entraînement ne confirme pas son edge sur la période récente.",
                "candidates": len(results), "best_train": best["train"], "best_test": best["test"], "baseline": baseline}
    if (baseline["test"]["trades"] >= min_test_trades
            and robustness_score(best["test"]) <= robustness_score(baseline["test"])):
        return {"status": "no_robust_candidate", "reason": "Le candidat ne surpasse pas suffisamment les paramètres actuels sur la validation récente.",
                "candidates": len(results), "best_train": best["train"], "best_test": best["test"], "baseline": baseline}
    return {"status": "proposal", "best": best, "candidates": len(results),
            "baseline": baseline, "alternatives": results[1:4]}
