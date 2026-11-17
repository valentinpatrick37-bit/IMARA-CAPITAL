from app.fonda import calculate_scores

def test_neutral_scores_are_zero():
    p = {
      "usd":{"fed":0,"inflation":0,"labor":0,"yields":0,"risk":0},
      "eur":{"ecb":0,"hicp":0,"growth":0,"spread":0,"risk":0},
      "gold":{"real":0,"usd":0,"haven":0,"flows":0,"cb":0},
    }
    s = calculate_scores(p)
    assert s["usd"] == s["eur"] == s["gold"] == 0
    assert s["xauusd"] == 0 and s["eurusd"] == 0

def test_full_bullish_gold_is_100():
    p = {
      "usd":{"fed":0,"inflation":0,"labor":0,"yields":0,"risk":0},
      "eur":{"ecb":0,"hicp":0,"growth":0,"spread":0,"risk":0},
      "gold":{"real":2,"usd":2,"haven":2,"flows":2,"cb":2},
    }
    assert calculate_scores(p)["xauusd"] == 100
