from app.fonda import calculate_scores

def test_neutral_scores_are_zero():
    p = {
      "usd":{"fed":0,"inflation":0,"labor":0,"yields":0,"risk":0},
      "eur":{"ecb":0,"hicp":0,"growth":0,"spread":0,"risk":0},
      "gold":{"real":0,"usd":0,"haven":0,"flows":0,"cb":0},
      "gbp":{"policy":0,"inflation":0,"labor":0,"growth":0,"spread":0,"risk":0},
      "jpy":{"policy":0,"inflation":0,"labor":0,"growth":0,"spread":0,"risk":0},
    }
    s = calculate_scores(p)
    assert s["usd"] == s["eur"] == s["gold"] == 0
    assert s["xauusd"] == 0 and s["eurusd"] == 0
    assert s["gbp"] == s["jpy"] == 0
    assert s["gbpusd"] == s["usdjpy"] == 0

def test_legacy_payload_without_gbp_jpy_keeps_legacy_scores_and_new_pairs_unavailable():
    p = {
      "usd":{"fed":0,"inflation":0,"labor":0,"yields":0,"risk":0},
      "eur":{"ecb":0,"hicp":0,"growth":0,"spread":0,"risk":0},
      "gold":{"real":2,"usd":2,"haven":2,"flows":2,"cb":2},
    }
    scores = calculate_scores(p)
    assert scores["xauusd"] == 100
    assert scores["eurusd"] == 0
    assert scores["gbp"] is None and scores["jpy"] is None
    assert scores["gbpusd"] is None and scores["usdjpy"] is None


def test_full_bullish_gold_is_100():
    p = {
      "usd":{"fed":0,"inflation":0,"labor":0,"yields":0,"risk":0},
      "eur":{"ecb":0,"hicp":0,"growth":0,"spread":0,"risk":0},
      "gold":{"real":2,"usd":2,"haven":2,"flows":2,"cb":2},
      "gbp":{"policy":2,"inflation":2,"labor":2,"growth":2,"spread":2,"risk":2},
      "jpy":{"policy":-2,"inflation":-2,"labor":-2,"growth":-2,"spread":-2,"risk":-2},
    }
    scores = calculate_scores(p)
    assert scores["xauusd"] == 100
    assert scores["gbp"] == 100 and scores["jpy"] == -100
    assert scores["gbpusd"] == 50 and scores["usdjpy"] == 50


def test_empty_manual_report_is_not_confirmed():
    from app.fonda import normalize_manual_touched
    pillars = {
        "usd": {"fed": 0, "risk": 0},
        "eur": {"ecb": 0, "risk": 0},
        "gold": {"haven": 0, "flows": 0, "cb": 0},
        "gbp": {"policy": 0, "spread": 0, "risk": 0},
        "jpy": {"policy": 0, "spread": 0, "risk": 0},
    }
    assert normalize_manual_touched(pillars, []) == []
    assert normalize_manual_touched(pillars, None) == []


def test_explicit_zero_manual_judgement_is_preserved_when_touched():
    from app.fonda import normalize_manual_touched
    pillars = {"gbp": {"policy": 0, "spread": 0, "risk": 0}}
    assert normalize_manual_touched(pillars, ["gbp.policy"]) == ["gbp.policy"]


def test_manual_touched_rejects_unknown_and_missing_fields():
    from app.fonda import normalize_manual_touched
    pillars = {"jpy": {"policy": -1}}
    assert normalize_manual_touched(pillars, ["jpy.policy", "jpy.risk", "jpy.unknown"]) == ["jpy.policy"]
