"""Tests de simulation RiskGuard / Kill Switch (faux MT5, aucune connexion broker).
Usage :  python test_riskguard.py            (le fichier du bot doit etre dans le meme dossier)
         IMARA_BOT_FILE=imara_bot.py python test_riskguard.py
"""
import os, sys, tempfile, importlib.util
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
BOT = os.path.join(HERE, os.environ.get("IMARA_BOT_FILE", "imara_bot_remote_switches_fixed.py"))
spec = importlib.util.spec_from_file_location("imara_bot_under_test", BOT)
bot = importlib.util.module_from_spec(spec); spec.loader.exec_module(bot)

class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0; ACCOUNT_TRADE_MODE_REAL = 2
    ORDER_TYPE_BUY = 0; ORDER_TYPE_SELL = 1; POSITION_TYPE_BUY = 0; POSITION_TYPE_SELL = 1
    def __init__(s): s.equity = 100000.0; s.mode = 0; s.pos = []; s.up = True
    def account_info(s): return None if not s.up else NS(equity=s.equity, balance=s.equity, trade_mode=s.mode, login=1, server="Fake", currency="USD")
    def positions_get(s, **kw): return list(s.pos)
    def symbol_info(s, sym):
        return NS(volume_min=0.01, volume_step=0.01, volume_max=100.0, trade_contract_size=100.0 if sym.upper().startswith("XAU") else 100000.0, point=0.01, digits=2)
    def order_calc_profit(s, ot, sym, vol, o, c):
        k = 100.0 if sym.upper().startswith("XAU") else 100000.0
        return (c - o) * vol * k * (1 if ot == 0 else -1)

class Clock:
    def __init__(s): s.t = 1_800_000_000.0
    def __call__(s): return s.t

def new_bot(**params):
    C = bot.Cfg()
    for k, v in params.items(): C.set(k, v)
    msgs = []
    b = bot.Bot(C, log=lambda m: msgs.append(m))
    b.tg = lambda text: msgs.append(text)
    clk = Clock(); b.risk._now = clk
    return b, clk, msgs

def pos(sym, vol, o, sl, typ=0): return NS(symbol=sym, volume=vol, price_open=o, sl=sl, type=typ, ticket=1)

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  OK   ", name)
    else: fail += 1; print("  FAIL ", name, extra)

print("0) Compatibilité des clés API Supabase")
new_secret = "sb_secret_test_only"
legacy_service_role = "eyJ.legacy.jwt.test"
check("sb_secret transmis uniquement dans apikey",
      bot._supabase_headers(new_secret) == {"apikey": new_secret})
check("ancienne clé JWT conservant Authorization Bearer",
      bot._supabase_headers(legacy_service_role) == {
          "apikey": legacy_service_role,
          "Authorization": "Bearer " + legacy_service_role
      })
check("Content-Type ajouté sans Bearer pour sb_secret",
      bot._supabase_headers(new_secret, {"Content-Type": "application/json"}) == {
          "apikey": new_secret,
          "Content-Type": "application/json"
      })

tmp = tempfile.mkdtemp(); os.chdir(tmp)
bot.mt5 = FakeMT5()
M = bot.mt5

def reset_env():
    for f in (bot.STATE_FILE, bot.RG_RESET_FLAG):
        if os.path.exists(f): os.remove(f)
    M.equity = 100000.0; M.mode = 0; M.pos = []; M.up = True

# XAUUSD : entry 2000, SL 1990 (10 $) -> 1 lot perd 1000 $ ; risque 0.5% de 100k = 500 $ -> 0.50 lot max
E, SL = 2000.0, 1990.0

print("1) baseline + trade normal + plafonnement du risque/trade")
reset_env(); b, clk, msgs = new_bot(); r = b.risk
r.tick(); check("baseline jour = hwm = equity", r.day_start_eq == 100000 and r.hwm == 100000)
lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("0.50 lot passe (risque 0.50%)", why is None and lots == 0.50, (lots, why))
lots, why = r.check("XAUUSD", 1, E, SL, 2.00); check("2.00 lots plafonne a 0.50", why is None and lots == 0.50, (lots, why))
lots, why = r.check("XAUUSD", 1, E, 1900.0, 0.50); check("SL tres large : lots reduits au budget (0.05)", why is None and lots == 0.05, (lots, why))
lots, why = r.check("XAUUSD", 1, E, 1000.0, 0.01); check("lot min > budget -> refuse", why is not None and "lot_minimum" in why, (lots, why))

print("2) perte journaliere 2% -> latch, persistance, reset au jour suivant")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
M.equity = 98100.0; r.tick(); check("pas de blocage a -1.9%", r.latch is None)
M.equity = 98000.0; r.tick(); check("blocage a -2.0% (kind daily)", r.latch and r.latch["kind"] == "daily")
lots, why = r.check("EURUSD", 1, 1.10, 1.09, 0.1); check("nouvelle execution refusee", why and "kill_switch_daily" in why, why)
M.equity = 100000.0; lots, why = r.check("EURUSD", 1, 1.10, 1.09, 0.1); check("reste bloque meme si l'equity remonte", why and "kill_switch_daily" in why, why)
b.save_state(); b2, clk2, _ = new_bot(); check("latch restaure apres redemarrage", b2.risk.latch and b2.risk.latch["kind"] == "daily")
clk.t += 24 * 3600; r.tick(); check("latch daily leve au jour suivant + nouvelle baseline", r.latch is None and r.day_start_eq == 100000.0)

print("3) drawdown 4% depuis le plus haut -> latch manuel, survit au changement de jour")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
M.equity = 104000.0; r.tick(); check("hwm monte", r.hwm == 104000.0)
clk.t += 24 * 3600; M.equity = 101000.0; r.tick(); check("jour 2 : -2.9% sous hwm, pas de blocage", r.latch is None)
M.equity = 99800.0; r.tick(); check("dd 4.04% -> latch dd (priorite sur daily)", r.latch and r.latch["kind"] == "dd", r.latch)
clk.t += 24 * 3600; M.equity = 99800.0; r.tick(); check("latch dd survit au changement de jour", r.latch and r.latch["kind"] == "dd")
open(bot.RG_RESET_FLAG, "w").close(); r.tick()
check("fichier reset : latch leve + hwm re-base", r.latch is None and r.hwm == 99800.0 and not os.path.exists(bot.RG_RESET_FLAG))

print("4) nombre de positions")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
M.pos = [pos("EURUSD", 0.1, 1.10, 1.0999) for _ in range(4)]
lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("4 positions -> la 5e passe", why is None, why)
M.pos.append(pos("EURUSD", 0.1, 1.10, 1.0999)); lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("5 positions -> la 6e refusee", why and "max_positions" in why, why)

print("5) risque cumule (cap 2%)")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
M.pos = [pos("XAUUSD", 0.5, E, SL), pos("XAUUSD", 0.5, E, SL), pos("XAUUSD", 0.5, E, SL)]   # 3 x 500 $ = 1.5%
lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("1.5% ouvert + 0.5% = 2.0% -> passe", why is None, why)
M.pos.append(pos("XAUUSD", 0.1, E, SL)); lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("1.6% ouvert + 0.5% > 2.0% -> refuse", why and "risque_cumule" in why, why)
M.pos = [pos("XAUUSD", 0.5, E, 2005.0) for _ in range(4)]; lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("positions avec SL au-dela du BE = risque 0", why is None, why)
M.pos = [pos("XAUUSD", 0.5, E, 0.0) for _ in range(4)]; lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("4 positions sans SL = 4 x risque plein -> refuse", why and "risque_cumule" in why, why)
M.pos = [pos("XAUUSD", 0.5, E, 2010.0, typ=1)]; M.pos[0].type = 1; lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("SELL : risque calcule cote vendeur", why is None, why)

print("6) instruments, compte reel, kill switch manuel, trading off")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
lots, why = r.check("USDCHF", 1, 0.9, 0.89, 0.1); check("USDCHF refuse", why and "instrument" in why, why)
lots, why = r.check("XAUUSDm", 1, E, SL, 0.1); check("XAUUSDm (suffixe broker) accepte", why is None, why)
M.mode = 2; lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("compte REEL refuse par defaut", why and "non_demo" in why, why)
b.C.set("rg_allow_real", True); lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("compte REEL accepte avec rg_allow_real", why is None, why)
M.mode = 0; b.C.set("rg_kill_switch", True); lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("kill switch manuel", why == "kill_switch_manuel", why)
b.C.set("rg_kill_switch", False); b.C.set("rg_trading_on", False); lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("trading desactive", why == "trading_desactive", why)

print("7) fail-closed, rg_on=False")
reset_env(); b, clk, msgs = new_bot(); r = b.risk; r.tick()
M.up = False; lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("compte illisible -> refuse", why == "etat_compte_indisponible", why)
M.up = True; r.bot.C.set("rg_symbols", 123); r.pol = lambda: (_ for _ in ()).throw(RuntimeError("boom")); lots, why = r.check("XAUUSD", 1, E, SL, 0.1)
check("exception interne -> refuse", why and "erreur_riskguard" in why, why)
reset_env(); b, clk, msgs = new_bot(rg_on=False); lots, why = b.risk.check("USDCHF", 1, 0.9, 0.8, 50.0); check("rg_on=False : aucun controle", why is None and lots == 50.0)

print("8) politique par compte lue depuis l'app")
reset_env(); b, clk, msgs = new_bot(rg_account_id="acc-5ers", remote_on=True); r = b.risk; r.tick()
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {"risk_per_trade_pct": 0.25, "max_simultaneous_positions": 2, "allowed_symbols": ["XAUUSD"], "execution_enabled": True, "kill_switch": False}}})
lots, why = r.check("XAUUSD", 1, E, SL, 0.50); check("risque/trade app 0.25% -> 0.25 lot", why is None and lots == 0.25, (lots, why))
lots, why = r.check("EURUSD", 1, 1.1, 1.09, 0.1); check("instrument limite par l'app", why and "instrument" in why, why)
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {"kill_switch": True}}}); lots, why = r.check("XAUUSD", 1, E, SL, 0.1)
check("kill switch depuis l'app", why == "kill_switch_manuel", why)
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {"max_drawdown_pct": 99}}}); check("valeur invalide : derniere politique valide conservee", r.remote.get("kill_switch") is True)
r.apply_remote({"execution_policy_by_account": {"autre-compte": {"kill_switch": False}}}); check("politique d'un autre compte ignoree", r.remote.get("kill_switch") is True)
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {}}}); lots, why = r.check("XAUUSD", 1, E, SL, 0.1); check("cles retirees dans l'app -> fail closed", why == "kill_switch_manuel", why)

print("9) strategies ON/OFF par compte (politique de l'app)")
reset_env(); b, clk, msgs = new_bot(rg_account_id="acc-5ers", remote_on=True); r = b.risk; r.tick()
b.C.set("strat_wick_on", True); b.C.set("strat_ema_on", True)
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {"strategies": {"wick": False}}}})
check("strat wick OFF pour ce compte", b.C.strat_wick_on is False and b.C.strat_ema_on is True)
check("strat_enabled(4) reflete l'interrupteur", b.strat_enabled(4) is False)
r.apply_remote({"execution_policy_by_account": {"autre": {"strategies": {"ema": False}}}}); check("strategies d'un autre compte ignorees", b.C.strat_ema_on is True)
r.apply_remote({"execution_policy_by_account": {"acc-5ers": {"strategies": {"wick": True, "ema": False}}}})
check("wick ON + ema OFF", b.C.strat_wick_on is True and b.C.strat_ema_on is False)

print("10) LiveSync : positions + evenements vers Supabase (faux requests)")
import time as _t
class FakeResp:
    def raise_for_status(s): pass
class FakeReq:
    def __init__(s): s.calls = []
    def post(s, url, **kw): s.calls.append(("POST", url, kw)); return FakeResp()
    def delete(s, url, **kw): s.calls.append(("DELETE", url, kw)); return FakeResp()
bot.requests = FakeReq(); FR = bot.requests
def waitfor(pred, sec=5):
    t0 = _t.time()
    while _t.time() - t0 < sec:
        if pred(): return True
        _t.sleep(0.05)
    return False
reset_env(); b, clk, msgs = new_bot(rg_account_id="acc-5ers", supabase_url="http://sb.test", supabase_service_key="k", supabase_user_id="u1", sync_interval=2)
M.pos = [NS(ticket=11, symbol="XAUUSD", type=0, volume=0.5, price_open=2000.0, price_current=2003.0, sl=1990.0, tp=0.0, profit=150.0, swap=-1.0, comment="IMARA_EMA"),
         NS(ticket=12, symbol="EURUSD", type=1, volume=0.1, price_open=1.1, price_current=1.099, sl=0.0, tp=1.09, profit=10.0, swap=0.0, comment="")]
b.live["11"] = dict(strat=1)
b.sync.tick()
check("positions publiees (upsert live_positions)", waitfor(lambda: any(c[0] == "POST" and "live_positions" in c[1] for c in FR.calls)))
up = [c for c in FR.calls if "live_positions" in c[1] and c[0] == "POST"][0]; import json as _j; rows = _j.loads(up[2]["data"])
check("2 lignes, cote/strategie corrects", len(rows) == 2 and rows[0]["side"] == "BUY" and rows[1]["side"] == "SELL" and rows[0]["strategy"] == bot.STRAT_NAME[1] and rows[1]["strategy"] == "manuel", rows)
check("sl/tp a 0 -> null, profit inclut le swap", rows[1]["sl"] is None and rows[0]["tp"] is None and abs(rows[0]["profit"] - 149.0) < 1e-9)
check("upsert merge-duplicates sur (account_id,ticket)", "on_conflict=account_id,ticket" in up[1] and "merge-duplicates" in up[2]["headers"]["Prefer"])
check("cle service_role dans les en-tetes", up[2]["headers"]["apikey"] == "k")
M.pos = [M.pos[0]]; b.sync.snap_t = 0; b.sync.tick()
check("position fermee -> DELETE des tickets absents", waitfor(lambda: any(c[0] == "DELETE" and "not.in.(11)" in c[1] and "account_id=eq.acc-5ers" in c[1] for c in FR.calls)), [c[1] for c in FR.calls if c[0] == "DELETE"])
M.pos = []; b.sync.snap_t = 0; b.sync.tick()
check("plus aucune position -> DELETE du compte", waitfor(lambda: any(c[0] == "DELETE" and c[1].endswith("account_id=eq.acc-5ers") for c in FR.calls)))
b.sync.event("opened", symbol="XAUUSD", side="BUY", volume=0.5, price=2000.0, sl=1990.0, tp=None, strategy="EMA", ticket=11)
check("evenement 'opened' poste dans trade_events", waitfor(lambda: any(c[0] == "POST" and "trade_events" in c[1] for c in FR.calls)))
ev = _j.loads([c for c in FR.calls if "trade_events" in c[1]][0][2]["data"])
check("evenement : compte, user, champs vides retires", ev["account_id"] == "acc-5ers" and ev["user_id"] == "u1" and ev["event"] == "opened" and "tp" not in ev and ev["ticket"] == 11, ev)
n = len(FR.calls); b2, _, _ = new_bot(); b2.sync.tick(); b2.sync.event("opened", symbol="X"); _t.sleep(0.3)
check("sans rg_account_id / cles : aucun appel reseau", len(FR.calls) == n)
class FailReq(FakeReq):
    def post(s, url, **kw): s.calls.append(("POST", url, kw)); raise RuntimeError("reseau coupe")
bot.requests = FailReq(); reset_env(); b3, _, m3 = new_bot(rg_account_id="a", supabase_url="http://x", supabase_service_key="k", supabase_user_id="u")
b3.sync.event("closed", symbol="XAUUSD", profit=5.0); check("erreur reseau : le bot ne plante pas, erreur journalisee", waitfor(lambda: any("LiveSync" in str(x) for x in m3)))



print("11) lecture directe de mt5_account_policies via REST (faux requests)")
class FakeGetResp:
    def __init__(s, data): s.data = data
    def raise_for_status(s): pass
    def json(s): return s.data
class FakeGetReq:
    def __init__(s): s.calls = []
    def get(s, url, **kw):
        s.calls.append((url, kw))
        if url.endswith("/app_settings"):
            return FakeGetResp([{"data": {"strat_ema": True, "strat_wick": True}}])
        if url.endswith("/mt5_account_policies"):
            return FakeGetResp([{"policy": {
                "risk_per_trade_pct": 0.25, "max_daily_loss_pct": 2.0, "max_drawdown_pct": 4.0,
                "max_simultaneous_positions": 5, "max_open_risk_pct": 2.0,
                "allowed_symbols": ["XAUUSD", "EURUSD"], "execution_enabled": False, "kill_switch": True,
                "strategies": {"ema": True, "asian_reint": False, "asian_brk": False, "wick": False}},
                "max_open_risk_pct": 2.0, "updated_at": "2026-12-04T09:00:00Z"}])
        raise AssertionError("URL inattendue : " + url)

bot.requests = FakeGetReq(); FGR = bot.requests
reset_env(); b, clk, msgs = new_bot(remote_on=True,
    supabase_url="https://dnmluzssfgwfomgppquf.supabase.co",
    supabase_service_key="fake-service-role",
    supabase_user_id="d8137148-d19c-4f14-96e9-97ae67c98605",
    rg_account_id="b20681ca-54de-4614-81b7-d1d151211fb3")
b.C.set("strat_wick_on", True); b._remote_fetch()
check("deux lectures REST : app_settings + politique compte", len(FGR.calls) == 2 and FGR.calls[1][0].endswith("/mt5_account_policies"), [x[0] for x in FGR.calls])
check("filtrage par account_id et user_id", FGR.calls[1][1]["params"].get("account_id") == "eq.b20681ca-54de-4614-81b7-d1d151211fb3" and FGR.calls[1][1]["params"].get("user_id") == "eq.d8137148-d19c-4f14-96e9-97ae67c98605")
check("risque par compte applique depuis mt5_account_policies", b.risk.remote.get("risk_per_trade_pct") == 0.25 and b.risk.remote.get("kill_switch") is True, b.risk.remote)
check("strategie par compte prioritaire", b.C.strat_wick_on is False)


print("11) stratégie et risque spécifiques à la paire")
reset_env(); b, clk, msgs = new_bot(rg_account_id="acc-pair")
b.C.set("accARisk", 0.50)
b.C.set("strat_wick_on", True)
b.risk.apply_remote({"execution_policy_by_account": {"acc-pair": {
    "risk_per_trade_pct": 0.50,
    "max_daily_loss_pct": 2.0,
    "max_drawdown_pct": 4.0,
    "max_simultaneous_positions": 5,
    "max_open_risk_pct": 2.0,
    "allowed_symbols": ["GBPUSD"],
    "execution_enabled": True,
    "kill_switch": False,
    "symbol_strategies": {"GBPUSD": "wick"},
    "risk_by_symbol_strategy_pct": {"GBPUSD": {"wick": 0.25}},
}}})
check("GBPUSD accepté dans l'allowlist", "GBPUSD" in b.risk.pol()["symbols"])
check("mode Wick lu pour GBPUSD.a", b.risk.symbol_strategy("GBPUSD.a") == "wick")
check("risque GBPUSD/Wick = 0.25%", abs(b.risk.effective_risk_pct("GBPUSD.a", 4) - 0.25) < 1e-9)
lots, why = b.risk.check("GBPUSD", 1, 1.30, 1.20, 0.10, 4)
check("lots plafonnés au risque pair/stratégie (0.02)", why is None and lots == 0.02, (lots, why))

# EURJPY est maintenant un instrument explicitement autorisé.
check("EURJPY présent dans l'univers actif", "EURJPY" in bot.RG_UNIVERSE)
b.risk.apply_remote({"execution_policy_by_account": {"acc-pair": {
    "allowed_symbols": ["EURJPY"],
    "execution_enabled": True,
    "kill_switch": False,
    "symbol_strategies": {"EURJPY": "wick"},
    "risk_by_symbol_strategy_pct": {"EURJPY": {"wick": 0.25}},
}}})
check("la politique distante EURJPY est conservée", b.risk.pol()["symbols"] == ["EURJPY"], b.risk.remote)
check("mode Wick lu pour EURJPY", b.risk.symbol_strategy("EURJPY") == "wick")
check("risque EURJPY/Wick = 0.25%", abs(b.risk.effective_risk_pct("EURJPY", 4) - 0.25) < 1e-9)
lots, why = b.risk.check("GBPUSD", 1, 1.30, 1.20, 0.10, 4)
check("GBPUSD reste bloqué quand seule EURJPY est autorisée",
      why is not None and "instrument_non_autorise" in why, (lots, why))

print("12) routage des stratégies par symbole")
b.C.set("strat_ema_on", True)
b.C.set("strat_asian_reint_on", True)
b.C.set("strat_asian_brk_on", True)
b.C.set("strat_wick_on", True)
b.risk.remote["symbol_strategies"] = {"GBPUSD": "asian_reint"}
E = bot.Engine(b, "GBPUSD"); E.route()
check("Asian réintégration seule sur GBPUSD", not E.emaOn and not E.wickOn and E.asianExtra and E.arFakeOn and not E.arBrkOn)
b.risk.remote["symbol_strategies"] = {"GBPUSD": "ema"}; E.route()
check("EMA seule sur GBPUSD", E.emaOn and not E.wickOn and not E.asianExtra and not E.arActive)
b.risk.remote["symbol_strategies"] = {"GBPUSD": "off"}; E.route()
check("OFF désactive les nouvelles stratégies", not E.emaOn and not E.wickOn and not E.asianExtra and not E.arActive)


print("13) remote policy must fail closed before first valid sync")
reset_env(); b, clk, msgs = new_bot(remote_on=True, rg_account_id="acc-not-yet-synced")
p = b.risk.pol()
check("no remote policy => entries disabled", not p["enabled"])
check("no remote policy => kill gate active", p["kill"])
b.risk.remote.update({"execution_enabled": True, "kill_switch": False})
p = b.risk.pol()
check("valid remote policy can release remote gates", p["enabled"] and not p["kill"])

print("\n%d OK, %d ECHEC(S)" % (ok, fail)); sys.exit(1 if fail else 0)