#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IMARA CAPITAL - Bot + App Python
Port du Pine "Gold Signals - EMA Pullback + ASIAN RANGE + WICK IMPULSE M5".

Installation :   pip install MetaTrader5 pandas numpy requests tzdata
Lancer l'app :   python imara_bot.py
Sans fenetre :   python imara_bot.py --headless
Backtest :       python imara_bot.py --backtest XAUUSD      (rejoue le moteur sur l'historique MT5, ecrit un CSV)

- TOUS les parametres sont dans SCHEMA (juste en dessous), avec les valeurs par defaut du Pine.
  Ils sont tous modifiables dans l'app (un onglet par groupe, comme les groupes du Pine) et sauvegardes dans imara_params.json.
- Le moteur est evalue UNIQUEMENT a la cloture de bougie (comme onlyOnClose=true dans le Pine).
- Le meme moteur sert au live, a l'historique (tableau + stats) et au backtest.
- FONDA : relu toutes les N minutes (fonda_refresh_min=15) ; sert de gate de direction + blackout news.
- Teste d'abord sur un compte DEMO.
"""
import os, sys, json, math, time, re, threading, queue, argparse, traceback
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None
try:
    import requests
except ImportError:
    requests = None

PARAMS_FILE = "imara_params.json"
STATE_FILE = "imara_live_state.json"

# =====================================================================================
#  PARAMETRES  (groupe, cle, defaut, libelle, options)   -> valeurs par defaut = Pine
# =====================================================================================
SCHEMA = []
def P(g, k, d, label, opts=None):
    SCHEMA.append((g, k, d, label, opts))

G = "01 Connexion MT5 / Execution"
P(G, "mt5_login", 0, "Login MT5 (compte DEMO)")
P(G, "mt5_password", "", "Mot de passe MT5")
P(G, "mt5_server", "", "Serveur MT5 (ex: Broker-Demo)")
P(G, "mt5_path", "", "Chemin terminal64.exe (optionnel)")
P(G, "symbols", "XAUUSD", "Symboles broker, separes par des virgules (ex: XAUUSD,EURUSD)")
P(G, "chart_tf", "M5", "Timeframe du bot (M5 obligatoire pour Wick Impulse)", ["M5", "M15", "M30"])
P(G, "server_utc_offset_h", 99.0, "Decalage heure serveur broker vs UTC en heures (99 = auto)")
P(G, "pip_override", 0.0, "Taille d'un pip en prix (0 = auto : XAU 0.1, XAG 0.01, forex point*10)")
P(G, "history_bars", 4000, "Bougies chargees au demarrage (warm-up + historique)")
P(G, "execute_trades", True, "Envoyer les ordres sur MT5 (False = signaux + Telegram seulement)")
P(G, "magic", 26111901, "Magic number")
P(G, "deviation", 30, "Deviation max (points)")
P(G, "max_pos_per_strat", 1, "Positions ouvertes max par strategie et par symbole")
P(G, "max_signal_age_bars", 1.5, "Age max d'un signal pour etre execute (en bougies)")
P(G, "max_entry_slip_pips", 0.0, "Slippage max entre entry du signal et prix reel (pips, 0 = off)")
P(G, "live_equity", True, "Lots calcules sur l'equity reelle MT5 (False = capital Compte A)")
P(G, "poll_seconds", 1.0, "Frequence de la boucle (secondes)")

G = "02 General / Strategies"
P(G, "symbolMode", "Auto (symbole)", "Mode de fonctionnement", ["Auto (symbole)", "EMA + Asian", "Wick Impulse"])
P(G, "asianOnForex", True, "Asian Range ON/OFF sur EURUSD / Forex (en plus de Wick Impulse)")
P(G, "asianFxScale", 0.2, "Echelle des seuils Asian sur Forex (1.0 = reglages Gold)")
P(G, "asianFxContract", 100000.0, "Contrat Forex (unites par lot) pour les lots des signaux")
P(G, "asianFxMode", "Les deux", "Mode Asian sur EURUSD / Forex", ["Reintegration", "Breakout", "Les deux"])
P(G, "atrLen", 14, "ATR length (mesure de conviction)")
P(G, "cooldownBars", 5, "Cooldown entre 2 signaux (bougies)")
P(G, "dispTz", "Europe/Lisbon", "Fuseau d'affichage des heures")
P(G, "useEMAStrat", True, "Activer EMA Pullback")
P(G, "useAsianStrat", True, "Activer Asian Range (fake-break / reintegration)")
P(G, "strat_ema_on", True, "ON/OFF TRADES : EMA Pullback (OFF = ni signal Telegram ni ordre ; positions deja ouvertes toujours gerees)")
P(G, "strat_asian_reint_on", True, "ON/OFF TRADES : Asian Reintegration")
P(G, "strat_asian_brk_on", True, "ON/OFF TRADES : Asian Breakout")
P(G, "strat_wick_on", True, "ON/OFF TRADES : Wick Impulse")

G = "03 Sessions (EMA Pullback)"
P(G, "useSessionFilter", True, "Filtrer les signaux par session")
P(G, "useLondonSession", True, "Autoriser London")
P(G, "useNewYorkSession", True, "Autoriser New York")
P(G, "useAsianSession", False, "Autoriser Asian / Tokyo")
P(G, "londonSession", "0800-1700", "London (heure locale Europe/London)")
P(G, "newYorkSession", "0800-1700", "New York (heure locale America/New_York)")
P(G, "asianSession", "0900-1800", "Asian / Tokyo (heure locale Asia/Tokyo)")

G = "04 Comptes A / B (lots)"
P(G, "accAName", "Compte A", "A - Nom")
P(G, "accAEquity", 10000.0, "A - Capital ($) (utilise si equity reelle desactivee + affichage)")
P(G, "accARisk", 0.5, "A - Risque par trade (%)  <- compte MT5 branche")
P(G, "accAContract", 100.0, "A - Taille contrat/lot (oz)")
P(G, "accALotStep", 0.01, "A - Pas de lot")
P(G, "accAMinLot", 0.01, "A - Lot minimum")
P(G, "accAMaxLot", 50.0, "A - Lot maximum")
P(G, "accBName", "Compte B", "B - Nom (stats / projection)")
P(G, "accBEquity", 5000.0, "B - Capital ($)")
P(G, "accBRisk", 0.5, "B - Risque par trade (%)")
P(G, "accBContract", 100.0, "B - Taille contrat/lot (oz)")
P(G, "accBLotStep", 0.01, "B - Pas de lot")
P(G, "accBMinLot", 0.01, "B - Lot minimum")
P(G, "accBMaxLot", 50.0, "B - Lot maximum")

G = "05 Biais H1 + ADX"
P(G, "htfTimeframe", "H1", "Timeframe du biais", ["M15", "M30", "H1", "H4"])
P(G, "emaH1Len", 50, "EMA H1")
P(G, "slopeLookback", 5, "Lookback pente H1 (bougies)")
P(G, "minSlopePips", 5.0, "Pente min H1 (pips)")
P(G, "useEMA200", False, "Exiger EMA50 > EMA200 (bull) / < (bear) sur H1")
P(G, "emaH1SlowLen", 200, "EMA H1 lente")
P(G, "adxLen", 14, "ADX : DI length")
P(G, "adxSmooth", 14, "ADX : smoothing")
P(G, "useADXH1", True, "Filtre ADX H1")
P(G, "adxMinH1", 15.0, "ADX H1 minimum")
P(G, "useADXM5", True, "Filtre ADX M5 (timeframe du bot)")
P(G, "adxMinM5", 12.0, "ADX M5 minimum")
P(G, "adxReqDIH1", True, "Exiger +DI > -DI (long) / inverse (short) sur H1")
P(G, "adxReqDIM5", True, "Exiger +DI > -DI sur M5")
P(G, "adxReqRising", False, "Exiger ADX en hausse sur les filtres actifs")
P(G, "adxRiseLb", 3, "Lookback ADX en hausse (bougies)")

G = "06 EMA Pullback"
P(G, "emaFastLen", 20, "EMA rapide")
P(G, "pullbackTolPips", 15.0, "Tolerance zone EMA20 (pips)")
P(G, "pbTouchLookback", 6, "Fenetre de recherche du touch EMA (bougies avant le rejet)")
P(G, "pbSLBufferPips", 10.0, "Buffer SL Pullback (pips)")
P(G, "depthATRThresh", 1.0, "Seuil profondeur pullback (x ATR)")
P(G, "bodyATRThresh", 0.5, "Seuil conviction bougie (x ATR)")

G = "07 EMA - Break Even / Trailing"
P(G, "useBE", True, "Activer Break Even (EMA)")
P(G, "beTriggerR", 1.0, "Declenchement BE (R)")
P(G, "beProfitR", 0.25, "SL apres BE (R)")
P(G, "useTrail", True, "Activer trailing additionnel (EMA)")
P(G, "trailTriggerR", 2.0, "Declenchement trailing (R)")
P(G, "trailProfitR", 1.0, "SL apres trailing (R)")
P(G, "useFollow", True, "Activer trailing SUIVEUR a paliers (EMA)")
P(G, "followStartR", 3.0, "Suiveur : debut (R)")
P(G, "followStepR", 1.0, "Suiveur : pas (R)")
P(G, "followLagR", 1.0, "Suiveur : retard du SL (R)")

G = "08 Profil Timeframe / Quality"
P(G, "qualityMode", "Auto", "Profil Timeframe", ["Auto", "M5", "M30"])
P(G, "tpM5R", 2.0, "TP cible M5 (R)")
P(G, "tpM30R", 3.75, "TP cible M30 (R)")
P(G, "qualityM5", 71, "Score minimum M5")
P(G, "qualityM30", 70, "Score minimum M30")

G = "09 Asian Range"
P(G, "arBrokerMode", "Europe/Lisbon", "Fuseau horaire Asian Range")
P(G, "arTfMin", 15, "Timeframe de reference de l'EA en minutes (15 = M15, 0 = tous)")
P(G, "arAllowM5", True, "Autoriser aussi M5 (retests convertis x3)")
P(G, "arOnePos", True, "1 seul trade Asian ouvert a la fois")
P(G, "arAsianStart", 0, "Range : debut de construction (h)")
P(G, "arAsianEnd", 7, "Range : fin de construction = verrouillage (h)")
P(G, "arTradeStart", -1, "Debut du trading (h, -1 = des la fin du range)")
P(G, "arEndMon", 17, "Lundi : fin fenetre d'entree (h)")
P(G, "arEndTue", 17, "Mardi : fin")
P(G, "arEndWed", 17, "Mercredi : fin")
P(G, "arEndThu", 17, "Jeudi : fin")
P(G, "arEndFri", 17, "Vendredi : fin (8 = 7h uniquement)")
for h_, d_ in ((8, True), (9, False), (10, False), (11, True), (12, True), (13, True), (14, True), (15, True), (16, True)):
    P(G, "arBlk%02d" % h_, d_, "Bloquer %02dh" % h_)
for k_, n_ in (("Mon", "Lundi"), ("Tue", "Mardi"), ("Wed", "Mercredi"), ("Thu", "Jeudi"), ("Fri", "Vendredi")):
    P(G, "arTr" + k_, True, "Jour tradable : " + n_)
P(G, "arMinRange", 50.0, "Range min (pips)")
P(G, "arMaxRange", 1000.0, "Range max (pips)")
P(G, "arUseFake", True, "Mode REINTEGRATION (Gold/BTC)")
P(G, "arUseBrk", False, "Mode BREAKOUT (Gold/BTC)")
P(G, "arMinSweep", 10.0, "Sweep min (pips)")
P(G, "arMaxSweep", 250.0, "Sweep max (pips)")
P(G, "arMinRatio", 1.5, "Force rejection min : meche / corps")
P(G, "arReqClose", True, "Exiger la cloture de reintegration dans le range")
P(G, "arReBuf", 5.0, "Marge autour de la borne (pips)")
P(G, "arMinReDepth", 10.0, "% min de la bougie qui doit revenir dans le range")
P(G, "arAllowSame", True, "Reintegration sur la bougie du sweep autorisee")
P(G, "arRetestMin", 0, "Retest : bougies min")
P(G, "arRetestMax", 20, "Retest : bougies max")
P(G, "arRetestTol", 15.0, "Breakout : tolerance retest (pips)")
P(G, "arSLBuf", 50.0, "Buffer SL (pips)")
P(G, "arTpMode", "Fixed RR", "Mode TP", ["Opposite Range", "Range Projection", "Fixed RR"])
P(G, "arTpMult", 1.0, "Projection du range : multiple")
P(G, "arRRFixed", 7.0, "RR fixe")

G = "10 Asian - BE / Trailing"
P(G, "arUseBE", True, "Gold/BTC : Activer BE")
P(G, "arBeTrigR", 1.0, "Gold/BTC : declenchement BE (R)")
P(G, "arBeProfitR", 0.25, "Gold/BTC : SL apres BE (R)")
P(G, "arUseTrail", True, "Gold/BTC : trailing additionnel")
P(G, "arTrailTrigR", 2.0, "Gold/BTC : declenchement trailing (R)")
P(G, "arTrailProfitR", 1.0, "Gold/BTC : SL apres trailing (R)")
P(G, "arUseFollow", True, "Gold/BTC : suiveur")
P(G, "arFollowStartR", 4.0, "Gold/BTC : suiveur debut (R)")
P(G, "arFollowStepR", 2.0, "Gold/BTC : suiveur pas (R)")
P(G, "arFollowLagR", 1.0, "Gold/BTC : suiveur retard (R)")
P(G, "arFxUseBE", True, "Forex : Activer BE")
P(G, "arFxBeTrigR", 1.0, "Forex : declenchement BE (R)")
P(G, "arFxBeProfitR", 0.25, "Forex : SL apres BE (R)")
P(G, "arFxUseTrail", True, "Forex : trailing additionnel")
P(G, "arFxTrailTrigR", 2.0, "Forex : declenchement trailing (R)")
P(G, "arFxTrailProfitR", 1.0, "Forex : SL apres trailing (R)")
P(G, "arFxUseFollow", True, "Forex : suiveur")
P(G, "arFxFollowStartR", 3.0, "Forex : suiveur debut (R)")
P(G, "arFxFollowStepR", 1.0, "Forex : suiveur pas (R)")
P(G, "arFxFollowLagR", 1.0, "Forex : suiveur retard (R)")

G = "11 Asian - Filtres / Score"
P(G, "arUseAdxH1", False, "Filtre ADX H1")
P(G, "arAdxH1Min", 15.0, "ADX H1 min")
P(G, "arAdxH1Max", 60.0, "ADX H1 max")
P(G, "arUseAdxM", False, "Filtre ADX du timeframe du bot")
P(G, "arAdxMMin", 15.0, "ADX bot min")
P(G, "arAdxMMax", 60.0, "ADX bot max")
P(G, "arBiasMode", "Off", "Biais H1 (EMA50 + pente)", ["Off", "Avec biais H1", "Contre biais H1"])
P(G, "arMinSLPips", 0.0, "SL min (pips, 0 = off)")
P(G, "arMaxSLPips", 0.0, "SL max (pips, 0 = off)")
P(G, "arMinRR", 0.5, "RR minimum (TP/SL) (0 = off)")
P(G, "arMinScore", 0, "Score Asian minimum (0 = off)")
P(G, "arScRngMin", 150.0, "Score - Range min (pips)")
P(G, "arScRngMax", 400.0, "Score - Range max (pips)")
P(G, "arScDepMin", 10.0, "Score - Sweep profondeur min (pips)")
P(G, "arScDepMax", 120.0, "Score - Sweep profondeur max (pips)")
P(G, "arScRatioMin", 1.5, "Score - meche/corps min")
P(G, "arScReMin", 30.0, "Score - reintegration min (%)")
P(G, "arScRetMax", 10, "Score - retest max (bougies M15)")
P(G, "arScSlMin", 70.0, "Score - SL min (pips)")
P(G, "arScSlMax", 250.0, "Score - SL max (pips)")
P(G, "arScAdxMin", 15.0, "Score - ADX H1 min")
P(G, "arScAdxMax", 45.0, "Score - ADX H1 max")

G = "12 Wick Impulse"
P(G, "wk_iSessTZ", "Europe/Lisbon", "Fuseau des sessions")
P(G, "wk_iEmaF", 9, "EMA rapide M5 (pente)")
P(G, "wk_iEmaS", 21, "EMA21 (biais)")
P(G, "wk_iBiasTF", "M15", "Timeframe du biais", ["M15", "M30", "H1"])
P(G, "wk_iAtrP", 14, "ATR periode")
P(G, "wk_iWickMin", 0.50, "Wick/range min (bougie A)")
P(G, "wk_iBodyMaxA", 0.35, "Corps/range max (bougie A)")
P(G, "wk_iImpMin", 0.65, "Corps/range min (bougie C impulsion)")
P(G, "wk_iScoreMin", 70, "Score minimum")
P(G, "wk_iSlopeThr", 0.0001, "Seuil pente EMA (prix, 6 barres)")
P(G, "wk_iSlopeAuto", True, "Seuil pente adaptatif au pip")
P(G, "wk_iScBase", 50.0, "Score de base")
P(G, "wk_iScSlope", 15.0, "Bonus pente OK")
P(G, "wk_iScImpCap", 15.0, "Bonus corps/ATR (plafond)")
P(G, "wk_iScM5Body", 20.0, "Bonus corps M5 >= 60%")
P(G, "wk_iScSess", 5.0, "Bonus session")
P(G, "wk_iScPat", 6.0, "Bonus/malus engulfing M5")
P(G, "wk_iUseSess", False, "Filtrer par session")
P(G, "wk_iS1H", 8, "Fenetre 1 debut (h)")
P(G, "wk_iS1M", 0, "Fenetre 1 debut (min)")
P(G, "wk_iE1H", 11, "Fenetre 1 fin (h)")
P(G, "wk_iE1M", 0, "Fenetre 1 fin (min)")
P(G, "wk_iUseW2", False, "Activer fenetre 2")
P(G, "wk_iS2H", 13, "Fenetre 2 debut (h)")
P(G, "wk_iS2M", 30, "Fenetre 2 debut (min)")
P(G, "wk_iE2H", 16, "Fenetre 2 fin (h)")
P(G, "wk_iE2M", 30, "Fenetre 2 fin (min)")
P(G, "wk_iAtrMult", 0.30, "Multiplicateur ATR M5 (SL)")
P(G, "wk_iBaseStop", 8, "Plancher SL (pips) - 8 auto si JPY")
P(G, "wk_iSimSpread", 20.0, "Spread simule (points) - historique/backtest")
P(G, "wk_iMaxSpread", 30.0, "Spread max autorise (points) - live compare au spread reel")
P(G, "wk_iContractA", 100000.0, "Contrat EURUSD - Compte A")
P(G, "wk_iContractB", 100000.0, "Contrat EURUSD - Compte B")
P(G, "wk_iOneTrade", False, "1 trade par jour")
P(G, "wk_iMaxSL", 2, "Max SL par jour")
P(G, "wk_iBETrig", 0.9, "BE : declenchement (R)")
P(G, "wk_iBELock", 0.25, "BE : SL verrouille a (R)")
P(G, "wk_iLockAt", 2.0, "Lock : declenchement (R)")
P(G, "wk_iLockR", 1.0, "Lock : SL verrouille a (R)")
P(G, "wk_iTrailR", 1.5, "Trailing : debut (R)")
P(G, "wk_iTrailMult", 1.5, "Trailing : multiplicateur ATR M15")
P(G, "wk_iTpR", 0.0, "TP fixe (R) - 0 = trailing only")
P(G, "wk_iMaxBars", 0, "Sortie temps : max barres (0 = off)")
P(G, "wk_iMgmt", "Close", "Prix utilise pour la gestion", ["Close", "High-Low"])

G = "13 Fonda / News"
P(G, "fonda_on", True, "Fonda actif")
P(G, "fonda_refresh_min", 15, "Relecture du fonda toutes les N minutes")
P(G, "fonda_gate_on", True, "GATE : pas de trade contre la direction fonda")
P(G, "fonda_block_neutral", False, "Bloquer aussi quand le fonda est NEUTRE")
P(G, "fonda_thr", 0.25, "Seuil de score pour BULL / BEAR (-1..+1)")
P(G, "fonda_dxy_symbol", "USDX", "Symbole indice dollar chez ton broker (vide = off)")
P(G, "fonda_us10y_symbol", "", "Symbole US 10 ans chez ton broker (vide = off)")
P(G, "fonda_eur_symbol", "EURUSD", "Symbole EURUSD chez ton broker")
P(G, "fonda_w_dxy", 0.6, "Poids dollar (inverse pour l'or)")
P(G, "fonda_w_y10", 0.4, "Poids rendements US 10 ans (inverse pour l'or)")
P(G, "fonda_manual_gold", "Auto", "Direction OR forcee", ["Auto", "BULL", "BEAR", "NEUTRE"])
P(G, "fonda_manual_eur", "Auto", "Direction EURUSD forcee", ["Auto", "BULL", "BEAR", "NEUTRE"])
P(G, "fonda_external_json", "", "Fichier JSON fonda externe (ex: {\"gold\":\"BULL\",\"eur\":\"BEAR\"}) relu toutes les N min")
P(G, "news_blackout_on", True, "Blackout news (pas de nouveau trade autour des grosses news)")
P(G, "news_before_min", 60, "Blackout : minutes AVANT")
P(G, "news_after_min", 60, "Blackout : minutes APRES")
P(G, "news_keywords", "CPI,FOMC,Fed,Powell,Non-Farm,NFP,Federal Funds,PCE,Unemployment Rate,ECB,Lagarde", "Mots-cles des news (high impact USD/EUR)")
P(G, "news_calendar_url", "https://nfs.faireconomy.media/ff_calendar_thisweek.json", "URL calendrier eco (JSON)")
P(G, "news_manual_events", "", "News manuelles UTC 'YYYY-MM-DD HH:MM;YYYY-MM-DD HH:MM'")
P(G, "fonda_recap_times", "07:45,14:00,20:00", "Heures du recap fonda Telegram (fuseau affichage)")

G = "14 Telegram"
P(G, "tg_on", True, "Telegram actif")
P(G, "tg_token", "", "Bot token")
P(G, "tg_chat_id", "", "Chat ID")
P(G, "tg_ev_start", True, "Message : bot actif")
P(G, "tg_ev_setup", True, "Message : signal / setup")
P(G, "tg_ev_range", True, "Message : range asiatique pret / invalide + sweep")
P(G, "tg_ev_be", True, "Message : trade passe en BE / trailing")
P(G, "tg_ev_sl", True, "Message : SL touche")
P(G, "tg_ev_tp", True, "Message : TP touche")
P(G, "tg_ev_fonda", True, "Message : changement de direction fonda + recap")

G = "15 Controle distant (app)"
P(G, "remote_on", False, "Lire les ON/OFF des strategies depuis l'app (Supabase app_settings)")
P(G, "remote_refresh_s", 30, "Relecture toutes les N secondes (min 10)")
P(G, "supabase_url", "", "Supabase URL (ou variable SUPABASE_URL)")
P(G, "supabase_service_key", "", "Supabase service_role key (ou variable SUPABASE_SERVICE_KEY)")
P(G, "supabase_user_id", "", "Supabase user id (ou variable SUPABASE_USER_ID)")

G = "16 RiskGuard / Kill Switch (par compte)"
P(G, "rg_on", True, "RiskGuard actif : bloque les NOUVELLES executions (les positions ouvertes restent gerees)")
P(G, "rg_account_id", "", "ID du compte dans l'app IMARA (accounts.id) : sert a lire la politique de CE compte (Controle distant)")
P(G, "rg_trading_on", True, "Trading autorise (False = aucune nouvelle position)")
P(G, "rg_kill_switch", False, "Kill Switch manuel (True = aucune nouvelle position)")
P(G, "rg_allow_real", False, "Autoriser l'execution si le compte MT5 est REEL (trade_mode REAL). A activer seulement apres validation du compte")
P(G, "rg_risk_pct", 0.50, "Risque max par trade (% equity) : plafonne les lots")
P(G, "rg_max_daily_loss_pct", 2.0, "Perte journaliere max (% de l'equity de debut de journee)")
P(G, "rg_max_dd_pct", 4.0, "Drawdown max (% sous le plus haut d'equity)")
P(G, "rg_max_positions", 5, "Positions simultanees max (toutes les positions du compte)")
P(G, "rg_max_open_risk_pct", 2.0, "Risque cumule max des positions ouvertes (% equity, distance au SL actuel)")
P(G, "rg_symbols", "XAUUSD,EURUSD,GBPUSD,USDJPY", "Instruments autorises (prefixe du symbole broker, separes par des virgules)")
P(G, "rg_day_tz", "Europe/Lisbon", "Fuseau du reset de la journee (a aligner sur la regle de la prop firm)")
P(G, "rg_day_reset_hour", 0, "Heure locale (0-23) du reset de la journee")
P(G, "sync_on", True, "Publier positions ouvertes + evenements de trade vers l'app (tables Supabase live_positions / trade_events). Necessite rg_account_id + cles Supabase")
P(G, "sync_interval", 5, "Intervalle de publication des positions vers l'app (secondes, min 2)")
P(G, "rg_hwm_manual", 0.0, "Plus haut d'equity de depart (0 = auto : equity au 1er demarrage). A renseigner si le compte est deja en drawdown")


def _cast(default, v):
    if isinstance(default, bool):
        return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "oui", "yes", "on")
    if isinstance(default, int):
        return int(float(v))
    if isinstance(default, float):
        return float(v)
    return str(v)

class Cfg:
    def __init__(self):
        self.__dict__["v"] = {k: d for _, k, d, _, _ in SCHEMA}
        self.__dict__["defaults"] = {k: d for _, k, d, _, _ in SCHEMA}
    def __getattr__(self, k):
        try:
            return self.__dict__["v"][k]
        except KeyError:
            raise AttributeError(k)
    def set(self, k, val):
        self.v[k] = _cast(self.defaults[k], val)
    def load(self, path=PARAMS_FILE):
        if os.path.exists(path):
            try:
                for k, val in json.load(open(path, encoding="utf-8")).items():
                    if k in self.defaults:
                        self.set(k, val)
            except Exception as e:
                print("Params illisibles:", e)
    def save(self, path=PARAMS_FILE):
        json.dump(self.v, open(path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

# =====================================================================================
#  OUTILS
# =====================================================================================
TFMIN = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}
CCY = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "NOK", "SEK", "MXN", "ZAR", "SGD", "HKD", "TRY", "PLN", "CZK", "HUF", "CNH"}

def tf_const(name):
    return {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
            "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4}[name]

@lru_cache(None)
def Z(name):
    return ZoneInfo(name)

def ldt(ts, tz):
    return datetime.fromtimestamp(int(ts), Z(tz))

def parse_sess(s):
    a, b = s.split(":")[0].split("-")
    return int(a[:2]) * 60 + int(a[2:]), int(b[:2]) * 60 + int(b[2:])

def in_sess(ts, sess, tz):
    d = ldt(ts, tz)
    m = d.hour * 60 + d.minute
    a, b = parse_sess(sess)
    return (a <= m < b) if a <= b else (m >= a or m < b)

def is_forex(sym):
    m = re.match(r"^([A-Z]{3})([A-Z]{3})", sym.upper())
    return bool(m) and m.group(1) in CCY and m.group(2) in CCY

def rnd(x):  # math.round Pine (demi vers le haut)
    return int(math.floor(x + 0.5))

def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values

def rma(x, n):
    return pd.Series(x).ewm(alpha=1.0 / n, adjust=False).mean().values

def tr_(h, l, c):
    pc = np.concatenate(([np.nan], c[:-1]))
    return np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)

def atr_(h, l, c, n):
    return rma(tr_(h, l, c), n)

def dmi_(h, l, c, n, sm):
    with np.errstate(all="ignore"):
        up = np.diff(h, prepend=np.nan)
        dn = -np.diff(l, prepend=np.nan)
        pdm = np.where((up > dn) & (up > 0), up, 0.0)
        mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
        trr = rma(tr_(h, l, c), n)
        pdi = 100 * rma(pdm, n) / trr
        mdi = 100 * rma(mdm, n) / trr
        sm_ = pdi + mdi
        sm_ = np.where(sm_ == 0, 1.0, sm_)
        adx = 100 * rma(np.abs(pdi - mdi) / sm_, sm)
    return adx, pdi, mdi

def rising(x, lb):
    r = np.zeros(len(x), dtype=bool)
    if len(x) > lb:
        with np.errstate(all="ignore"):
            r[lb:] = x[lb:] > x[:-lb]
    return r

def shift(x, k):
    o = np.full(len(x), np.nan)
    if k < len(x):
        o[k:] = x[:len(x) - k]
    return o

def map_htf(t_chart, t_htf_open, htf_min, series):
    """Valeur de la derniere bougie HTF CLOTUREE a l'ouverture de chaque bougie du chart."""
    end = t_htf_open + htf_min * 60
    idx = np.searchsorted(end, t_chart, side="right") - 1
    out = []
    for s_ in series:
        s_ = np.asarray(s_, dtype=float)
        out.append(np.where(idx >= 0, s_[np.clip(idx, 0, None)], np.nan))
    return out

def calc_lots(dist, equity, risk_pct, contract, step, mn, mx):
    risk_amt = equity * risk_pct / 100.0
    per_lot = dist * contract
    lots = risk_amt / per_lot if per_lot > 0 else 0.0
    lots = math.floor(lots / step + 1e-9) * step
    lots = max(mn, min(mx, lots))
    return round(lots, 4)

def f2(x):
    try:
        return "%.2f" % x
    except Exception:
        return str(x)

def mg(C, kind, fx=False):
    if kind == "ema":
        return SimpleNamespace(useBE=C.useBE, beT=C.beTriggerR, beP=C.beProfitR, useTr=C.useTrail, trT=C.trailTriggerR,
                               trP=C.trailProfitR, useFo=C.useFollow, foT=C.followStartR, foS=C.followStepR, foL=C.followLagR)
    if fx:
        return SimpleNamespace(useBE=C.arFxUseBE, beT=C.arFxBeTrigR, beP=C.arFxBeProfitR, useTr=C.arFxUseTrail, trT=C.arFxTrailTrigR,
                               trP=C.arFxTrailProfitR, useFo=C.arFxUseFollow, foT=C.arFxFollowStartR, foS=C.arFxFollowStepR, foL=C.arFxFollowLagR)
    return SimpleNamespace(useBE=C.arUseBE, beT=C.arBeTrigR, beP=C.arBeProfitR, useTr=C.arUseTrail, trT=C.arTrailTrigR,
                           trP=C.arTrailProfitR, useFo=C.arUseFollow, foT=C.arFollowStartR, foS=C.arFollowStepR, foL=C.arFollowLagR)

STRAT_NAME = {1: "EMA PB", 2: "ASIAN REINT", 3: "ASIAN BRK", 4: "WICK"}

# =====================================================================================
#  SIMULATION D'UN TRADE EMA / ASIAN (historique : BE + trailing + suiveur, comme le Pine)
# =====================================================================================
class Sim:
    def __init__(s, sig, bidx):
        s.sig = sig; s.dir = sig.side; s.entry = sig.entry; s.sl0 = sig.sl; s.tp = sig.tp
        s.risk = abs(sig.entry - sig.sl); s.stop = sig.sl; s.m = sig.mgmt; s.rr = sig.rr
        s.be = False; s.trail = False; s.fo = False; s.stat = 0; s.R = 0.0; s.bidx = bidx; s.closeT = 0

    def _close(s, stat, R, t):
        s.stat = stat; s.R = R; s.closeT = t

    def manage(s, h, l, t):
        if s.stat != 0 or s.risk <= 0:
            return
        d = s.dir; m = s.m; e = s.entry; r = s.risk
        trig = e + d * m.beT * r
        slHit = (l <= s.stop) if d == 1 else (h >= s.stop)
        tpHit = (h >= s.tp) if d == 1 else (l <= s.tp)
        trigHit = (h >= trig) if d == 1 else (l <= trig)
        if not s.be:
            if slHit:
                s._close(-1, -1.0, t)
            elif m.useBE and trigHit:
                s.stop = e + d * m.beP * r
                s.be = True
            elif tpHit:
                s._close(1, s.rr, t)
        else:
            trP = e + d * m.trT * r
            trHit = (h >= trP) if d == 1 else (l <= trP)
            if slHit:
                s._close(2, (s.stop - e) / r * d, t)
            elif m.useTr and not s.trail and trHit and s.rr > m.trT:
                new = e + d * m.trP * r
                s.stop = max(s.stop, new) if d == 1 else min(s.stop, new)
                s.trail = True
            elif tpHit:
                s._close(1, s.rr, t)
        if s.stat == 0 and m.useFo and m.foS > 0:
            fav = (h - e) / r if d == 1 else (e - l) / r
            if fav >= m.foT:
                lvl = m.foT + math.floor((fav - m.foT) / m.foS + 1e-9) * m.foS
                ns = e + d * (lvl - m.foL) * r
                best = max(s.stop, ns) if d == 1 else min(s.stop, ns)
                if best != s.stop:
                    s.stop = best; s.be = True; s.fo = True

    def label(s):
        if s.stat == 0: return "OPEN"
        if s.stat == 1: return "+%sR" % f2(s.R)
        if s.stat == 2: return "%s +%sR" % ("SUIVEUR" if s.fo else "TRAIL" if s.trail else "BE", f2(s.R))
        return "-1R"

def wick_target(C, d, e, r, ref, cur_sl, stage, m15atr):
    """Palier de gestion Wick (BE -> lock -> trailing ATR M15). Retourne (nouveau SL ou None, nouveau stage)."""
    rn = (ref - e) / r * d
    nsl = None; ns = stage
    if rn >= C.wk_iTrailR:
        nsl = ref - d * C.wk_iTrailMult * m15atr; ns = 3
    elif rn >= C.wk_iLockAt:
        nsl = e + d * C.wk_iLockR * r; ns = 2
    elif rn >= C.wk_iBETrig:
        nsl = e + d * C.wk_iBELock * r; ns = 1
    if nsl is not None and not (np.isnan(nsl)):
        if (nsl > cur_sl) if d == 1 else (nsl < cur_sl):
            return nsl, max(stage, ns)
    return None, stage

def stats(rows):
    n = len(rows); w = b = l = o = 0; net = 0.0; eq = pk = dd = 0.0; gp = gl = 0.0; ls = ms = 0
    for r in rows:
        st = r["stat"]
        if st == 0: o += 1; continue
        R = -1.0 if st == -1 else r["R"]
        net += R; eq += R; pk = max(pk, eq); dd = max(dd, pk - eq)
        if st == 1: w += 1
        elif st == 2: b += 1
        else: l += 1
        if st == -1: ls += 1; ms = max(ms, ls); gl += 1.0
        else:
            ls = 0
            if R > 0: gp += R
    cl = w + b + l
    return dict(n=n, w=w, be=b, l=l, open=o, wr=(100.0 * w / cl if cl else 0.0), net=net, dd=dd,
                pf=(gp / gl if gl > 0 else float("nan")), avg=(net / cl if cl else 0.0), ls=ms)

def stats_txt(st):
    return "%d trades | W %d | BE/Trail %d | L %d | Open %d | WR %.1f%% | Net %sR | MaxDD -%sR | PF %s | R/trade %s | LS %d" % (
        st["n"], st["w"], st["be"], st["l"], st["open"], st["wr"], f2(st["net"]), f2(st["dd"]),
        "-" if np.isnan(st["pf"]) else f2(st["pf"]), f2(st["avg"]), st["ls"])

# =====================================================================================
#  MACHINE D'ETATS ASIAN RANGE (1 instance reintegration, 1 instance breakout)
# =====================================================================================
class ArM:
    def __init__(s, fk):
        s.fk = fk; s.reset()
    def reset(s):
        s.st = 4; s.attL = False; s.attS = False; s.brk = None; s.brkT = 0; s.rtx = None; s.rtb = 0
        s.swD = s.swW = s.swB = s.swR = s.reen = 0.0

    def step(s, E, go, dayNew, lockOK, phase, j):
        C = E.C; pip = E.pip; S = E.arS; fk = s.fk
        out = dict(L=False, S=False, ev=0, sig=None)
        if not go:
            return out
        O_, H_, L_, C_ = E.O[j], E.H[j], E.L[j], E.Cl[j]; T_ = int(E.T[j])
        tpm = "Range Projection" if (not fk and C.arTpMode == "Opposite Range") else C.arTpMode
        if dayNew: s.reset()
        if lockOK: s.st = 1
        if s.st != 4 and phase == 2:
            s.st = 4
        elif s.st != 4 and phase == 1:
            if s.st == 1:
                if fk:
                    if not s.attL and L_ < E.arLow:
                        dep = (E.arLow - L_) / pip; bdy = abs(C_ - O_) / pip; lw = (min(O_, C_) - L_) / pip; rat = lw / max(bdy, 0.1)
                        if C.arMinSweep * S <= dep <= C.arMaxSweep * S and rat >= C.arMinRatio:
                            s.brk = E.arLow; s.brkT = T_; s.rtx = L_; s.rtb = 0
                            s.swD = dep; s.swW = lw; s.swB = bdy; s.swR = rat; s.reen = 0.0; s.st = 2; out["ev"] = 1
                    if not s.attS and s.st == 1 and H_ > E.arHigh:
                        dep = (H_ - E.arHigh) / pip; bdy = abs(C_ - O_) / pip; uw = (H_ - max(O_, C_)) / pip; rat = uw / max(bdy, 0.1)
                        if C.arMinSweep * S <= dep <= C.arMaxSweep * S and rat >= C.arMinRatio:
                            s.brk = E.arHigh; s.brkT = T_; s.rtx = H_; s.rtb = 0
                            s.swD = dep; s.swW = uw; s.swB = bdy; s.swR = rat; s.reen = 0.0; s.st = 3; out["ev"] = -1
                else:
                    if not s.attL and C_ > E.arHigh:
                        s.brk = E.arHigh; s.brkT = T_; s.rtx = L_; s.rtb = 0
                        s.swD = s.swW = s.swB = s.swR = 0.0; s.st = 2; out["ev"] = 1
                    elif not s.attS and C_ < E.arLow:
                        s.brk = E.arLow; s.brkT = T_; s.rtx = H_; s.rtb = 0
                        s.swD = s.swW = s.swB = s.swR = 0.0; s.st = 3; out["ev"] = -1
            elif s.st in (2, 3):
                isL = s.st == 2
                s.rtb += 1
                if isL:
                    if L_ < s.rtx: s.rtx = L_
                else:
                    if H_ > s.rtx: s.rtx = H_
                if fk:
                    candle = max(H_ - L_, E.mintick)
                    depIn = max(0.0, C_ - E.arLow) if isL else max(0.0, E.arHigh - C_)
                    s.reen = 100.0 * depIn / candle
                    touched = (L_ <= s.brk + C.arReBuf * S * pip) if isL else (H_ >= s.brk - C.arReBuf * S * pip)
                    closeIn = E.arLow < C_ < E.arHigh
                    conf = touched and closeIn and s.reen >= C.arMinReDepth and (C.arAllowSame or T_ > s.brkT)
                else:
                    touched = (L_ <= s.brk + C.arRetestTol * S * pip) if isL else (H_ >= s.brk - C.arRetestTol * S * pip)
                    conf = touched and ((C_ > s.brk) if isL else (C_ < s.brk))
                if s.rtb >= max(0, E.retMinE):
                    if conf and not (C.arOnePos and E.hasOpen):
                        e_ = C_
                        sl_ = (s.rtx - C.arSLBuf * S * pip) if isL else (s.rtx + C.arSLBuf * S * pip)
                        d_ = (e_ - sl_) if isL else (sl_ - e_)
                        if d_ > 0:
                            if isL:
                                tp_ = E.arHigh if tpm == "Opposite Range" else (e_ + (E.arHigh - E.arLow) * C.arTpMult if tpm == "Range Projection" else e_ + C.arRRFixed * d_)
                                tp_ = max(tp_, e_ + E.mintick); rr_ = (tp_ - e_) / d_
                            else:
                                tp_ = E.arLow if tpm == "Opposite Range" else (e_ - (E.arHigh - E.arLow) * C.arTpMult if tpm == "Range Projection" else e_ - C.arRRFixed * d_)
                                tp_ = min(tp_, e_ - E.mintick); rr_ = (e_ - tp_) / d_
                            slp = d_ / pip; rng = (E.arHigh - E.arLow) / pip
                            sc = E.ar_score(fk, rng, s.swD, s.swR, s.reen, s.rtb, slp, E.cur["adxH"])
                            if E.ar_filters(isL, slp, rr_, sc):
                                out["L" if isL else "S"] = True
                                out["sig"] = dict(entry=e_, sl=sl_, tp=tp_, rt=s.rtb, score=sc, rtx=s.rtx, dep=s.swD, wk=s.swW,
                                                  bd=s.swB, ra=s.swR, re=s.reen)
                        if isL: s.attL = True; s.st = 4 if s.attS else 1
                        else: s.attS = True; s.st = 4 if s.attL else 1
                    elif s.rtb > E.retMaxE:
                        if isL: s.attL = True; s.st = 4 if s.attS else 1
                        else: s.attS = True; s.st = 4 if s.attL else 1
        return out

# =====================================================================================
#  MOTEUR (1 par symbole) : EMA Pullback + Asian Range + Wick Impulse
# =====================================================================================
class Engine:
    def __init__(s, bot, sym):
        s.bot = bot; s.C = bot.C; s.sym = sym
        s.point = 0.01; s.digits = 2; s.mintick = 0.01; s.pip = 0.1; s.quoteUSD = 1.0
        s.reset()

    def reset(s):
        s.last_t = 0; s.bidx = 0; s.sims = []; s.openSims = []; s.wk_trades = []; s.sig_counter = 0
        s.lastPbL = None; s.lastPbS = None
        s.arCurDay = 0; s.arStartBar = None; s.arHigh = None; s.arLow = None
        s.arLocked = False; s.arRangeOk = False; s.hasOpen = False; s.arRangePips = None
        s.mf = ArM(True); s.mb = ArM(False)
        s.events = []; s.cur = {"adxH": float("nan")}; s.dash = {}
        s.wk = SimpleNamespace(inTrade=False, dir=0, bar=0, tTime=0, entry=0.0, sl=0.0, sl0=0.0, risk=0.0, tp=None, mfe=0.0, mae=0.0,
                               stage=0, score=0.0, curDay=0, slToday=0, closedToday=False, dayLocked=False, lots=(0, 0), slPips=0.0,
                               cum=0.0, tOpenIdx=0)

    def setup(s, info, quote_rate=1.0):
        C = s.C
        s.point = info.point; s.digits = info.digits; s.mintick = info.point
        up = s.sym.upper()
        if C.pip_override > 0: s.pip = C.pip_override
        elif "XAU" in up or "GOLD" in up: s.pip = 0.1
        elif "XAG" in up or "SILVER" in up: s.pip = 0.01
        else: s.pip = info.point * 10
        s.quoteUSD = quote_rate

    # ---------- routage par symbole ----------
    def route(s):
        C = s.C; up = s.sym.upper()
        gold = any(k in up for k in ("XAU", "XAG", "GOLD", "SILVER", "BTC", "ETH"))
        s.wickAuto = ("EURUSD" in up) or (is_forex(up) and not gold)
        auto = C.symbolMode.startswith("Auto")
        s.wickOn = C.symbolMode == "Wick Impulse" or (auto and s.wickAuto)
        s.emaOn = C.symbolMode == "EMA + Asian" or (auto and not s.wickAuto)
        s.asianExtra = C.asianOnForex and s.wickOn
        s.arS = C.asianFxScale if s.wickAuto else 1.0
        s.tfm = TFMIN[C.chart_tf]; s.tfsec = s.tfm * 60
        s.arTfOk = C.arTfMin == 0 or (s.tfm == C.arTfMin or (C.arAllowM5 and s.tfm == 5))
        s.arTfScale = (C.arTfMin / s.tfm) if (C.arTfMin > 0 and s.tfm < C.arTfMin) else 1.0
        s.retMinE = rnd(C.arRetestMin * s.arTfScale); s.retMaxE = rnd(C.arRetestMax * s.arTfScale)
        # Remote switches are applied before strategy generation, not only at execution.
        s.arFakeOn = ((C.asianFxMode != "Breakout") if s.wickAuto else C.arUseFake) and C.strat_asian_reint_on
        s.arBrkOn = ((C.asianFxMode != "Reintegration") if s.wickAuto else C.arUseBrk) and C.strat_asian_brk_on
        s.arActive = (s.emaOn or s.asianExtra) and C.useAsianStrat and s.arTfOk and (s.arFakeOn or s.arBrkOn)
        s.cA = C.asianFxContract if s.wickAuto else C.accAContract
        s.cB = C.asianFxContract if s.wickAuto else C.accBContract

    # ---------- donnees ----------
    def update_data(s, dc, dh, db, dm):
        C = s.C; s.route()
        s.T = dc["time"].values.astype(np.int64)
        s.O = dc["open"].values; s.H = dc["high"].values; s.L = dc["low"].values; s.Cl = dc["close"].values
        n = len(s.T)
        s.ef = ema(s.Cl, C.emaFastLen)
        s.atr = atr_(s.H, s.L, s.Cl, C.atrLen)
        s.adxC, s.dipC, s.dimC = dmi_(s.H, s.L, s.Cl, C.adxLen, C.adxSmooth)
        s.riseC = rising(s.adxC, C.adxRiseLb)
        # biais H1 : derniere bougie H1 cloturee a l'ouverture de la bougie courante
        hm = TFMIN[C.htfTimeframe]
        e50 = ema(dh["close"].values, C.emaH1Len); e200 = ema(dh["close"].values, C.emaH1SlowLen)
        ax, dp, dm_ = dmi_(dh["high"].values, dh["low"].values, dh["close"].values, C.adxLen, C.adxSmooth)
        rs = rising(ax, C.adxRiseLb).astype(float)
        m = map_htf(s.T, dh["time"].values.astype(np.int64), hm, [e50, e200, dh["close"].values, shift(e50, C.slopeLookback), ax, dp, dm_, rs])
        s.h = dict(ema=m[0], slow=m[1], close=m[2], past=m[3], adx=m[4], dip=m[5], dim=m[6], rise=m[7])
        # Wick : biais (M15 par defaut) et ATR M15 (derniere bougie cloturee a l'ouverture)
        s.ema9 = ema(s.Cl, C.wk_iEmaF); s.atrW = atr_(s.H, s.L, s.Cl, C.wk_iAtrP)
        bm = TFMIN[C.wk_iBiasTF]
        mb = map_htf(s.T, db["time"].values.astype(np.int64), bm, [db["close"].values, ema(db["close"].values, C.wk_iEmaS)])
        s.bc, s.be_ = mb
        s.m15atr = map_htf(s.T, dm["time"].values.astype(np.int64), 15, [atr_(dm["high"].values, dm["low"].values, dm["close"].values, C.wk_iAtrP)])[0]

    def process_new(s, start_min=60):
        sigs = []
        for j in range(len(s.T)):
            if j < start_min or int(s.T[j]) <= s.last_t:
                continue
            sigs += s.process_bar(j)
            s.last_t = int(s.T[j])
        return sigs

    # ---------- helpers Asian ----------
    def ar_score(s, fk, rng, dep, rat, reen, retb, slp, adxv):
        C = s.C; S = s.arS; pts = 0
        pts += 1 if C.arScRngMin * S <= rng <= C.arScRngMax * S else 0
        pts += 1 if (not fk) or (C.arScDepMin * S <= dep <= C.arScDepMax * S) else 0
        pts += 1 if (not fk) or rat >= C.arScRatioMin else 0
        pts += 1 if (not fk) or reen >= C.arScReMin else 0
        pts += 1 if retb <= C.arScRetMax * s.arTfScale else 0
        pts += 1 if C.arScSlMin * S <= slp <= C.arScSlMax * S else 0
        pts += 1 if (not np.isnan(adxv)) and C.arScAdxMin <= adxv <= C.arScAdxMax else 0
        return rnd(100.0 * pts / 7.0)

    def ar_filters(s, isL, slp, rr, score):
        C = s.C; S = s.arS; c = s.cur; ok = True
        if C.arUseAdxH1: ok = ok and (not np.isnan(c["adxH"])) and C.arAdxH1Min <= c["adxH"] <= C.arAdxH1Max
        if C.arUseAdxM: ok = ok and (not np.isnan(c["adxC"])) and C.arAdxMMin <= c["adxC"] <= C.arAdxMMax
        if C.arBiasMode == "Avec biais H1": ok = ok and (c["bull"] if isL else c["bear"])
        elif C.arBiasMode == "Contre biais H1": ok = ok and (c["bear"] if isL else c["bull"])
        if C.arMinSLPips > 0: ok = ok and slp >= C.arMinSLPips * S
        if C.arMaxSLPips > 0: ok = ok and slp <= C.arMaxSLPips * S
        if C.arMinRR > 0: ok = ok and rr >= C.arMinRR
        if C.arMinScore > 0: ok = ok and score >= C.arMinScore
        return ok

    def quality(s, isL, j, atr, h1Dist, slope, isM5):
        C = s.C; pip = s.pip
        h1D = h1Dist if isL else -h1Dist; slD = slope if isL else -slope
        depth = abs(s.L[j - 2] - s.ef[j - 2]) / atr if isL else abs(s.H[j - 2] - s.ef[j - 2]) / atr
        c = s.Cl[j]; o = s.O[j]; body = abs(c - o); rng = s.H[j] - s.L[j]
        bR = body / rng if rng > 0 else 0.0; bA = body / atr if atr > 0 else 0.0
        dEma = abs(c - s.ef[j]) / atr; rej = abs(s.Cl[j - 1] - s.ef[j - 1]) / pip
        adxC = s.adxC[j]; adxH = s.cur["adxH"]; sc = 0.0
        if isM5:
            sc += 20 if h1D <= 180 else 14 if h1D <= 280 else 7 if h1D <= 400 else 0
            sc += 20 if dEma <= 1.15 else 13 if dEma <= 1.45 else 6 if dEma <= 1.75 else 0
            sc += 15 if depth <= 0.55 else 10 if depth <= 0.85 else 4 if depth <= 1.10 else 0
            sc += 15 if 10 <= rej <= 25 else 9 if 5 <= rej <= 35 else 3
            sc += 10 if bR <= 0.82 else 6 if bR <= 0.90 else 2
            sc += 10 if 0.55 <= bA <= 1.05 else 5 if bA <= 1.30 else 1
            sc += 10 if 18 <= adxC <= 25 else 6 if 15 <= adxC <= 28 else 2
        else:
            sc += 5 if h1D < 100 else 12 if h1D < 250 else 20 if h1D <= 650 else 10 if h1D <= 900 else 0
            sc += 10 if slD >= 20 else 7 if slD > 0 else 2
            sc += 20 if bA >= 0.85 else 14 if bA >= 0.65 else 8 if bA >= 0.50 else 2
            sc += 15 if 0.65 <= bR <= 0.85 else 10 if 0.55 <= bR <= 0.95 else 3
            sc += 15 if 1.0 <= dEma <= 1.8 else 10 if 0.70 <= dEma <= 2.0 else 3
            sc += 10 if 50 <= rej <= 130 else 6 if 30 <= rej <= 180 else 2
            sc += 5 if depth <= 0.80 else 3 if depth <= 1.20 else 0
            sc += 5 if 20 <= adxH <= 32 else 3 if 18 <= adxH <= 38 else 1
        return rnd(min(100.0, max(0.0, sc))), depth

    def mk_sig(s, strat, side, t, entry, sl, tp, score, mgmt, info, lotsA=None, lotsB=None):
        d = abs(entry - sl)
        s.sig_counter += 1
        return SimpleNamespace(id=s.sig_counter, sym=s.sym, strat=strat, side=side, t=t, entry=entry, sl=sl, tp=tp,
                               rr=(abs(tp - entry) / d if (tp and d > 0) else 0.0), slPips=d / s.pip, score=score, mgmt=mgmt,
                               info=info, lotA=lotsA, lotB=lotsB, fresh=False)

    # =====================================================================
    #  UNE BOUGIE CLOTUREE
    # =====================================================================
    def process_bar(s, j):
        C = s.C; pip = s.pip; sigs = []
        t = int(s.T[j]); o = s.O[j]; h = s.H[j]; l = s.L[j]; c = s.Cl[j]
        s.bidx += 1; s.route()
        atr = s.atr[j]
        emaH1 = s.h["ema"][j]; slowH1 = s.h["slow"][j]; h1c = s.h["close"][j]; past = s.h["past"][j]
        adxH = s.h["adx"][j]; dipH = s.h["dip"][j]; dimH = s.h["dim"][j]; riseH = s.h["rise"][j] > 0.5
        adxC = s.adxC[j]; dipC = s.dipC[j]; dimC = s.dimC[j]; riseC = s.riseC[j]
        slope = (emaH1 - past) / pip; h1Dist = (h1c - emaH1) / pip
        bull = bool(slope >= C.minSlopePips and h1c > emaH1 and (not C.useEMA200 or emaH1 > slowH1))
        bear = bool(slope <= -C.minSlopePips and h1c < emaH1 and (not C.useEMA200 or emaH1 < slowH1))
        s.cur = dict(adxH=adxH, adxC=adxC, bull=bull, bear=bear)

        def adx_ok(isL):
            ok = True
            if C.useADXH1:
                ok = ok and (not np.isnan(adxH)) and adxH >= C.adxMinH1
                ok = ok and (not C.adxReqRising or riseH)
                ok = ok and (not C.adxReqDIH1 or ((dipH > dimH) if isL else (dimH > dipH)))
            if C.useADXM5:
                ok = ok and (not np.isnan(adxC)) and adxC >= C.adxMinM5
                ok = ok and (not C.adxReqRising or riseC)
                ok = ok and (not C.adxReqDIM5 or ((dipC > dimC) if isL else (dimC > dipC)))
            return ok

        inL = in_sess(t, C.londonSession, "Europe/London"); inNY = in_sess(t, C.newYorkSession, "America/New_York")
        inA = in_sess(t, C.asianSession, "Asia/Tokyo")
        sessOK = (not C.useSessionFilter) or ((C.useLondonSession and inL) or (C.useNewYorkSession and inNY) or (C.useAsianSession and inA))

        # ---------------- EMA PULLBACK ----------------
        isM5 = C.qualityMode == "M5" or (C.qualityMode == "Auto" and s.tfm == 5)
        isM30 = C.qualityMode == "M30" or (C.qualityMode == "Auto" and s.tfm == 30)
        profRR = C.tpM30R if isM30 else C.tpM5R
        minQ = C.qualityM30 if isM30 else C.qualityM5
        pbL = pbS = False; qL = qS = 0; lagL = lagS = None; depL = depS = 0.0; forte = False
        if s.emaOn and C.useEMAStrat and C.strat_ema_on and atr > 0 and not np.isnan(emaH1):
            tol = C.pullbackTolPips * pip
            for i in range(2, C.pbTouchLookback + 2):
                if lagL is None and s.L[j - i] <= s.ef[j - i] + tol: lagL = i
                if lagS is None and s.H[j - i] >= s.ef[j - i] - tol: lagS = i
            rejL = s.Cl[j - 1] > s.O[j - 1] and s.Cl[j - 1] > s.ef[j - 1]
            rejS = s.Cl[j - 1] < s.O[j - 1] and s.Cl[j - 1] < s.ef[j - 1]
            forte = abs(c - o) / atr >= C.bodyATRThresh
            cfL = lagL is not None and rejL and c > o and c > s.ef[j] and c > s.Cl[j - 1] and forte
            cfS = lagS is not None and rejS and c < o and c < s.ef[j] and c < s.Cl[j - 1] and forte
            readyL = s.lastPbL is None or s.bidx - s.lastPbL >= C.cooldownBars
            readyS = s.lastPbS is None or s.bidx - s.lastPbS >= C.cooldownBars
            baseL = bull and adx_ok(True) and cfL and readyL
            baseS = bear and adx_ok(False) and cfS and readyS
            if baseL: qL, depL = s.quality(True, j, atr, h1Dist, slope, isM5)
            if baseS: qS, depS = s.quality(False, j, atr, h1Dist, slope, isM5)
            pbL = baseL and qL >= minQ and sessOK
            pbS = baseS and qS >= minQ and sessOK
            if pbL: s.lastPbL = s.bidx
            if pbS: s.lastPbS = s.bidx
        emaAny = pbL or pbS

        # ---------------- ASIAN RANGE ----------------
        newDay = False; lockOK = False; phase = 0
        if s.arActive:
            d = ldt(t, C.arBrokerMode); hr = d.hour; mq = (d.weekday() + 1) % 7; dk = d.year * 10000 + d.month * 100 + d.day
            trDay = {1: C.arTrMon, 2: C.arTrTue, 3: C.arTrWed, 4: C.arTrThu, 5: C.arTrFri}.get(mq, False)
            endH = {1: C.arEndMon, 2: C.arEndTue, 3: C.arEndWed, 4: C.arEndThu, 5: C.arEndFri}.get(mq, 0)
            tsE = max(C.arTradeStart, C.arAsianEnd) if C.arTradeStart >= 0 else C.arAsianEnd
            if dk != s.arCurDay:
                newDay = True; s.arCurDay = dk; s.arHigh = None; s.arLow = None; s.arLocked = False; s.arRangeOk = False; s.arRangePips = None
            a0, a1 = C.arAsianStart, C.arAsianEnd
            inWin = (a0 <= hr < a1) if a0 <= a1 else (hr >= a0 or hr < a1)
            if not trDay:
                phase = 0
            elif a0 <= a1 and hr < a0:
                phase = 0
            elif inWin:
                if s.arHigh is None: s.arStartBar = s.bidx
                s.arHigh = h if s.arHigh is None else max(s.arHigh, h)
                s.arLow = l if s.arLow is None else min(s.arLow, l)
            else:
                if not s.arLocked:
                    if s.arHigh is None or s.arLow is None:
                        s.arLocked = True
                    else:
                        rp = (s.arHigh - s.arLow) / pip
                        valid = C.arMinRange * s.arS <= rp <= C.arMaxRange * s.arS
                        s.arRangePips = rp
                        s.events.append((t, "range", "%s ASIAN RANGE %s %s\nHigh: %s | Low: %s\nRange: %s pips (autorise %s - %s)" % (
                            "🟡" if valid else "⚠️", "PRET" if valid else "INVALIDE", s.sym, ("%." + str(s.digits) + "f") % s.arHigh,
                            ("%." + str(s.digits) + "f") % s.arLow, f2(rp), f2(C.arMinRange * s.arS), f2(C.arMaxRange * s.arS))))
                        if valid: s.arRangeOk = True; lockOK = True
                        s.arLocked = True
                if s.arRangeOk:
                    if hr < tsE: phase = 0
                    elif not (tsE <= hr < endH): phase = 2
                    elif getattr(C, "arBlk%02d" % hr, False) if 8 <= hr <= 16 else False: phase = 0
                    else: phase = 1
        goF = s.arActive and s.arFakeOn; goB = s.arActive and s.arBrkOn
        rf = s.mf.step(s, goF, newDay, lockOK, phase, j)
        rb = s.mb.step(s, goB, newDay, lockOK, phase, j)
        for enabled, r_, nm in ((s.arFakeOn, rf, "REINTEGRATION"), (s.arBrkOn, rb, "BREAKOUT")):
            if enabled and r_["ev"] != 0:
                s.events.append((t, "setup", "🎯 ASIAN %s %s %s\\nAttente du retest / de la reintegration (max %d bougies)." % (
                    nm, "🟢 BUY" if r_["ev"] == 1 else "🔴 SELL", s.sym, s.retMaxE)))
        # An OFF strategy must not win priority and mask the enabled Asian strategy.
        pickF = bool(s.arFakeOn and (rf["L"] or rf["S"]))
        pickB = bool(s.arBrkOn and (rb["L"] or rb["S"]))
        src = rf if pickF else rb
        arLong = bool((pickF or pickB) and src["L"])
        arShort = bool((pickF or pickB) and src["S"])
        arLongUse = arLong and not emaAny; arShortUse = arShort and not emaAny; arAny = arLongUse or arShortUse
        sigAny = emaAny or arAny; sigLong = pbL or arLongUse

        # ---------------- gestion des sims (avant le nouveau signal, comme le Pine) ----------------
        for sm in s.openSims:
            if sm.sig.t < t:
                sm.manage(h, l, t)
        s.openSims = [x for x in s.openSims if x.stat == 0]

        newSig = None
        if sigAny and (not s.sims or s.sims[-1].sig.t != t):
            qf = s.quoteUSD if s.wickAuto else 1.0
            if arAny:
                x = src["sig"]; strat = 2 if pickF else 3
                dist = abs(x["entry"] - x["sl"]) * qf
                info = dict(range=(s.arHigh - s.arLow) / pip, high=s.arHigh, low=s.arLow, dep=x["dep"], ratio=x["ra"], reen=x["re"], rt=x["rt"])
                newSig = s.mk_sig(strat, 1 if arLongUse else -1, t, x["entry"], x["sl"], x["tp"], x["score"], mg(C, "ar", s.wickAuto), info,
                                  calc_lots(dist, C.accAEquity, C.accARisk, s.cA, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                                  calc_lots(dist, C.accBEquity, C.accBRisk, s.cB, C.accBLotStep, C.accBMinLot, C.accBMaxLot))
            else:
                swL = min(s.L[j], s.L[j - 1], s.L[j - 2]); swH = max(s.H[j], s.H[j - 1], s.H[j - 2])
                if sigLong:
                    sl_ = swL - C.pbSLBufferPips * pip; tp_ = c + profRR * (c - sl_)
                else:
                    sl_ = swH + C.pbSLBufferPips * pip; tp_ = c - profRR * (sl_ - c)
                dist = abs(c - sl_)
                info = dict(depth=(depL if sigLong else depS), lag=(lagL if sigLong else lagS), distEma=abs(c - s.ef[j]) / atr, adxH=adxH)
                newSig = s.mk_sig(1, 1 if sigLong else -1, t, c, sl_, tp_, (qL if sigLong else qS), mg(C, "ema"), info,
                                  calc_lots(dist, C.accAEquity, C.accARisk, C.accAContract, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                                  calc_lots(dist, C.accBEquity, C.accBRisk, C.accBContract, C.accBLotStep, C.accBMinLot, C.accBMaxLot))
            sm_ = Sim(newSig, s.bidx); s.sims.append(sm_); s.openSims.append(sm_); sigs.append(newSig)
            if len(s.sims) > 1000: s.sims.pop(0)
        s.hasOpen = any(x.sig.strat >= 2 for x in s.openSims) if (C.arOnePos and s.arActive) else False

        # ---------------- WICK IMPULSE ----------------
        if s.wickOn and s.tfm == 5:
            ws = s.wick_step(j)
            if ws is not None: sigs.append(ws)

        # ---------------- dashboard ----------------
        st_txt = "OFF" if not s.arActive else (("ATTENTE RANGE / JOUR OFF" if s.arHigh is None else "RANGE EN COURS") if not s.arLocked else
                 "RANGE INVALIDE" if not s.arRangeOk else "TERMINE" if (((not s.arFakeOn) or s.mf.st == 4) and ((not s.arBrkOn) or s.mb.st == 4)) else "ACTIF")
        s.dash = dict(bias="BULL" if bull else "BEAR" if bear else "NEUTRE", adxH=adxH, adxC=adxC, asian=st_txt,
                      range=(None if s.arHigh is None or s.arLow is None else (s.arHigh - s.arLow) / pip), t=t, wickOn=s.wickOn, emaOn=s.emaOn,
                      wbias=("BULL" if s.bc[j] > s.be_[j] else "BEAR" if s.bc[j] < s.be_[j] else "NEUTRE"), wlock=s.wk.dayLocked,
                      reint=s.mf.st if s.arFakeOn else None, brk=s.mb.st if s.arBrkOn else None)
        return sigs

    # ---------------- WICK IMPULSE : une bougie M5 cloturee ----------------
    def wick_step(s, j):
        C = s.C; w = s.wk; pip = s.pip
        t = int(s.T[j]); tclose = t + s.tfsec
        o = s.O[j]; h = s.H[j]; l = s.L[j]; c = s.Cl[j]
        wpip = C.pip_override if C.pip_override > 0 else s.point * (10 if (round(-math.log10(s.point)) % 2 == 1) else 1)
        isJPY = "JPY" in s.sym.upper(); spread = C.wk_iSimSpread * s.mintick
        w.dayLocked = w.slToday >= C.wk_iMaxSL or (w.closedToday and C.wk_iOneTrade)   # evalue AVANT le reset de jour (comme le Pine)
        d_ = ldt(tclose, C.wk_iSessTZ); dk = d_.year * 10000 + d_.month * 100 + d_.day
        if dk != w.curDay:
            w.curDay = dk; w.slToday = 0; w.closedToday = False
        slLossThr = 0.1 / max(0.01, min(C.accARisk, C.accBRisk))
        # --- gestion du trade simule ---
        if w.inTrade and s.bidx > w.bar:
            isBuy = w.dir == 1; spr = 0.0 if isBuy else spread
            hi = h + spr; lo = l + spr; cl = c + spr; op = o + spr
            favR = (hi - w.entry) / w.risk if isBuy else (w.entry - lo) / w.risk
            advR = (lo - w.entry) / w.risk if isBuy else (w.entry - hi) / w.risk
            w.mfe = max(w.mfe, favR); w.mae = min(w.mae, advR)
            hitSL = lo <= w.sl if isBuy else hi >= w.sl
            hitTP = w.tp is not None and (hi >= w.tp if isBuy else lo <= w.tp)
            ex = None; why = ""
            if hitSL:
                ex = min(op, w.sl) if isBuy else max(op, w.sl); why = ["SL", "BE", "LOCK", "TRAIL"][w.stage]
            elif hitTP:
                ex = max(op, w.tp) if isBuy else min(op, w.tp); why = "TP"
            elif C.wk_iMaxBars > 0 and s.bidx - w.bar >= C.wk_iMaxBars:
                ex = cl; why = "TIME"
            if ex is None:
                ref = cl if C.wk_iMgmt == "Close" else (hi if isBuy else lo)
                nsl, w.stage = wick_target(C, w.dir, w.entry, w.risk, ref, w.sl, w.stage, s.m15atr[j])
                if nsl is not None: w.sl = nsl
            else:
                rr = ((ex - w.entry) if isBuy else (w.entry - ex)) / w.risk
                w.closedToday = True
                if rr < -slLossThr: w.slToday += 1
                s.wk_trades.append(dict(id=len(s.wk_trades) + 1, sym=s.sym, strat=4, open=w.tTime, close=t, side=w.dir, stat=(1 if rr > 0.05 else -1 if rr < -0.05 else 2),
                                        R=rr, score=w.score, why=why, entry=w.entry, sl=w.sl0, mfe=w.mfe))
                if len(s.wk_trades) > 1000: s.wk_trades.pop(0)
                w.inTrade = False
        # --- nouvelle entree ---
        bc = s.bc[j]; be = s.be_[j]
        bias = 1 if bc > be else -1 if bc < be else 0
        aO, aC, aH, aL = s.O[j - 2], s.Cl[j - 2], s.H[j - 2], s.L[j - 2]
        rngA = max(1e-9, aH - aL); bodyA = abs(aC - aO); wickA = rngA - bodyA
        rngC = max(1e-9, h - l); bodyC = abs(c - o)