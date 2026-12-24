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
- FONDA central : scores et réglages du gate relus toutes les 30 secondes ; blackout news relu toutes les 15 minutes.
- Teste d'abord sur un compte DEMO.
"""
import copy
import os, sys, json, math, time, re, threading, copy, queue, argparse, traceback

# Headless Windows consoles may use cp1252 ("charmap"), which cannot encode
# Telegram/status emojis. Keep UTF-8 logs and never let console encoding stop the bot.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, OSError, ValueError):
        pass
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import hashlib

from strategy_governor import StrategyGovernor, STRATEGY_IDS, latest_trade_key
from strategy_optimizer import (GRIDS as OPTIMIZER_GRIDS, EXIT_GRIDS,
                                optimize as optimize_parameters, optimize_walk_forward,
                                metrics as optimizer_metrics, validate_proposal_params)

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None
try:
    import requests
except ImportError:
    requests = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PARAMS_FILE = os.path.join(BASE_DIR, "imara_params.json")
STATE_FILE = os.path.join(BASE_DIR, "imara_live_state.json")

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
P(G, "expected_mt5_login", 0, "Login MT5 attendu : blocage si un autre compte est connecte (0 = non defini)")
P(G, "expected_mt5_server", "", "Serveur MT5 attendu : blocage si un autre serveur est connecte")
P(G, "symbols", "XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY", "Symboles broker, separes par des virgules (ex: XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY)")
P(G, "chart_tf", "M5", "Timeframe du bot (M5 obligatoire pour Wick Impulse)", ["M5", "M15", "M30"])
P(G, "server_utc_offset_h", 99.0, "Decalage heure serveur broker vs UTC en heures (99 = auto)")
P(G, "pip_override", 0.0, "Taille d'un pip en prix (0 = auto : XAU 0.1, XAG 0.01, forex point*10)")
P(G, "history_bars", 4000, "Bougies chargees au demarrage (warm-up + historique)")
P(G, "execute_trades", False, "Envoyer les ordres sur MT5 (False = signaux + Telegram seulement)")
P(G, "observer_mode", False, "Mode observation strict : interdit tout ordre et toute modification de stop")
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
P(G, "shadow_raw_on", True, "SHADOW RAW : journaliser tous les signaux emis par le moteur, sans ordre reel")
P(G, "shadow_live_on", True, "SHADOW LIVE : journaliser les trades simules avec les parametres actifs, sans ordre reel")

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
P(G, "arRRFixed", 7.0, "RR fixe historique (compatibilité)")
P(G, "arReintRRFixed", 7.0, "RR fixe Asian Reintegration")
P(G, "arBrkRRFixed", 7.0, "RR fixe Asian Breakout")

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
P(G, "fonda_on", True, "Legacy ignoré : le moteur FONDA central se rafraîchit toujours")
P(G, "fonda_refresh_min", 15, "Legacy ignoré : FONDA central et réglages de gate relus toutes les 30 s")
P(G, "fonda_gate_on", True, "Legacy ignoré : activation du gate contrôlée par FONDA app")
P(G, "fonda_block_neutral", False, "Legacy ignoré : le neutre reste autorisé; seul le biais opposé est bloqué")
P(G, "fonda_thr", 0.30, "Ancien seuil local — le seuil actif est lu dans FONDA app (gate_threshold / 100)")
P(G, "fonda_dxy_symbol", "USDX", "Legacy ignoré : le FONDA central n’utilise plus les symboles du broker")
P(G, "fonda_us10y_symbol", "", "Legacy ignoré : les taux viennent des sources centrales FONDA")
P(G, "fonda_eur_symbol", "EURUSD", "Legacy ignoré : EURUSD vient de la cotation commune FONDA")
P(G, "fonda_w_dxy", 0.6, "Poids dollar (inverse pour l'or)")
P(G, "fonda_w_y10", 0.4, "Poids rendements US 10 ans (inverse pour l'or)")
P(G, "fonda_manual_gold", "Auto", "Legacy ignoré : les jugements manuels se saisissent dans FONDA app", ["Auto", "BULL", "BEAR", "NEUTRE"])
P(G, "fonda_manual_eur", "Auto", "Legacy ignoré : les jugements manuels se saisissent dans FONDA app", ["Auto", "BULL", "BEAR", "NEUTRE"])
P(G, "fonda_external_json", "", "Legacy ignoré : la source FONDA unique est Supabase")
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
P(G, "rg_trading_on", False, "Trading autorise (False = aucune nouvelle position)")
P(G, "rg_kill_switch", True, "Kill Switch manuel (True = aucune nouvelle position)")
P(G, "rg_allow_real", False, "Autoriser l'execution si le compte MT5 est REEL (trade_mode REAL). A activer seulement apres validation du compte")
P(G, "rg_risk_pct", 0.50, "Risque max par trade (% equity) : plafonne les lots")
P(G, "rg_max_daily_loss_pct", 2.0, "Perte journaliere max (% de l'equity de debut de journee)")
P(G, "rg_max_dd_pct", 4.0, "Drawdown max (% sous le plus haut d'equity)")
P(G, "rg_max_positions", 5, "Positions simultanees max (toutes les positions du compte)")
P(G, "rg_max_open_risk_pct", 2.0, "Risque cumule max des positions ouvertes (% equity, distance au SL actuel)")
P(G, "rg_symbols", "XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY", "Instruments autorises (prefixe du symbole broker, separes par des virgules)")
P(G, "rg_day_tz", "Europe/Lisbon", "Fuseau du reset de la journee (a aligner sur la regle de la prop firm)")
P(G, "rg_day_reset_hour", 0, "Heure locale (0-23) du reset de la journee")
P(G, "sync_on", True, "Publier positions ouvertes + evenements de trade vers l'app (tables Supabase live_positions / trade_events). Necessite rg_account_id + cles Supabase")
P(G, "sync_interval", 5, "Intervalle de publication des positions vers l'app (secondes, min 2)")
P(G, "rg_hwm_manual", 0.0, "Plus haut d'equity de depart (0 = auto : equity au 1er demarrage). A renseigner si le compte est deja en drawdown")

G = "17 Optimisation / Gouverneur"
P(G, "optimizer_on", True, "Optimisation automatique au demarrage, par compte / symbole / strategie")
P(G, "optimizer_all_strategies", True, "Simuler les 4 strategies meme si elles ne tradent pas en reel")
P(G, "optimizer_ema_on", True, "Optimiser EMA Pullback")
P(G, "optimizer_asian_reint_on", True, "Optimiser Asian Reintegration")
P(G, "optimizer_asian_brk_on", True, "Optimiser Asian Breakout")
P(G, "optimizer_wick_on", True, "Optimiser Wick Impulse")
P(G, "optimizer_symbols", "XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY", "Univers independant des symboles autorises en execution")
P(G, "optimizer_history_days", 730, "Periode historique d'evaluation (jours, selon historique broker; max 24 mois)")
P(G, "optimizer_history_bars", 50000, "Maximum de bougies MT5 chargees pour replay et warm-up (limite API verifiee : 50000)")
P(G, "optimizer_min_train_trades", 30, "Trades minimum dans l'echantillon d'entrainement")
P(G, "optimizer_min_test_trades", 10, "Trades minimum dans la validation recente")
P(G, "optimizer_refresh_days", 30, "Recalcul si les donnees ont change ou apres N jours")
P(G, "optimizer_commission_per_lot", 0.0, "Commission aller-retour par lot dans la devise du compte")
P(G, "optimizer_slippage_points", 0.0, "Slippage estime par cote, en points broker (0 = desactive)")
P(G, "optimizer_cost_profiles_json", '{"FivePercentOnline-Real":{"XAUUSD":{"commission_per_lot_round_turn":7.3582,"account_currency":"USD","commission_source":"MT5 deals 60d; 10 closed positions","commission_confidence":"medium"},"EURUSD":{"commission_per_lot_round_turn":4.0,"account_currency":"USD","commission_source":"MT5 deals 60d; 35 closed positions","commission_confidence":"high"},"GBPUSD":{"commission_per_lot_round_turn":4.0,"commission_source":"MT5 deals 60d; 1 closed position","commission_confidence":"low"},"EURJPY":{"commission_per_lot_round_turn":4.0,"commission_source":"MT5 deals 60d; 2 closed positions","commission_confidence":"low"}}}', "Commission aller-retour par broker et symbole; absence = optimisation bloquee")
P(G, "governor_on", True, "Gouverneur automatique ACTIVE / WATCH / OFF / PROBATION")
P(G, "governor_watch_trades", 12, "Trades negatifs avant passage en surveillance")
P(G, "governor_off_trades", 25, "Trades minimum avant suspension automatique")
P(G, "governor_reactivate_trades", 20, "Trades fantomes positifs avant probation")
P(G, "governor_probation_trades", 10, "Trades en probation avant retour ACTIVE")

G = "18 Historique / Classification"
P(G, "hist_win_r", 0.50, "WIN : toute sortie a +R ou plus (trailing, suiveur, TP...) est comptee WIN")
P(G, "hist_be_band_r", 0.30, "BE : sortie protegee (BE/lock/trailing) entre -X R et +win_r = BE (neutre : ni win ni perte). En dessous de -X R = PERTE")



def optimizer_cost_profile(C, account, symbol):
    """Resolve account-specific override first, then broker default; never assume zero commission."""
    raw = getattr(C, "optimizer_cost_profiles_json", "")
    try:
        profiles = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None
    if not isinstance(profiles, dict):
        return None
    broker = str(getattr(account, "server", "") or "")
    login = str(getattr(account, "login", "") or "")
    # An exact broker|login entry overrides the broker-wide profile.
    broker_profiles = profiles.get(broker + "|" + login)
    if not isinstance(broker_profiles, dict):
        broker_profiles = profiles.get(broker, {})
    if not isinstance(broker_profiles, dict):
        return None
    symbol_name = str(symbol or "")
    profile = broker_profiles.get(symbol_name)
    if not isinstance(profile, dict):
        # Broker suffixes (for example XAUUSD.pi) may reuse a base-symbol cost
        # profile, but only when the prefix match is unique.
        matches = [value for key, value in broker_profiles.items()
                   if isinstance(value, dict) and symbol_name.upper().startswith(str(key).upper())]
        profile = matches[0] if len(matches) == 1 else None
    if not isinstance(profile, dict):
        return None
    commission = profile.get("commission_per_lot_round_turn")
    if commission is None:
        return None
    try:
        commission = float(commission)
    except (TypeError, ValueError):
        return None
    if commission < 0:
        return None
    expected_currency = profile.get("account_currency")
    actual_currency = str(getattr(account, "currency", "") or "")
    if expected_currency and str(expected_currency).upper() != actual_currency.upper():
        return None
    return {
        "commission_per_lot_round_turn": commission,
        "commission_source": str(profile.get("commission_source", "user configured")),
        "commission_confidence": str(profile.get("commission_confidence", "unverified")),
        "account_currency": actual_currency,
        "profile_key": broker + "|" + login if broker + "|" + login in profiles else broker,
    }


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
    def load(self, path=None):
        path = path or PARAMS_FILE
        if not os.path.exists(path):
            print("Fichier de parametres absent : %s. Valeurs de securite conservees." % path)
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("la racine JSON doit etre un objet")
            for k, val in data.items():
                if k in self.defaults:
                    self.set(k, val)
        except Exception as e:
            # Fail closed: never continue with defaults after a corrupt config.
            self.v["execute_trades"] = False
            self.v["rg_trading_on"] = False
            self.v["rg_kill_switch"] = True
            self.v["rg_allow_real"] = False
            raise RuntimeError("Configuration IMARA invalide (%s) : demarrage bloque par securite." % e)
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
    """Size down to the risk budget; never force an undersized trade up to min lot."""
    vals = (dist, equity, risk_pct, contract, step, mn, mx)
    try:
        dist, equity, risk_pct, contract, step, mn, mx = map(float, vals)
    except (TypeError, ValueError):
        return 0.0
    if not all(math.isfinite(x) for x in (dist, equity, risk_pct, contract, step, mn, mx)):
        return 0.0
    if dist <= 0 or equity <= 0 or risk_pct <= 0 or contract <= 0 or step <= 0 or mn < 0 or mx < mn:
        return 0.0
    risk_amt = equity * risk_pct / 100.0
    per_lot = dist * contract
    raw_lots = risk_amt / per_lot if per_lot > 0 else 0.0
    # A minimum-lot clamp can silently multiply the intended account risk.
    if raw_lots + 1e-12 < mn:
        return 0.0
    lots = math.floor(raw_lots / step + 1e-9) * step
    lots = min(mx, lots)
    if lots + 1e-12 < mn:
        return 0.0
    return round(lots, 4)

def f2(x):
    try:
        return "%.2f" % x
    except Exception:
        return str(x)


def round_turn_slippage_r(points_per_side, point_size, risk_price):
    """Convert configurable per-side execution slippage into round-turn R."""
    risk = float(risk_price or 0.0)
    if risk <= 0:
        return 0.0
    points = max(0.0, float(points_per_side or 0.0))
    point = max(0.0, float(point_size or 0.0))
    return (2.0 * points * point) / risk


def ohlc_exit_fill(side, open_price, high, low, stop, target=None):
    """Return (fill_price, reason) for one OHLC bar using executable gap fills.

    Opening gaps are resolved at the open before considering later intrabar
    extremes. Without an opening gap, ambiguous stop/target touches are
    resolved stop-first because OHLC data cannot establish tick order.
    """
    is_long = int(side) == 1
    stop_hit = low <= stop if is_long else high >= stop
    stop_gapped = open_price < stop if is_long else open_price > stop
    if stop_hit and stop_gapped:
        return (min(open_price, stop) if is_long else max(open_price, stop), "SL")

    target_hit = target is not None and (high >= target if is_long else low <= target)
    target_gapped = target is not None and (open_price >= target if is_long else open_price <= target)
    if target_hit and target_gapped:
        return (max(open_price, target) if is_long else min(open_price, target), "TP")

    if stop_hit:
        return (stop, "SL")
    if target_hit:
        return (target, "TP")
    return None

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

# --- Parametres modifiables par PAIRE x STRATEGIE -------------------------------------------------
# Chaque strategie lit ses propres cles ; un override est stocke dans strategy_params[paire]["by_strategy"][strategie]
# et n'est applique QU'A cette strategie (Engine.Cs[strat]). Les indicateurs communs et la construction du range
# Asian restent au niveau paire (partages par plusieurs strategies).
STRAT_GROUPS = {
    1: ["03 Sessions (EMA Pullback)", "05 Biais H1 + ADX", "06 EMA Pullback", "07 EMA - Break Even / Trailing", "08 Profil Timeframe / Quality"],
    2: ["09 Asian Range", "10 Asian - BE / Trailing", "11 Asian - Filtres / Score"],
    3: ["09 Asian Range", "10 Asian - BE / Trailing", "11 Asian - Filtres / Score"],
    4: ["12 Wick Impulse"],
}
STRAT_EXTRA_KEYS = {1: ["cooldownBars"]}
SHARED_KEYS = {"emaFastLen", "htfTimeframe", "emaH1Len", "slopeLookback", "emaH1SlowLen", "adxLen", "adxSmooth", "adxRiseLb",
               "wk_iEmaF", "wk_iAtrP", "wk_iBiasTF", "wk_iEmaS",
               "arBrokerMode", "arTfMin", "arAllowM5", "arOnePos", "arAsianStart", "arAsianEnd", "arTradeStart",
               "arMinRange", "arMaxRange", "arUseFake", "arUseBrk"}
SHARED_KEYS |= {"arEnd" + d for d in ("Mon", "Tue", "Wed", "Thu", "Fri")} | {"arTr" + d for d in ("Mon", "Tue", "Wed", "Thu", "Fri")}
SHARED_KEYS |= {"arBlk%02d" % h for h in range(8, 17)}

def strategy_param_schema(sid):
    """[(groupe, cle, defaut, libelle, options)] des parametres modifiables pour la strategie sid."""
    groups = STRAT_GROUPS.get(sid, []); extra = STRAT_EXTRA_KEYS.get(sid, [])
    return [x for x in SCHEMA if x[1] not in SHARED_KEYS and (x[0] in groups or x[1] in extra)]

def strategy_key_set(sid):
    return {x[1] for x in strategy_param_schema(sid)}

class _CfgSwap:
    """Remplace temporairement Engine.C par la config d'une strategie (le moteur est mono-thread)."""
    def __init__(s, E, cfg): s.E = E; s.cfg = cfg
    def __enter__(s): s.old = s.E.C; s.E.C = s.cfg; return s.cfg
    def __exit__(s, *a): s.E.C = s.old; return False


def strategy_param_bucket(store, symbol, strategy):
    """Return the parameter dictionary for one symbol/strategy pair.

    Legacy symbol-wide keys remain at the symbol level for backward compatibility;
    strategy overrides live under ``by_strategy`` and never overwrite one another.
    """
    sid = strategy if isinstance(strategy, int) else next(
        (k for k, v in STRATEGY_IDS.items() if v == strategy), None
    )
    if sid not in STRATEGY_IDS:
        raise ValueError("Strategie inconnue: %s" % strategy)
    pair = store.setdefault(str(symbol), {})
    if not isinstance(pair, dict):
        pair = {}; store[str(symbol)] = pair
    by_strategy = pair.setdefault("by_strategy", {})
    if not isinstance(by_strategy, dict):
        by_strategy = {}; pair["by_strategy"] = by_strategy
    name = STRATEGY_IDS[sid]
    bucket = by_strategy.setdefault(name, {})
    if not isinstance(bucket, dict):
        bucket = {}; by_strategy[name] = bucket
    return bucket


def get_strategy_params(store, symbol, strategy):
    """Merge legacy pair defaults with the selected strategy overrides."""
    pair = store.get(str(symbol), {}) if isinstance(store, dict) else {}
    if not isinstance(pair, dict): return {}
    legacy = {k: v for k, v in pair.items() if k != "by_strategy"}
    sid = strategy if isinstance(strategy, int) else next(
        (k for k, v in STRATEGY_IDS.items() if v == strategy), None
    )
    name = STRATEGY_IDS.get(sid)
    specific = (pair.get("by_strategy", {}).get(name, {})
                if name and isinstance(pair.get("by_strategy", {}), dict) else {})
    return dict(legacy, **(specific if isinstance(specific, dict) else {}))


def set_strategy_params(store, symbol, strategy, params):
    """Persist validated values only in the selected symbol/strategy bucket."""
    bucket = strategy_param_bucket(store, symbol, strategy)
    bucket.update(dict(params or {}))
    return bucket
STRAT_POLICY_KEY = {1: "ema", 2: "asian_reint", 3: "asian_brk", 4: "wick"}
STRAT_RISK_POLICY_KEY = {1: "risk_ema_pullback_pct", 2: "risk_asian_range_reintegration_pct",
                         3: "risk_asian_range_breakout_pct", 4: "risk_wick_impulse_pct"}

# =====================================================================================
#  SIMULATION D'UN TRADE EMA / ASIAN (historique : BE + trailing + suiveur, comme le Pine)
# =====================================================================================
class Sim:
    def __init__(s, sig, bidx):
        s.sig = sig; s.dir = sig.side; s.entry = sig.entry; s.sl0 = sig.sl; s.tp = sig.tp
        s.risk = abs(sig.entry - sig.sl); s.stop = sig.sl; s.m = sig.mgmt; s.rr = sig.rr
        s.cost_r = max(0.0, float(getattr(sig, "cost_r", 0.0) or 0.0))
        s.be = False; s.trail = False; s.fo = False; s.stat = 0; s.R = 0.0; s.bidx = bidx; s.closeT = 0
        s.gross_R = 0.0; s.exit_price = None; s.exit_reason = "OPEN"
        s.management_stage = "NONE"; s.active_sl_at_exit = None; s.gap_R = 0.0

    def _stage(s):
        if s.fo: return "FOLLOW"
        if s.trail: return "TRAIL"
        if s.be: return "BE"
        return "NONE"

    def _stop_reason(s):
        stage = s._stage()
        return {"FOLLOW": "FOLLOW_STOP", "TRAIL": "TRAIL_STOP", "BE": "BE_STOP"}.get(stage, "STOP")

    def _close(s, stat, R, t, fill=None, reason=None, gap=False):
        # R is gross price movement divided by the immutable initial risk.
        s.stat = stat; s.gross_R = float(R); s.R = s.gross_R - s.cost_r; s.closeT = t
        s.exit_price = float(fill) if fill is not None else None
        s.exit_reason = str(reason or ("TP" if stat == 1 else "STOP"))
        s.management_stage = s._stage()
        s.active_sl_at_exit = float(s.stop)
        if gap and s.exit_price is not None:
            s.gap_R = ((s.exit_price - s.stop) / s.risk) * s.dir

    def manage(s, o, h, l, t):
        """Manage a closed OHLC bar conservatively, including opening gaps.

        If a stop/target is crossed at the bar open, the open is the executable
        fill (not the requested level). If intrabar ordering is ambiguous, the
        adverse stop is evaluated before the target. Newly tightened stops are
        also checked against the same bar's adverse extreme.
        """
        if s.stat != 0 or s.risk <= 0:
            return
        d = s.dir; m = s.m; e = s.entry; r = s.risk
        stop_hit = (l <= s.stop) if d == 1 else (h >= s.stop)
        target_hit = (h >= s.tp) if d == 1 else (l <= s.tp)

        # Opening gaps through an existing protective stop are filled at open.
        stop_gapped = (o < s.stop) if d == 1 else (o > s.stop)
        if stop_hit and stop_gapped:
            fill = min(o, s.stop) if d == 1 else max(o, s.stop)
            s._close(-1, (fill - e) / r * d, t, fill, "GAP_STOP", gap=True)
            return

        # A target gapped through at the open receives the better opening fill.
        target_gapped = (o > s.tp) if d == 1 else (o < s.tp)
        if target_hit and target_gapped:
            fill = max(o, s.tp) if d == 1 else min(o, s.tp)
            s._close(1, (fill - e) / r * d, t, fill, "GAP_TP", gap=True)
            return

        trig = e + d * m.beT * r
        trig_hit = (h >= trig) if d == 1 else (l <= trig)
        if stop_hit:
            s._close(-1, (s.stop - e) / r * d, t, s.stop, s._stop_reason())
            return
        if target_hit and not (m.useBE and not s.be and trig_hit):
            s._close(1, s.rr, t, s.tp, "TP")
            return

        # OHLC cannot reveal whether price retraced after triggering BE/trailing.
        # For a conservative replay, assume a newly tightened stop was hit if
        # the same candle's adverse extreme crossed it.
        if not s.be and m.useBE and trig_hit:
            s.stop = e + d * m.beP * r
            s.be = True
            tightened_hit = (l <= s.stop) if d == 1 else (h >= s.stop)
            if tightened_hit:
                s._close(2, (s.stop - e) / r * d, t, s.stop, s._stop_reason())
                return
            if target_hit:
                s._close(1, s.rr, t, s.tp, "TP")
                return
        elif s.be:
            trP = e + d * m.trT * r
            tr_hit = (h >= trP) if d == 1 else (l <= trP)
            if m.useTr and not s.trail and tr_hit and s.rr > m.trT:
                new = e + d * m.trP * r
                s.stop = max(s.stop, new) if d == 1 else min(s.stop, new)
                s.trail = True
                tightened_hit = (l <= s.stop) if d == 1 else (h >= s.stop)
                if tightened_hit:
                    s._close(2, (s.stop - e) / r * d, t, s.stop, s._stop_reason())
                    return

        if s.stat == 0 and m.useFo and m.foS > 0:
            fav = (h - e) / r if d == 1 else (e - l) / r
            if fav >= m.foT:
                lvl = m.foT + math.floor((fav - m.foT) / m.foS + 1e-9) * m.foS
                ns = e + d * (lvl - m.foL) * r
                best = max(s.stop, ns) if d == 1 else min(s.stop, ns)
                if best != s.stop:
                    s.stop = best; s.be = True; s.fo = True
                    tightened_hit = (l <= s.stop) if d == 1 else (h >= s.stop)
                    if tightened_hit:
                        s._close(2, (s.stop - e) / r * d, t, s.stop, s._stop_reason())

    def label(s):
        if s.stat == 0: return "OPEN"
        # Exit reason is primary; management stage is separate metadata.
        # A trade that reached BE but later gapped through its stop must not be
        # displayed as a normal BE exit.
        tag = s.exit_reason
        if s.management_stage != "NONE": tag += "[" + s.management_stage + "]"
        return "%s %+.2fR" % (tag, s.R)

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

def classify_row(r, win_r=0.50, be_band=0.30):
    """Classe un trade ferme : 'W' (win), 'BE' (neutre) ou 'L' (perte) ; 'OPEN' si encore ouvert.

    La classe depend du R NET reel et de l'etape de gestion atteinte, jamais du flag brut du simulateur
    (un stop touche apres BE / trailing n'est PAS une perte)."""
    raw = r.get("sim_stat", r.get("stat", 0))
    try: raw = int(raw)
    except (TypeError, ValueError): raw = 0
    if raw == 0: return "OPEN"
    R = float(r.get("R", 0.0) or 0.0)
    stage = str(r.get("management_stage", "") or "").upper()
    reason = str(r.get("exit_reason", "") or "").upper()
    if R >= win_r: return "W"                              # trailing >= +win_r, suiveur, TP
    if reason in ("TP", "GAP_TP") and R > 0: return "W"
    if R <= -be_band: return "L"                           # vraie perte (stop initial, gap, etc.)
    if stage in ("BE", "LOCK", "TRAIL", "FOLLOW"): return "BE"   # trade protege sorti autour de l'entree
    return "BE" if R >= 0 else "L"

def stats(rows, win_r=0.50, be_band=0.30):
    n = len(rows); w = b = l = o = 0
    be_exit = lock_exit = trail_exit = follow_exit = gap_exit = 0
    closed = []
    for r in rows:
        cls = r.get("cls") or classify_row(r, win_r, be_band)
        if cls == "OPEN": o += 1; continue
        closed.append((r, cls))
    # La courbe d'equity (et donc le MaxDD) suit l'ordre de CLOTURE des trades.
    closed.sort(key=lambda x: (int(x[0].get("close") or x[0].get("open") or 0), int(x[0].get("open") or 0)))
    net = 0.0; eq = pk = dd = 0.0; gp = gl = 0.0; ls = ms = 0; sw = sl_ = 0.0
    for r, cls in closed:
        R = float(r.get("R", 0.0) or 0.0)
        why = str(r.get("why", "")).upper()
        reason = str(r.get("exit_reason", "")).upper()
        if reason == "GAP_STOP": gap_exit += 1
        if reason == "FOLLOW_STOP" or (not reason and ("SUIVEUR" in why or "FOLLOW" in why)): follow_exit += 1
        elif reason == "TRAIL_STOP" or (not reason and "TRAIL" in why): trail_exit += 1
        elif reason == "LOCK_STOP" or (not reason and "LOCK" in why): lock_exit += 1
        elif reason == "BE_STOP" or (not reason and "BE" in why): be_exit += 1
        net += R; eq += R; pk = max(pk, eq); dd = max(dd, pk - eq)
        if R > 0: gp += R
        elif R < 0: gl += abs(R)
        if cls == "W":
            w += 1; sw += R; ls = 0
        elif cls == "L":
            l += 1; sl_ += abs(R); ls += 1; ms = max(ms, ls)
        else:
            b += 1                                       # BE : neutre, ne casse pas la serie de pertes
    cl = w + b + l
    managed = be_exit + lock_exit + trail_exit + follow_exit
    return dict(n=n, w=w, be=b, be_exit=be_exit, lock_exit=lock_exit, trail_exit=trail_exit,
                follow_exit=follow_exit, gap_exit=gap_exit, managed_exits=managed, l=l, open=o, closed=cl,
                wr=(100.0 * w / (w + l) if (w + l) else 0.0),          # WR hors BE
                wr_all=(100.0 * w / cl if cl else 0.0),                 # WR BE inclus
                net=net, dd=dd,
                pf=(gp / gl if gl > 0 else float("nan")),
                recov=(net / dd if dd > 0 else float("nan")),
                avg=(net / cl if cl else 0.0),
                avg_w=(sw / w if w else 0.0), avg_l=(-sl_ / l if l else 0.0), ls=ms)

def stats_txt(st):
    return ("%d trades | W %d | BE %d | L %d | Open %d | WR %.1f%% (hors BE) / %.1f%% (avec BE) | Net %sR | MaxDD -%sR | PF %s | Recovery %s | "
            "R/trade %s | LS %d | Sorties : BE %d Lock %d Trail %d Follow %d Gap %d") % (
        st["n"], st["w"], st["be"], st["l"], st["open"], st["wr"], st["wr_all"], f2(st["net"]), f2(st["dd"]),
        "-" if np.isnan(st["pf"]) else f2(st["pf"]), "-" if np.isnan(st["recov"]) else f2(st["recov"]), f2(st["avg"]), st["ls"],
        st["be_exit"], st["lock_exit"], st["trail_exit"], st["follow_exit"], st["gap_exit"])

def recap_groups(rows, mode):
    """Recap par strategie ('strat'), par paire ('pair') ou paire x strategie ('pair_strat') + ligne TOTAL."""
    groups = {}
    for r in rows:
        sym = str(r.get("sym", "?")); sn = STRAT_NAME.get(r.get("strat"), "?")
        key = sn if mode == "strat" else sym if mode == "pair" else (sym, sn)
        groups.setdefault(key, []).append(r)
    out = []
    for key in sorted(groups, key=lambda k: (k if isinstance(k, tuple) else (k,))):
        label = key if isinstance(key, str) else "%s  |  %s" % key
        out.append((label, stats(groups[key])))
    out.append(("TOTAL", stats(rows)))
    return out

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
                if s.rtb >= max(0, rnd(C.arRetestMin * E.arTfScale)):
                    if conf and not (C.arOnePos and E.hasOpen):
                        e_ = C_
                        sl_ = (s.rtx - C.arSLBuf * S * pip) if isL else (s.rtx + C.arSLBuf * S * pip)
                        d_ = (e_ - sl_) if isL else (sl_ - e_)
                        if d_ > 0:
                            if isL:
                                rr_fixed = C.arReintRRFixed if fk else C.arBrkRRFixed
                                tp_ = E.arHigh if tpm == "Opposite Range" else (e_ + (E.arHigh - E.arLow) * C.arTpMult if tpm == "Range Projection" else e_ + rr_fixed * d_)
                                tp_ = max(tp_, e_ + E.mintick); rr_ = (tp_ - e_) / d_
                            else:
                                rr_fixed = C.arReintRRFixed if fk else C.arBrkRRFixed