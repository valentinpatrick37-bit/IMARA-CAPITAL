"""Adaptive per-account/per-symbol strategy governor.

This module only controls NEW entries. It never closes or modifies live positions.
All thresholds are intentionally conservative and use closed simulated/live R rows.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any
import math
import random
import time

STRATEGY_IDS = {1: "ema", 2: "asian_reint", 3: "asian_brk", 4: "wick"}
VALID_MODES = {"AUTO", "ON", "OFF"}
RISK_MULTIPLIERS = {"ACTIVE": 1.0, "WATCH": 0.5, "OFF": 0.0, "PROBATION": 0.25}

def _closed_records(rows):
    out = []
    for row in rows:
        try:
            if int(row.get("stat", 0)) == 0:
                continue
            r = float(row.get("R", 0.0))
            close = int(row.get("close") or row.get("open") or 0)
            if close > 0 and math.isfinite(r):
                out.append(row)
        except (TypeError, ValueError):
            continue
    return sorted(out, key=lambda row: (int(row.get("close") or row.get("open") or 0),
                                        int(row.get("open") or 0), str(row.get("id", ""))))

def _trade_key(row):
    close = int(row.get("close") or row.get("open") or 0)
    opened = int(row.get("open") or 0)
    return f"{close:020d}|{opened:020d}|{row.get('id', '')}|{float(row.get('R', 0.0)):.8f}"

def latest_trade_key(rows):
    records = _closed_records(rows)
    return _trade_key(records[-1]) if records else ""

def _closed(rows):
    return [(int(row.get("close") or row.get("open") or 0), float(row.get("R", 0.0)))
            for row in _closed_records(rows)]

def _metrics(rows):
    records = _closed_records(rows)
    values = [float(row.get("R", 0.0)) for row in records]
    # Keep actual net R (including small BE costs) in expectancy and drawdown,
    # but never classify a BE as a win or a loss for WR / losing-streak logic.
    decisive = [row for row in records if int(row.get("stat", 0) or 0) in (-1, 1)]
    wins = sum(1 for row in decisive if int(row.get("stat", 0) or 0) == 1)
    losses = sum(1 for row in decisive if int(row.get("stat", 0) or 0) == -1)
    eq = peak = dd = gross_win = gross_loss = 0.0
    for value in values:
        eq += value
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    for row in decisive:
        value = float(row.get("R", 0.0))
        if int(row.get("stat", 0) or 0) == 1:
            gross_win += max(0.0, value)
        elif int(row.get("stat", 0) or 0) == -1:
            gross_loss += abs(min(0.0, value))
    outcome_values = [1.0 if int(row.get("stat", 0) or 0) == 1 else -1.0
                      for row in decisive]
    n = len(values)
    decisive_n = len(decisive)
    return {
        "trades": n,
        "decisive_trades": decisive_n,
        "breakeven_trades": n - decisive_n,
        "net_r": round(sum(values), 4),
        "expectancy_r": round(sum(values) / n, 4) if n else 0.0,
        "max_dd_r": round(dd, 4),
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss else (99.0 if gross_win else 0.0),
        "win_rate": round(wins / decisive_n, 4) if decisive_n else 0.0,
        "loss_streak": _max_loss_streak(outcome_values),
        "loss_streak_99": _loss_streak_99([float(row.get("R", 0.0)) for row in decisive][-25:]),
    }

def _max_loss_streak(values):
    cur = best = 0
    for value in values:
        cur = cur + 1 if value < 0 else 0
        best = max(best, cur)
    return best

def _loss_streak_99(values, simulations=1000):
    """99th percentile of maximum losing streak under the observed win rate."""
    n = len(values)
    if n < 10:
        return n + 1
    wins = sum(1 for value in values if value > 0)
    p_win = wins / n
    if p_win <= 0.0:
        return n + 1
    if p_win >= 1.0:
        return 1
    rng = random.Random("%d|%d|%.4f" % (n, wins, sum(values)))
    maxima = []
    for _ in range(simulations):
        cur = best = 0
        for _ in range(n):
            if rng.random() < p_win:
                cur = 0
            else:
                cur += 1
                best = max(best, cur)
        maxima.append(best)
    maxima.sort()
    return maxima[min(simulations - 1, int(simulations * 0.99))]

@dataclass
class StrategyState:
    state: str = "ACTIVE"
    manual_mode: str = "AUTO"
    reason: str = "Initialisation"
    risk_multiplier: float = 1.0
    changed_at: float = 0.0
    trades_at_change: int = 0
    last_evaluated_count: int = 0
    last_evaluated_key: str = ""
    state_change_key: str = ""
    metrics: dict[str, Any] | None = None

class StrategyGovernor:
    """Hysteresis state machine: ACTIVE -> WATCH -> OFF -> PROBATION -> ACTIVE."""
    def __init__(self, min_watch_trades=12, min_off_trades=25,
                 min_reactivate_trades=20, probation_trades=10):
        self.min_watch_trades = int(min_watch_trades)
        self.min_off_trades = int(min_off_trades)
        self.min_reactivate_trades = int(min_reactivate_trades)
        self.probation_trades = int(probation_trades)
        self.states: dict[str, StrategyState] = {}

    @staticmethod
    def key(symbol: str, strategy: str) -> str:
        return f"{str(symbol).upper()}|{str(strategy).lower()}"

    def get(self, symbol, strategy):
        return self.states.setdefault(self.key(symbol, strategy), StrategyState())

    def set_manual(self, symbol, strategy, mode):
        mode = str(mode or "AUTO").upper()
        if mode not in VALID_MODES:
            raise ValueError("manual mode must be AUTO, ON or OFF")
        st = self.get(symbol, strategy)
        if mode != st.manual_mode:
            baseline = int((st.metrics or {}).get("trades", st.last_evaluated_count) or 0)
            st.trades_at_change = max(st.trades_at_change, baseline)
            st.last_evaluated_count = max(st.last_evaluated_count, baseline)
            st.state_change_key = st.last_evaluated_key
        st.manual_mode = mode
        if mode == "ON":
            st.state, st.reason, st.risk_multiplier = "ACTIVE", "Activation manuelle", 1.0
        elif mode == "OFF":
            st.state, st.reason, st.risk_multiplier = "OFF", "Désactivation manuelle", 0.0
        st.changed_at = time.time()
        return st

    def effective(self, symbol, strategy):
        st = self.get(symbol, strategy)
        if st.manual_mode == "ON":
            return True, 1.0, st
        if st.manual_mode == "OFF":
            return False, 0.0, st
        mult = RISK_MULTIPLIERS.get(st.state, 1.0)
        return mult > 0, mult, st

    def evaluate(self, symbol, strategy, rows, now=None):
        st = self.get(symbol, strategy)
        records = _closed_records(rows)
        latest_key = _trade_key(records[-1]) if records else ""
        if not latest_key:
            return st, None
        if latest_key == st.last_evaluated_key:
            # Refresh diagnostics after a code upgrade even when no new trade
            # arrived. Do not trigger a state transition without a new close.
            st.metrics = _metrics(rows)
            st.last_evaluated_count = st.metrics["trades"]
            return st, None
        closed = [(int(row.get("close") or row.get("open") or 0), float(row.get("R", 0.0))) for row in records]
        metrics = _metrics(rows)
        st.metrics = metrics
        count = metrics["trades"]
        st.last_evaluated_count = count
        st.last_evaluated_key = latest_key
        if st.manual_mode != "AUTO":
            return st, None
        # Governor transitions are based on decisive closed trades only.
        # BE rows remain in net expectancy / drawdown, but cannot create a
        # false win-rate improvement or an artificial losing streak.
        decisive_records = [row for row in records if int(row.get("stat", 0) or 0) in (-1, 1)]
        recent12_rows = decisive_records[-12:]
        recent25_records = decisive_records[-25:]
        recent12 = [float(row.get("R", 0.0)) for row in recent12_rows]
        recent25_rows = [(int(row.get("close") or row.get("open") or 0), float(row.get("R", 0.0)))
                         for row in recent25_records]
        recent25 = [r for _, r in recent25_rows]
        recent25_metrics = _metrics(recent25_records)
        streak99_12 = _loss_streak_99(recent12)
        streak99_25 = _loss_streak_99(recent25)
        # One-sided CUSUM against a modest +0.10R reference expectancy.
        cusum = 0.0
        for value in recent12:
            cusum = min(0.0, cusum + value - 0.10)
        event = None
        old = st.state
        if old == "ACTIVE" and len(recent12) >= self.min_watch_trades:
            if ((sum(recent12) / len(recent12) < -0.05 and sum(recent12) <= -1.0)
                    or cusum <= -2.5 or _max_loss_streak(recent12) >= streak99_12):
                st.state, st.reason = "WATCH", "Dégradation détectée par espérance glissante / CUSUM"
        elif old == "WATCH":
            if (len(recent25) >= self.min_off_trades and sum(recent25) / len(recent25) < -0.12
                    and (recent25_metrics["max_dd_r"] >= 3.0
                         or _max_loss_streak(recent25) >= streak99_25)):
                st.state, st.reason = "OFF", "Dégradation confirmée : espérance négative et DD récent élevé"
            elif len(recent12) >= self.min_watch_trades and sum(recent12) > 0.5 and sum(recent12) / len(recent12) > 0.05:
                st.state, st.reason = "ACTIVE", "Reprise confirmée sur la fenêtre récente"
        elif old == "OFF":
            ghost_all = [row for row in records if _trade_key(row) > st.state_change_key]
            ghost_decisive = [row for row in ghost_all if int(row.get("stat", 0) or 0) in (-1, 1)]
            ghost_r = [float(row.get("R", 0.0)) for row in ghost_all]
            ghost_metrics = _metrics(ghost_all)
            if (len(ghost_decisive) >= self.min_reactivate_trades and ghost_r
                    and sum(ghost_r) > 1.0 and sum(ghost_r) / len(ghost_r) >= 0.08
                    and ghost_metrics["max_dd_r"] <= 4.0):
                st.state, st.reason = "PROBATION", "Edge fantôme positif avec drawdown contenu"
                st.trades_at_change = count
        elif old == "PROBATION":
            probation_rows = [row for row in records if _trade_key(row) > st.state_change_key]
            decisive_probation = [row for row in probation_rows if int(row.get("stat", 0) or 0) in (-1, 1)]
            probation = [float(row.get("R", 0.0)) for row in probation_rows]
            if len(decisive_probation) >= self.probation_trades and probation:
                avg = sum(probation) / len(probation)
                probation_dd = _metrics(probation_rows)["max_dd_r"]
                if avg > 0.0 and probation_dd <= 2.5:
                    st.state, st.reason = "ACTIVE", "Probation validée avec DD contenu"
                elif avg < -0.10 or probation_dd > 3.5:
                    st.state, st.reason = "OFF", "Probation échouée : edge ou drawdown insuffisant"
        if st.state != old:
            st.risk_multiplier = RISK_MULTIPLIERS[st.state]
            st.changed_at = float(now or time.time())
            st.trades_at_change = count
            st.state_change_key = latest_key
            event = {"from": old, "to": st.state, "reason": st.reason,
                     "metrics": metrics, "risk_multiplier": st.risk_multiplier}
        return st, event

    def dump(self):
        return {key: asdict(value) for key, value in self.states.items()}

    def load(self, payload):
        if not isinstance(payload, dict):
            return
        for key, value in payload.items():
            if not isinstance(value, dict):
                continue
            try:
                mode = str(value.get("manual_mode", "AUTO")).upper()
                state = str(value.get("state", "ACTIVE")).upper()
                if mode not in VALID_MODES or state not in RISK_MULTIPLIERS:
                    continue
                self.states[key] = StrategyState(
                    state=state, manual_mode=mode,
                    reason=str(value.get("reason", "")),
                    risk_multiplier=float(value.get("risk_multiplier", RISK_MULTIPLIERS[state])),
                    changed_at=float(value.get("changed_at", 0)),
                    trades_at_change=int(value.get("trades_at_change", 0)),
                    last_evaluated_count=int(value.get("last_evaluated_count", 0)),
                    last_evaluated_key=str(value.get("last_evaluated_key", "")),
                    state_change_key=str(value.get("state_change_key", "")),
                    metrics=value.get("metrics") if isinstance(value.get("metrics"), dict) else None)
            except (TypeError, ValueError):
                continue