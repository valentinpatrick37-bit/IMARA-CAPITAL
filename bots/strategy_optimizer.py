"""Deterministic, broker-local parameter search and robust ranking.

The optimizer only evaluates closed simulated trades.  It never sends orders.
The caller supplies a warm-up-inclusive replay and explicit UTC epoch bounds.
"""
from __future__ import annotations

from datetime import datetime, timezone
from itertools import product
import math
from statistics import pstdev
from typing import Callable

GRIDS = {
    "ema": {"qualityM5": [60, 65, 70, 75], "tpM5R": [1.5, 2.0, 2.5, 3.0], "pbSLBufferPips": [5.0, 8.0, 10.0, 12.0]},
    "asian_reint": {"arMinSweep": [5.0, 10.0, 15.0, 20.0], "arMinRatio": [1.2, 1.5, 2.0, 2.5], "arReintRRFixed": [1.5, 2.0, 3.0, 4.0]},
    "asian_brk": {"arRetestTol": [8.0, 12.0, 16.0, 20.0], "arRetestMax": [8, 12, 16, 20], "arBrkRRFixed": [1.5, 2.0, 3.0, 4.0]},
    "wick": {"wk_iScoreMin": [60, 65, 70, 75], "wk_iAtrMult": [0.2, 0.3, 0.4, 0.5], "wk_iTrailR": [1.0, 1.5, 2.0, 2.5]},
}
STRAT_ID = {"ema": 1, "asian_reint": 2, "asian_brk": 3, "wick": 4}
# Exit parameters are perturbed one at a time around the current configuration.
# This bounds replay cost and reduces the risk of fitting a large Cartesian grid.
EXIT_GRIDS = {
    "ema": {
        "beTriggerR": [0.5, 0.75, 1.0, 1.25, 1.5],
        "beProfitR": [0.0, 0.1, 0.25, 0.4],
        "trailTriggerR": [1.5, 2.0, 2.5, 3.0],
        "trailProfitR": [0.5, 0.75, 1.0, 1.25],
        "followStartR": [2.5, 3.0, 3.5, 4.0],
        "followStepR": [0.5, 1.0, 1.5],
        "followLagR": [0.5, 0.75, 1.0, 1.25],
    },
    "asian": {
        "BeTrigR": [0.5, 0.75, 1.0, 1.25, 1.5],
        "BeProfitR": [0.0, 0.1, 0.25, 0.4],
        "TrailTrigR": [1.5, 2.0, 2.5, 3.0],
        "TrailProfitR": [0.5, 0.75, 1.0, 1.25],
        "FollowStartR": [2.5, 3.0, 3.5, 4.0],
        "FollowStepR": [0.5, 1.0, 1.5],
        "FollowLagR": [0.5, 0.75, 1.0, 1.25],
    },
    "wick": {
        "wk_iBETrig": [0.5, 0.7, 0.9, 1.1],
        "wk_iBELock": [0.0, 0.1, 0.25, 0.4],
        "wk_iLockAt": [1.5, 2.0, 2.5, 3.0],
        "wk_iLockR": [0.5, 0.75, 1.0, 1.25],
        "wk_iTrailR": [1.5, 2.0, 2.5, 3.0],
        "wk_iTrailMult": [1.0, 1.25, 1.5, 1.75],
        "wk_iTpR": [0.0, 2.0, 3.0, 4.0],
        "wk_iMaxBars": [0, 12, 24, 36],
    },
}


def optimize_walk_forward(
    strategy: str,
    base_params: dict,
    evaluate: Callable[[dict], list[dict]],
    *,
    window_start: int,
    window_end: int,
    train_days: int = 30,
    test_days: int = 10,
    step_days: int = 10,
    min_train_trades: int = 30,
    min_test_trades: int = 10,
    management_grid: dict | None = None,
):
    """Rolling-origin walk-forward search; every candidate is replayed once.

    With the default 60-day window this creates three folds:
    train days 0-30/test 30-40, train 10-40/test 40-50,
    and train 20-50/test 50-60. Test folds do not overlap.
    """
    if strategy not in GRIDS:
        raise ValueError(f"Unknown strategy: {strategy}")
    if train_days <= 0 or test_days <= 0 or step_days <= 0:
        raise ValueError("walk-forward day lengths must be positive")
    duration = int(window_end) - int(window_start)
    if duration < (train_days + test_days) * 86400:
        raise ValueError("history window is too short for one walk-forward fold")

    folds = []
    train_start = int(window_start)
    while train_start + (train_days + test_days) * 86400 <= int(window_end):
        train_end = train_start + train_days * 86400
        test_end = train_end + test_days * 86400
        folds.append((train_start, train_end, test_end))
        train_start += step_days * 86400
    if not folds:
        raise ValueError("no complete walk-forward folds")

    def within(rows, start, end):
        return [r for r in closed_rows(rows)
                if _timestamp(r, "open") >= start
                and _timestamp(r, "open") < end
                and _timestamp(r, "close") < end
                and _timestamp(r, "close") > 0]

    def unique_trades(rows):
        # Training windows overlap by design. Deduplicate before reporting the
        # aggregate training sample so a trade is never counted multiple times.
        seen, unique = set(), []
        for row in sorted(rows, key=lambda r: (_timestamp(r, "close"), _timestamp(r, "open"))):
            key = (str(row.get("id", "")), _timestamp(row, "open"),
                   _timestamp(row, "close"), int(row.get("side", 0) or 0),
                   round(float(row.get("R", 0.0)), 8))
            if key not in seen:
                seen.add(key)
                unique.append(row)
        return unique

    baseline_rows = evaluate(dict(base_params))
    baseline_train = []
    baseline_test = []
    baseline_fold_train = []
    baseline_fold_test = []
    for a, b, d in folds:
        tr, te = within(baseline_rows, a, b), within(baseline_rows, b, d)
        baseline_fold_train.append(metrics(tr))
        baseline_fold_test.append(metrics(te))
        baseline_train.extend(tr)
        baseline_test.extend(te)
    baseline_train = unique_trades(baseline_train)
    baseline_test = unique_trades(baseline_test)
    baseline = {
        "train": metrics(baseline_train),
        "test": metrics(baseline_test),
        "fold_train": baseline_fold_train,
        "fold_test": baseline_fold_test,
        "window": metrics(within(baseline_rows, int(window_start), int(window_end))),
        "window_60d": metrics(within(baseline_rows, int(window_start), int(window_end))),
        "window_30d": metrics(baseline_test),
    }

    results = []
    for params in candidate_grid(strategy, base_params, management_grid=management_grid):
        rows = evaluate(params)
        train_rows, test_rows = [], []
        fold_train, fold_test = [], []
        for a, b, d in folds:
            tr, te = within(rows, a, b), within(rows, b, d)
            fold_train.append(metrics(tr))
            fold_test.append(metrics(te))
            train_rows.extend(tr)
            test_rows.extend(te)
        if len(train_rows) < min_train_trades:
            continue
        if any(m["trades"] < min_test_trades for m in fold_test):
            continue
        train_rows = unique_trades(train_rows)
        test_rows = unique_trades(test_rows)
        if len(train_rows) < min_train_trades:
            continue
        train_m, test_m = metrics(train_rows), metrics(test_rows)
        score = sum(robustness_score(m) for m in fold_train) / len(fold_train)
        results.append({
            "params": params, "train": train_m, "test": test_m,
            "fold_train": fold_train, "fold_test": fold_test,
            "window": metrics(within(rows, int(window_start), int(window_end))),
            "window_60d": metrics(within(rows, int(window_start), int(window_end))),
            "window_30d": test_m,
            "score": round(score, 6),
        })

    if not results:
        return {
            "status": "insufficient_data",
            "reason": "Échantillon insuffisant sur au moins une fenêtre walk-forward.",
            "candidates": 0, "folds": len(folds), "baseline": baseline,
        }
    results.sort(key=lambda item: item["score"], reverse=True)
    # Do not stop at the highest in-sample score: it may fail forward testing
    # while a lower-ranked candidate remains robust. Select the first candidate
    # in training-rank order that passes every independent out-of-sample gate.
    ranked_best = results[0]
    baseline_is_comparable = baseline["test"]["trades"] >= min_test_trades
    baseline_score = robustness_score(baseline["test"]) if baseline_is_comparable else None
    best = None
    rejection_reasons = {
        "fold_expectancy": 0,
        "aggregate_expectancy": 0,
        "baseline_not_beaten": 0,
    }
    for candidate in results:
        if any(m["expectancy_r"] <= 0 for m in candidate["fold_test"]):
            rejection_reasons["fold_expectancy"] += 1
            continue
        if candidate["test"]["net_r"] <= 0 or candidate["test"]["expectancy_r"] <= 0:
            rejection_reasons["aggregate_expectancy"] += 1
            continue
        if baseline_is_comparable and robustness_score(candidate["test"]) <= baseline_score:
            rejection_reasons["baseline_not_beaten"] += 1
            continue
        best = candidate
        break
    if best is None:
        if rejection_reasons["fold_expectancy"]:
            reason = "Aucun candidat ne conserve une espérance positive dans chaque fenêtre hors échantillon."
        elif rejection_reasons["aggregate_expectancy"]:
            reason = "Aucun candidat n'a un rendement agrégé positif hors échantillon."
        else:
            reason = "Aucun candidat ne surpasse les paramètres actuels hors échantillon."
        return {
            "status": "no_robust_candidate", "reason": reason,
            "candidates": len(results), "folds": len(folds),
            "best_train": ranked_best["train"], "best_test": ranked_best["test"],
            "best_fold_test": ranked_best["fold_test"],
            "rejection_reasons": rejection_reasons, "baseline": baseline,
        }
    return {
        "status": "proposal", "best": best, "candidates": len(results),
        "folds": len(folds), "baseline": baseline, "alternatives": results[1:4],
    }

def validate_proposal_params(strategy: str, params: dict) -> dict | None:
    """Validate legacy entry-only or complete entry+management proposals."""
    entry_grid = GRIDS.get(strategy)
    if not isinstance(params, dict) or not entry_grid:
        return None
    if strategy == "ema":
        exit_grid = EXIT_GRIDS["ema"]
    elif strategy in ("asian_reint", "asian_brk"):
        gold_grid = {"ar" + k: v for k, v in EXIT_GRIDS["asian"].items()}
        forex_grid = {"arFx" + k: v for k, v in EXIT_GRIDS["asian"].items()}
        valid_key_sets = (set(entry_grid), set(entry_grid) | set(gold_grid), set(entry_grid) | set(forex_grid))
        exit_grid = {**gold_grid, **forex_grid}
    else:
        exit_grid = EXIT_GRIDS["wick"]
    combined = {**entry_grid, **exit_grid}
    if strategy not in ("asian_reint", "asian_brk"):
        valid_key_sets = (set(entry_grid), set(combined))
    if not params or not set(params).issubset(set(combined)):
        return None
    validated = {}
    for key, value in params.items():
        allowed = combined.get(key)
        if allowed is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        number = float(value)
        if not math.isfinite(number) or not any(number == float(candidate) for candidate in allowed):
            return None
        validated[key] = int(number) if all(isinstance(candidate, int) for candidate in allowed) else number
    return validated



def _timestamp(row, field):
    try:
        return int(row.get(field) or 0)
    except (TypeError, ValueError):
        return 0


def closed_rows(rows):
    out = []
    for row in rows:
        try:
            if int(row.get("stat", 0)) != 0 and _timestamp(row, "close") > 0:
                value = float(row.get("R", 0.0))
                if value == value and abs(value) != float("inf"):
                    out.append(row)
        except (TypeError, ValueError):
            continue
    return out


def _max_loss_streak(values):
    current = maximum = 0
    for value in values:
        current = current + 1 if value < 0 else 0
        maximum = max(maximum, current)
    return maximum


def metrics(rows):
    rows = sorted(closed_rows(rows), key=lambda r: (_timestamp(r, "close"), _timestamp(r, "open")))
    rs = [float(r.get("R", 0.0)) for r in rows]
    if not rs:
        return {
            "trades": 0, "net_r": 0.0, "expectancy_r": 0.0,
            "max_dd_r": 0.0, "profit_factor": 0.0, "recovery": 0.0,
            "win_rate": 0.0, "max_loss_streak": 0, "monthly_stability": 0.0,
        }
    equity = peak = drawdown = gross_profit = gross_loss = 0.0
    # Standardized fractional-equity curve: 1% risk per 1R, independent of
    # account settings. This makes candidates comparable without changing risk.
    pct_equity = pct_peak = 100.0
    pct_drawdown = 0.0
    months = {}
    wins = 0
    for row, value in zip(rows, rs):
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        pct_equity *= max(0.0, 1.0 + value * 0.01)
        pct_peak = max(pct_peak, pct_equity)
        if pct_peak > 0:
            pct_drawdown = max(pct_drawdown, (pct_peak - pct_equity) / pct_peak * 100.0)
        gross_profit += max(0.0, value)
        gross_loss += abs(min(0.0, value))
        wins += value > 0
        stamp = _timestamp(row, "close") or _timestamp(row, "open")
        month = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m")
        months[month] = months.get(month, 0.0) + value
    net = sum(rs)
    month_values = list(months.values())
    pf = gross_profit / gross_loss if gross_loss else (99.0 if gross_profit else 0.0)
    return {
        "trades": len(rs), "net_r": round(net, 4),
        "expectancy_r": round(net / len(rs), 4), "max_dd_r": round(drawdown, 4),
        "max_dd_pct_at_1pct_risk": round(pct_drawdown, 4),
        "return_pct_at_1pct_risk": round(pct_equity - 100.0, 4),
        "profit_factor": round(pf, 4), "recovery": round(net / drawdown, 4) if drawdown else (99.0 if net > 0 else 0.0),
        "win_rate": round(wins / len(rs), 4), "max_loss_streak": _max_loss_streak(rs),
        "monthly_stability": round(pstdev(month_values), 4) if len(month_values) > 1 else 0.0,
    }


def robustness_score(m):
    """Bounded risk-adjusted ranking; sample size tempers small-sample winners."""
    sample_factor = math.sqrt(m["trades"] / (m["trades"] + 30.0)) if m["trades"] else 0.0
    expectancy = max(-2.0, min(2.0, m["expectancy_r"]))
    recovery = min(max(0.0, m["recovery"]), 5.0)
    profit_factor = min(max(0.0, m["profit_factor"]), 3.0)
    dd_penalty = min(m["max_dd_r"], 30.0) * 0.8
    pct_dd_penalty = min(m.get("max_dd_pct_at_1pct_risk", 0.0), 50.0) * 0.12
    stability_penalty = min(m["monthly_stability"], 20.0) * 0.25
    streak_penalty = max(0, m["max_loss_streak"] - 3) * 0.35
    return round(sample_factor * (
        expectancy * 8.0 + recovery * 2.0 + profit_factor * 1.5
        - dd_penalty - pct_dd_penalty - stability_penalty - streak_penalty
    ), 6)


def candidate_grid(strategy, base, management_grid=None):
    """Entry Cartesian grid plus one-factor exit perturbations around baseline."""
    keys = GRIDS[strategy]
    names = list(keys)
    seen = set()
    for values in product(*(keys[name] for name in names)):
        candidate = dict(base)
        candidate.update(dict(zip(names, values)))
        signature = tuple(sorted(candidate.items()))
        if signature not in seen:
            seen.add(signature)
            yield candidate
    for key, values in (management_grid or {}).items():
        if key not in base:
            continue
        for value in values:
            if value == base[key]:
                continue
            candidate = dict(base)
            candidate[key] = value
            if strategy == "wick":
                if not (candidate["wk_iBETrig"] < candidate["wk_iLockAt"]
                        and candidate["wk_iBETrig"] < candidate["wk_iTrailR"]):
                    continue
                if not (candidate["wk_iBELock"] <= candidate["wk_iLockR"] < candidate["wk_iLockAt"]):
                    continue
            signature = tuple(sorted(candidate.items()))
            if signature not in seen:
                seen.add(signature)
                yield candidate


def _in_window(rows, start_time, end_time):
    selected = []
    for row in closed_rows(rows):
        opened = _timestamp(row, "open")
        closed = _timestamp(row, "close")
        # Keep trades fully contained in the evaluation window. A position opened
        # before the window or closed after its end must not leak its outcome in.
        if opened >= start_time and (not end_time or (opened < end_time and closed < end_time)) and closed > 0:
            selected.append(row)
    return sorted(selected, key=lambda r: (_timestamp(r, "open"), _timestamp(r, "close")))


def optimize(
    strategy: str,
    base_params: dict,
    evaluate: Callable[[dict], list[dict]],
    *,
    split_time=None,
    window_start=None,
    window_end=None,
    min_train_trades=30,
    min_test_trades=10,
):
    """Replay candidates on 60d; rank on first 30d, validate on untouched recent 30d.

    window_start/split_time/window_end are UTC epoch seconds.  The caller must
    retain sufficient pre-window candles for indicator warm-up, then this module
    filters completed trades into the requested evaluation window.
    """
    if strategy not in GRIDS:
        raise ValueError(f"Unknown strategy: {strategy}")
    if window_start is not None and split_time is None:
        raise ValueError("split_time is required when window_start is supplied")

    def segments(rows):
        if window_start is None:
            closed = sorted(closed_rows(rows), key=lambda r: _timestamp(r, "open"))
            split = int(len(closed) * 0.70) if split_time is None else None
            if split is not None:
                return closed[:split], closed[split:], closed
            train = [r for r in closed if _timestamp(r, "open") < int(split_time)]
            test = [r for r in closed if _timestamp(r, "open") >= int(split_time)]
            return train, test, closed
        all_window = _in_window(rows, int(window_start), int(window_end or 0))
        # Exclude trades crossing the train/holdout boundary from BOTH segments.
        # Their final R is not known at the split, so including it in training
        # would contaminate the untouched validation period.
        train = [r for r in all_window
                 if _timestamp(r, "open") < int(split_time)
                 and _timestamp(r, "close") < int(split_time)]
        test = [r for r in all_window
                if _timestamp(r, "open") >= int(split_time)
                and _timestamp(r, "close") < int(window_end or 0)]
        return train, test, all_window

    baseline_train, baseline_test, baseline_all = segments(evaluate(dict(base_params)))
    baseline = {
        "train": metrics(baseline_train), "test": metrics(baseline_test),
        "window_60d": metrics(baseline_all), "window_30d": metrics(baseline_test),
    }
    results = []
    for params in candidate_grid(strategy, base_params):
        train, test, all_window = segments(evaluate(params))
        if len(train) < min_train_trades or len(test) < min_test_trades:
            continue
        train_m, test_m, all_m = metrics(train), metrics(test), metrics(all_window)
        score = robustness_score(train_m)
        results.append({
            "params": params, "train": train_m, "test": test_m,
            "window_60d": all_m, "window_30d": test_m, "score": round(score, 4),
        })
    if not results:
        return {
            "status": "insufficient_data",
            "reason": "Échantillon insuffisant : minimum de trades non atteint sur l'entraînement ou la validation récente.",
            "candidates": 0, "baseline": baseline,
        }
    results.sort(key=lambda x: x["score"], reverse=True)
    best = results[0]
    if best["test"]["net_r"] <= 0 or best["test"]["expectancy_r"] <= 0:
        return {
            "status": "no_robust_candidate",
            "reason": "Le meilleur candidat d'entraînement ne confirme pas son edge sur les 30 jours de validation récents.",
            "candidates": len(results), "best_train": best["train"],
            "best_test": best["test"], "baseline": baseline,
        }
    if baseline["test"]["trades"] >= min_test_trades and robustness_score(best["test"]) <= robustness_score(baseline["test"]):
        return {
            "status": "no_robust_candidate",
            "reason": "Le candidat ne surpasse pas les paramètres actuels sur la validation récente.",
            "candidates": len(results), "best_train": best["train"],
            "best_test": best["test"], "baseline": baseline,
        }
    return {
        "status": "proposal", "best": best, "candidates": len(results),
        "baseline": baseline, "alternatives": results[1:4],
    }
