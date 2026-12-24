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
                                tp_ = E.arLow if tpm == "Opposite Range" else (e_ - (E.arHigh - E.arLow) * C.arTpMult if tpm == "Range Projection" else e_ - rr_fixed * d_)
                                tp_ = min(tp_, e_ - E.mintick); rr_ = (e_ - tp_) / d_
                            slp = d_ / pip; rng = (E.arHigh - E.arLow) / pip
                            sc = E.ar_score(fk, rng, s.swD, s.swR, s.reen, s.rtb, slp, E.cur["adxH"])
                            if E.ar_filters(isL, slp, rr_, sc):
                                out["L" if isL else "S"] = True
                                out["sig"] = dict(entry=e_, sl=sl_, tp=tp_, rt=s.rtb, score=sc, rtx=s.rtx, dep=s.swD, wk=s.swW,
                                                  bd=s.swB, ra=s.swR, re=s.reen)
                        if isL: s.attL = True; s.st = 4 if s.attS else 1
                        else: s.attS = True; s.st = 4 if s.attL else 1
                    elif s.rtb > rnd(C.arRetestMax * E.arTfScale):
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
        s.Cs = {}      # config effective par strategie (paire x strategie) ; vide = config de la paire
        s.reset()

    def cfg_for(s, strat):
        """Config de la strategie (overrides paire x strategie), sinon config de la paire."""
        return s.Cs.get(int(strat), s.C) if s.Cs else s.C

    def reset(s):
        s.last_t = 0; s.bidx = 0; s.sims = []; s.openSims = []; s.wk_trades = []; s.sig_counter = 0
        s.lastPbL = None; s.lastPbS = None
        s.arCurDay = 0; s.arStartBar = None; s.arHigh = None; s.arLow = None
        s.arLocked = False; s.arRangeOk = False; s.hasOpen = False; s.arRangePips = None
        s.mf = ArM(True); s.mb = ArM(False)
        s.events = []; s.signal_events = []; s.signal_event_keys = set(); s.cur = {"adxH": float("nan")}; s.dash = {}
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
        s.tfm = TFMIN[C.chart_tf]; s.tfsec = s.tfm * 60
        s.arS = C.asianFxScale if s.wickAuto else 1.0
        s.arTfOk = C.arTfMin == 0 or (s.tfm == C.arTfMin or (C.arAllowM5 and s.tfm == 5))
        s.arTfScale = (C.arTfMin / s.tfm) if (C.arTfMin > 0 and s.tfm < C.arTfMin) else 1.0
        s.retMinE = rnd(C.arRetestMin * s.arTfScale); s.retMaxE = rnd(C.arRetestMax * s.arTfScale)
        forced = getattr(s.bot, "optimizer_strategy", None)
        if forced is not None:
            s.emaOn = forced == 1
            s.asianExtra = forced in (2, 3)
            s.wickOn = forced == 4 and s.tfm == 5
            s.arFakeOn = forced == 2
            s.arBrkOn = forced == 3
        elif C.optimizer_all_strategies:
            s.emaOn = True
            s.asianExtra = True
            s.wickOn = s.tfm == 5
            s.arFakeOn = bool(C.optimizer_asian_reint_on)
            s.arBrkOn = bool(C.optimizer_asian_brk_on)
        else:
            auto = C.symbolMode.startswith("Auto")
            s.wickOn = C.symbolMode == "Wick Impulse" or (auto and s.wickAuto)
            s.emaOn = C.symbolMode == "EMA + Asian" or (auto and not s.wickAuto)
            s.asianExtra = C.asianOnForex and s.wickOn
            s.arFakeOn = ((C.asianFxMode != "Breakout") if s.wickAuto else C.arUseFake) and s.bot.strat_sim_enabled(2, s.sym)
            s.arBrkOn = ((C.asianFxMode != "Reintegration") if s.wickAuto else C.arUseBrk) and s.bot.strat_sim_enabled(3, s.sym)
        s.arActive = (s.emaOn or s.asianExtra) and (C.useAsianStrat or C.optimizer_all_strategies or forced is not None) and s.arTfOk and (s.arFakeOn or s.arBrkOn)
        s.cA = C.asianFxContract if s.wickAuto else C.accAContract
        s.cB = C.asianFxContract if s.wickAuto else C.accBContract

    # ---------- donnees ----------
    def update_data(s, dc, dh, db, dm):
        C = s.C; s.route()
        s.T = dc["time"].values.astype(np.int64)
        s.O = dc["open"].values; s.H = dc["high"].values; s.L = dc["low"].values; s.Cl = dc["close"].values
        s.Spread = dc["spread"].values.astype(float) if "spread" in dc.columns else np.zeros(len(dc))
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
            new_signals = s.process_bar(j)
            sigs += new_signals
            # Audit stream of signals emitted by the strategy engine.
            # Filtered/rejected setups are not represented in this first version.
            for sig in new_signals:
                key = (int(sig.t), int(sig.strat), int(sig.side))
                if key not in s.signal_event_keys:
                    s.signal_event_keys.add(key)
                    event = {
                        "event_id": "%s|%s|%s" % (str(sig.sym), int(sig.t), int(sig.strat)),
                        "time": int(sig.t), "symbol": str(sig.sym),
                        "strategy": int(sig.strat), "side": int(sig.side),
                        "entry": float(sig.entry), "sl": float(sig.sl),
                        "tp": None if sig.tp is None else float(sig.tp),
                        "score": float(sig.score), "rr": float(sig.rr),
                        "sl_pips": float(sig.slPips), "cost_r": float(sig.cost_r),
                        "info": dict(sig.info or {}),
                        "status": "ENGINE_SIGNAL_EMITTED"
                    }
                    s.signal_events.append(event)
                    if len(s.signal_events) > 50000:
                        s.signal_events = s.signal_events[-50000:]
                    # SHADOW RAW: journal des signaux du moteur avant les filtres d'execution.
                    # Les replays candidats de l'optimiseur ne polluent jamais le journal operationnel.
                    if (getattr(s.bot, "optimizer_strategy", None) is None
                            and bool(getattr(s.C, "shadow_raw_on", True))):
                        try:
                            ledger = os.path.join(BASE_DIR, "imara_shadow_raw.jsonl")
                            with open(ledger, "a", encoding="utf-8") as fh:
                                fh.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
                        except OSError:
                            pass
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
        # MT5 spread history is preferred; use the configured simulation
        # spread when the broker omits/zeros the historical spread field.
        spread_points = float(getattr(s, "curSpread", 0.0) or 0.0)
        if spread_points <= 0:
            spread_points = float(getattr(s.C, "wk_iSimSpread", 0.0) or 0.0)
        spread_price = max(0.0, spread_points) * s.point
        spread_cost_r = (spread_price / d if d > 0 else 0.0) if strat != 4 else 0.0
        slippage_cost_r = round_turn_slippage_r(getattr(s.C, "optimizer_slippage_points", 0.0), s.point, d)
        cost_profile = optimizer_cost_profile(s.C, getattr(s.bot, "acct", None), s.sym)
        commission = float(cost_profile["commission_per_lot_round_turn"]) if (strat != 4 and cost_profile) else 0.0
        contract_a = float(s.C.wk_iContractA if strat == 4 else s.cA)
        quote_factor = float(s.quoteUSD if s.wickAuto else 1.0)
        risk_money_per_lot = d * quote_factor * contract_a
        commission_r = (commission / risk_money_per_lot) if risk_money_per_lot > 0 else 0.0
        return SimpleNamespace(id=s.sig_counter, sym=s.sym, strat=strat, side=side, t=t, entry=entry, sl=sl, tp=tp,
                               rr=(abs(tp - entry) / d if (tp and d > 0) else 0.0), slPips=d / s.pip, score=score, mgmt=mgmt,
                               info=info, lotA=lotsA, lotB=lotsB, cost_r=spread_cost_r + commission_r + (slippage_cost_r if strat != 4 else 0.0), fresh=False)

    # =====================================================================
    #  UNE BOUGIE CLOTUREE
    # =====================================================================
    def process_bar(s, j):
        C = s.C; pip = s.pip; sigs = []
        t = int(s.T[j]); o = s.O[j]; h = s.H[j]; l = s.L[j]; c = s.Cl[j]
        s.curSpread = float(s.Spread[j]) if hasattr(s, "Spread") and j < len(s.Spread) else 0.0
        if s.curSpread <= 0: s.curSpread = float(C.wk_iSimSpread)
        s.bidx += 1; s.route()
        atr = s.atr[j]
        emaH1 = s.h["ema"][j]; slowH1 = s.h["slow"][j]; h1c = s.h["close"][j]; past = s.h["past"][j]
        adxH = s.h["adx"][j]; dipH = s.h["dip"][j]; dimH = s.h["dim"][j]; riseH = s.h["rise"][j] > 0.5
        adxC = s.adxC[j]; dipC = s.dipC[j]; dimC = s.dimC[j]; riseC = s.riseC[j]
        Cb = C                      # config de la paire (parties partagees : range Asian, indicateurs)
        C = s.cfg_for(1)            # config EMA Pullback pour tout le bloc EMA
        slope = (emaH1 - past) / pip; h1Dist = (h1c - emaH1) / pip
        bull = bool(slope >= C.minSlopePips and h1c > emaH1 and (not C.useEMA200 or emaH1 > slowH1))
        bear = bool(slope <= -C.minSlopePips and h1c < emaH1 and (not C.useEMA200 or emaH1 < slowH1))
        # Le biais lu par les filtres Asian reste celui de la paire (independant des overrides EMA)
        bullB = bool(slope >= Cb.minSlopePips and h1c > emaH1 and (not Cb.useEMA200 or emaH1 > slowH1))
        bearB = bool(slope <= -Cb.minSlopePips and h1c < emaH1 and (not Cb.useEMA200 or emaH1 < slowH1))
        s.cur = dict(adxH=adxH, adxC=adxC, bull=bullB, bear=bearB)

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
        if s.emaOn and (C.useEMAStrat or C.optimizer_all_strategies or getattr(s.bot, "optimizer_strategy", None) is not None) and s.bot.strat_sim_enabled(1, s.sym) and atr > 0 and not np.isnan(emaH1):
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
        C = Cb                      # retour a la config de la paire (range Asian partage)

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
        with _CfgSwap(s, s.cfg_for(2)): rf = s.mf.step(s, goF, newDay, lockOK, phase, j)
        with _CfgSwap(s, s.cfg_for(3)): rb = s.mb.step(s, goB, newDay, lockOK, phase, j)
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
        arLongUse = arLong; arShortUse = arShort; arAny = arLongUse or arShortUse
        sigLong = pbL

        # ---------------- gestion des sims (avant les nouveaux signaux) ----------------
        for sm in s.openSims:
            if sm.sig.t < t:
                sm.manage(o, h, l, t)
        s.openSims = [x for x in s.openSims if x.stat == 0]

        qf = s.quoteUSD if s.wickAuto else 1.0
        # EMA et Asian sont simules independamment : une strategie ne masque plus l'autre.
        if arAny and not any(sm.sig.t == t and sm.sig.strat in (2, 3) for sm in s.sims):
            x = src["sig"]; strat = 2 if pickF else 3
            dist = abs(x["entry"] - x["sl"]) * qf
            info = dict(range=(s.arHigh - s.arLow) / pip, high=s.arHigh, low=s.arLow, dep=x["dep"], ratio=x["ra"], reen=x["re"], rt=x["rt"])
            newSig = s.mk_sig(strat, 1 if arLongUse else -1, t, x["entry"], x["sl"], x["tp"], x["score"], mg(s.cfg_for(strat), "ar", s.wickAuto), info,
                              calc_lots(dist, C.accAEquity, C.accARisk, s.cA, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                              calc_lots(dist, C.accBEquity, C.accBRisk, s.cB, C.accBLotStep, C.accBMinLot, C.accBMaxLot))
            sm_ = Sim(newSig, s.bidx); s.sims.append(sm_); s.openSims.append(sm_); sigs.append(newSig)
        if emaAny and not any(sm.sig.t == t and sm.sig.strat == 1 for sm in s.sims):
            swL = min(s.L[j], s.L[j - 1], s.L[j - 2]); swH = max(s.H[j], s.H[j - 1], s.H[j - 2])
            if sigLong:
                sl_ = swL - s.cfg_for(1).pbSLBufferPips * pip; tp_ = c + profRR * (c - sl_)
            else:
                sl_ = swH + s.cfg_for(1).pbSLBufferPips * pip; tp_ = c - profRR * (sl_ - c)
            dist = abs(c - sl_)
            info = dict(depth=(depL if sigLong else depS), lag=(lagL if sigLong else lagS), distEma=abs(c - s.ef[j]) / atr, adxH=adxH)
            newSig = s.mk_sig(1, 1 if sigLong else -1, t, c, sl_, tp_, (qL if sigLong else qS), mg(s.cfg_for(1), "ema"), info,
                              calc_lots(dist * qf, C.accAEquity, C.accARisk, s.cA, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                              calc_lots(dist * qf, C.accBEquity, C.accBRisk, s.cB, C.accBLotStep, C.accBMinLot, C.accBMaxLot))
            sm_ = Sim(newSig, s.bidx); s.sims.append(sm_); s.openSims.append(sm_); sigs.append(newSig)
        if len(s.sims) > 50000: s.sims = s.sims[-50000:]
        s.hasOpen = any(x.sig.strat >= 2 for x in s.openSims) if (C.arOnePos and s.arActive) else False

        # ---------------- WICK IMPULSE ----------------
        if s.wickOn and s.tfm == 5:
            with _CfgSwap(s, s.cfg_for(4)): ws = s.wick_step(j)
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
        isJPY = "JPY" in s.sym.upper()
        spread_points = float(s.Spread[j]) if hasattr(s, "Spread") and j < len(s.Spread) and float(s.Spread[j]) > 0 else float(C.wk_iSimSpread)
        spread = spread_points * s.mintick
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
            gap_or_touch = ohlc_exit_fill(w.dir, op, hi, lo, w.sl, w.tp)
            active_sl_at_exit = float(w.sl)
            stage_name = ["NONE", "BE", "LOCK", "TRAIL"][min(3, max(0, int(w.stage)))]
            if gap_or_touch is not None:
                ex, exit_kind = gap_or_touch
                is_gap = ((w.dir == 1 and op < active_sl_at_exit) or (w.dir == -1 and op > active_sl_at_exit)) if exit_kind == "SL" else ((w.dir == 1 and op > float(w.tp)) or (w.dir == -1 and op < float(w.tp)))
                stop_reason = {"BE": "BE_STOP", "LOCK": "LOCK_STOP", "TRAIL": "TRAIL_STOP"}.get(stage_name, "STOP")
                why = ("GAP_STOP" if is_gap else stop_reason) if exit_kind == "SL" else ("GAP_TP" if is_gap else "TP")
            elif C.wk_iMaxBars > 0 and s.bidx - w.bar >= C.wk_iMaxBars:
                ex = cl; why = "TIME"
            if ex is None:
                ref = cl if C.wk_iMgmt == "Close" else (hi if isBuy else lo)
                nsl, w.stage = wick_target(C, w.dir, w.entry, w.risk, ref, w.sl, w.stage, s.m15atr[j])
                if nsl is not None: w.sl = nsl
            else:
                rr = ((ex - w.entry) if isBuy else (w.entry - ex)) / w.risk
                cost_profile = optimizer_cost_profile(C, getattr(s.bot, "acct", None), s.sym)
                commission = float(cost_profile["commission_per_lot_round_turn"]) if cost_profile else 0.0
                wick_lots = float(getattr(w, "lotsA", 0.0) or 0.0)
                if not wick_lots:
                    wick_lots = float((getattr(w, "lots", (0.0, 0.0)) or (0.0, 0.0))[0] or 0.0)
                risk_money_per_lot = float(w.risk) * float(s.quoteUSD) * float(C.wk_iContractA)
                commission_r = (commission / risk_money_per_lot) if risk_money_per_lot > 0 else 0.0
                slippage_r = round_turn_slippage_r(getattr(C, "optimizer_slippage_points", 0.0), s.mintick, w.risk)
                # MT5 OHLC candles are bid-based. Wick entries are recorded at
                # the candle close without moving the entry to ask, so charge
                # Long entries are not ask-adjusted in the replay, so charge
                # one spread for BUY. SELL exits already use ask-adjusted OHLC
                # above; charging again there would double-count the spread.
                spread_r = (spread / w.risk) if (isBuy and w.risk > 0) else 0.0
                gross_rr = rr
                cost_r = spread_r + commission_r + slippage_r
                rr = gross_rr - cost_r
                gap_r = (((float(ex) - active_sl_at_exit) / float(w.risk)) * w.dir) if why == "GAP_STOP" and w.risk > 0 else 0.0
                w.closedToday = True
                if rr < -slLossThr: w.slToday += 1
                s.wk_trades.append(dict(id=len(s.wk_trades) + 1, sym=s.sym, strat=4, open=w.tTime, close=t, side=w.dir, stat=(1 if rr > 0.05 else -1 if rr < -0.05 else 2),
                                        R=rr, gross_R=gross_rr, cost_R=cost_r, net_R=rr, initial_risk_price=float(w.risk),
                                        initial_sl=float(w.sl0), active_sl_at_exit=active_sl_at_exit, exit_price=float(ex),
                                        exit_reason=why, management_stage=stage_name, gap_R=gap_r,
                                        score=w.score, why=(why + "[" + stage_name + "]"), entry=w.entry, sl=w.sl0, tp=w.tp, mfe=w.mfe))
                if len(s.wk_trades) > 1000: s.wk_trades.pop(0)
                w.inTrade = False
        # --- nouvelle entree ---
        bc = s.bc[j]; be = s.be_[j]
        bias = 1 if bc > be else -1 if bc < be else 0
        aO, aC, aH, aL = s.O[j - 2], s.Cl[j - 2], s.H[j - 2], s.L[j - 2]
        rngA = max(1e-9, aH - aL); bodyA = abs(aC - aO); wickA = rngA - bodyA
        rngC = max(1e-9, h - l); bodyC = abs(c - o)
        candDir = 1 if (bias == 1 and c > aH) else -1 if (bias == -1 and c < aL) else 0
        wickOK = wickA / rngA >= C.wk_iWickMin and bodyA / rngA <= C.wk_iBodyMaxA
        impOK = bodyC / rngC >= C.wk_iImpMin
        setup = (wickOK and aC > aO and impOK and c > o and c > aH) or (wickOK and aC < aO and impOK and c < o and c < aL)
        sigDir = candDir if setup else 0
        hm = d_.hour * 60 + d_.minute
        inS = (C.wk_iS1H * 60 + C.wk_iS1M <= hm < C.wk_iE1H * 60 + C.wk_iE1M) or (C.wk_iUseW2 and C.wk_iS2H * 60 + C.wk_iS2M <= hm < C.wk_iE2H * 60 + C.wk_iE2M)
        sessOK = (not C.wk_iUseSess) or inS
        thr = C.wk_iSlopeThr * wpip / 0.0001 if C.wk_iSlopeAuto else C.wk_iSlopeThr
        slopeOK = abs(s.ema9[j] - s.ema9[j - 5]) >= thr
        rng5 = max(1e-9, h - l); bR = abs(c - o) / rng5
        bull0 = s.Cl[j - 1] > s.O[j - 1]; bull1 = c > o
        engB = bull1 and (not bull0) and o <= s.Cl[j - 1] and c >= s.O[j - 1] and bR >= 0.6
        engS = (not bull1) and bull0 and o >= s.Cl[j - 1] and c <= s.O[j - 1] and bR >= 0.6
        pat = 1 if engB else -1 if engS else 0
        atrPrev = s.atrW[j - 1]
        edge = C.wk_iScBase + (C.wk_iScSlope if slopeOK else 0.0)
        edge += min(C.wk_iScImpCap, 100.0 * bodyC / atrPrev * 0.15) if atrPrev > 0 else 0.0
        edge += C.wk_iScM5Body if bR >= 0.6 else 0.0
        edge += C.wk_iScSess if inS else 0.0
        edge = max(0.0, min(100.0, edge))
        pb = 0.0 if pat == 0 else (C.wk_iScPat if pat == sigDir else -C.wk_iScPat)
        score = max(0.0, min(100.0, edge + pb))
        basePips = 8 if isJPY else C.wk_iBaseStop
        atrPips = atrPrev / wpip if wpip > 0 else 0.0
        stopPips = max(basePips, math.ceil(atrPips * C.wk_iAtrMult)) if not np.isnan(atrPips) else basePips
        stopDist = stopPips * wpip
        spreadOK = spread_points <= C.wk_iMaxSpread
        # Existing Wick trades are managed above even when the strategy is OFF.
        # This switch gates only the creation of a new Wick entry.
        if s.bot.strat_sim_enabled(4, s.sym) and (not w.inTrade) and sessOK and (not w.dayLocked) and sigDir != 0 and score >= C.wk_iScoreMin and spreadOK and stopDist > 0:
            entry = c + spread if sigDir == 1 else c
            sl = l - stopDist if sigDir == 1 else h + stopDist
            risk = abs(entry - sl)
            if risk > 0:
                qf = s.quoteUSD
                l1 = calc_lots(risk * qf, C.accAEquity, C.accARisk, C.wk_iContractA, C.accALotStep, C.accAMinLot, C.accAMaxLot)
                l2 = calc_lots(risk * qf, C.accBEquity, C.accBRisk, C.wk_iContractB, C.accBLotStep, C.accBMinLot, C.accBMaxLot)
                w.inTrade = True; w.dir = sigDir; w.bar = s.bidx; w.tTime = t; w.entry = entry; w.sl = sl; w.sl0 = sl; w.risk = risk; w.lotsA = l1
                w.tp = (entry + sigDir * C.wk_iTpR * risk) if C.wk_iTpR > 0 else None
                w.mfe = 0.0; w.mae = 0.0; w.stage = 0; w.score = score
                info = dict(wick=wickA / rngA, body=bodyA / rngA, imp=bodyC / rngC, bias=bias, inS=inS, stopPips=stopPips, m15atr=s.m15atr[j])
                return s.mk_sig(4, sigDir, t, c, sl, (c + sigDir * C.wk_iTpR * abs(c - sl)) if C.wk_iTpR > 0 else None,
                                score, None, info, l1, l2)
        return None

    # ---------------- journal des signaux emis ----------------
    def signal_rows(s):
        return [dict(row) for row in s.signal_events]

    # ---------------- historique ----------------
    def history_rows(s):
        rows = []
        for sm in s.sims:
            rows.append(dict(id=sm.sig.id, sym=s.sym, strat=sm.sig.strat, open=sm.sig.t, close=sm.closeT, side=sm.dir, stat=sm.stat, R=sm.R,
                             gross_R=sm.gross_R, cost_R=sm.cost_r, net_R=sm.R,
                             initial_risk_price=sm.risk, initial_sl=sm.sl0,
                             active_sl_at_exit=sm.active_sl_at_exit, exit_price=sm.exit_price,
                             exit_reason=sm.exit_reason, management_stage=sm.management_stage, gap_R=sm.gap_R,
                             score=sm.sig.score, why=sm.label(), entry=sm.entry, sl=sm.sl0, tp=sm.sig.tp, mfe=0.0))
        for wt in s.wk_trades:
            r = dict(wt); r["why"] = "%s %+.2fR" % (wt["why"], wt["R"]); rows.append(r)
        if s.wk.inTrade:
            w = s.wk
            rows.append(dict(id=0, sym=s.sym, strat=4, open=w.tTime, close=0, side=w.dir, stat=0, R=0.0, score=w.score, why="OPEN SL %.5g" % w.sl, entry=w.entry, sl=w.sl0, tp=w.tp, mfe=w.mfe, initial_risk_price=w.risk, initial_sl=w.sl0, active_sl_at_exit=w.sl, exit_reason="OPEN", management_stage=["NONE", "BE", "LOCK", "TRAIL"][min(3, max(0, int(w.stage)))], gap_R=0.0))
        win_r = float(getattr(s.C, "hist_win_r", 0.50)); be_band = float(getattr(s.C, "hist_be_band_r", 0.30))
        for r in rows:
            r["sim_stat"] = r.get("stat", 0)                  # flag brut du simulateur (conserve pour audit)
            r["cls"] = classify_row(r, win_r, be_band)
            r["stat"] = {"OPEN": 0, "W": 1, "BE": 2, "L": -1}[r["cls"]]
        rows.sort(key=lambda r: r["open"])
        return rows

# =====================================================================================
#  FONDA (relu toutes les N minutes) + NEWS
# =====================================================================================
class Fonda:
    """Consommateur du FONDA central. Aucun score n'est calculé depuis les symboles MT5 du broker."""
    def __init__(s, bot):
        s.bot = bot; s.C = bot.C
        s.st = {"gold": "INDISPONIBLE", "eur": "INDISPONIBLE", "gbp": "INDISPONIBLE", "jpy": "INDISPONIBLE", "usd": "INDISPONIBLE"}
        s.sc = {"gold": None, "eur": None, "gbp": None, "jpy": None, "usd": None,
                "xauusd": None, "eurusd": None, "gbpusd": None, "usdjpy": None}
        s.upd = 0.0; s.src = "Supabase FONDA indisponible"
        s.events = []; s.ev_upd = 0.0; s.recap_done = set()
        s.available = False; s.quality = "NONE"; s.error = "FONDA central non chargé"
        s.gate_enabled = True; s.gate_threshold = 0.35; s.age_min = None
        s.rows = {}

    def asset(s, sym):
        """Map broker symbols (including suffixes) to centrally scored FONDA assets."""
        up = str(sym or "").upper()
        if any(k in up for k in ("XAU", "GOLD")): return "gold"
        if "EURUSD" in up: return "eur"
        if "GBPUSD" in up: return "gbp"
        if "USDJPY" in up: return "jpy"
        return None

    def direction(s, sym):
        a = s.asset(sym)
        return s.st.get(a, "INDISPONIBLE") if a else "INDISPONIBLE"

    def _cfg(s):
        C = s.C
        url = (C.supabase_url or os.environ.get("SUPABASE_URL", "")).strip().rstrip("/")
        key = (C.supabase_service_key or os.environ.get("SUPABASE_SERVICE_KEY", "")).strip()
        uid = (C.supabase_user_id or os.environ.get("SUPABASE_USER_ID", "")).strip()
        if not (url and key and uid):
            raise RuntimeError("supabase_url / service_role / supabase_user_id manquants")
        return url, key, uid, {"apikey": key, "Authorization": "Bearer " + key}

    def _get(s, table, params):
        url, key, uid, headers = s._cfg()
        response = requests.get(url + "/rest/v1/" + table, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list):
            raise RuntimeError("%s : réponse Supabase inattendue" % table)
        return data

    @staticmethod
    def _score(value):
        try:
            x = float(value)
            return x if math.isfinite(x) and -1.0001 <= x <= 1.0001 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _timestamp(value):
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except (TypeError, ValueError):
            return None

    def _label(s, score):
        if score is None: return "INDISPONIBLE"
        if score >= s.gate_threshold: return "BULL"
        if score <= -s.gate_threshold: return "BEAR"
        return "NEUTRE"

    def refresh(s):
        old = dict(s.st); s.upd = time.time()
        s.available = False; s.quality = "NONE"; s.error = None
        s.st = {"gold": "INDISPONIBLE", "eur": "INDISPONIBLE", "gbp": "INDISPONIBLE", "jpy": "INDISPONIBLE", "usd": "INDISPONIBLE"}
        s.sc = {"gold": None, "eur": None, "gbp": None, "jpy": None, "usd": None,
                "xauusd": None, "eurusd": None, "gbpusd": None, "usdjpy": None}
        s.rows = {}; s.age_min = None
        try:
            url, key, uid, headers = s._cfg()
            settings_rows = s._get("app_settings", {
                "select": "data", "user_id": "eq." + uid, "limit": "1"
            })
            settings = settings_rows[0].get("data") if settings_rows else {}
            if not isinstance(settings, dict): settings = {}
            s.gate_enabled = settings.get("gate_enabled", True) is not False
            try:
                threshold = float(settings.get("gate_threshold", 30.0))
            except (TypeError, ValueError):
                threshold = 30.0
            s.gate_threshold = max(0.10, min(0.60, threshold / 100.0))
            s.C.fonda_thr = s.gate_threshold

            rows = s._get("fonda_scores", {
                "select": "symbol,macro_score,technical_score,final_score,bias,macro_quality,fusion_quality,macro_coverage_pct,components,engine_version,created_at",
                "user_id": "eq." + uid,
                "source_bot": "eq.FONDA-IMARA-UNIFIED",
                "order": "created_at.desc",
                "limit": "10",
            })
            latest = {}
            for row in rows:
                symbol = str(row.get("symbol") or "").upper()
                if symbol in ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY") and symbol not in latest:
                    latest[symbol] = row

            now = time.time()
            max_age_min = 45.0  # même seuil d'expiration que l'app, quel que soit le compte
            for symbol, row in latest.items():
                timestamp = s._timestamp(row.get("created_at"))
                age = ((now - timestamp) / 60.0) if timestamp is not None else None
                if age is None or age < -2 or age > max_age_min: continue
                final_score = s._score(row.get("final_score"))
                fusion_quality = str(row.get("fusion_quality") or "NONE").upper()
                if final_score is None or fusion_quality == "NONE": continue
                asset, score_key = {
                    "XAUUSD": ("gold", "xauusd"), "EURUSD": ("eur", "eurusd"),
                    "GBPUSD": ("gbp", "gbpusd"), "USDJPY": ("jpy", "usdjpy"),
                }[symbol]
                s.rows[symbol] = row
                s.sc[asset] = final_score
                s.sc[score_key] = final_score
                # Le seuil vient des paramètres globaux de l'app, relus ci-dessus.
                s.st[asset] = s._label(final_score)
                s.age_min = age if s.age_min is None else max(s.age_min, age)

            auto_rows = s._get("fonda_auto", {
                "select": "final_scores,final_quality,generated_at,engine_version",
                "user_id": "eq." + uid,
                "order": "generated_at.desc",
                "limit": "1",
            })
            if auto_rows:
                data = auto_rows[0]
                scores = data.get("final_scores") if isinstance(data.get("final_scores"), dict) else {}
                usd_raw = scores.get("usd")
                usd_value = s._score(float(usd_raw) / 100.0) if usd_raw is not None else None
                s.sc["usd"] = usd_value
                s.st["usd"] = s._label(usd_value)
                s.quality = str(data.get("final_quality") or "NONE").upper()
                auto_time = s._timestamp(data.get("generated_at"))
                if auto_time is not None:
                    auto_age = (now - auto_time) / 60.0
                    s.age_min = auto_age if s.age_min is None else max(s.age_min, auto_age)

            # La disponibilité se décide par instrument; une macro partielle peut encore
            # fournir un score final valide grâce à la composante momentum commune.
            s.available = bool(s.rows)
            if s.rows:
                fusion_qualities = [str(row.get("fusion_quality") or "NONE").upper() for row in s.rows.values()]
                s.quality = "FULL" if fusion_qualities and all(q == "FULL" for q in fusion_qualities) else "PARTIAL"
                s.src = "Supabase FONDA central / " + str(
                    next(iter(s.rows.values())).get("engine_version") or "version inconnue"
                )
                s.error = None
            else:
                s.src = "Supabase FONDA central : score absent, qualité insuffisante ou données périmées"
                s.error = s.src
        except Exception as exc:
            s.available = False; s.quality = "NONE"
            s.error = "%s: %s" % (exc.__class__.__name__, str(exc)[:180])
            s.src = "Supabase FONDA indisponible"
            s.bot.log("FONDA central : %s" % s.error)

        if s.st != old and s.C.tg_ev_fonda and s.bot.started:
            s.bot.tg("📊 FONDA CENTRAL mis à jour\nOR : %s | EURUSD : %s | GBPUSD : %s | USDJPY : %s | USD : %s\nQualité : %s | Source : %s" %
                     (s.st["gold"], s.st["eur"], s.st["gbp"], s.st["jpy"], s.st["usd"], s.quality, s.src))

    def load_news(s):
        C = s.C; ev = []; now = datetime.now(timezone.utc)
        try:
            url, key, uid, headers = s._cfg()
            start = (now - timedelta(hours=12)).isoformat()
            end = (now + timedelta(days=14)).isoformat()
            params = {
                "select": "event_time,country,title,impact",
                "event_time": "gte." + start,
                "or": "(user_id.is.null,user_id.eq." + uid + ")",
                "order": "event_time.asc",
                "limit": "200",
                "and": "(event_time.lte." + end + ")",
            }
            rows = s._get("calendar_events", params)
            for e in rows:
                if str(e.get("impact") or "").lower() != "high": continue
                country = str(e.get("country") or "").upper()
                if country not in ("US", "EU"): continue
                ts = s._timestamp(e.get("event_time"))
                if ts is None: continue
                ev.append(dict(t=ts, title=str(e.get("title") or "News économique")[:180],
                               ccy="USD" if country == "US" else "EUR"))
        except Exception as exc:
            s.bot.log("Calendrier FONDA central : %s: %s" % (exc.__class__.__name__, str(exc)[:140]))
        for part in C.news_manual_events.split(";"):
            part = part.strip()
            if part:
                try:
                    ts = datetime.strptime(part, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()
                    ev.append(dict(t=ts, title="News manuelle", ccy="ALL"))
                except Exception:
                    pass
        s.events = sorted(ev, key=lambda x: x["t"])
        s.ev_upd = time.time()

    def blackout(s, sym, now=None):
        C = s.C
        if not C.news_blackout_on: return None
        now = now or time.time(); asset = s.asset(sym)
        for event in s.events:
            if event["ccy"] == "EUR" and asset == "gold": continue
            if event["t"] - C.news_before_min * 60 <= now <= event["t"] + C.news_after_min * 60:
                return event
        return None

    def allows(s, sym, side):
        if not s.gate_enabled: return True, ""
        asset = s.asset(sym)
        if asset is None: return True, ""
        if not s.available:
            return False, "FONDA central indisponible/périmé : nouvelle entrée bloquée"
        direction = s.direction(sym)
        if direction == "INDISPONIBLE":
            return False, "FONDA central sans score exploitable : nouvelle entrée bloquée"
        if direction == "BULL" and side == -1: return False, "FONDA BULL (short bloqué)"
        if direction == "BEAR" and side == 1: return False, "FONDA BEAR (long bloqué)"
        # Le neutre est traité de la même façon sur tous les comptes : il n'interdit ni LONG ni SHORT.
        return True, ""

    def recap_text(s):
        z = lambda key: ("%+.2f" % s.sc[key]) if s.sc.get(key) is not None else "n/a"
        next_events = [e for e in s.events if e["t"] >= time.time()][:5]
        gate = "ON" if s.gate_enabled else "OFF"
        text = (
            "📊 RECAP FONDA CENTRAL (source commune app + tous les comptes)\n"
            "XAUUSD : %s (%s) | EURUSD : %s (%s)\n"
            "GBPUSD : %s (%s) | USDJPY : %s (%s)\n"
            "USD macro : %s (%s)\n"
            "Qualité : %s | Fraîcheur max : %s | Gate : %s | Source : %s\n"
        ) % (
            s.st["gold"], z("gold"), s.st["eur"], z("eur"),
            s.st["gbp"], z("gbpusd"), s.st["jpy"], z("usdjpy"),
            s.st["usd"], z("usd"), s.quality,
            ("%.0f min" % s.age_min) if s.age_min is not None else "inconnue",
            gate, s.src,
        )
        if s.error: text += "État : " + s.error + "\n"
        if next_events:
            text += "Prochaines news :\n" + "\n".join(
                "- %s %s (%s)" % (
                    datetime.fromtimestamp(e["t"], Z(s.C.dispTz)).strftime("%a %H:%M"),
                    e["title"], e["ccy"],
                ) for e in next_events
            )
        return text

    def tick(s):
        C = s.C; now = time.time()
        # Re-read both the shared score and the app-owned gate every 30 seconds.
        # The former local fonda_refresh_min parameter is intentionally ignored.
        if now - s.upd >= 30.0: s.refresh()
        if now - s.ev_upd >= 900: s.load_news()
        d = datetime.now(Z(C.dispTz)); key = d.strftime("%Y%m%d %H:%M")
        if d.strftime("%H:%M") in [x.strip() for x in C.fonda_recap_times.split(",")] and key not in s.recap_done:
            s.recap_done.add(key)
            if C.tg_ev_fonda: s.bot.tg(s.recap_text())


# =====================================================================================
#  LIVESYNC - positions ouvertes + evenements de trade -> Supabase (lus en temps reel par l'app IMARA)
#  Thread d'arriere-plan : aucun appel reseau dans la boucle de trading. Les appels MT5 restent dans le thread principal.
# =====================================================================================
class LiveSync:
    def __init__(s, bot):
        s.bot = bot; s.q = queue.Queue(maxsize=300); s.snap = None; s.snap_t = 0.0
        s.th = None; s.err = None; s.prev = None; s.lock = threading.Lock()

    def _cfg(s):
        C = s.bot.C
        if not C.sync_on or requests is None: return None
        aid = (C.rg_account_id or "").strip()
        url = (C.supabase_url or os.environ.get("SUPABASE_URL", "")).strip().rstrip("/")
        key = (C.supabase_service_key or os.environ.get("SUPABASE_SERVICE_KEY", "")).strip()
        uid = (C.supabase_user_id or os.environ.get("SUPABASE_USER_ID", "")).strip()
        if not (aid and url and key and uid): return None
        return dict(aid=aid, uid=uid, url=url, h={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"})

    def _ensure_thread(s):
        if s.th is None or not s.th.is_alive():
            s.th = threading.Thread(target=s._run, daemon=True); s.th.start()

    def event(s, kind, **kw):
        """kind : opened | closed | blocked | killswitch ; kw : symbol, side, volume, price, sl, tp, profit, strategy, ticket, message"""
        if not s._cfg(): return
        kw["event"] = kind
        try: s.q.put_nowait((kw, 0))
        except queue.Full: pass
        s._ensure_thread()

    def tick(s):
        cfg = s._cfg()
        if not cfg or mt5 is None: return
        if time.time() - s.snap_t < max(2, int(s.bot.C.sync_interval)): return
        s.snap_t = time.time()
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()); rows = []
        for p in (mt5.positions_get() or []):
            lt = s.bot.live.get(str(p.ticket))
            strat = STRAT_NAME[lt["strat"]] if lt and lt.get("strat") in (1, 2, 3, 4) else ((str(p.comment) or "").strip() or "manuel")
            rows.append(dict(account_id=cfg["aid"], user_id=cfg["uid"], ticket=int(p.ticket), symbol=str(p.symbol),
                             side="BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL", volume=float(p.volume), price_open=float(p.price_open),
                             price_current=float(p.price_current), sl=(float(p.sl) or None), tp=(float(p.tp) or None),
                             profit=float(p.profit + p.swap), strategy=strat, updated_at=now))
        with s.lock: s.snap = rows
        s._ensure_thread()

    def _push_positions(s, cfg, rows):
        base = cfg["url"] + "/rest/v1/live_positions"
        tickets = sorted(r["ticket"] for r in rows); prev = s.prev
        if rows:
            r = requests.post(base + "?on_conflict=account_id,ticket", headers=dict(cfg["h"], Prefer="resolution=merge-duplicates,return=minimal"),
                              data=json.dumps(rows), timeout=8); r.raise_for_status()
            if prev is not None and not (set(prev) - set(tickets)): s.prev = tickets; return      # rien a purger
            flt = "account_id=eq.%s&ticket=not.in.(%s)" % (cfg["aid"], ",".join(str(x) for x in tickets))
        else:
            if prev == []: return
            flt = "account_id=eq.%s" % cfg["aid"]
        r = requests.delete(base + "?" + flt, headers=dict(cfg["h"], Prefer="return=minimal"), timeout=8); r.raise_for_status()
        s.prev = tickets

    def _run(s):
        while True:
            item = None
            try: item = s.q.get(timeout=1.0)
            except queue.Empty: pass
            cfg = s._cfg()
            if cfg is None: continue
            try:
                if item is not None:
                    kw, n = item
                    row = dict(account_id=cfg["aid"], user_id=cfg["uid"]); row.update({k: v for k, v in kw.items() if v is not None and v != ""})
                    r = requests.post(cfg["url"] + "/rest/v1/trade_events", headers=dict(cfg["h"], Prefer="return=minimal"), data=json.dumps(row), timeout=8)
                    r.raise_for_status(); continue
                with s.lock: rows = s.snap; s.snap = None
                if rows is None: continue
                s._push_positions(cfg, rows); s.err = None
            except Exception as e:
                msg = str(e)[:160]
                if msg != s.err: s.err = msg; s.bot.log("LiveSync : %s" % msg)
                if item is not None and item[1] < 3:
                    time.sleep(2)
                    try: s.q.put_nowait((item[0], item[1] + 1))
                    except queue.Full: pass

# =====================================================================================
#  RISKGUARD / KILL SWITCH  - bloque les NOUVELLES executions ; les positions ouvertes restent gerees
#  Un RiskGuard par instance du bot = un jeu de regles par compte (1 dossier + 1 params + 1 terminal MT5 par compte).
#  Fail-closed : si l'etat du compte est illisible ou si le controle plante, l'ordre est refuse.
# =====================================================================================
RG_UNIVERSE = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"}
RG_RESET_FLAG = "imara_reset_risk.flag"      # creer ce fichier (vide) dans le dossier du bot pour lever un blocage

class RiskGuard:
    def __init__(s, bot):
        s.bot = bot
        s.day_key = None; s.day_start_eq = 0.0; s.hwm = 0.0
        s.latch = None                       # dict(kind="daily"|"dd", reason, t, equity)
        s.remote = {}; s.remote_err = None
        s.last_eq = 0.0; s.save_t = 0.0

    def _now(s):
        return time.time()

    # ---------- etat persistant ----------
    def dump(s):
        return dict(day_key=s.day_key, day_start_eq=s.day_start_eq, hwm=s.hwm, latch=s.latch)
    def load(s, d):
        if not isinstance(d, dict): return
        try:
            s.day_key = d.get("day_key"); s.day_start_eq = float(d.get("day_start_eq") or 0.0); s.hwm = float(d.get("hwm") or 0.0)
            lt = d.get("latch"); s.latch = lt if isinstance(lt, dict) and lt.get("kind") in ("daily", "dd") else None
        except Exception:
            s.day_key = None; s.day_start_eq = 0.0; s.hwm = 0.0; s.latch = None

    # ---------- politique effective = params locaux + surcharge de l'app (si lue) ----------
    def pol(s):
        C = s.bot.C; r = s.remote
        syms = r.get("allowed_symbols")
        if not isinstance(syms, list): syms = [x.strip() for x in C.rg_symbols.split(",") if x.strip()]
        return dict(risk=float(r.get("risk_per_trade_pct", C.rg_risk_pct)),
                    daily=float(r.get("max_daily_loss_pct", C.rg_max_daily_loss_pct)),
                    dd=float(r.get("max_drawdown_pct", C.rg_max_dd_pct)),
                    npos=int(r.get("max_simultaneous_positions", C.rg_max_positions)),
                    open_risk=float(r.get("max_open_risk_pct", C.rg_max_open_risk_pct)),
                    symbols=[x.upper() for x in syms],
                    enabled=bool(C.rg_trading_on) and bool(r.get("execution_enabled", True)),
                    kill=bool(C.rg_kill_switch) or bool(r.get("kill_switch", False)),
                    pair_rules=r.get("pair_rules", {}) if isinstance(r.get("pair_rules", {}), dict) else {})

    def pair_rule(s, sym):
        rules = s.remote.get("pair_rules", {})
        if not isinstance(rules, dict): return {}
        up = str(sym or "").upper()
        matches = [(len(str(k)), v) for k, v in rules.items()
                   if isinstance(v, dict) and (up == str(k).upper() or up.startswith(str(k).upper()))]
        return max(matches, key=lambda x: x[0])[1] if matches else {}

    def strategy_enabled(s, sym, strat):
        C = s.bot.C
        if not s.bot.pair_strategy_enabled(sym, strat): return False
        local = {1: C.strat_ema_on, 2: C.strat_asian_reint_on,
                 3: C.strat_asian_brk_on, 4: C.strat_wick_on}.get(strat, True)
        if not local: return False
        key = STRAT_POLICY_KEY.get(strat)
        rule = s.pair_rule(sym)
        switches = rule.get("strategies", {}) if isinstance(rule, dict) else {}
        return bool(local) and (bool(switches[key]) if key in switches else True)

    def risk_pct(s, sym, strat=None):
        p = s.pol()
        ceiling = float(p["risk"])
        if strat not in STRAT_POLICY_KEY: return ceiling
        key = STRAT_POLICY_KEY[strat]
        configured = s.remote.get("strategy_risk_pct", {}).get(key, ceiling)
        rule = s.pair_rule(sym)
        pair_risks = rule.get("strategy_risk_pct", {}) if isinstance(rule, dict) else {}
        if key in pair_risks: configured = pair_risks[key]
        effective = min(ceiling, float(configured))
        if s.bot.C.governor_on:
            _, multiplier, _ = s.bot.governor.effective(sym, STRATEGY_IDS[strat])
            effective *= multiplier
        return effective

    def apply_remote(s, data):
        """Lit app_settings.data.execution_policy_by_account[rg_account_id]. Valeur invalide = on garde la derniere politique valide."""
        C = s.bot.C; aid = (C.rg_account_id or "").strip()
        if not aid: return
        allp = data.get("execution_policy_by_account")
        if not isinstance(allp, dict) or not isinstance(allp.get(aid), dict): return
        p = allp[aid]; new = {}
        try:
            for k, hi in (("risk_per_trade_pct", 2.0), ("max_daily_loss_pct", 10.0), ("max_drawdown_pct", 20.0), ("max_open_risk_pct", 10.0)):
                if k in p:
                    v = float(p[k])
                    if not (math.isfinite(v) and 0 < v <= hi): raise ValueError("%s=%r hors limites (0,%s]" % (k, p[k], hi))
                    new[k] = v
            if "max_simultaneous_positions" in p:
                v = int(p["max_simultaneous_positions"])
                if not 1 <= v <= 20: raise ValueError("max_simultaneous_positions=%r hors limites [1,20]" % p["max_simultaneous_positions"])
                new["max_simultaneous_positions"] = v
            if "allowed_symbols" in p:
                if not isinstance(p["allowed_symbols"], list): raise ValueError("allowed_symbols doit etre une liste")
                lst = [str(x).upper().strip() for x in p["allowed_symbols"]]; lst = [x for x in lst if x in RG_UNIVERSE]
                if not lst: raise ValueError("allowed_symbols vide ou invalide")
                new["allowed_symbols"] = lst
            # Risque de base par strategie (plafonne ensuite par risk_per_trade_pct).
            base_risks = {}
            for strat_key, policy_key in STRAT_RISK_POLICY_KEY.items():
                if policy_key in p:
                    v = float(p[policy_key])
                    if not (math.isfinite(v) and 0 < v <= 2.0):
                        raise ValueError("%s=%r hors limites (0,2]" % (policy_key, p[policy_key]))
                    base_risks[STRAT_POLICY_KEY[strat_key]] = v
            if base_risks:
                new["strategy_risk_pct"] = base_risks
            # Surcharges distinctes par instrument, avec suffixes broker reconnus au runtime.
            if "pair_rules" in p:
                raw_pairs = p["pair_rules"]
                if not isinstance(raw_pairs, dict): raise ValueError("pair_rules doit etre un objet")
                normalized_pairs = {}
                for pair, rule in raw_pairs.items():
                    pair_key = str(pair).upper().strip()
                    if pair_key not in RG_UNIVERSE: raise ValueError("pair_rules: instrument non autorise (%s)" % pair_key)
                    if not isinstance(rule, dict): raise ValueError("pair_rules[%s] doit etre un objet" % pair_key)
                    normalized_rule = {}
                    pair_strats = rule.get("strategies", {})
                    if pair_strats is not None:
                        if not isinstance(pair_strats, dict): raise ValueError("pair_rules[%s].strategies invalide" % pair_key)
                        clean_strats = {}
                        for sk, enabled in pair_strats.items():
                            if sk not in STRAT_POLICY_KEY.values(): raise ValueError("strategie inconnue dans pair_rules[%s]: %s" % (pair_key, sk))
                            clean_strats[sk] = _cast(True, enabled)
                        normalized_rule["strategies"] = clean_strats
                    pair_risks = rule.get("strategy_risk_pct", {})
                    if pair_risks is not None:
                        if not isinstance(pair_risks, dict): raise ValueError("pair_rules[%s].strategy_risk_pct invalide" % pair_key)
                        clean_risks = {}
                        for sk, raw_risk in pair_risks.items():
                            if sk not in STRAT_POLICY_KEY.values(): raise ValueError("strategie inconnue dans pair_rules[%s].strategy_risk_pct: %s" % (pair_key, sk))
                            v = float(raw_risk)
                            if not (math.isfinite(v) and 0 < v <= 2.0):
                                raise ValueError("risque pair/strategie hors limites: %s.%s" % (pair_key, sk))
                            clean_risks[sk] = v
                        normalized_rule["strategy_risk_pct"] = clean_risks
                    normalized_pairs[pair_key] = normalized_rule
                new["pair_rules"] = normalized_pairs
            for k in ("execution_enabled", "kill_switch"):
                if k in p: new[k] = _cast(True, p[k])
        except Exception as e:
            msg = str(e)[:160]
            if msg != s.remote_err: s.remote_err = msg; s.bot.log("RiskGuard : politique de l'app invalide, derniere politique valide conservee (%s)" % msg)
            return
        strat = p.get("strategies")
        if isinstance(strat, dict):               # ON/OFF par strategie pour CE compte (prioritaire sur les interrupteurs globaux de l'app)
            for rk, ck in (("ema", "strat_ema_on"), ("asian_reint", "strat_asian_reint_on"), ("asian_brk", "strat_asian_brk_on"), ("wick", "strat_wick_on")):
                if rk in strat:
                    v = _cast(True, strat[rk])
                    if v != getattr(C, ck):
                        C.set(ck, v)
                        s.bot.tg("⚙️ Strategie %s -> %s (app, ce compte)" % (STRAT_NAME[{"strat_ema_on": 1, "strat_asian_reint_on": 2, "strat_asian_brk_on": 3, "strat_wick_on": 4}[ck]], "ON" if v else "OFF"))
        s.remote_err = None
        changed = sorted(k for k in new if s.remote.get(k) != new[k])
        s.remote = new
        if changed:
            detail = ", ".join("%s=%s" % (k, new[k]) for k in changed)
            s.bot.tg("⚙️ RiskGuard (app) : " + detail)
            s.bot.log("RiskGuard APP -> PYTHON : politique appliquée pour compte %s | %s" % (aid, detail))
            s.bot.sync.event("risk_policy_applied", message=("account=%s | %s" % (aid, detail))[:500])

    # ---------- baselines + latch ----------
    def _day_key(s, now):
        C = s.bot.C
        return (datetime.fromtimestamp(now, Z(C.rg_day_tz)) - timedelta(hours=int(C.rg_day_reset_hour))).strftime("%Y-%m-%d")

    def reset(s, why, eq=None):
        was = s.latch; s.latch = None
        if eq and eq > 0 and was and was.get("kind") == "dd":
            s.hwm = eq                        # l'operateur reprend la main : le plus haut d'equity repart de l'equity actuelle
        s.bot.tg("♻️ RiskGuard : blocage leve (%s)%s" % (why, " | plus haut d'equity re-base a %.2f" % eq if (was and was.get("kind") == "dd" and eq) else ""))
        s.bot.save_state()

    def _trip(s, kind, reason, eq):
        s.latch = dict(kind=kind, reason=reason, t=int(s._now()), equity=eq)
        s.bot.sync.event("killswitch", message=("%s : %s" % (kind, reason))[:200], profit=None)
        s.bot.tg("🛑 KILL SWITCH (%s) : %s | equity %.2f | nouvelles executions BLOQUEES (positions ouvertes toujours gerees)%s"
                 % (kind, reason, eq, "" if kind == "daily" else " | levee manuelle : fichier %s" % RG_RESET_FLAG))
        s.bot.save_state()

    def tick(s):
        C = s.bot.C
        if not C.rg_on or mt5 is None: return
        ai = mt5.account_info()
        if ai is None or not math.isfinite(ai.equity) or ai.equity <= 0: return
        eq = float(ai.equity); s.last_eq = eq; now = s._now(); dirty = False
        if os.path.exists(RG_RESET_FLAG):
            try: os.remove(RG_RESET_FLAG)
            except Exception: pass
            s.reset("fichier %s" % RG_RESET_FLAG, eq)
        dk = s._day_key(now)
        if dk != s.day_key or s.day_start_eq <= 0:
            s.day_key = dk; s.day_start_eq = eq; dirty = True
            s.bot.log("RiskGuard : nouvelle journee %s | equity de depart %.2f" % (dk, eq))
            if s.latch and s.latch["kind"] == "daily":
                s.latch = None; s.bot.tg("✅ RiskGuard : nouvelle journee, blocage perte journaliere leve")
        hwm = max(s.hwm, float(C.rg_hwm_manual), eq)
        if hwm != s.hwm: s.hwm = hwm; dirty = True
        p = s.pol()
        dd_hit = eq <= s.hwm * (1 - p["dd"] / 100.0)
        daily_hit = eq <= s.day_start_eq * (1 - p["daily"] / 100.0)
        if dd_hit and (s.latch is None or s.latch["kind"] != "dd"):
            s._trip("dd", "drawdown %.2f%% >= %.2f%% (plus haut %.2f)" % ((1 - eq / s.hwm) * 100, p["dd"], s.hwm), eq)
        elif daily_hit and s.latch is None:
            s._trip("daily", "perte journaliere %.2f%% >= %.2f%% (depart %.2f)" % ((1 - eq / s.day_start_eq) * 100, p["daily"], s.day_start_eq), eq)
        elif dirty and (time.time() - s.save_t > 30 or dk != s.day_key):
            s.save_t = time.time(); s.bot.save_state()

    # ---------- calcul de risque ----------
    def _loss_per_lot(s, sym, ot, entry, sl, info=None):
        info = info or mt5.symbol_info(sym)
        pr = mt5.order_calc_profit(ot, sym, 1.0, entry, sl)
        if pr: return abs(pr)
        return abs(entry - sl) * info.trade_contract_size if info else 0.0

    def check(s, sym, side, px, sl, lots, strat=None):
        """Retourne (lots, None) si OK; strat sélectionne le plafond stratégie/paire."""
        if not s.bot.C.rg_on: return lots, None
        try:
            return s._check(sym, side, px, sl, lots, strat)
        except Exception as e:
            return lots, "erreur_riskguard(%s)" % str(e)[:80]      # fail-closed

    def _check(s, sym, side, px, sl, lots, strat=None):
        C = s.bot.C; p = s.pol()
        if not isinstance(lots, (int, float)) or not math.isfinite(float(lots)) or float(lots) <= 0:
            return lots, "volume_nul_ou_invalide (risque/minimum lot)"
        ai = mt5.account_info() if mt5 is not None else None
        if ai is None or not math.isfinite(ai.equity) or ai.equity <= 0: return lots, "etat_compte_indisponible"
        s.tick()
        if s.latch: return lots, "kill_switch_%s : %s" % (s.latch["kind"], s.latch["reason"])
        if p["kill"]: return lots, "kill_switch_manuel"
        if not p["enabled"]: return lots, "trading_desactive"
        if ai.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO and not C.rg_allow_real: return lots, "compte_non_demo_non_autorise (rg_allow_real=False)"
        su = sym.upper()
        if not any(su.startswith(a) for a in p["symbols"]): return lots, "instrument_non_autorise (%s)" % sym
        pos = mt5.positions_get() or []
        if len(pos) >= p["npos"]: return lots, "max_positions (%d/%d)" % (len(pos), p["npos"])
        info = mt5.symbol_info(sym)
        if info is None: return lots, "symbole_introuvable"
        ref = float(ai.equity) if C.live_equity else float(C.accAEquity)
        ot = mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL
        per_lot = s._loss_per_lot(sym, ot, px, sl, info)
        if not per_lot > 0: return lots, "risque_par_lot_indeterminable"
        effective_risk = s.risk_pct(sym, strat)
        cap = ref * effective_risk / 100.0
        account_cap = ref * p["risk"] / 100.0
        step = info.volume_step
        if lots * per_lot > cap * (1 + 1e-9):
            lc = round(math.floor(cap / per_lot / step + 1e-9) * step, 2 if step >= 0.01 else 4)
            if lc < max(info.volume_min, C.accAMinLot) - 1e-12:
                return lots, "lot_minimum_depasse_risque_trade (%.2f%% max)" % p["risk"]
            s.bot.log("RiskGuard : lots %s -> %s (%s risque plafonne a %.2f%%)" % (lots, lc, STRAT_NAME.get(strat, "trade"), effective_risk)); lots = lc
        new_risk = lots * per_lot
        open_risk = 0.0
        for q in pos:
            r_ = None
            if q.sl and q.sl > 0:
                qt = mt5.ORDER_TYPE_BUY if q.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_SELL
                pr = mt5.order_calc_profit(qt, q.symbol, q.volume, q.price_open, q.sl)
                if pr is not None: r_ = max(0.0, -pr)       # SL deja au-dela du BE = risque 0
            open_risk += r_ if r_ is not None else account_cap      # SL absent / illisible : hypothese conservative au plafond compte
        if open_risk + new_risk > ref * p["open_risk"] / 100.0 * (1 + 1e-9):
            return lots, "risque_cumule (%.2f%% + %.2f%% > %.2f%%)" % (open_risk / ref * 100, new_risk / ref * 100, p["open_risk"])
        return lots, None

    # ---------- affichage ----------
    def status(s):
        p = s.pol(); eq = s.last_eq
        return dict(kill_switch=bool(s.latch) or p["kill"], latch=s.latch, trading_on=p["enabled"], equity=eq, day_start_equity=s.day_start_eq, hwm=s.hwm,
                    daily_loss_pct=(1 - eq / s.day_start_eq) * 100 if eq and s.day_start_eq else 0.0,
                    drawdown_pct=(1 - eq / s.hwm) * 100 if eq and s.hwm else 0.0, policy=p)

    def startup_log(s):
        C = s.bot.C; p = s.pol()
        s.bot.log("RiskGuard %s | risque/trade %.2f%% | perte jour max %.2f%% | DD max %.2f%% | positions max %d | risque cumule max %.2f%% | %s | kill switch %s | trading %s | reel %s"
                  % ("ON" if C.rg_on else "OFF", p["risk"], p["daily"], p["dd"], p["npos"], p["open_risk"], ",".join(p["symbols"]),
                     "ACTIF" if (s.latch or p["kill"]) else "off", "ON" if p["enabled"] else "OFF", "autorise" if C.rg_allow_real else "bloque"))
        s.bot.log("LiveSync : %s" % ("ON (positions toutes les %ss + evenements de trade)" % C.sync_interval if s.bot.sync._cfg() else "OFF (sync_on=False, ou rg_account_id / cles Supabase manquants)"))
        if not C.rg_on: s.bot.tg("⚠️ RiskGuard DESACTIVE (rg_on=False) : aucun controle de risque sur ce compte")
        if C.accARisk > p["risk"] + 1e-9:
            s.bot.log("RiskGuard : accARisk=%.2f%% > risque/trade RiskGuard %.2f%% -> les lots seront plafonnes a %.2f%%" % (C.accARisk, p["risk"], p["risk"]))
        if C.remote_on and not (C.rg_account_id or "").strip():
            s.bot.log("RiskGuard : rg_account_id vide -> la politique de l'app n'est pas appliquee a ce compte (params locaux utilises)")
        if s.latch: s.bot.log("RiskGuard : blocage actif restaure (%s : %s)" % (s.latch["kind"], s.latch["reason"]))

# =====================================================================================
#  BOT LIVE (MT5)
# =====================================================================================
# Grilles du Strategy Lab (optimisation multi-parametres). Seules les cles reellement modifiables pour la strategie
# (strategy_key_set) sont testees ; les autres sont ignorees. Modifie librement les listes de valeurs.
LAB_PARAM_GRIDS = {
    4: {"wk_iScoreMin": [50, 60, 70, 80], "wk_iWickMin": [0.40, 0.50, 0.60], "wk_iBodyMaxA": [0.25, 0.35, 0.45],
        "wk_iImpMin": [0.55, 0.65, 0.75], "wk_iAtrMult": [0.20, 0.30, 0.50], "wk_iBaseStop": [4, 6, 8, 10],
        "wk_iUseSess": [False, True], "wk_iBETrig": [0.6, 0.8, 1.0, 1.2], "wk_iBELock": [0.10, 0.20, 0.30],
        "wk_iLockAt": [1.5, 2.0, 3.0], "wk_iLockR": [0.8, 1.0, 1.5], "wk_iTrailR": [1.5, 2.0, 3.0],
        "wk_iTrailMult": [1.0, 1.5, 2.0, 3.0], "wk_iTpR": [0.0, 2.0, 3.0, 4.0]},
    1: {"qualityM5": [60, 65, 70, 75, 80], "qualityM30": [60, 65, 70, 75, 80], "pullbackTolPips": [10, 15, 20],
        "pbTouchLookback": [4, 6, 10], "pbSLBufferPips": [5, 10, 15], "bodyATRThresh": [0.4, 0.5, 0.7],
        "depthATRThresh": [0.8, 1.0, 1.3], "tpM5R": [1.5, 2.0, 3.0], "tpM30R": [2.5, 3.75, 5.0],
        "beTriggerR": [0.8, 1.0, 1.5], "beProfitR": [0.0, 0.25, 0.5]},
    2: {"arMinScore": [0, 43, 57, 71, 86], "arMinSweep": [5, 10, 20], "arMinRatio": [1.0, 1.5, 2.0], "arReBuf": [3, 5, 10],
        "arMinReDepth": [10, 30, 50], "arSLBuf": [10, 20, 30, 50, 80], "arReintRRFixed": [1.5, 2.0, 3.0, 5.0, 7.0],
        "arRetestMax": [10, 20, 30]},
    3: {"arMinScore": [0, 43, 57, 71, 86], "arRetestTol": [5, 15, 30], "arRetestMax": [10, 20, 30],
        "arSLBuf": [10, 20, 30, 50, 80], "arBrkRRFixed": [1.5, 2.0, 3.0, 5.0, 7.0]},
}

class Bot:
    def __init__(s, C, log=print):
        s.C = C; s._log_sink = log; s.sync = None; s.log = s.emit_log; s.engines = {}; s.fonda = Fonda(s); s.live = {}; s.executed = set()
        s.pair_engine_attempts = set()
        s.governor = StrategyGovernor(C.governor_watch_trades, C.governor_off_trades, C.governor_reactivate_trades, C.governor_probation_trades)
        s.strategy_params = {}; s.strategy_switches = {}; s.backtest_history = {}; s.optimizer_busy = False; s.lab_busy = False; s.optimizer_last_run = 0.0; s.optimizer_thread = None; s.optimizer_seen = set()
        s.shadow_published = {}; s.shadow_live_seen = set(); s.shadow_raw_published = {}; s.strategy_control_poll_t = 0.0
        s.strategy_lab_poll_t = 0.0; s.strategy_lab_job_busy = False; s.strategy_lab_job_thread = None
        s.running = False; s.started = False; s.thread = None; s.off = 0; s.off_t = 0; s.cur_open = {}; s.need_reset = False
        s.acct = None
        s.remote_t = 0.0; s.remote_busy = False; s.remote_err = None
        s.risk = RiskGuard(s)
        s.sync = LiveSync(s)
        s.load_state()
        s._cfg_sig = json.dumps(s.strategy_params, sort_keys=True, default=str)

    def emit_log(s, message):
        """Send the same operational log to the local UI and, when configured, IMARA app."""
        try:
            s._log_sink(message)
        except Exception:
            pass
        # Reuse the existing trade_events channel; no new Supabase table or migration.
        # Queueing is non-blocking and LiveSync performs all network I/O off-thread.
        sync = getattr(s, "sync", None)
        if sync is not None:
            sync.event("bot_log", message=str(message)[:500])

    # ---------- etat persistant ----------
    def load_state(s):
        try:
            if os.path.exists(STATE_FILE):
                d = json.load(open(STATE_FILE, encoding="utf-8")); s.live = d.get("live", {}); s.executed = set(d.get("executed", [])); s.risk.load(d.get("risk")); s.governor.load(d.get("governor", {})); s.strategy_params = d.get("strategy_params", {}) if isinstance(d.get("strategy_params"), dict) else {}; s.strategy_switches = d.get("strategy_switches", {}) if isinstance(d.get("strategy_switches"), dict) else {}; s.shadow_published = d.get("shadow_published", {}) if isinstance(d.get("shadow_published"), dict) else {}; s.shadow_raw_published = d.get("shadow_raw_published", {}) if isinstance(d.get("shadow_raw_published"), dict) else {}
                s.shadow_live_seen = set(d.get("shadow_live_seen", []))
                # Normalize the new pair -> strategy layout without deleting legacy
                # pair-wide values. Existing state files remain readable.
                for _sym, _pair in list(s.strategy_params.items()):
                    if isinstance(_pair, dict):
                        _pair.setdefault("by_strategy", {})
        except Exception:
            pass
    def save_state(s):
        try:
            json.dump(dict(live=s.live, executed=list(s.executed)[-500:], risk=s.risk.dump(), governor=s.governor.dump(), strategy_params=s.strategy_params, strategy_switches=s.strategy_switches, shadow_published=s.shadow_published, shadow_raw_published=s.shadow_raw_published, shadow_live_seen=list(s.shadow_live_seen)[-50000:]), open(STATE_FILE, "w", encoding="utf-8"))
        except Exception:
            pass
        try: s.rebuild_strategy_cfgs()
        except Exception: pass

    # ---------- activation locale PAIRE x STRATEGIE ----------
    def pair_strategy_enabled(s, sym, strat):
        """Interrupteur local persistant ; True par defaut pour compatibilite."""
        if not sym:
            return True
        sid = strat if isinstance(strat, int) else next(
            (k for k, v in STRATEGY_IDS.items() if v == strat), None
        )
        name = STRATEGY_IDS.get(sid)
        if not name:
            return True
        pair = s.strategy_switches.get(str(sym).upper(), {})
        return bool(pair.get(name, True)) if isinstance(pair, dict) else True

    def set_pair_strategy_enabled(s, sym, strat, enabled):
        sid = strat if isinstance(strat, int) else next(
            (k for k, v in STRATEGY_IDS.items() if v == strat), None
        )
        name = STRATEGY_IDS.get(sid)
        if not sym or not name:
            raise ValueError("Paire ou strategie invalide")
        pair = s.strategy_switches.setdefault(str(sym).upper(), {})
        pair[name] = bool(enabled)
        s.save_state()
        s.need_reset = True
        s.log("Activation %s | %s : %s ; historique a recalculer." %
              (str(sym).upper(), name, "ON" if enabled else "OFF"))

    # ---------- parametres par PAIRE x STRATEGIE ----------
    def pair_cfg(s, sym):
        """Config globale + valeurs 'paire' (anciennes cles a plat) ; sert de base aux overrides par strategie."""
        cfg = Cfg(); cfg.v.update(s.C.v)
        pair = s.strategy_params.get(sym, {})
        if isinstance(pair, dict):
            for k, v in pair.items():
                if k in cfg.defaults and not isinstance(v, dict):
                    try: cfg.set(k, v)
                    except Exception: pass
        return cfg

    def strat_cfg(s, sym, sid, base=None):
        """Config effective de la strategie sid sur la paire sym : base paire + overrides de cette strategie uniquement."""
        cfg = Cfg(); cfg.v.update((base if base is not None else s.pair_cfg(sym)).v)
        pair = s.strategy_params.get(sym, {})
        bucket = {}
        if isinstance(pair, dict) and isinstance(pair.get("by_strategy"), dict):
            b = pair["by_strategy"].get(STRATEGY_IDS[sid]); bucket = b if isinstance(b, dict) else {}
        allowed = strategy_key_set(sid)
        for k, v in bucket.items():
            if k in allowed:
                try: cfg.set(k, v)
                except Exception: pass
        return cfg

    def refresh_engine_cfgs(s, sync_global=False, reset=True):
        """Reconstruit les configs par strategie des moteurs. sync_global=True recopie aussi les parametres globaux
        (bouton 'Sauvegarder les parametres') ; l'historique est alors recalcule avec les nouveaux parametres."""
        for E in list(s.engines.values()):
            if sync_global:
                base = s.pair_cfg(E.sym); E.C.v.clear(); E.C.v.update(base.v)
            E.Cs = {sid: s.strat_cfg(E.sym, sid, E.C) for sid in STRATEGY_IDS}
        s._cfg_sig = json.dumps(s.strategy_params, sort_keys=True, default=str)
        if reset and s.engines: s.need_reset = True

    def rebuild_strategy_cfgs(s):
        sig = json.dumps(s.strategy_params, sort_keys=True, default=str)
        if sig != getattr(s, "_cfg_sig", None):
            s.refresh_engine_cfgs(sync_global=False, reset=True)
            s.log("Parametres paire x strategie modifies : historique recalcule a la prochaine bougie.")

    def tg(s, text):
        C = s.C; s.log(text.replace("\n", " | "))
        if not C.tg_on or not C.tg_token or not C.tg_chat_id or requests is None: return
        def _s():
            try:
                requests.post("https://api.telegram.org/bot%s/sendMessage" % C.tg_token, json={"chat_id": C.tg_chat_id, "text": text}, timeout=10)
            except Exception as e:
                s.log("Telegram: %s" % e)
        threading.Thread(target=_s, daemon=True).start()

    # ---------- MT5 ----------
    def connect(s):
        C = s.C
        if mt5 is None:
            raise RuntimeError("Module MetaTrader5 absent : pip install MetaTrader5 (Windows uniquement)")
        kw = {}
        if C.mt5_path: kw["path"] = C.mt5_path
        if C.mt5_login: kw.update(login=int(C.mt5_login), password=C.mt5_password, server=C.mt5_server)
        if not mt5.initialize(**kw):
            raise RuntimeError("mt5.initialize a echoue : %s" % (mt5.last_error(),))
        s.acct = mt5.account_info()
        if s.acct is None:
            raise RuntimeError("Connexion MT5 sans account_info : arrêt de sécurité.")
        if C.mt5_login and int(s.acct.login) != int(C.mt5_login):
            raise RuntimeError("Compte MT5 inattendu : login reçu %s, attendu %s." % (s.acct.login, C.mt5_login))
        if C.mt5_server and str(s.acct.server) != str(C.mt5_server):
            raise RuntimeError("Serveur MT5 inattendu : reçu %s, attendu %s." % (s.acct.server, C.mt5_server))
        if int(getattr(C, "expected_mt5_login", 0) or 0) and int(s.acct.login) != int(C.expected_mt5_login):
            mt5.shutdown()
            raise RuntimeError("Compte MT5 inattendu : login reçu %s, attendu %s (expected_mt5_login)." %
                               (s.acct.login, C.expected_mt5_login))
        if str(getattr(C, "expected_mt5_server", "") or "").strip() and str(s.acct.server) != str(C.expected_mt5_server).strip():
            mt5.shutdown()
            raise RuntimeError("Serveur MT5 inattendu : reçu %s, attendu %s (expected_mt5_server)." %
                               (s.acct.server, C.expected_mt5_server))
        is_demo = s.acct.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
        s.log("MT5 connecte : compte %s | %s | equity %.2f %s | %s" % (s.acct.login, s.acct.server, s.acct.equity, s.acct.currency,
              "DEMO" if is_demo else "REEL/CONTEST"))
        if C.observer_mode and not is_demo:
            mt5.shutdown()
            raise RuntimeError("OBSERVATION REFUSEE : le compte connecte n'est pas DEMO.")
        if C.observer_mode:
            s.log("MODE OBSERVATION STRICT ACTIF : envoi d'ordres et modifications SL/TP interdits.")

    def server_offset(s, sym):
        C = s.C
        if C.server_utc_offset_h != 99.0: return int(C.server_utc_offset_h * 3600)
        if time.time() - s.off_t < 3600 and s.off_t: return s.off
        tk = mt5.symbol_info_tick(sym)
        if tk is not None:
            raw = tk.time - time.time()
            if abs(raw) < 15 * 3600 and abs(raw - round(raw / 3600) * 3600) < 600:
                s.off = int(round(raw / 3600) * 3600); s.off_t = time.time()
                return s.off
        if s.off_t == 0:
            s.log("Decalage serveur non detecte (marche ferme ?) -> 0. Renseigne 'server_utc_offset_h' si les heures sont fausses.")
        return s.off

    def fetch(s, sym, tfname, n):
        # MT5 Python API rejects large single requests even when terminal
        # maxbars is higher. Empirically verified on the connected The5ers
        # terminal: 50,000 succeeds; 100,000 returns Invalid params.
        # Cap every request at the reliable API limit and log any reduction.
        requested = max(1, int(n))
        safe_limit = 50000
        if requested > safe_limit:
            s.log("Historique MT5 %s %s : demande %d bougies plafonnee a %d (limite API verifiee)." %
                  (sym, tfname, requested, safe_limit))
            requested = safe_limit
        r = mt5.copy_rates_from_pos(sym, tf_const(tfname), 0, requested)
        if r is None or len(r) < 30:
            s.log("Historique MT5 %s %s indisponible : demande %d | erreur %s" %
                  (sym, tfname, requested, mt5.last_error()))
            return None
        raw = pd.DataFrame(r)
        cols = ["time", "open", "high", "low", "close"]
        if "spread" in raw.columns: cols.append("spread")
        df = raw[cols].copy()
        df["time"] = df["time"].astype("int64") - s.server_offset(sym)
        return df.iloc[:-1].reset_index(drop=True)

    def fetch_history_days(s, sym, tfname, days, chunk_days=30):
        """Fetch the oldest available MT5 history up to `days`, in date chunks.

        copy_rates_from_pos is limited to 50k bars by the broker/API. Range chunks
        avoid that artificial cap while respecting MT5's actual available history.
        Returned timestamps use the same server-offset normalization as fetch().
        """
        if mt5 is None or not hasattr(mt5, "copy_rates_range"):
            return s.fetch(sym, tfname, max(5000, min(50000, int(days * 24 * 60 / TFMIN[tfname]))))
        end_utc = datetime.now(timezone.utc)
        start_utc = end_utc - timedelta(days=max(1, int(days)))
        cursor = start_utc
        frames = []
        while cursor < end_utc:
            chunk_end = min(end_utc, cursor + timedelta(days=max(1, int(chunk_days))))
            # MT5's Python API accepts UTC datetimes; timestamps returned are UTC.
            rates = mt5.copy_rates_range(sym, tf_const(tfname), cursor, chunk_end)
            if rates is not None and len(rates):
                frames.append(pd.DataFrame(rates))
            cursor = chunk_end
        if not frames:
            s.log("Historique MT5 %s %s indisponible sur %d jours : %s" %
                  (sym, tfname, int(days), mt5.last_error()))
            return None
        raw = pd.concat(frames, ignore_index=True)
        raw = raw.drop_duplicates(subset=["time"], keep="last").sort_values("time")
        cols = [c for c in ("time", "open", "high", "low", "close", "spread", "tick_volume", "real_volume") if c in raw.columns]
        df = raw[cols].copy()
        df["time"] = df["time"].astype("int64") - s.server_offset(sym)
        # Keep the latest closed candle only; the final row is the currently forming bar.
        if len(df) > 1:
            df = df.iloc[:-1]
        actual_days = (int(df["time"].iloc[-1]) - int(df["time"].iloc[0])) / 86400.0 if len(df) > 1 else 0.0
        s.log("Historique MT5 %s %s : %d bougies, %.1f jours réellement disponibles (cible %d)." %
              (sym, tfname, len(df), actual_days, int(days)))
        return df.reset_index(drop=True) if len(df) >= 30 else None

    def quote_rate(s, sym):
        up = sym.upper()
        if not is_forex(up): return 1.0
        q = up[3:6]
        if q == "USD": return 1.0
        for nm, inv in ((q + "USD", False), ("USD" + q, True)):
            tk = mt5.symbol_info_tick(nm)
            if tk and tk.bid > 0: return (1.0 / tk.bid) if inv else tk.bid
        return 1.0

    def get_engine(s, sym):
        C = s.C
        if sym not in s.engines:
            if not mt5.symbol_select(sym, True): raise RuntimeError("Symbole introuvable chez le broker : %s" % sym)
            E = Engine(s, sym)
            EC = Cfg(); EC.v.update(C.v)
            # Apply only legacy pair-wide defaults to the shared Engine config.
            # Strategy-specific values are stored under by_strategy and must not
            # be flattened into this shared object.
            for key, value in s.strategy_params.get(sym, {}).items():
                if key != "by_strategy" and key in EC.defaults: EC.set(key, value)
            E.C = EC
            E.Cs = {sid: s.strat_cfg(sym, sid, EC) for sid in STRATEGY_IDS}
            E.setup(mt5.symbol_info(sym), s.quote_rate(sym)); s.engines[sym] = E
        return s.engines[sym]

    def load_engine_data(s, E):
        C = s.C; n = int(C.history_bars)
        dc = s.fetch(E.sym, C.chart_tf, n)
        dh = s.fetch(E.sym, C.htfTimeframe, max(1500, n // max(1, TFMIN[C.htfTimeframe] // TFMIN[C.chart_tf]) + 300))
        db = s.fetch(E.sym, C.wk_iBiasTF, 3000); dm = s.fetch(E.sym, "M15", 3000)
        if dc is None or dh is None or db is None or dm is None: return False
        E.update_data(dc, dh, db, dm); return True

    def load_backtest_engine_data(s, E, days=None):
        """Load a long, date-bounded MT5 history for the History tab backtest.

        This is deliberately separate from load_engine_data(): the live engine
        keeps its configured warm-up window, while the historical test bench
        can replay up to 24 months (or the oldest data the broker provides).
        """
        C = s.C
        requested_days = int(days if days is not None else getattr(C, "optimizer_history_days", 730))
        requested_days = max(120, min(730, requested_days))
        dc = s.fetch_history_days(E.sym, C.chart_tf, requested_days)
        dh = s.fetch_history_days(E.sym, C.htfTimeframe, requested_days)
        db = s.fetch_history_days(E.sym, C.wk_iBiasTF, requested_days)
        dm = s.fetch_history_days(E.sym, "M15", requested_days)
        if dc is None or dh is None or db is None or dm is None:
            s.log("Backtest %s : historique MT5 incomplet, impossible de charger les 4 timeframes." % E.sym)
            return False
        actual_days = (int(dc["time"].iloc[-1]) - int(dc["time"].iloc[0])) / 86400.0 if len(dc) > 1 else 0.0
        s.log("Backtest %s : replay historique %.1f jours demandes %d | %d bougies %s." %
              (E.sym, actual_days, requested_days, len(dc), C.chart_tf))
        E.update_data(dc, dh, db, dm)
        return True

    def sync_pair_engines(s):
        """Charge les paires configurées dans l'app, sans démarrer de symbole ambigu."""
        rules = s.risk.remote.get("pair_rules", {})
        if not isinstance(rules, dict) or not rules: return
        try:
            allowed = set(s.risk.pol()["symbols"])
            broker_symbols = list(mt5.symbols_get() or [])
            names = [str(getattr(x, "name", "")) for x in broker_symbols]
            for base in sorted(rules):
                base = str(base).upper()
                if base not in allowed or base in s.pair_engine_attempts: continue
                if any(name.upper().startswith(base) for name in s.engines):
                    s.pair_engine_attempts.add(base); continue
                exact = [name for name in names if name.upper() == base]
                candidates = exact or [name for name in names if name.upper().startswith(base)]
                if len(candidates) != 1:
                    if base not in s.pair_engine_attempts:
                        why = "aucun symbole broker" if not candidates else "plusieurs suffixes broker possibles"
                        s.log("TradeSync paire %s : %s; ajoute le nom exact dans 'symbols' pour l'activer." % (base, why))
                    s.pair_engine_attempts.add(base); continue
                actual = candidates[0]
                try:
                    E = s.get_engine(actual)
                    if not s.load_engine_data(E):
                        s.engines.pop(actual, None)
                        s.log("TradeSync paire %s : historique MT5 indisponible; activation ignoree." % actual)
                    else:
                        E.process_new()       # initialise l'historique; aucune ancienne entree n'est executee ici
                        s.update_governor(E, bootstrap=True)
                        s.log("TradeSync paire %s activee depuis la configuration IMARA." % actual)
                except Exception as e:
                    s.engines.pop(actual, None)
                    s.log("TradeSync paire %s non chargee : %s" % (actual, str(e)[:120]))
                s.pair_engine_attempts.add(base)
        except Exception as e:
            s.log("TradeSync activation des paires : %s" % str(e)[:120])

    # ---------- lots / ordres ----------
    def lots_for(s, sym, side, entry, sl, strat=None):
        C = s.C; info = mt5.symbol_info(sym)
        if info is None: return 0.0
        eq = mt5.account_info().equity if C.live_equity else C.accAEquity
        risk_pct = s.risk.risk_pct(sym, strat)
        risk_money = float(eq) * float(risk_pct) / 100.0
        pr = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL, sym, 1.0, entry, sl)
        per_lot = abs(pr) if pr else abs(entry - sl) * info.trade_contract_size
        if not (math.isfinite(risk_money) and risk_money > 0 and math.isfinite(per_lot) and per_lot > 0):
            return 0.0
        step = float(info.volume_step)
        min_lot = max(float(info.volume_min), float(C.accAMinLot))
        max_lot = min(float(info.volume_max), float(C.accAMaxLot))
        if step <= 0 or max_lot < min_lot: return 0.0
        raw_lots = risk_money / per_lot
        # Never round a trade up to broker minimum: skip if min volume exceeds risk budget.
        if raw_lots + 1e-12 < min_lot: return 0.0
        lots = math.floor(raw_lots / step + 1e-9) * step
        lots = min(max_lot, lots)
        if lots + 1e-12 < min_lot: return 0.0
        return round(lots, 2 if step >= 0.01 else 4)

    def send_order(s, sym, side, lots, sl, tp, comment):
        C = s.C
        info = mt5.symbol_info(sym)
        if info is None or not math.isfinite(float(lots)) or float(lots) < max(float(info.volume_min), float(C.accAMinLot)) - 1e-12:
            s.log("ORDRE BLOQUE : volume nul/inferieur au minimum broker (%s | %s)." % (sym, lots))
            return None
        if C.observer_mode or not C.execute_trades:
            s.log("ORDRE BLOQUE PAR LE MODE OBSERVATION (%s)." % sym)
            return None
        info = mt5.symbol_info(sym); tk = mt5.symbol_info_tick(sym)
        req = dict(action=mt5.TRADE_ACTION_DEAL, symbol=sym, volume=lots, type=mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL,
                   price=tk.ask if side == 1 else tk.bid, sl=round(sl, info.digits), tp=round(tp, info.digits) if tp else 0.0,
                   deviation=int(C.deviation), magic=int(C.magic), comment=comment[:31], type_time=mt5.ORDER_TIME_GTC)
        r = None
        for fill in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_RETURN):
            req["type_filling"] = fill
            r = mt5.order_send(req)
            if r is not None and r.retcode in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED): return r
            if r is None or r.retcode != mt5.TRADE_RETCODE_INVALID_FILL: break
        return r

    def modify_sl(s, p, new_sl):
        if s.C.observer_mode:
            s.log("MODIFICATION SL/TP BLOQUEE PAR LE MODE OBSERVATION (ticket %s)." % p.ticket)
            return False
        info = mt5.symbol_info(p.symbol)
        r = mt5.order_send(dict(action=mt5.TRADE_ACTION_SLTP, position=p.ticket, symbol=p.symbol, sl=round(new_sl, info.digits), tp=p.tp, magic=int(s.C.magic)))
        ok = r is not None and r.retcode == mt5.TRADE_RETCODE_DONE
        if not ok: s.log("Modif SL refusee (%s) : %s" % (p.ticket, getattr(r, "retcode", mt5.last_error())))
        return ok

    def sig_text(s, E, g):
        C = s.C; D = "(" + str(E.digits) + ")"; fm = "%." + str(E.digits) + "f"
        head = "✅ SIGNAL PRET %s %s %s %s | %s | Score %s\n" % ("🟢 LONG" if g.side == 1 else "🔴 SHORT", E.sym, C.chart_tf, "", STRAT_NAME[g.strat], f2(g.score))
        d = ldt(g.t + E.tfsec, C.dispTz).strftime("%Y-%m-%d %H:%M")
        t = head + "Heure : %s (%s)\nEntry: %s\nSL: %s (%s pips)\n" % (d, C.dispTz, fm % g.entry, fm % g.sl, f2(g.slPips))
        if g.tp: t += "TP: %s (RR %s)\n" % (fm % g.tp, f2(g.rr))
        m = g.mgmt
        if m is not None and m.useBE:
            t += "BE: +%sR -> SL +%sR\n" % (f2(m.beT), f2(m.beP))
            if m.useTr: t += "Trailing: +%sR -> SL +%sR\n" % (f2(m.trT), f2(m.trP))
        if m is not None and m.useFo: t += "Suiveur: des +%sR, pas %sR, retard %sR\n" % (f2(m.foT), f2(m.foS), f2(m.foL))
        if g.strat == 4:
            t += "Wick A %.0f%% | Impulsion C %.0f%% | Biais %s\nBE +%sR | Lock +%sR | Trail +%sR (ATR M15 x%s)\n" % (
                g.info["wick"] * 100, g.info["imp"] * 100, "BULL" if g.info["bias"] == 1 else "BEAR", f2(C.wk_iBETrig), f2(C.wk_iLockAt), f2(C.wk_iTrailR), f2(C.wk_iTrailMult))
        elif g.strat >= 2:
            i = g.info; t += "Range asiatique: %s pips (%s - %s)\nSweep: %s pips | meche/corps %s | reintegration %s%%\n" % (f2(i["range"]), fm % i["low"], fm % i["high"], f2(i["dep"]), f2(i["ratio"]), f2(i["reen"]))
        else:
            t += "Dist EMA20: %s xATR | ADX H1 %s\n" % (f2(g.info["distEma"]), f2(g.info["adxH"]))
        fd = s.fonda.direction(E.sym)
        t += "Fonda : %s" % fd
        return t

    # ---------- ON/OFF des strategies ----------
    def strat_sim_enabled(s, strat, sym=None):
        # Pair/strategy manual switch always applies, including optimizer/backtest modes.
        if sym and not s.pair_strategy_enabled(sym, strat):
            return False
        # Keep generating broker-local shadow trades while the governor is WATCH,
        # OFF or PROBATION. Live entries remain independently gated by
        # strat_enabled() in process_new(), and risk_pct() applies the multiplier.
        # This is required for OFF -> PROBATION recovery to ever collect evidence.
        if not s.C.optimizer_all_strategies and s.C.governor_on:
            return s.risk.strategy_enabled(sym, strat)
        if not s.C.optimizer_all_strategies:
            return s.strat_enabled(strat, sym)
        key = {1: "optimizer_ema_on", 2: "optimizer_asian_reint_on", 3: "optimizer_asian_brk_on", 4: "optimizer_wick_on"}.get(strat)
        return bool(getattr(s.C, key, True))

    def strat_enabled(s, strat, sym=None):
        C = s.C
        manual = s.risk.strategy_enabled(sym, strat) if sym else {1: C.strat_ema_on, 2: C.strat_asian_reint_on, 3: C.strat_asian_brk_on, 4: C.strat_wick_on}.get(strat, True)
        if sym:
            mode = s.governor.get(sym, STRATEGY_IDS[strat]).manual_mode
            if mode == "OFF": return False
            if mode == "ON": return True
        if not manual: return False
        if C.governor_on and sym:
            allowed, _, _ = s.governor.effective(sym, STRATEGY_IDS[strat])
            return allowed
        return True

    REMOTE_KEYS = {"strat_ema": "strat_ema_on", "strat_asian_reint": "strat_asian_reint_on",
                   "strat_asian_brk": "strat_asian_brk_on", "strat_wick": "strat_wick_on"}

    def remote_tick(s):
        C = s.C
        if not C.remote_on or requests is None or s.remote_busy: return
        if time.time() - s.remote_t < max(10, C.remote_refresh_s): return
        s.remote_t = time.time(); s.remote_busy = True
        threading.Thread(target=s._remote_fetch, daemon=True).start()   # thread : ne bloque jamais la boucle de trading

    def _remote_fetch(s):
        C = s.C
        try:
            url = (C.supabase_url or os.environ.get("SUPABASE_URL", "")).strip().rstrip("/")
            key = (C.supabase_service_key or os.environ.get("SUPABASE_SERVICE_KEY", "")).strip()
            uid = (C.supabase_user_id or os.environ.get("SUPABASE_USER_ID", "")).strip()
            aid = (C.rg_account_id or "").strip()
            if not (url and key and uid):
                raise RuntimeError("supabase_url / supabase_service_key / supabase_user_id manquants")
            headers = {"apikey": key, "Authorization": "Bearer " + key}

            # Les interrupteurs globaux de strategie restent dans app_settings.data.
            r = requests.get(url + "/rest/v1/app_settings", params={"select": "data", "user_id": "eq." + uid, "limit": "1"},
                             headers=headers, timeout=8)
            r.raise_for_status()
            rows = r.json()
            data = rows[0].get("data") if rows else None
            if isinstance(data, dict):
                for rk, ck in s.REMOTE_KEYS.items():
                    if rk not in data: continue          # cle absente = on garde la valeur locale
                    new_value = _cast(True, data[rk])
                    if new_value != getattr(C, ck):
                        C.set(ck, new_value)
                        s.tg("⚙️ Strategie %s -> %s (app, global)" % (
                            STRAT_NAME[{"strat_ema": 1, "strat_asian_reint": 2, "strat_asian_brk": 3, "strat_wick": 4}[rk]],
                            "ON" if new_value else "OFF"))

            # La politique et les strategies par compte sont stockees dans
            # mt5_account_policies.policy, ecrite par l'ecran TradeSync actuel.
            # Ne plus lire execution_policy_by_account depuis app_settings.
            if aid:
                pr = requests.get(url + "/rest/v1/mt5_account_policies",
                                  params={"select": "policy,max_open_risk_pct,updated_at",
                                          "account_id": "eq." + aid,
                                          "user_id": "eq." + uid,
                                          "limit": "1"},
                                  headers=headers, timeout=8)
                pr.raise_for_status()
                policy_rows = pr.json()
                if policy_rows:
                    policy = policy_rows[0].get("policy")
                    if isinstance(policy, dict):
                        policy = dict(policy)
                        policy.setdefault("max_open_risk_pct", policy_rows[0].get("max_open_risk_pct"))
                        s.risk.apply_remote({"execution_policy_by_account": {aid: policy}})
            s.remote_err = None
        except Exception as e:
            msg = str(e)[:160]
            if msg != s.remote_err:                       # on logge une fois par erreur ; en cas d'echec on garde le dernier etat connu
                s.remote_err = msg; s.log("Controle distant : %s" % msg)
        finally:
            s.remote_busy = False

    def execute(s, E, g):
        C = s.C; key = "%s|%d|%d|%d" % (E.sym, g.strat, g.t, g.side)
        if key in s.executed: return
        s.executed.add(key)
        if not s.strat_enabled(g.strat, E.sym):
            s.log("Strategie OFF : signal ignore (%s %s %s)" % (E.sym, STRAT_NAME[g.strat], "LONG" if g.side == 1 else "SHORT")); return
        if C.tg_ev_setup: s.tg(s.sig_text(E, g))
        if not C.execute_trades: return
        ok, why = s.fonda.allows(E.sym, g.side)
        if not ok: s.tg("⛔ Trade BLOQUE (%s) : %s %s %s" % (why, E.sym, STRAT_NAME[g.strat], "LONG" if g.side == 1 else "SHORT")); return
        ev = s.fonda.blackout(E.sym)
        if ev: s.tg("⛔ Trade BLOQUE (blackout news : %s) : %s %s" % (ev["title"], E.sym, STRAT_NAME[g.strat])); return
        mine = [p for p in (mt5.positions_get(symbol=E.sym) or []) if p.magic == int(C.magic)]
        nsame = sum(1 for lt in s.live.values() if lt["sym"] == E.sym and lt["strat"] == g.strat)
        if nsame >= C.max_pos_per_strat: s.log("Signal ignore : position deja ouverte (%s %s)" % (E.sym, STRAT_NAME[g.strat])); return
        tk = mt5.symbol_info_tick(E.sym); info = mt5.symbol_info(E.sym)
        px = tk.ask if g.side == 1 else tk.bid
        if C.max_entry_slip_pips > 0 and abs(px - g.entry) > C.max_entry_slip_pips * E.pip:
            s.log("Signal ignore : prix trop loin de l'entry (%.1f pips)" % (abs(px - g.entry) / E.pip)); return
        if g.strat == 4:
            spr = (tk.ask - tk.bid) / info.point
            if spr > C.wk_iMaxSpread: s.log("Wick ignore : spread %.0f pts > max" % spr); return
        lots = s.lots_for(E.sym, g.side, px, g.sl, g.strat)
        lots, rg_why = s.risk.check(E.sym, g.side, px, g.sl, lots, g.strat)
        if rg_why:
            s.sync.event("blocked", symbol=E.sym, side="BUY" if g.side == 1 else "SELL", strategy=STRAT_NAME[g.strat], message=str(rg_why)[:200])
            s.tg("⛔ Trade BLOQUE (RiskGuard : %s) : %s %s %s" % (rg_why, E.sym, STRAT_NAME[g.strat], "LONG" if g.side == 1 else "SHORT")); return
        r = s.send_order(E.sym, g.side, lots, g.sl, g.tp, "IMARA_%s" % ["", "EMA", "ARR", "ARB", "WICK"][g.strat])
        if r is None or r.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED):
            s.tg("❌ ORDRE REFUSE %s : %s" % (E.sym, getattr(r, "retcode", mt5.last_error()))); return
        pos = mt5.positions_get(ticket=r.order) or []
        if not pos:
            pos = sorted([p for p in (mt5.positions_get(symbol=E.sym) or []) if p.magic == int(C.magic)], key=lambda p: -p.time)[:1]
        if not pos: s.log("Position introuvable apres l'ordre"); return
        p = pos[0]; risk = abs(p.price_open - g.sl)
        m = g.mgmt
        s.live[str(p.ticket)] = dict(sym=E.sym, strat=g.strat, side=g.side, entry=p.price_open, sl0=g.sl, tp=g.tp or 0.0, risk=risk, rr=g.rr, lots=p.volume,
                                     be=False, mfe=0.0, stage=0, last_label="", m=(vars(m) if m is not None else None))
        s.save_state()
        s.sync.event("opened", symbol=E.sym, side="BUY" if g.side == 1 else "SELL", volume=float(p.volume), price=float(p.price_open), sl=float(g.sl), tp=(float(g.tp) if g.tp else None), strategy=STRAT_NAME[g.strat], ticket=int(p.ticket))
        s.tg("🚀 TRADE OUVERT %s %s %s | %.2f lot @ %s | SL %s | TP %s | Fonda %s" % (E.sym, STRAT_NAME[g.strat], "LONG" if g.side == 1 else "SHORT", lots,
             p.price_open, g.sl, g.tp or "-", s.fonda.direction(E.sym)))

    # ---------- gestion live EMA / Asian (tick) ----------
    def manage_live(s):
        C = s.C
        for tk_, lt in list(s.live.items()):
            pos = mt5.positions_get(ticket=int(tk_))
            if not pos:
                s.on_closed(tk_, lt); continue
            if lt["strat"] == 4: continue
            p = pos[0]; tick = mt5.symbol_info_tick(p.symbol)
            if tick is None: continue
            d = lt["side"]; e = lt["entry"]; r = lt["risk"]; m = lt["m"]
            if r <= 0 or m is None: continue
            px = tick.bid if d == 1 else tick.ask
            lt["mfe"] = max(lt["mfe"], (px - e) / r * d)
            mfe = lt["mfe"]; cands = []
            if m["useBE"] and mfe >= m["beT"]: cands.append((e + d * m["beP"] * r, "BE +%sR" % f2(m["beP"]), 1))
            if m["useBE"] and m["useTr"] and mfe >= m["trT"] and lt["rr"] > m["trT"]: cands.append((e + d * m["trP"] * r, "TRAIL +%sR" % f2(m["trP"]), 2))
            if m["useFo"] and m["foS"] > 0 and mfe >= m["foT"]:
                lvl = m["foT"] + math.floor((mfe - m["foT"]) / m["foS"] + 1e-9) * m["foS"]
                cands.append((e + d * (lvl - m["foL"]) * r, "SUIVEUR +%sR" % f2(lvl - m["foL"]), 3))
            if not cands: continue
            tgt, lab, stg = (max(cands, key=lambda x: x[0]) if d == 1 else min(cands, key=lambda x: x[0]))
            eps = mt5.symbol_info(p.symbol).point
            if ((tgt > p.sl + eps) if d == 1 else (tgt < p.sl - eps)):
                if s.modify_sl(p, tgt):
                    lt["be"] = True; lt["last_label"] = lab
                    if C.tg_ev_be: s.tg("🔵 %s %s : SL deplace -> %s (%s)" % (p.symbol, STRAT_NAME[lt["strat"]], tgt, lab))
        s.save_state()

    def on_closed(s, tk_, lt):
        C = s.C; R = None; why = "?"
        try:
            deals = mt5.history_deals_get(position=int(tk_)) or []
            outs = [x for x in deals if x.entry == mt5.DEAL_ENTRY_OUT]
            if outs:
                x = outs[-1]; d = lt["side"]; R = (x.price - lt["entry"]) / lt["risk"] * d if lt["risk"] > 0 else 0.0
                prof = sum(y.profit + y.commission + y.swap for y in deals)
                tpP = lt["tp"]
                if tpP and abs(x.price - tpP) <= 3 * mt5.symbol_info(lt["sym"]).point * 10: why = "TP"
                elif R > 0.05: why = lt["last_label"] or "BE/TRAIL"
                elif R > -0.05: why = "BE"
                else: why = "SL"
                msg = "%s %s %s %s : %s | %+.2fR | PnL %.2f" % ("✅" if R > 0.05 else "🛑" if R < -0.05 else "⚪", lt["sym"], STRAT_NAME[lt["strat"]], "LONG" if lt["side"] == 1 else "SHORT", why, R, prof)
                s.sync.event("closed", symbol=lt["sym"], side="BUY" if lt["side"] == 1 else "SELL", volume=float(lt.get("lots") or 0), price=float(x.price), profit=float(prof), strategy=STRAT_NAME[lt["strat"]], ticket=int(tk_), message="%s | %+.2fR" % (why, R))
                if (why == "TP" and C.tg_ev_tp) or (why == "SL" and C.tg_ev_sl) or (why not in ("TP", "SL") and C.tg_ev_be): s.tg(msg)
                else: s.log(msg)
        except Exception as ex:
            s.log("on_closed: %s" % ex)
        s.live.pop(tk_, None); s.save_state()

    def manage_wick_bar(s, E, j):
        """Gestion des trades Wick LIVE a la cloture de bougie (BE -> lock -> trailing ATR M15), comme le Pine."""
        C = E.cfg_for(4)
        for tk_, lt in list(s.live.items()):
            if lt["sym"] != E.sym or lt["strat"] != 4: continue
            pos = mt5.positions_get(ticket=int(tk_))
            if not pos: continue
            p = pos[0]; d = lt["side"]
            ref = E.Cl[j] if C.wk_iMgmt == "Close" else (E.H[j] if d == 1 else E.L[j])
            nsl, st = wick_target(C, d, lt["entry"], lt["risk"], ref, p.sl, lt["stage"], E.m15atr[j])
            if nsl is not None and s.modify_sl(p, nsl):
                lt["stage"] = st; lt["last_label"] = ["", "BE", "LOCK", "TRAIL"][st]
                if C.tg_ev_be: s.tg("🔵 %s WICK : SL deplace -> %s (%s)" % (E.sym, nsl, lt["last_label"]))
        s.save_state()

    # ---------- boucle principale ----------
    def handle(s, E, sigs, now):
        C = s.C
        for g in sigs:
            age = (now - (g.t + E.tfsec)) / E.tfsec
            g.fresh = age <= C.max_signal_age_bars
            if g.fresh: s.execute(E, g)
        for (t, kind, txt) in E.events:
            if kind == "range" and not (s.strat_enabled(2, E.sym) or s.strat_enabled(3, E.sym)): continue
            if kind == "setup":
                # Setup text includes the exact strategy; suppress only the disabled one.
                if "REINTEGRATION" in txt and not s.strat_enabled(2, E.sym): continue
                if "BREAKOUT" in txt and not s.strat_enabled(3, E.sym): continue
            if (now - t) / E.tfsec <= C.max_signal_age_bars + 1 and C.tg_ev_range:
                key = "%s|%s|%d" % (E.sym, kind, t)
                if key not in s.executed: s.executed.add(key); s.tg(txt)
        E.events = []


    # ---------- Gouverneur adaptatif / publication IMARA ----------
    def _sb_cfg(s):
        C=s.C; url=(C.supabase_url or os.environ.get("SUPABASE_URL","")).strip().rstrip("/")
        key=(C.supabase_service_key or os.environ.get("SUPABASE_SERVICE_KEY","")).strip()
        uid=(C.supabase_user_id or os.environ.get("SUPABASE_USER_ID","")).strip()
        aid=(C.rg_account_id or "").strip()
        if not (url and key and uid and aid) or requests is None: return None
        return url,key,uid,aid,{"apikey":key,"Authorization":"Bearer "+key}

    def _sb_request(s, method, table, params=None, payload=None, prefer=None):
        cfg=s._sb_cfg()
        if not cfg: return None
        url,key,uid,aid,headers=cfg
        h=dict(headers)
        if prefer: h["Prefer"]=prefer
        r=requests.request(method,url+"/rest/v1/"+table,params=params,json=payload,headers=h,timeout=12)
        r.raise_for_status()
        return r.json() if r.content else None

    def _publish_governor(s, sym, strat, state, event=None):
        cfg=s._sb_cfg()
        if not cfg: return
        url,key,uid,aid,headers=cfg
        row={"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,
             "state":state.state,"reason":state.reason,"risk_multiplier":state.risk_multiplier,
             "metrics":state.metrics or {},"trades_at_change":state.trades_at_change,
             "updated_at":datetime.now(timezone.utc).isoformat()}
        h=dict(headers,Prefer="resolution=merge-duplicates,return=minimal")
        r=requests.post(url+"/rest/v1/strategy_states?on_conflict=account_id,symbol,strategy",json=row,headers=h,timeout=10)
        r.raise_for_status()
        if event:
            name=event["to"]
            ev={"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,
                "event_type":name,"title":"Gouverneur · %s · %s"%(sym,strat),
                "message":event["reason"],"metadata":event,
                "dedupe_key":"%s|%s|%s|%s"%(sym,strat,name,int(state.changed_at))}
            er=requests.post(url+"/rest/v1/strategy_events",json=ev,headers=dict(headers,Prefer="return=minimal"),timeout=10)
            er.raise_for_status()

    def publish_shadow_trades(s, sym, strat, rows):
        if not bool(getattr(s.C, "shadow_live_on", True)):
            return
        cfg=s._sb_cfg()
        if not cfg: return
        url,key,uid,aid,headers=cfg
        closed=sorted([r for r in rows if int(r.get("stat",0))!=0 and int(r.get("close") or 0)>0],
                      key=lambda r:(int(r.get("close") or 0),int(r.get("open") or 0),str(r.get("id",""))))
        scope=sym+"|"+strat
        last=s.shadow_published.get(scope,"")
        def trade_key(r):
            close=int(r.get("close") or 0); opened=int(r.get("open") or 0)
            return "%020d|%020d|%s|%.8f"%(close,opened,str(r.get("id","")),float(r.get("R",0.0)))
        new_rows=[r for r in closed if trade_key(r)>last]
        if not last: new_rows=new_rows[-500:]
        if not new_rows: return
        broker=str(getattr(s.acct,"server","") or "")
        payload=[]
        for r in new_rows:
            net=float(r.get("R",0.0))
            payload.append({
                "account_id":aid,"user_id":uid,"broker":broker,"symbol":sym,"strategy":strat,
                "mode":"LIVE-MIRROR","trade_key":trade_key(r),
                "open_time":datetime.fromtimestamp(int(r.get("open") or 0),timezone.utc).isoformat(),
                "close_time":datetime.fromtimestamp(int(r.get("close") or 0),timezone.utc).isoformat(),
                "side":"BUY" if int(r.get("side",1))>0 else "SELL",
                "status":"WIN" if net>0 else "LOSS" if net<0 else "BE",
                "entry":r.get("entry"),"sl":r.get("sl"),"tp":r.get("tp"),
                "net_r":net,"score":r.get("score"),
                "metadata":{"why":r.get("why"),"mfe":r.get("mfe"),"id":r.get("id")}
            })
        requests.post(url+"/rest/v1/strategy_shadow_trades?on_conflict=account_id,symbol,strategy,mode,trade_key",
            json=payload,headers=dict(headers,Prefer="resolution=ignore-duplicates,return=minimal"),timeout=15).raise_for_status()
        s.shadow_published[scope]=trade_key(new_rows[-1])
        s.save_state()

    def publish_shadow_raw(s, E):
        if not bool(getattr(s.C,"shadow_raw_on",True)): return
        cfg=s._sb_cfg()
        if not cfg: return
        url,key,uid,aid,headers=cfg
        events=getattr(E,"signal_events",[]) or []
        scope=str(E.sym)
        last=str(s.shadow_raw_published.get(scope,""))
        def event_key(event):
            return "%020d|%s"%(int(event.get("time") or 0),str(event.get("event_id") or ""))
        ordered=sorted((event for event in events if isinstance(event,dict)),key=event_key)
        fresh=[event for event in ordered if event_key(event)>last]
        if not last: fresh=fresh[-5000:]
        if not fresh: return
        payload=[]
        for event in fresh:
            sid=int(event.get("strategy",0) or 0)
            strat=STRATEGY_IDS.get(sid)
            if not strat: continue
            payload.append({"account_id":aid,"user_id":uid,"symbol":str(event.get("symbol") or E.sym),
                "strategy":strat,"signal_key":str(event.get("event_id") or event_key(event)),
                "signal_time":datetime.fromtimestamp(int(event.get("time") or 0),timezone.utc).isoformat(),
                "side":"BUY" if int(event.get("side",1))>0 else "SELL","entry":event.get("entry"),
                "sl":event.get("sl"),"tp":event.get("tp"),"score":event.get("score"),"rr":event.get("rr"),
                "status":str(event.get("status") or "ENGINE_SIGNAL_EMITTED"),"metadata":{"info":event.get("info",{}),
                "sl_pips":event.get("sl_pips"),"cost_r":event.get("cost_r")}})
        if payload:
            requests.post(url+"/rest/v1/strategy_shadow_signals?on_conflict=account_id,signal_key",
                json=payload,headers=dict(headers,Prefer="resolution=ignore-duplicates,return=minimal"),timeout=15).raise_for_status()
            s.shadow_raw_published[scope]=event_key(fresh[-1])
            s.save_state()

    def update_governor(s, E, bootstrap=False):
        try: s.publish_shadow_raw(E)
        except Exception as ex: s.log("Shadow RAW %s : %s"%(E.sym,str(ex)[:140]))
        rows=E.history_rows()
        # SHADOW LIVE: persist closed simulations produced by the current strategy
        # configuration. This path never calls order_send and is independent of MT5 execution.
        if bool(getattr(s.C, "shadow_live_on", True)):
            ledger = os.path.join(BASE_DIR, "imara_shadow_live.jsonl")
            new_rows = []
            for row in rows:
                if int(row.get("stat", 0)) == 0 or int(row.get("close") or 0) <= 0:
                    continue
                key = "%s|%s|%s|%s|%s" % (E.sym, row.get("strat"), row.get("id"), row.get("open"), row.get("close"))
                if key in s.shadow_live_seen:
                    continue
                clean = dict(row); clean["shadow_mode"] = "LIVE_CONFIG_SIMULATION"; clean["shadow_key"] = key
                new_rows.append(clean); s.shadow_live_seen.add(key)
            if new_rows:
                try:
                    with open(ledger, "a", encoding="utf-8") as fh:
                        for row in new_rows:
                            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    s.save_state()
                except OSError as ex:
                    s.log("Shadow Live journal indisponible: %s" % str(ex)[:120])
        for sid,strat in STRATEGY_IDS.items():
            subset=[r for r in rows if int(r.get("strat",0))==sid]
            try: s.publish_shadow_trades(E.sym,strat,subset)
            except Exception as ex: s.log("Historique fantôme %s %s: %s"%(E.sym,strat,str(ex)[:120]))
            if not s.C.governor_on: continue
            state=s.governor.get(E.sym,strat)
            if bootstrap and state.last_evaluated_count==0:
                closed=sum(1 for r in subset if int(r.get("stat",0))!=0)
                state.last_evaluated_count=closed; state.trades_at_change=closed
                state.last_evaluated_key=latest_trade_key(subset); state.state_change_key=state.last_evaluated_key
                state.metrics=optimizer_metrics(subset); state.metrics["source"]="warmup baseline"
                try: s._publish_governor(E.sym,strat,state)
                except Exception as ex: s.log("Publication état initial gouverneur: %s"%str(ex)[:140])
                continue
            previous_key=state.last_evaluated_key
            state,event=s.governor.evaluate(E.sym,strat,subset)
            if state.last_evaluated_key != previous_key:
                try: s._publish_governor(E.sym,strat,state,event)
                except Exception as ex: s.log("Publication gouverneur: %s"%str(ex)[:140])
                s.save_state()
            if event:
                s.log("GOUVERNEUR %s %s : %s -> %s | %s"%(E.sym,strat,event["from"],event["to"],event["reason"]))
                s.tg("🧭 IMARA GOUVERNEUR\n%s · %s\n%s → %s\n%s"%(E.sym,strat,event["from"],event["to"],event["reason"]))
                s.save_state()

    def _apply_remote_strategy_controls(s):
        cfg=s._sb_cfg()
        if not cfg: return
        url,key,uid,aid,headers=cfg
        try:
            r=requests.get(url+"/rest/v1/strategy_controls",
                params={"select":"symbol,strategy,manual_mode","account_id":"eq."+aid},
                headers=headers,timeout=10)
            r.raise_for_status()
            configured_symbols=[x.strip() for x in s.C.symbols.split(",") if x.strip()]
            control_rows=sorted(r.json(),key=lambda x:len(str(x.get("symbol",""))))
            for row in control_rows:
                try:
                    raw_sym=str(row["symbol"]).upper(); strat=row["strategy"]; mode=str(row.get("manual_mode","AUTO")).upper()
                    exact=[x for x in configured_symbols if x.upper()==raw_sym]
                    matches=exact or [x for x in configured_symbols if x.upper().startswith(raw_sym)]
                    sym=matches[0] if len(matches)==1 else str(row["symbol"])
                    prior=s.governor.get(sym,strat); old_mode=prior.manual_mode; old_state=prior.state
                    state=s.governor.set_manual(sym,strat,mode)
                    if old_mode != mode:
                        event=None
                        if old_state != state.state:
                            event={"from":old_state,"to":state.state,"reason":state.reason,
                                   "metrics":state.metrics or {},"risk_multiplier":state.risk_multiplier}
                        s._publish_governor(sym,strat,state,event)
                        s.save_state()
                except Exception as ex: s.log("Mode strategie invalide: %s"%str(ex)[:100])
            active=requests.get(url+"/rest/v1/strategy_parameter_sets",
                params={"select":"symbol,strategy,params","account_id":"eq."+aid},
                headers=headers,timeout=10)
            active.raise_for_status()
            for row in active.json():
                params=dict(row.get("params") or {}); sym=row.get("symbol"); strat=row.get("strategy")
                if not isinstance(params,dict) or not sym: continue
                # Backward compatibility: migrate the former shared Asian RR value
                # into the dedicated key for the stored strategy.
                if "arRRFixed" in params:
                    legacy_rr=params.get("arRRFixed")
                    target_rr={"asian_reint":"arReintRRFixed","asian_brk":"arBrkRRFixed"}.get(strat)
                    if target_rr and target_rr not in params: params[target_rr]=legacy_rr
                valid={k:v for k,v in params.items() if k in Cfg().defaults and k!="arRRFixed"}
                E=s.engines.get(sym)
                sid=STRATEGY_IDS.get(strat)
                has_open_live=any(x.get("sym")==sym and int(x.get("strat",0) or 0)==sid for x in s.live.values())
                has_open_sim=bool(E is not None and any(getattr(getattr(x,"sig",None),"strat",None)==sid for x in getattr(E,"openSims",[])))
                has_open_wick=bool(strat=="wick" and E is not None and E.wk.inTrade)
                if has_open_live or has_open_sim or has_open_wick: continue
                set_strategy_params(s.strategy_params, sym, strat, valid)
                # The persisted override is strategy-scoped. Do not write it into
                # the shared Engine.C object: that would leak into other strategies.
                # Engine-level scoped application is handled by the strategy context.

        except Exception as ex:
            s.log("Lecture controles/parametres strategie: %s"%str(ex)[:140])

    # ---------- Optimiseur MT5 : historique natif, sans CSV ----------
    def optimizer_start(s):
        if not s.C.optimizer_on or s.optimizer_busy or mt5 is None: return
        if s.optimizer_thread and s.optimizer_thread.is_alive(): return
        refresh_seconds=max(1,int(s.C.optimizer_refresh_days))*86400
        if s.optimizer_last_run and (time.time()-s.optimizer_last_run)<refresh_seconds: return
        s.optimizer_busy=True
        s.log("Optimiseur : lancement du calcul local (aucun ordre MT5 ne sera envoye par l'optimiseur).")
        s.optimizer_thread=threading.Thread(target=s.run_optimizer,daemon=True)
        s.optimizer_thread.start()

    def run_optimizer(s):
        completed=False
        processed_any=False
        try:
            # Le calcul de l'optimiseur est local et ne depend pas de Supabase.
            # Supabase sert uniquement a publier les propositions dans l'application.
            cfg=s._sb_cfg()
            if cfg:
                url,key,uid,aid,headers=cfg
            else:
                url=key=uid=headers=None
                account=s.acct
                aid="LOCAL-%s-%s"%(getattr(account,"login","unknown"),getattr(account,"server","unknown"))
            account=s.acct
            broker=str(getattr(account,"server","") or "")
            local_path=os.path.join(BASE_DIR,"imara_optimizer_proposals.json")
            try:
                with open(local_path,"r",encoding="utf-8") as fh:
                    local_proposals=json.load(fh)
                if not isinstance(local_proposals,list): local_proposals=[]
            except (OSError,ValueError,TypeError):
                local_proposals=[]
            optimizer_symbols = [x.strip() for x in str(getattr(
                s.C, "optimizer_symbols", s.C.symbols)).split(",") if x.strip()]
            history_days = max(120, min(730, int(getattr(s.C, "optimizer_history_days", 730))))
            for requested_symbol in optimizer_symbols:
                sym = requested_symbol
                if mt5.symbol_info(sym) is None:
                    matches = [item.name for item in (mt5.symbols_get() or [])
                               if str(item.name).upper().startswith(str(requested_symbol).upper())]
                    if len(matches) == 1:
                        sym = matches[0]
                    else:
                        s.log("Optimiseur %s : symbole broker introuvable ou ambigu (%d correspondances)." %
                              (requested_symbol, len(matches)))
                        continue
                # Retrieve the requested calendar window in MT5 date chunks; do not
                # mistake the 50k single-call cap for the broker's total history.
                bars=int(max(5000,min(50000,s.C.optimizer_history_bars)))
                dc=s.fetch_history_days(sym,s.C.chart_tf,history_days)
                if dc is None or len(dc)<1000:
                    s.log("Optimiseur %s : historique MT5 insuffisant (%s bougies)."%(sym,0 if dc is None else len(dc))); continue
                ratio=max(1,TFMIN[s.C.htfTimeframe]//TFMIN[s.C.chart_tf])
                dh=s.fetch_history_days(sym,s.C.htfTimeframe,history_days)
                bias_ratio=max(1,TFMIN[s.C.wk_iBiasTF]//TFMIN[s.C.chart_tf])
                m15_ratio=max(1,15//TFMIN[s.C.chart_tf])
                db=s.fetch_history_days(sym,s.C.wk_iBiasTF,history_days)
                dm=s.fetch_history_days(sym,"M15",history_days)
                if dh is None or db is None or dm is None: continue
                # Evaluate the requested historical window. Earlier candles are
                # retained for indicator warm-up; WFO folds are chronological.
                evaluation_end=int(dc["time"].iloc[-1])
                available_start=int(dc["time"].iloc[0])
                available_days=max(0.0,(evaluation_end-available_start)/86400.0)
                # Use the full configured window when available; otherwise use
                # the broker's actual history instead of rejecting a valid 120d+
                # sample merely because the default asks for 365 days.
                effective_days=min(float(history_days),available_days)
                if effective_days < 120.0:
                    s.log("Optimiseur %s : historique exploitable trop court (%.1f jours; minimum 120)."%
                          (sym,available_days)); continue
                evaluation_start=max(available_start,evaluation_end-int(effective_days*86400))
                history_days=int((evaluation_end-evaluation_start)/86400)
                if history_days < 120:
                    s.log("Optimiseur %s : fenêtre exploitable inférieure à 120 jours (%d)."%(sym,history_days)); continue
                if history_days < int(getattr(s.C,"optimizer_history_days",730)):
                    s.log("Optimiseur %s : fenêtre ajustée à l'historique disponible (%.1f jours au lieu de %d)."%
                          (sym,effective_days,int(getattr(s.C,"optimizer_history_days",730))))
                # Count a symbol as processed only after all required history
                # and the full 60-day evaluation window have been verified.
                # Otherwise retry in six hours instead of sleeping 30 days.
                info=mt5.symbol_info(sym)
                if info is None:
                    s.log("Optimiseur %s : symbol_info indisponible."%sym); continue
                cost_profile=optimizer_cost_profile(s.C,account,sym)
                if cost_profile is None:
                    s.log("Optimiseur %s : profil de commission absent pour le broker %s; optimisation bloquee pour eviter un cout nul fictif."%(sym,broker)); continue
                processed_any=True
                # Fingerprint actual candle content and execution-cost assumptions.
                # Row count + last timestamp alone can collide after broker history corrections.
                hash_cols=[col for col in ("time","open","high","low","close","tick_volume","spread","real_volume") if col in dc.columns]
                if not all(col in hash_cols for col in ("time","open","high","low","close")):
                    s.log("Optimiseur %s : colonnes OHLC/time incomplètes, hash fiable impossible."%sym); continue
                candle_digest=hashlib.sha256(pd.util.hash_pandas_object(dc[hash_cols],index=True).values.tobytes()).hexdigest()
                cost_signature="%s|%s|%s|%s|%s|%s|%s"%(s.C.chart_tf,
                    json.dumps(cost_profile,sort_keys=True),float(s.C.optimizer_slippage_points),
                    float(s.C.wk_iSimSpread),float(getattr(info,"point",0.0)),broker,getattr(account,"login",""))
                fingerprint="%s|%s|%s|%s|%s|%sd|%s|%s"%(aid,broker,sym,len(dc),evaluation_end,history_days,candle_digest,cost_signature)
                data_hash=hashlib.sha256(fingerprint.encode()).hexdigest()
                for strat in ("ema","asian_reint","asian_brk","wick"):
                    if not bool(getattr(s.C,"optimizer_"+strat+"_on",True)): continue
                    # Avoid repeating an identical proposal locally or remotely.
                    if (not cfg and any(row.get("data_hash")==data_hash and row.get("symbol")==sym
                                             and row.get("strategy")==strat for row in local_proposals)):
                        continue
                    if cfg:
                        recent=(datetime.now(timezone.utc)-timedelta(days=int(s.C.optimizer_refresh_days))).isoformat()
                        existing=requests.get(url+"/rest/v1/strategy_optimizer_proposals",
                            params={"select":"id,data_hash,status","account_id":"eq."+aid,"symbol":"eq."+sym,"strategy":"eq."+strat,
                                    "created_at":"gte."+recent,"status":"in.(pending,accepted,applied,rejected)","limit":"20"},
                            headers=headers,timeout=10)
                        existing.raise_for_status()
                        # A rejected proposal blocks only the exact same market-data /
                        # cost fingerprint. Fresh candles or changed cost assumptions
                        # must be allowed to generate a genuinely new candidate.
                        if any(row.get("data_hash")==data_hash for row in existing.json()):
                            continue
                    sid = next(
                        (strategy_id for strategy_id, strategy_name
                         in STRATEGY_IDS.items() if strategy_name == strat),
                        None
                    )
                    if sid is None:
                        raise ValueError(
                            "Strategie inconnue dans STRATEGY_IDS: %s" % strat
                        )
                    entry_keys=list(OPTIMIZER_GRIDS[strat])
                    if strat=="ema":
                        management_grid=EXIT_GRIDS["ema"]
                    elif strat in ("asian_reint","asian_brk"):
                        prefix="arFx" if is_forex(sym) else "ar"
                        management_grid={prefix+k:v for k,v in EXIT_GRIDS["asian"].items()}
                    else:
                        management_grid=EXIT_GRIDS["wick"]
                    keys=entry_keys+list(management_grid)
                    source_cfg=Cfg(); source_cfg.v.update(s.C.v)
                    active_params=get_strategy_params(s.strategy_params, sym, strat)
                    base={k:active_params.get(k,getattr(source_cfg,k)) for k in keys}
                    def evaluate(params):
                        local=Cfg(); local.v.update(source_cfg.v)
                        for k,v in active_params.items():
                            if k in local.defaults: local.set(k,v)
                        local.set("useEMAStrat", True); local.set("useAsianStrat", True)
                        for k,v in params.items(): local.set(k,v)
                        proxy=SimpleNamespace(C=local,optimizer_strategy=sid,
                            strat_sim_enabled=lambda strategy, symbol=None: True)
                        engine=Engine(proxy,sym); engine.C=local
                        engine.setup(info,s.quote_rate(sym))
                        engine.update_data(dc,dh,db,dm); engine.process_new()
                        return [r for r in engine.history_rows() if int(r.get("strat",0))==sid]
                    try:
                        train_days=max(60, int(history_days * 0.25))
                        test_days=max(20, int(history_days * 0.08))
                        step_days=test_days
                        if train_days + test_days > history_days:
                            train_days=max(30, history_days-test_days)
                        result=optimize_walk_forward(strat,base,evaluate,
                            window_start=evaluation_start,window_end=evaluation_end+1,
                            train_days=train_days,test_days=test_days,step_days=step_days,
                            min_train_trades=int(s.C.optimizer_min_train_trades),
                            min_test_trades=int(s.C.optimizer_min_test_trades),
                            management_grid=management_grid)
                    except Exception as ex:
                        s.log("Optimiseur %s %s : erreur de simulation : %s"%(sym,strat,str(ex)[:140])); continue
                    if result.get("status")!="proposal":
                        s.log("Optimiseur %s %s : %s"%(sym,strat,result.get("reason",result.get("status")))); continue
                    best=result["best"]
                    proposal={"account_id":aid,"user_id":uid,"broker":broker,"symbol":sym,"strategy":strat,
                        "status":"pending","current_params":base,"proposed_params":{k:v for k,v in best["params"].items() if base.get(k)!=v},
                        "train_metrics":best["train"],"test_metrics":best["test"],
                        "sample_size":best["window_60d"]["trades"],
                        "data_period":{"from":evaluation_start,"to":evaluation_end,"bars":len(dc),
                                       "evaluation_days":history_days,
                                       "training_days":train_days,
                                       "validation_days":test_days,
                                       "step_days":step_days,
                                       "validation_method":"Rolling-origin walk-forward; %dd train / %dd forward test / %dd step"%(train_days,test_days,step_days),
                                       "walk_forward_folds":result.get("folds",0),
                                        "candidate_count":result.get("candidates",0),
                                        "management_search":"one_parameter_at_a_time; entry_grid_expanded",
                                        "fold_test_metrics":best.get("fold_test",[]),
                                       "timeframe":s.C.chart_tf,
                                       "window_30d":best["window_30d"],"window_60d":best["window_60d"],
                                       "window_metrics_note":"Legacy field names: window_60d is the full evaluation window (%d days); window_30d is the aggregate out-of-sample test folds."%history_days,
                                       "evaluation_window_metrics":best.get("window",best["window_60d"]),
                                       "cost_model":"Spread MT5 historique (fallback wk_iSimSpread points) + commission round-turn par broker/symbole (%.4f/lot; %s; confiance %s) + slippage %.2f points/cote"%(
                                            float(cost_profile["commission_per_lot_round_turn"]),cost_profile["commission_source"],cost_profile["commission_confidence"],float(s.C.optimizer_slippage_points)),
                                       "baseline":result.get("baseline",{})},
                        "data_hash":data_hash}
                    if cfg:
                        pr=requests.post(url+"/rest/v1/strategy_optimizer_proposals",json=proposal,
                            headers=dict(headers,Prefer="return=representation"),timeout=15)
                        pr.raise_for_status()
                        s.log("Optimiseur %s %s : proposition publiee dans IMARA | train %.2fR / DD %.2fR | test %.2fR / DD %.2fR"%
                            (sym,strat,best["train"]["net_r"],best["train"]["max_dd_r"],best["test"]["net_r"],best["test"]["max_dd_r"]))
                        ev={"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,
                            "event_type":"OPTIMIZER_PROPOSAL","title":"Optimisation disponible · %s %s"%(sym,strat),
                            "message":"Nouvelle proposition de paramètres à examiner dans IMARA.",
                            "metadata":{"proposal":best,"data_hash":data_hash},
                            "dedupe_key":"optimizer|%s|%s|%s"%(sym,strat,data_hash)}
                        requests.post(url+"/rest/v1/strategy_events",json=ev,headers=dict(headers,Prefer="return=minimal"),timeout=10).raise_for_status()
                    else:
                        proposal["status"]="local_review"
                        proposal["user_id"]=None
                        local_proposals.append(proposal)
                        tmp_path=local_path+".tmp"
                        with open(tmp_path,"w",encoding="utf-8") as fh:
                            json.dump(local_proposals,fh,ensure_ascii=False,indent=2)
                        os.replace(tmp_path,local_path)
                        s.log("Optimiseur %s %s : proposition locale sauvegardee | train %.2fR / DD %.2fR | test %.2fR / DD %.2fR | %s"%
                            (sym,strat,best["train"]["net_r"],best["train"]["max_dd_r"],best["test"]["net_r"],best["test"]["max_dd_r"],local_path))
            completed=processed_any
            s.log("Optimiseur : calcul termine | donnees exploitables=%s | propositions locales=%d." %
                  ("oui" if processed_any else "non", len(local_proposals) if not cfg else 0))
        except Exception as ex:
            s.log("Optimiseur : ECHEC | %s"%(str(ex)[:220]))
        finally:
            s.optimizer_busy=False
            # Retry transient setup/data failures in six hours instead of
            # suppressing optimization for the full 30-day refresh interval.
            refresh=max(1,int(s.C.optimizer_refresh_days))*86400
            s.optimizer_last_run=time.time() if completed else time.time()-max(0,refresh-6*3600)

    def poll_optimizer_approvals(s):
        cfg=s._sb_cfg()
        if not cfg: return
        url,key,uid,aid,headers=cfg
        try:
            r=requests.get(url+"/rest/v1/strategy_optimizer_proposals",
                params={"select":"id,symbol,strategy,proposed_params,status","account_id":"eq."+aid,
                        "status":"eq.accepted","limit":"30","order":"created_at.asc"},
                headers=headers,timeout=10)
            r.raise_for_status()
            for p in r.json():
                sym=p["symbol"]; strat=p["strategy"]; params=p.get("proposed_params") or {}
                if not isinstance(params,dict) or not params: continue
                E=s.engines.get(sym)
                sid=STRATEGY_IDS.get(strat)
                # Apply approved parameters only after this pair/strategy has no
                # live or simulated position still being managed.
                has_open_live=any(
                    x.get("sym")==sym and int(x.get("strat",0) or 0)==sid
                    for x in s.live.values()
                )
                has_open_sim=bool(E is not None and any(
                    getattr(getattr(x,"sig",None),"strat",None)==sid
                    for x in getattr(E,"openSims",[])
                ))
                has_open_wick=bool(strat=="wick" and E is not None and E.wk.inTrade)
                if has_open_live or has_open_sim or has_open_wick:
                    continue
                valid=validate_proposal_params(strat,params)
                if valid is None:
                    s.log("Validation optimiseur : proposition approuvée invalide (%s %s), application bloquée."%(sym,strat))
                    continue
                set_strategy_params(s.strategy_params, sym, strat, valid)
                # Keep the approval isolated to this pair/strategy in persisted state.
                # Never mutate the shared symbol configuration here.

                old=requests.get(url+"/rest/v1/strategy_parameter_sets",
                    params={"select":"version","account_id":"eq."+aid,"symbol":"eq."+sym,"strategy":"eq."+strat,"limit":"1"},
                    headers=headers,timeout=10)
                old.raise_for_status(); version=(int(old.json()[0].get("version",0))+1) if old.json() else 1
                row={"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,"params":valid,
                     "version":version,"source_proposal_id":p["id"],"updated_at":datetime.now(timezone.utc).isoformat()}
                requests.post(url+"/rest/v1/strategy_parameter_sets?on_conflict=account_id,symbol,strategy",
                    json=row,headers=dict(headers,Prefer="resolution=merge-duplicates,return=minimal"),timeout=10).raise_for_status()
                requests.patch(url+"/rest/v1/strategy_optimizer_proposals",
                    params={"id":"eq."+p["id"]},json={"status":"applied","applied_at":datetime.now(timezone.utc).isoformat()},
                    headers=dict(headers,Prefer="return=minimal"),timeout=10).raise_for_status()
                applied_event={"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,
                    "event_type":"OPTIMIZER_APPLIED","title":"Paramètres optimisés appliqués · %s %s"%(sym,strat),
                    "message":"Les nouveaux paramètres sont actifs pour les prochains signaux uniquement.",
                    "metadata":{"proposal_id":p["id"],"params":valid},
                    "dedupe_key":"optimizer-applied|"+p["id"]}
                requests.post(url+"/rest/v1/strategy_events",json=applied_event,
                    headers=dict(headers,Prefer="return=minimal"),timeout=10).raise_for_status()
                s.tg("✅ OPTIMISATION VALIDEE · %s %s\nParamètres appliqués aux nouveaux signaux."%(sym,strat))
                s.save_state()
        except Exception as ex:
            s.log("Validation optimiseur: %s"%str(ex)[:160])

    # ---------- Command queue : Strategy Lab mobile -> moteur Python ----------
    def _lab_job_patch(s, job_id, payload):
        cfg = s._sb_cfg()
        if not cfg: raise RuntimeError("Connexion Supabase indisponible")
        url, key, uid, aid, headers = cfg
        response = requests.patch(
            url + "/rest/v1/strategy_lab_jobs",
            params={"id": "eq." + str(job_id), "account_id": "eq." + aid, "user_id": "eq." + uid},
            json=payload, headers=dict(headers, Prefer="return=minimal"), timeout=15)
        response.raise_for_status()

    def _lab_job_claim(s):
        cfg = s._sb_cfg()
        if not cfg: return None
        url, key, uid, aid, headers = cfg
        response = requests.get(url + "/rest/v1/strategy_lab_jobs",
            params={"select":"id,action,symbol,strategy,payload", "account_id":"eq."+aid,
                    "user_id":"eq."+uid, "status":"eq.queued", "order":"requested_at.asc", "limit":"1"},
            headers=headers, timeout=10)
        response.raise_for_status()
        rows = response.json()
        if not rows: return None
        job = rows[0]
        claimed = requests.patch(url + "/rest/v1/strategy_lab_jobs",
            params={"id":"eq."+str(job["id"]), "account_id":"eq."+aid,
                    "user_id":"eq."+uid, "status":"eq.queued"},
            json={"status":"running","progress":1,"started_at":datetime.now(timezone.utc).isoformat()},
            headers=dict(headers, Prefer="return=representation"), timeout=10)
        claimed.raise_for_status()
        if not claimed.json(): return None
        return job

    def _lab_json_safe(s, value):
        if isinstance(value, dict): return {str(k):s._lab_json_safe(v) for k,v in value.items()}
        if isinstance(value, (list, tuple)): return [s._lab_json_safe(v) for v in value]
        if isinstance(value, (np.integer,)): return int(value)
        if isinstance(value, (np.floating, float)):
            v = float(value)
            return v if math.isfinite(v) else None
        if isinstance(value, (np.bool_,)): return bool(value)
        if isinstance(value, (str, int, bool)) or value is None: return value
        return str(value)

    def _lab_apply_params(s, sym, strat, params):
        if not isinstance(params, dict) or not params: raise ValueError("Aucun parametre a appliquer")
        valid = validate_proposal_params(strat, params)
        if valid is None or not valid: raise ValueError("Parametres invalides pour cette strategie")
        sid = next((k for k,v in STRATEGY_IDS.items() if v == strat), None)
        if sid is None: raise ValueError("Strategie inconnue")
        E = s.engines.get(sym)
        has_live = any(x.get("sym") == sym and int(x.get("strat",0) or 0) == sid for x in s.live.values())
        has_sim = bool(E is not None and any(
            getattr(getattr(x,"sig",None),"strat",None) == sid for x in getattr(E,"openSims",[])))
        has_wick = bool(strat == "wick" and E is not None and E.wk.inTrade)
        if has_live or has_sim or has_wick:
            raise RuntimeError("Application bloquee : une position %s %s est encore ouverte" % (sym,strat))
        cfg = s._sb_cfg()
        if not cfg: raise RuntimeError("Supabase non configure pour ce compte MT5")
        url,key,uid,aid,headers = cfg
        old = requests.get(url + "/rest/v1/strategy_parameter_sets",
            params={"select":"version","account_id":"eq."+aid,"symbol":"eq."+sym,"strategy":"eq."+strat,"limit":"1"},
            headers=headers, timeout=10)
        old.raise_for_status()
        version = int(old.json()[0].get("version",0))+1 if old.json() else 1
        row = {"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,"params":valid,
               "version":version,"updated_at":datetime.now(timezone.utc).isoformat()}
        saved = requests.post(url + "/rest/v1/strategy_parameter_sets?on_conflict=account_id,symbol,strategy",
            json=row, headers=dict(headers,Prefer="resolution=merge-duplicates,return=minimal"), timeout=15)
        saved.raise_for_status()
        # Persist centrally first. If the local state write is interrupted, the
        # normal remote-parameter poll will restore the committed version.
        set_strategy_params(s.strategy_params, sym, strat, valid)
        s.save_state()
        s.refresh_engine_cfgs()
        event = {"account_id":aid,"user_id":uid,"symbol":sym,"strategy":strat,
                 "event_type":"OPTIMIZER_APPLIED","title":"Strategy Lab mobile · paramètres appliqués",
                 "message":"Paramètres validés par Python et actifs pour les prochains signaux uniquement.",
                 "metadata":{"params":valid,"version":version},
                 "dedupe_key":"mobile-lab-applied|%s|%s|%s"%(sym,strat,version)}
        try:
            requests.post(url + "/rest/v1/strategy_events", json=event,
                headers=dict(headers,Prefer="return=minimal"), timeout=10).raise_for_status()
        except Exception as ex:
            s.log("Journal Strategy Lab indisponible après application : %s"%str(ex)[:120])
        return {"params":valid,"version":version,"applied":True}

    def _run_strategy_lab_job(s, job):
        job_id = job["id"]
        try:
            payload = job.get("payload") if isinstance(job.get("payload"),dict) else {}
            action = str(job.get("action","")).upper()
            sym = str(job.get("symbol","")).upper()
            strat = str(job.get("strategy",""))
            sid = next((k for k,v in STRATEGY_IDS.items() if v == strat), None)
            if action in ("SCORE_WHATIF","PARAM_WHATIF","APPLY_PARAMS","GET_PARAMS") and (not sym or sid is None):
                raise ValueError("Paire ou strategie invalide")
            if action == "GET_PARAMS":
                effective, overrides = s.lab_effective_params(sym,sid)
                result = {"pair":sym,"strategy":strat,"params_used":effective,"overrides":overrides}
            elif action == "SCORE_WHATIF":
                s._lab_job_patch(job_id,{"progress":10})
                effective, overrides = s.lab_effective_params(sym,sid)
                thresholds = payload.get("thresholds")
                results = s.whatif_score_sweep(sym,sid,thresholds=thresholds)
                result = {"pair":sym,"strategy":strat,"results":results,
                          "params_used":effective,"overrides":overrides}
            elif action == "PARAM_WHATIF":
                s._lab_job_patch(job_id,{"progress":5})
                passes = max(1,min(4,int(payload.get("passes",2))))
                train_frac = max(0.55,min(0.85,float(payload.get("train_frac",0.70))))
                max_evals = max(10,min(300,int(payload.get("max_evals",150))))
                result = s.whatif_param_sweep(sym,sid,passes=passes,train_frac=train_frac,
                    min_train=max(5,min(100,int(payload.get("min_train",20)))),
                    min_test=max(3,min(50,int(payload.get("min_test",8)))),
                    max_evals=max_evals)
                result["params_used"] = s.lab_effective_params(sym,sid)[0]
            elif action in ("HISTORY_LOAD","HISTORY_RECALCULATE"):
                days = max(30,min(730,int(payload.get("days",365))))
                configured = [x.strip().upper() for x in str(s.C.symbols).split(",") if x.strip()]
                requested = payload.get("symbols")
                symbols = [str(x).upper() for x in requested if str(x).strip()] if isinstance(requested,list) else configured
                symbols = list(dict.fromkeys(symbols))
                if not symbols: raise ValueError("Aucune paire configuree dans le bot")
                monthly = {}; grouped = {}; pair_results = {}; errors = []
                for index, symbol in enumerate(symbols):
                    try:
                        s.backtest(symbol,days=days)
                        rows = [r for r in s.backtest_history.get(symbol,[]) if int(r.get("stat",0) or 0)!=0]
                        pair_results[symbol] = {"trades":len(rows),"net_r":stats(rows).get("net",0.0)}
                        for strategy_id,strategy_name in STRATEGY_IDS.items():
                            subset = [r for r in rows if int(r.get("strat",0) or 0)==strategy_id]
                            grouped[symbol+"|"+strategy_name] = s._lab_json_safe(stats(subset))
                            for trade in subset:
                                close = int(trade.get("close") or trade.get("open") or 0)
                                if close <= 0: continue
                                month_key = datetime.fromtimestamp(close,timezone.utc).strftime("%Y-%m")
                                key = month_key+"|"+symbol+"|"+strategy_name
                                monthly.setdefault(key,[]).append(trade)
                    except Exception as ex:
                        errors.append(symbol+": "+str(ex)[:160])
                    s._lab_job_patch(job_id,{"progress":int((index+1)*90/max(1,len(symbols)))})
                monthly_rows = []
                for key, trades in monthly.items():
                    month_key,symbol,strategy_name = key.split("|",2)
                    m = stats(trades)
                    monthly_rows.append({"month":month_key,"symbol":symbol,"strategy":strategy_name,
                        "trades":m.get("n",len(trades)),"wins":m.get("w",0),"be":m.get("be",0),
                        "losses":m.get("l",0),"net_r":m.get("net",0.0),"max_dd_r":m.get("dd",0.0),
                        "profit_factor":m.get("pf")})
                all_rows = [r for rows in s.backtest_history.values() for r in rows
                            if int(r.get("stat",0) or 0)!=0]
                recent_trades = []
                rolling_metrics = {}
                now_epoch = int(datetime.now(timezone.utc).timestamp())
                for symbol in symbols:
                    symbol_rows = s.backtest_history.get(symbol, [])
                    for strategy_id, strategy_name in STRATEGY_IDS.items():
                        subset = [trade for trade in symbol_rows if int(trade.get("strat",0) or 0)==strategy_id
                                  and int(trade.get("stat",0) or 0)!=0]
                        roll = {}
                        for period in (3,6,12):
                            cutoff = now_epoch - period*31*86400
                            period_rows = [trade for trade in subset
                                           if int(trade.get("close") or 0)>=cutoff]
                            roll[str(period)] = s._lab_json_safe(stats(period_rows))
                        rolling_metrics[symbol+"|"+strategy_name] = roll
                        for trade in subset:
                            close = int(trade.get("close") or 0)
                            recent_trades.append({
                                "symbol":symbol,"strategy":strategy_name,
                                "side":"BUY" if int(trade.get("side",1))>0 else "SELL",
                                "close_time":datetime.fromtimestamp(close,timezone.utc).isoformat() if close>0 else None,
                                "status":"WIN" if float(trade.get("R",0.0))>0 else "LOSS" if float(trade.get("R",0.0))<0 else "BE",
                                "net_r":float(trade.get("R",0.0)),
                                "entry":trade.get("entry"),"sl":trade.get("sl"),"tp":trade.get("tp"),
                                "score":trade.get("score")})
                recent_trades.sort(key=lambda trade:trade.get("close_time") or "",reverse=True)
                result = {"days":days,"symbols":symbols,"pair_metrics":pair_results,
                          "strategy_metrics":grouped,"rolling_metrics":rolling_metrics,
                          "monthly":monthly_rows,"recent_trades":recent_trades[:300],
                          "overall":s._lab_json_safe(stats(all_rows)),"errors":errors,
                          "completed_pairs":len(pair_results)}
            elif action == "APPLY_PARAMS":
                result = s._lab_apply_params(sym,strat,payload.get("params"))
            else:
                raise ValueError("Commande Strategy Lab non prise en charge : "+action)
            s._lab_job_patch(job_id,{"status":"completed","progress":100,
                "result":s._lab_json_safe(result),"finished_at":datetime.now(timezone.utc).isoformat(),"error":None})
            s.log("Strategy Lab mobile : %s termine (%s %s)."%(action,sym,strat))
        except Exception as ex:
            message = str(ex)[:1000]
            try:
                s._lab_job_patch(job_id,{"status":"failed","progress":100,"error":message,
                    "finished_at":datetime.now(timezone.utc).isoformat()})
            except Exception as patch_ex:
                s.log("Strategy Lab mobile : impossible de publier l'echec du job %s : %s"%(job_id,str(patch_ex)[:120]))
            s.log("Strategy Lab mobile : job %s en echec : %s"%(job_id,message))
        finally:
            s.strategy_lab_job_busy = False

    def poll_strategy_lab_jobs(s):
        if s.strategy_lab_job_busy or mt5 is None: return
        thread = s.strategy_lab_job_thread
        if thread is not None and thread.is_alive(): return
        try:
            job = s._lab_job_claim()
            if not job: return
            s.strategy_lab_job_busy = True
            s.strategy_lab_job_thread = threading.Thread(
                target=s._run_strategy_lab_job,args=(job,),daemon=True)
            s.strategy_lab_job_thread.start()
        except Exception as ex:
            s.log("Strategy Lab mobile : lecture file impossible : %s"%str(ex)[:160])

    def run(s):
        C = s.C
        try:
            s.connect()
            # Charger les commandes AUTO/ON/OFF et les derniers parametres approuves avant le warm-up.
            s._apply_remote_strategy_controls()
            s.poll_optimizer_approvals()
            for sym in [x.strip() for x in C.symbols.split(",") if x.strip()]: s.get_engine(sym)
            s.fonda.refresh(); s.fonda.load_news()
            s.running = True
            s.log("Chargement de l'historique et warm-up du moteur...")
            for E in s.engines.values():
                if s.load_engine_data(E):
                    sigs = E.process_new(); s.handle(E, sigs, time.time()); st = stats(E.history_rows())
                    s.update_governor(E, bootstrap=True)
                    s.log("%s warm-up OK : %s" % (E.sym, stats_txt(st)))
                else:
                    s.log("Donnees indisponibles pour %s" % E.sym)
            s.started = True
            s.risk.startup_log(); s.risk.tick()
            s.optimizer_start()
            if C.tg_ev_start:
                s.tg("🤖 IMARA BOT ACTIF (%s) | %s | %s | execution %s | fonda %s" % (C.chart_tf, ",".join(s.engines), s.acct.server, "ON" if C.execute_trades else "OFF (signaux seuls)", "ON" if C.fonda_on else "OFF"))
            while s.running:
                try:
                    now = time.time()
                    if s.need_reset:
                        s.need_reset = False
                        for E in s.engines.values(): E.reset(); s.cur_open[E.sym] = 0
                    for E in s.engines.values():
                        r = mt5.copy_rates_from_pos(E.sym, tf_const(C.chart_tf), 0, 1)
                        if r is None or len(r) == 0: continue
                        cur = int(r[0]["time"])
                        if cur != s.cur_open.get(E.sym):
                            if s.load_engine_data(E):
                                had = s.cur_open.get(E.sym) is not None
                                sigs = E.process_new()
                                s.cur_open[E.sym] = cur
                                if had:
                                    s.handle(E, sigs, now)
                                    s.update_governor(E)
                                    if E.last_t:
                                        s.manage_wick_bar(E, len(E.T) - 1)
                                else:
                                    s.handle(E, sigs, now)
                                    s.update_governor(E, bootstrap=True)
                    s.remote_tick()
                    if time.time() - s.strategy_lab_poll_t >= 5:
                        s.strategy_lab_poll_t = time.time()
                        s.poll_strategy_lab_jobs()
                    s.optimizer_start()
                    if time.time() - s.strategy_control_poll_t >= 30:
                        s.strategy_control_poll_t = time.time()
                        s._apply_remote_strategy_controls()
                        s.poll_optimizer_approvals()
                    s.sync_pair_engines(); s.fonda.tick(); s.manage_live(); s.risk.tick(); s.sync.tick()
                except Exception as ex:
                    s.log("Erreur boucle: %s\n%s" % (ex, traceback.format_exc()))
                time.sleep(max(0.2, C.poll_seconds))
        except Exception as ex:
            s.log("ARRET: %s" % ex)
        finally:
            s.running = False; s.started = False
            try: mt5.shutdown()
            except Exception: pass
            s.log("Bot arrete.")

    def start(s):
        if s.thread and s.thread.is_alive(): return
        s.engines = {}; s.cur_open = {}
        s.thread = threading.Thread(target=s.run, daemon=True); s.thread.start()
    def stop(s):
        s.running = False

    # ---------- backtest ----------
    def backtest(s, sym, days=None):
        C = s.C
        if mt5 is None or not mt5.terminal_info():
            s.connect()
        E = Engine(s, sym)
        E.C = s.pair_cfg(sym); E.Cs = {sid: s.strat_cfg(sym, sid, E.C) for sid in STRATEGY_IDS}
        if not mt5.symbol_select(sym, True): raise RuntimeError("Symbole introuvable : %s" % sym)
        E.setup(mt5.symbol_info(sym), s.quote_rate(sym))
        if not s.load_backtest_engine_data(E, days=days): raise RuntimeError("Historique MT5 insuffisant pour le backtest")
        E.process_new()
        rows = [r for r in E.history_rows()]
        # Research history is independent of execution switches: OFF pairs/strategies remain analyzable.
        # Keep recalculated test results separate from the live engine state.
        # This lets the user compare parameter sets without resetting open/live tracking.
        s.backtest_history[sym] = [dict(r) for r in rows]
        st = stats(rows)
        df = pd.DataFrame(rows)
        if len(df):
            df["open"] = df["open"].apply(lambda x: ldt(x, C.dispTz).strftime("%Y-%m-%d %H:%M")); df["strat"] = df["strat"].map(STRAT_NAME)
            df.to_csv("imara_backtest_%s.csv" % sym, index=False)
        out = "BACKTEST %s (%d bougies %s) : %s" % (sym, len(E.T), C.chart_tf, stats_txt(st))
        for k in (1, 2, 3, 4):
            sub = [r for r in rows if r["strat"] == k]
            if sub: out += "\n  %-12s %s" % (STRAT_NAME[k], stats_txt(stats(sub)))
        s.log(out); return out

    def whatif_score_sweep(s, sym, sid, thresholds=None):
        """WHAT-IF isole : snapshot Bot prive, sans mutation de l'etat live."""
        if sid not in STRATEGY_IDS: raise ValueError("Strategie invalide")
        score_key = {1:"qualityM5", 2:"arMinScore", 3:"arMinScore", 4:"wk_iScoreMin"}[sid]
        if thresholds is None: thresholds = [50,55,60,65,70,75,80,85,90,95]
        thresholds = sorted(set(int(x) for x in thresholds if 0 <= int(x) <= 100))
        if not thresholds: raise ValueError("Aucun seuil valide")
        sym = str(sym).upper()
        lab_bot = Bot(copy.deepcopy(s.C), lambda _msg: None)
        lab_bot.strategy_params = copy.deepcopy(s.strategy_params)
        lab_bot.strategy_switches = copy.deepcopy(s.strategy_switches)
        lab_bot.live = {}; lab_bot.executed = set(); lab_bot.engines = {}; lab_bot.backtest_history = {}
        lab_bot.acct = copy.copy(s.acct) if s.acct is not None else None
        pair_switches = lab_bot.strategy_switches.setdefault(sym, {})
        for other_sid, other_name in STRATEGY_IDS.items():
            pair_switches[other_name] = (other_sid == sid)
        results = []
        for threshold in thresholds:
            bucket = strategy_param_bucket(lab_bot.strategy_params, sym, sid)
            if sid == 1:
                bucket["qualityM5"] = threshold; bucket["qualityM30"] = threshold
            else:
                bucket[score_key] = threshold
            lab_bot.backtest(sym)
            rows = [dict(r) for r in lab_bot.backtest_history.get(sym, [])
                    if int(r.get("strat",0) or 0) == sid]
            st = stats(rows)
            results.append(dict(pair=sym, strategy=STRATEGY_IDS[sid], threshold=threshold,
                trades=st["n"], wins=st["w"], be=st["be"], losses=st["l"], wr=st["wr"],
                net_r=st["net"], profit_factor=st["pf"], max_dd_r=st["dd"],
                recovery=st["recov"], expectancy=st["avg"]))
        results.sort(key=lambda x:(x["net_r"],x["expectancy"],
            x["profit_factor"] if not math.isnan(x["profit_factor"]) else -1), reverse=True)
        return results

    # ---------- STRATEGY LAB : params effectivement utilises ----------
    def lab_effective_params(s, sym, sid):
        """(valeurs effectives, overrides) de la strategie sid sur sym = ce que le what-if / le live utilisent REELLEMENT."""
        cfg = s.strat_cfg(str(sym).upper(), sid)
        keys = [x[1] for x in strategy_param_schema(sid)]
        eff = {k: cfg.v[k] for k in keys if k in cfg.v}
        pair = s.strategy_params.get(str(sym).upper(), {})
        ov = {}
        if isinstance(pair, dict) and isinstance(pair.get("by_strategy"), dict):
            b = pair["by_strategy"].get(STRATEGY_IDS[sid], {})
            if isinstance(b, dict): ov = dict(b)
        return eff, ov

    # ---------- STRATEGY LAB : optimisation multi-parametres (descente par coordonnees + validation hors-echantillon) ----------
    def whatif_param_sweep(s, sym, sid, grid=None, passes=2, train_frac=0.70, min_train=20, min_test=8,
                           max_evals=150, progress=None):
        """Teste plusieurs valeurs de CHAQUE parametre de la strategie (un a la fois, en gardant les meilleurs, 'passes' tours).
        Choix des valeurs sur la partie TRAIN (premiers train_frac des trades) ; la partie TEST (derniers trades) ne sert
        qu'a verifier. Snapshot prive : ne modifie NI l'etat live NI les parametres sauvegardes."""
        if sid not in STRATEGY_IDS: raise ValueError("Strategie invalide")
        sym = str(sym).upper()
        allowed = strategy_key_set(sid); defaults = Cfg().defaults
        grid = dict(grid or LAB_PARAM_GRIDS.get(sid, {}))
        skipped = [k for k in grid if k not in allowed or k not in defaults]
        grid = {k: list(v) for k, v in grid.items() if k in allowed and k in defaults}
        if not grid: raise ValueError("Aucun parametre optimisable pour cette strategie")
        lab_bot = Bot(copy.deepcopy(s.C), lambda _msg: None)
        lab_bot.strategy_params = copy.deepcopy(s.strategy_params)
        lab_bot.strategy_switches = copy.deepcopy(s.strategy_switches)
        lab_bot.live = {}; lab_bot.executed = set(); lab_bot.engines = {}; lab_bot.backtest_history = {}
        lab_bot.acct = copy.copy(s.acct) if s.acct is not None else None
        pair_switches = lab_bot.strategy_switches.setdefault(sym, {})
        for other_sid, other_name in STRATEGY_IDS.items():
            pair_switches[other_name] = (other_sid == sid)
        bucket = strategy_param_bucket(lab_bot.strategy_params, sym, sid)
        base_cfg = lab_bot.strat_cfg(sym, sid)
        cur = {k: base_cfg.v[k] for k in grid}
        state = {"cut": None}; cache = {}

        def compact(st):
            pf = st["pf"]
            return dict(trades=st["closed"], w=st["w"], be=st["be"], l=st["l"], wr=st["wr"], net_r=st["net"],
                        pf=(None if (pf != pf) else pf), max_dd_r=st["dd"], expectancy=st["avg"])

        def objective(st, min_n):
            if st["closed"] < min_n: return -1e6 + st["closed"]            # d'abord atteindre un echantillon minimal
            pf = st["pf"]; pf = 3.0 if (pf != pf) else min(pf, 3.0)
            return (st["net"] / (1.0 + st["dd"]) * pf) if st["net"] > 0 else st["net"]

        def run(params):
            key = tuple(sorted((k, repr(v)) for k, v in params.items()))
            if key in cache: return cache[key]
            for k, v in params.items(): bucket[k] = v
            lab_bot.backtest(sym)
            rows = [dict(r) for r in lab_bot.backtest_history.get(sym, [])
                    if int(r.get("strat", 0) or 0) == sid and r.get("cls") != "OPEN"]
            rows.sort(key=lambda r: int(r.get("open") or 0))
            if state["cut"] is None and len(rows) >= 4:
                t0 = int(rows[0]["open"]); t1 = int(rows[-1]["open"])
                state["cut"] = t0 + (t1 - t0) * float(train_frac)
            cut = state["cut"]
            tr = [r for r in rows if cut is None or int(r["open"]) < cut]
            te = [r for r in rows if cut is not None and int(r["open"]) >= cut]
            res = (stats(tr), stats(te)); cache[key] = res
            return res

        best = dict(cur); b_tr, b_te = run(best)
        if state["cut"] is None:
            return dict(pair=sym, strategy=STRATEGY_IDS[sid], status="too_few_trades", evals=1,
                        message="Moins de 4 trades avec les params actuels : assouplis d'abord le score / les filtres "
                                "(voir le what-if score), sinon pas assez de trades pour decouper train/test.",
                        baseline=dict(params=cur, train=compact(b_tr), test=compact(b_te)))
        base_tr, base_te = b_tr, b_te
        best_obj = objective(b_tr, min_train); evals = 1; tested = []
        total = max(1, sum(max(0, len(v) - 1) for v in grid.values()) * max(1, passes))
        for _p in range(max(1, passes)):
            improved = False
            for k, vals in grid.items():
                for v in vals:
                    if evals >= max_evals: break
                    v = _cast(defaults[k], v)
                    if repr(v) == repr(best[k]): continue
                    cand = dict(best); cand[k] = v
                    tr, te = run(cand); evals += 1
                    o = objective(tr, min_train)
                    tested.append(dict(param=k, value=v, train_trades=tr["closed"], train_net=tr["net"],
                                       test_trades=te["closed"], test_net=te["net"], objective=o))
                    if o > best_obj + 1e-9:
                        best, b_tr, b_te, best_obj = cand, tr, te, o; improved = True
                    if progress:
                        try: progress(evals, min(total, max_evals))
                        except Exception: pass
            if not improved or evals >= max_evals: break
        reasons = []
        if b_tr["closed"] < min_train: reasons.append("train : %d trades < %d" % (b_tr["closed"], min_train))
        if b_te["closed"] < min_test: reasons.append("test : %d trades < %d" % (b_te["closed"], min_test))
        if b_tr["net"] <= 0: reasons.append("train net <= 0")
        if b_te["net"] <= 0: reasons.append("test net <= 0 (hors-echantillon)")
        pf_te = b_te["pf"]
        if b_te["closed"] and not (pf_te != pf_te) and pf_te <= 1.0: reasons.append("test PF <= 1")
        changed = {k: v for k, v in best.items() if repr(v) != repr(cur[k])}
        return dict(pair=sym, strategy=STRATEGY_IDS[sid], status="ok", evals=evals, split_train_pct=int(train_frac * 100),
                    split_time=int(state["cut"]), skipped_keys=skipped, reliable=(not reasons), reasons=reasons,
                    baseline=dict(params=cur, train=compact(base_tr), test=compact(base_te)),
                    best=dict(params=best, changed=changed, train=compact(b_tr), test=compact(b_te), objective=best_obj),
                    tested=tested[-400:])

def run_gui(C):
    import tkinter as tk
    from tkinter import ttk, scrolledtext, messagebox
    logq = queue.Queue()
    def log(m): logq.put("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), m))
    bot = Bot(C, log)
    root = tk.Tk(); root.title("IMARA CAPITAL - Bot Python"); root.geometry("1280x800")
    NAVY, GOLD = "#0B1F3A", "#D4AF37"
    st = ttk.Style(); st.theme_use("clam")
    st.configure("TNotebook", background=NAVY); st.configure("TFrame", background="#101826")
    st.configure("TLabel", background="#101826", foreground="white"); st.configure("TCheckbutton", background="#101826", foreground="white")
    st.configure("TButton", background=GOLD, foreground="black")
    top = tk.Frame(root, bg=NAVY); top.pack(fill="x")
    tk.Label(top, text="IMARA CAPITAL  |  EMA Pullback + Asian Range + Wick Impulse", bg=NAVY, fg=GOLD, font=("Segoe UI", 13, "bold")).pack(side="left", padx=10, pady=6)
    nb = ttk.Notebook(root); nb.pack(fill="both", expand=True)

    # --- dashboard ---
    dash = ttk.Frame(nb); nb.add(dash, text="Dashboard")
    btns = ttk.Frame(dash); btns.pack(fill="x", padx=8, pady=6)
    def apply_save():
        C.save(); bot.refresh_engine_cfgs(sync_global=True); log("Parametres sauvegardes (%s) et appliques aux moteurs ; historique recalcule a la prochaine bougie." % PARAMS_FILE)
    def reset_hist():
        bot.need_reset = True; log("Historique / etat du moteur recalcules a la prochaine bougie (positions live non touchees).")
    def do_bt():
        def _t():
            try:
                if mt5 is None: log("MetaTrader5 absent"); return
                if not mt5.terminal_info(): bot.connect()
                for sym in [x.strip() for x in C.symbols.split(",") if x.strip()]: bot.backtest(sym)
            except Exception as ex: log("Backtest: %s" % ex)
        threading.Thread(target=_t, daemon=True).start()
    for txt, cmd in (("▶ DEMARRER", bot.start), ("■ STOP", bot.stop), ("Sauvegarder les parametres", apply_save), ("Recalculer l'historique", reset_hist), ("Backtest (historique MT5)", do_bt)):
        ttk.Button(btns, text=txt, command=cmd).pack(side="left", padx=4)
    dtxt = tk.Text(dash, bg="#101826", fg="white", font=("Consolas", 10), height=30, borderwidth=0); dtxt.pack(fill="both", expand=True, padx=8, pady=4)

    # --- historique ---
    hf = ttk.Frame(nb); nb.add(hf, text="Historique")
    hbar = ttk.Frame(hf); hbar.pack(fill="x", padx=6, pady=(6, 2))
    ttk.Label(hbar, text="Periode :").pack(side="left")
    hist_period = tk.StringVar(value="24 mois")
    hist_period_cb = ttk.Combobox(hbar, textvariable=hist_period,
        values=["1 mois", "3 mois", "6 mois", "12 mois", "24 mois"], state="readonly", width=10)
    hist_period_cb.pack(side="left", padx=5)
    ttk.Label(hbar, text="Mois recap :").pack(side="left", padx=(12, 2))
    hist_month = tk.StringVar(value="Tous les mois")
    hist_month_cb = ttk.Combobox(hbar, textvariable=hist_month,
        values=["Tous les mois"], state="readonly", width=12)
    hist_month_cb.pack(side="left", padx=4)
    hist_load_status = ttk.Label(hbar, text="Historique local ; charge le replay MT5 pour obtenir la periode complete.")
    hist_load_status.pack(side="left", padx=10)

    # Dark, high-contrast KPI cards.
    hist_style = ttk.Style(root)
    hist_style.configure("HistKPI.TFrame", background="#172536")
    hist_style.configure("HistKPIName.TLabel", background="#172536", foreground="#AAB8C8", font=("Segoe UI", 8, "bold"))
    hist_style.configure("HistKPIValue.TLabel", background="#172536", foreground="#FFFFFF", font=("Segoe UI", 14, "bold"))
    hist_style.configure("Hist.Treeview", background="#172536", fieldbackground="#172536",
                         foreground="#FFFFFF", rowheight=23, font=("Segoe UI", 9))
    hist_style.configure("Hist.Treeview.Heading", background="#263449", foreground="#FFFFFF",
                         font=("Segoe UI", 9, "bold"))
    kpi_frame = ttk.Frame(hf); kpi_frame.pack(fill="x", padx=6, pady=(4, 2))
    kpi_vars = [tk.StringVar(value="—") for _ in range(6)]
    kpi_labels = []
    kpi_names = ["NET R", "PROFIT FACTOR", "MAX DD R", "RECOVERY", "TRADES", "WIN RATE"]
    for name, var in zip(kpi_names, kpi_vars):
        cell = ttk.Frame(kpi_frame, style="HistKPI.TFrame")
        cell.pack(side="left", fill="x", expand=True, padx=2)
        ttk.Label(cell, text=name, style="HistKPIName.TLabel").pack(anchor="w", padx=8, pady=(5, 0))
        value_label = ttk.Label(cell, textvariable=var, style="HistKPIValue.TLabel")
        value_label.pack(anchor="w", padx=8, pady=(0, 5))
        kpi_labels.append(value_label)

    ttk.Label(hf, text="GOVERNOR — PERFORMANCE GLISSANTE 3 / 6 / 12 MOIS · INDICATIF").pack(anchor="w", padx=8, pady=(5, 0))
    gov_cols = ("groupe", "n3", "r3", "n6", "r6", "n12", "r12", "pf12", "dd12", "etat", "raison")
    gov_tree = ttk.Treeview(hf, columns=gov_cols, show="headings", height=5, style="Hist.Treeview")
    for c_, w_ in zip(gov_cols, (190, 45, 65, 45, 65, 50, 70, 55, 65, 95, 250)):
        gov_tree.heading(c_, text=c_); gov_tree.column(c_, width=w_, anchor="w" if c_ in ("groupe", "raison") else "center")
    gov_tree.tag_configure("watch", background="#55451b", foreground="#FFFFFF")
    gov_tree.tag_configure("on", background="#17402a", foreground="#FFFFFF")
    gov_tree.tag_configure("review", background="#263449", foreground="#FFFFFF")
    gov_tree.tag_configure("sample", background="#343434", foreground="#FFFFFF")
    gov_tree.pack(fill="x", padx=6, pady=(2, 4))

    ttk.Label(hf, text="HEATMAP MENSUELLE — Net R par paire × stratégie · 24 mois").pack(anchor="w", padx=8, pady=(4, 0))
    heat_frame = ttk.Frame(hf); heat_frame.pack(fill="x", padx=6, pady=(1, 4))
    heat_canvas = tk.Canvas(heat_frame, height=190, background="#101B2A", highlightthickness=0)
    heat_xscroll = ttk.Scrollbar(heat_frame, orient="horizontal", command=heat_canvas.xview)
    heat_yscroll = ttk.Scrollbar(heat_frame, orient="vertical", command=heat_canvas.yview)
    heat_canvas.configure(xscrollcommand=heat_xscroll.set, yscrollcommand=heat_yscroll.set)
    heat_canvas.grid(row=0, column=0, sticky="nsew")
    heat_yscroll.grid(row=0, column=1, sticky="ns")
    heat_xscroll.grid(row=1, column=0, sticky="ew")
    heat_frame.grid_columnconfigure(0, weight=1)
    heat_frame.grid_rowconfigure(0, weight=1)

    # Seasonal Governor remains available as a secondary, collapsed advisory panel.
    seasonal_panel = ttk.Frame(hf)
    seasonal_open = tk.BooleanVar(value=False)
    def toggle_seasonal():
        if seasonal_open.get():
            seasonal_panel.pack_forget()
            seasonal_open.set(False)
            seasonal_toggle.configure(text="＋ Governor saisonnier (indicatif)")
        else:
            seasonal_panel.pack(fill="x", padx=6, pady=(2, 4), after=gov_tree)
            seasonal_open.set(True)
            seasonal_toggle.configure(text="－ Governor saisonnier (indicatif)")
    seasonal_toggle = ttk.Button(hf, text="＋ Governor saisonnier (indicatif)", command=toggle_seasonal)
    seasonal_toggle.pack(anchor="w", padx=8, pady=(3, 0))
    seasonal_bar = ttk.Frame(seasonal_panel); seasonal_bar.pack(fill="x", padx=2, pady=(2, 0))
    ttk.Label(seasonal_bar, text="Mois cible :").pack(side="left")
    seasonal_month = tk.StringVar(value=datetime.now().strftime("%m"))
    seasonal_month_cb = ttk.Combobox(seasonal_bar, textvariable=seasonal_month,
        values=["%02d" % i for i in range(1, 13)], state="readonly", width=4)
    seasonal_month_cb.pack(side="left", padx=4)
    ttk.Label(seasonal_bar, text="Analyse historique indicative · validation manuelle obligatoire").pack(side="left", padx=8)
    seasonal_cols = ("groupe", "annees", "trades", "Net R", "MaxDD R", "PF", "suggestion", "risque")
    seasonal_tree = ttk.Treeview(seasonal_panel, columns=seasonal_cols, show="headings", height=4, style="Hist.Treeview")
    for c_, w_ in zip(seasonal_cols, (190, 80, 60, 70, 80, 60, 130, 65)):
        seasonal_tree.heading(c_, text=c_); seasonal_tree.column(c_, width=w_, anchor="center" if c_ != "groupe" else "w")
    seasonal_tree.tag_configure("watch", background="#55451b")
    seasonal_tree.tag_configure("ok", background="#17402a")
    seasonal_tree.tag_configure("sample", background="#263449")
    seasonal_tree.pack(fill="x", padx=2, pady=(2, 4))

    cols = ("id", "sym", "strat", "open", "close", "side", "result", "cls", "R", "score", "entry", "sl")
    tree = ttk.Treeview(hf, columns=cols, show="headings", height=14, style="Hist.Treeview")
    for c_, w_ in zip(cols, (40, 80, 100, 130, 130, 60, 220, 45, 60, 60, 90, 90)):
        tree.heading(c_, text=c_); tree.column(c_, width=w_, anchor="center")
    tree.tag_configure("win", background="#17402a", foreground="#FFFFFF"); tree.tag_configure("loss", background="#4a1d1d", foreground="#FFFFFF"); tree.tag_configure("be", background="#1d3350", foreground="#FFFFFF"); tree.tag_configure("open", background="#3a3a3a", foreground="#FFFFFF")
    tree.pack(fill="both", expand=True, padx=6, pady=(6, 2))
    hstat = ttk.Label(hf, text=""); hstat.pack(fill="x", padx=6)

    # --- recap par strategie / par paire / paire x strategie ---
    rbar = ttk.Frame(hf); rbar.pack(fill="x", padx=6, pady=(8, 0))
    ttk.Label(rbar, text="Recap :").pack(side="left")
    recap_mode = tk.StringVar(value="Par strategie")
    recap_cb = ttk.Combobox(rbar, textvariable=recap_mode, values=["Par strategie", "Par paire", "Paire x strategie"], state="readonly", width=20)
    recap_cb.pack(side="left", padx=6)
    rcols = ("groupe", "n", "W", "BE", "L", "WR% (hors BE)", "WR% (avec BE)", "Net R", "R/trade", "PF", "MaxDD R", "Recovery", "Serie L max", "Moy W", "Moy L")
    rtree = ttk.Treeview(hf, columns=rcols, show="headings", height=10, style="Hist.Treeview")
    for c_, w_ in zip(rcols, (210, 50, 50, 50, 50, 100, 100, 75, 70, 60, 80, 80, 80, 65, 65)):
        rtree.heading(c_, text=c_); rtree.column(c_, width=w_, anchor="center" if c_ != "groupe" else "w")
    rtree.tag_configure("pos", background="#17402a", foreground="#FFFFFF"); rtree.tag_configure("neg", background="#4a1d1d", foreground="#FFFFFF"); rtree.tag_configure("tot", background="#3a3a3a", foreground="#FFFFFF")
    rtree.pack(fill="x", padx=6, pady=(4, 6))

    # Performance mensuelle : total + detail paire x strategie pour chaque mois.
    ttk.Label(hf, text="PERFORMANCES MENSUELLES — Net R, MaxDD et Recovery").pack(anchor="w", padx=8, pady=(4, 0))
    mcols = ("mois", "groupe", "trades", "W", "BE", "L", "Net R", "MaxDD R", "Recovery", "PF")
    mtree = ttk.Treeview(hf, columns=mcols, show="headings", height=8, style="Hist.Treeview")
    for c_, w_ in zip(mcols, (85, 210, 65, 45, 45, 45, 75, 85, 85, 65)):
        mtree.heading(c_, text=c_); mtree.column(c_, width=w_, anchor="center" if c_ != "groupe" else "w")
    mtree.tag_configure("pos", background="#17402a", foreground="#FFFFFF"); mtree.tag_configure("neg", background="#4a1d1d", foreground="#FFFFFF"); mtree.tag_configure("tot", background="#3a3a3a", foreground="#FFFFFF")
    mtree.pack(fill="x", padx=6, pady=(2, 6))

    def load_history_period():
        if bot.lab_busy or bot.optimizer_busy:
            messagebox.showinfo("Historique", "Une optimisation est en cours. Reessaie apres sa fin.")
            return
        days = {"1 mois": 30, "3 mois": 90, "6 mois": 183, "12 mois": 365, "24 mois": 730}.get(hist_period.get(), 730)
        symbols = sorted(set(x.strip().upper() for x in str(C.symbols).split(",") if x.strip()) | set(bot.strategy_switches.keys()) | set(bot.engines.keys()) | set(bot.backtest_history.keys()))
        if not symbols:
            messagebox.showwarning("Historique", "Aucune paire configuree.")
            return
        hist_load_status.config(text="Chargement MT5 : %d mois / %d paires..." % (max(1, round(days / 30)), len(symbols)))
        def _worker():
            done, errors = [], []
            try:
                for sym in symbols:
                    try:
                        bot.backtest(sym, days=days)
                        done.append(sym)
                    except Exception as ex:
                        errors.append("%s: %s" % (sym, str(ex)[:100]))
                def _show():
                    refresh_hist()
                    msg = "Historique %d jours charge pour %d/%d paires." % (days, len(done), len(symbols))
                    if errors: msg += " Erreurs: " + " | ".join(errors[:3])
                    hist_load_status.config(text=msg)
                root.after(0, _show)
            except Exception as ex:
                root.after(0, lambda: hist_load_status.config(text="Erreur historique: %s" % str(ex)[:180]))
        threading.Thread(target=_worker, daemon=True).start()

    ttk.Button(hbar, text="CHARGER L'HISTORIQUE", command=load_history_period).pack(side="left", padx=6)
    hist_period_cb.bind("<<ComboboxSelected>>", lambda _e: load_history_period())

    def recalculate_history_all():
        """Rejoue toutes les paires configurees avec les parametres et switches actuels."""
        if bot.lab_busy or bot.optimizer_busy:
            messagebox.showinfo("Historique", "Une optimisation est en cours. Reessaie apres sa fin.")
            return
        configured = [x.strip().upper() for x in str(C.symbols).split(",") if x.strip()]
        symbols = sorted(set(configured) | set(bot.strategy_switches.keys()) | set(bot.engines.keys()) | set(bot.backtest_history.keys()))
        if not symbols:
            messagebox.showwarning("Historique", "Aucune paire configuree.")
            return
        days = {"1 mois": 30, "3 mois": 90, "6 mois": 183, "12 mois": 365, "24 mois": 730}.get(hist_period.get(), 730)
        hist_load_status.config(text="Recalcul complet : %d jours / %d paires..." % (days, len(symbols)))
        def _worker_recalc():
            done, errors = [], []
            for sym in symbols:
                try:
                    bot.backtest(sym, days=days)
                    done.append(sym)
                except Exception as ex:
                    errors.append("%s: %s" % (sym, str(ex)[:100]))
            def _show_recalc():
                refresh_hist()
                msg = "Historique recalcule : %d/%d paires, %d jours." % (len(done), len(symbols), days)
                if errors: msg += " Erreurs: " + " | ".join(errors[:4])
                hist_load_status.config(text=msg)
            root.after(0, _show_recalc)
        threading.Thread(target=_worker_recalc, daemon=True).start()

    ttk.Button(hbar, text="RECALCULER L'HISTORIQUE", command=recalculate_history_all).pack(side="left", padx=6)

    # --- Strategy Lab : optimisation des seuils de score par paire x strategie ---
    lab = ttk.Frame(nb); nb.add(lab, text="Strategy Lab")
    labbar = ttk.Frame(lab); labbar.pack(fill="x", padx=8, pady=8)
    ttk.Label(labbar, text="Paire").pack(side="left")
    lab_pair = tk.StringVar(value="EURUSD")
    lab_pairs = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"]
    lab_pair_cb = ttk.Combobox(labbar, textvariable=lab_pair, values=lab_pairs, state="readonly", width=12)
    lab_pair_cb.pack(side="left", padx=5)
    ttk.Label(labbar, text="Strategie").pack(side="left", padx=(12, 0))
    lab_strat = tk.StringVar(value="Asian Reintegration")
    lab_strat_names = ["EMA Pullback", "Asian Reintegration", "Asian Breakout", "Wick Impulse"]
    lab_strat_cb = ttk.Combobox(labbar, textvariable=lab_strat, values=lab_strat_names, state="readonly", width=22)
    lab_strat_cb.pack(side="left", padx=5)
    # Shadow controls : separate raw signal audit and live-configuration simulation.
    shadow_bar = ttk.Frame(lab); shadow_bar.pack(fill="x", padx=8, pady=(0, 6))
    shadow_raw_var = tk.BooleanVar(value=bool(getattr(C, "shadow_raw_on", True)))
    shadow_live_var = tk.BooleanVar(value=bool(getattr(C, "shadow_live_on", True)))
    shadow_status = ttk.Label(shadow_bar, text="Shadow Raw = signaux bruts | Shadow Live = simulations avec parametres actifs")
    def set_shadow_modes():
        C.set("shadow_raw_on", bool(shadow_raw_var.get()))
        C.set("shadow_live_on", bool(shadow_live_var.get()))
        C.save()
        log("Shadow modes : Raw %s | Live %s (aucun ordre reel genere par les shadows)." %
            ("ON" if shadow_raw_var.get() else "OFF", "ON" if shadow_live_var.get() else "OFF"))
        refresh_shadow_status()
    ttk.Checkbutton(shadow_bar, text="SHADOW RAW", variable=shadow_raw_var, command=set_shadow_modes).pack(side="left", padx=(0, 8))
    ttk.Checkbutton(shadow_bar, text="SHADOW LIVE", variable=shadow_live_var, command=set_shadow_modes).pack(side="left", padx=(0, 12))
    shadow_status.pack(side="left", fill="x", expand=True)

    shadow_cols = ("mode", "date", "pair", "strategy", "side", "score", "result", "net_r")
    shadow_tree = ttk.Treeview(lab, columns=shadow_cols, show="headings", height=7)
    for c_, w_ in zip(shadow_cols, (115, 135, 80, 125, 65, 65, 160, 70)):
        shadow_tree.heading(c_, text=c_.upper()); shadow_tree.column(c_, width=w_, anchor="center")
    shadow_tree.pack(fill="x", padx=8, pady=(0, 6))

    def refresh_shadow_status():
        raw_path = os.path.join(BASE_DIR, "imara_shadow_raw.jsonl")
        live_path = os.path.join(BASE_DIR, "imara_shadow_live.jsonl")
        def count_lines(path):
            try:
                with open(path, "r", encoding="utf-8") as fh: return sum(1 for _ in fh)
            except OSError: return 0
        shadow_status.config(text="Raw %s · %d signaux | Live %s · %d trades simules | Aucun ordre shadow" % (
            "ON" if shadow_raw_var.get() else "OFF", count_lines(raw_path),
            "ON" if shadow_live_var.get() else "OFF", count_lines(live_path)))
        shadow_tree.delete(*shadow_tree.get_children())
        items = []
        for path, mode in ((raw_path, "RAW"), (live_path, "LIVE")):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    for line in fh.readlines()[-100:]:
                        try:
                            r = json.loads(line)
                            ts = int(r.get("time") or r.get("open") or 0)
                            sid = int(r.get("strategy") or r.get("strat") or 0)
                            side = int(r.get("side", 1))
                            items.append((ts, mode, r, sid, side))
                        except Exception: pass
            except OSError: pass
        for ts, mode, r, sid, side in sorted(items, key=lambda x:x[0], reverse=True)[:100]:
            date_txt = ldt(ts, C.dispTz).strftime("%Y-%m-%d %H:%M") if ts else "-"
            strategy = STRAT_NAME.get(sid, str(sid))
            result = r.get("why", r.get("status", "SIGNAL"))
            net = r.get("R", r.get("net_R", ""))
            shadow_tree.insert("", "end", values=(mode, date_txt, r.get("sym", r.get("symbol", "-")), strategy,
                "BUY" if side > 0 else "SELL", f2(r.get("score", 0)), str(result)[:35], f2(net) if isinstance(net, (int,float)) else net))

    ttk.Button(shadow_bar, text="ACTUALISER SHADOW", command=refresh_shadow_status).pack(side="right")
    root.after(1500, refresh_shadow_status)
    lab_status = ttk.Label(lab, text="Choisis une paire et une strategie, puis lance la simulation. Les reglages actifs ne sont pas modifies.")
    lab_status.pack(fill="x", padx=8, pady=(0, 5))
    lab_summary = ttk.Frame(lab)
    lab_summary.pack(fill="x", padx=8, pady=4)
    lab_best = ttk.Label(lab_summary, text="MEILLEUR SCENARIO : --", font=("Segoe UI", 10, "bold"))
    lab_best.pack(side="left", padx=(0, 24))
    lab_count = ttk.Label(lab_summary, text="SCENARIOS : 0")
    lab_count.pack(side="left", padx=8)
    lab_params_box = scrolledtext.ScrolledText(lab, height=13, bg="#0b0f17", fg="#cfe3ff", font=("Consolas", 9))
    lab_params_box.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
    lab_opt = {}
    def lab_put(text):
        lab_params_box.config(state="normal"); lab_params_box.delete("1.0", "end")
        lab_params_box.insert("end", text); lab_params_box.config(state="normal")
    def lab_params_txt(sym, sid, title="PARAMETRES UTILISES PAR LE WHAT-IF"):
        eff, ov = bot.lab_effective_params(sym, sid)
        L = ["%s  |  %s | %s" % (title, sym, STRATEGY_IDS[sid]),
             "(● = override paire x strategie ; sinon valeur globale. Seul le SEUIL DE SCORE varie dans le what-if score.)"]
        for k, v in eff.items(): L.append("  %s %-18s = %s" % ("●" if k in ov else " ", k, v))
        return "\n".join(L)
    lab_tree_frame = ttk.Frame(lab)
    lab_tree_frame.pack(fill="both", expand=True, padx=8, pady=6)
    lab_cols = ("threshold", "trades", "wins", "be", "losses", "wr", "net", "pf", "dd", "recovery", "expectancy")
    lab_tree = ttk.Treeview(lab_tree_frame, columns=lab_cols, show="headings", height=18)
    lab_headers = {"threshold":"Seuil score", "trades":"Trades", "wins":"W", "be":"BE", "losses":"L",
                   "wr":"Win rate", "net":"Net R", "pf":"Profit factor", "dd":"Max DD (R)",
                   "recovery":"Recovery", "expectancy":"Esperance (R)"}
    lab_widths = {"threshold":90, "trades":70, "wins":55, "be":55, "losses":55, "wr":90,
                  "net":90, "pf":100, "dd":100, "recovery":100, "expectancy":110}
    for c in lab_cols:
        lab_tree.heading(c, text=lab_headers[c])
        lab_tree.column(c, width=lab_widths[c], anchor="center")
    lab_tree.tag_configure("best", background="#1c5738", foreground="white")
    lab_tree.tag_configure("positive", background="#173b2a", foreground="white")
    lab_tree.tag_configure("negative", background="#4a2428", foreground="white")
    lab_tree.pack(side="left", fill="both", expand=True)
    lab_scroll = ttk.Scrollbar(lab_tree_frame, orient="vertical", command=lab_tree.yview)
    lab_tree.configure(yscrollcommand=lab_scroll.set)
    lab_scroll.pack(side="right", fill="y")

    def run_score_lab():
        if bot.lab_busy:
            messagebox.showinfo("Strategy Lab", "Un WHAT-IF est deja en cours.")
            return
        sym = lab_pair.get().strip().upper()
        sid = {"EMA Pullback":1, "Asian Reintegration":2, "Asian Breakout":3, "Wick Impulse":4}.get(lab_strat.get())
        if not sid:
            messagebox.showerror("Strategy Lab", "Strategie invalide.")
            return
        bot.lab_busy = True
        try:
            _eff0, _ov0 = bot.lab_effective_params(sym, sid)
            lab_put(lab_params_txt(sym, sid))
        except Exception:
            _eff0, _ov0 = {}, {}
        lab_status.config(text="Simulation en cours pour %s | %s. L'optimiseur peut continuer en parallele." % (sym, lab_strat.get()))
        for item in lab_tree.get_children():
            lab_tree.delete(item)
        lab_best.config(text="MEILLEUR SCENARIO : calcul...")
        lab_count.config(text="SCENARIOS : ...")

        def _worker():
            try:
                results = bot.whatif_score_sweep(sym, sid)
                record = {"timestamp": datetime.now().isoformat(timespec="seconds"),
                          "pair": sym, "strategy": STRATEGY_IDS[sid], "results": results,
                          "params_used": _eff0, "overrides": _ov0}
                path = os.path.join(BASE_DIR, "imara_strategy_lab_results.json")
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        saved = json.load(fh)
                    if not isinstance(saved, list):
                        saved = []
                except (OSError, ValueError, TypeError):
                    saved = []
                saved.append(record)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(saved[-200:], fh, ensure_ascii=False, indent=2)

                def _show():
                    for row in sorted(results, key=lambda x: int(x.get("threshold", 0))):
                        pf = row.get("profit_factor", float("nan"))
                        rec = row.get("recovery", float("nan"))
                        tag = "positive" if row.get("net_r", 0) > 0 else "negative"
                        lab_tree.insert("", "end", values=(
                            row.get("threshold", ""), row.get("trades", 0), row.get("wins", 0),
                            row.get("be", 0), row.get("losses", 0), "%.1f%%" % row.get("wr", 0),
                            "%+.2f" % row.get("net_r", 0),
                            ("%.2f" % pf) if isinstance(pf, (int, float)) and math.isfinite(pf) else "--",
                            "%+.2f" % row.get("max_dd_r", 0),
                            ("%.2f" % rec) if isinstance(rec, (int, float)) and math.isfinite(rec) else "--",
                            "%+.3f" % row.get("expectancy", 0)), tags=(tag,))
                    ranked = sorted(results, key=lambda x: (x.get("net_r", -999), x.get("expectancy", -999)), reverse=True)
                    if ranked:
                        best = ranked[0]
                        pf_best = best.get("profit_factor", float("nan"))
                        lab_best.config(text="MEILLEUR SCENARIO : seuil %s | Net %+.2f R | PF %s" % (
                            best.get("threshold"), best.get("net_r", 0),
                            ("%.2f" % pf_best) if isinstance(pf_best, (int, float)) and math.isfinite(pf_best) else "--"))
                        for iid in lab_tree.get_children():
                            if str(lab_tree.item(iid, "values")[0]) == str(best.get("threshold")):
                                lab_tree.item(iid, tags=("best",))
                                break
                    else:
                        lab_best.config(text="MEILLEUR SCENARIO : aucun resultat")
                    lab_count.config(text="SCENARIOS : %d | PAIRE : %s | STRATEGIE : %s" % (len(results), sym, STRATEGY_IDS[sid]))
                    lab_status.config(text="Simulation terminee. Resultats sauvegardes. Parametres actifs inchanges.")
                    bot.lab_busy = False
                    refresh_optimizer_results()
                root.after(0, _show)
            except Exception as ex:
                msg = str(ex)
                def _failed():
                    lab_status.config(text="Erreur Strategy Lab : " + msg[:220])
                    lab_best.config(text="MEILLEUR SCENARIO : erreur")
                    bot.lab_busy = False
                root.after(0, _failed)
        threading.Thread(target=_worker, daemon=True).start()

    def apply_selected_score_scenario():
        selected = lab_tree.selection()
        if not selected:
            messagebox.showinfo("Strategy Lab", "Selectionne une ligne du tableau Score What-If.")
            return
        sym = lab_pair.get().strip().upper()
        sid = {"EMA Pullback":1, "Asian Reintegration":2, "Asian Breakout":3, "Wick Impulse":4}.get(lab_strat.get())
        if not sid: return
        values = lab_tree.item(selected[0], "values")
        try: threshold = int(float(values[0]))
        except (ValueError, TypeError, IndexError):
            messagebox.showerror("Strategy Lab", "Seuil selectionne invalide."); return
        E = bot.engines.get(sym)
        busy = any(x.get("sym") == sym and int(x.get("strat", 0) or 0) == sid for x in bot.live.values()) or \
               bool(E is not None and (any(getattr(getattr(x, "sig", None), "strat", None) == sid for x in getattr(E, "openSims", [])) or (sid == 4 and E.wk.inTrade)))
        if busy:
            messagebox.showwarning("Strategy Lab", "Une position %s %s est ouverte : applique apres sa cloture." % (sym, STRATEGY_IDS[sid])); return
        score_key = {1:"qualityM5", 2:"arMinScore", 3:"arMinScore", 4:"wk_iScoreMin"}[sid]
        changed = ({"qualityM5": threshold, "qualityM30": threshold} if sid == 1 else {score_key: threshold})
        if not messagebox.askyesno("Appliquer le scenario selectionne (LIVE)",
            "%s | %s | seuil %d\n\nLes parametres suivants seront appliques :\n%s\n\nConfirmer ?" %
            (sym, STRATEGY_IDS[sid], threshold, "\n".join("%s = %s" % kv for kv in changed.items()))): return
        set_strategy_params(bot.strategy_params, sym, STRATEGY_IDS[sid], changed)
        bot.save_state(); bot.refresh_engine_cfgs()
        log("Strategy Lab : scenario selectionne applique %s | %s | seuil %d" % (sym, STRATEGY_IDS[sid], threshold))
        lab_put(lab_params_txt(sym, sid, "PARAMETRES MAINTENANT ACTIFS (live)"))
        try: load_pair_strat()
        except Exception: pass
        # Recalculate the History tab for this symbol with the newly saved live
        # strategy parameters. The backtest runs in an isolated Engine and does
        # not place orders or disturb the running live engine.
        def _retest_selected_pair():
            try:
                days = {"1 mois": 30, "3 mois": 90, "6 mois": 183, "12 mois": 365, "24 mois": 730}.get(hist_period.get(), 730)
                result = bot.backtest(sym, days=days)
                log("HISTORIQUE ACTUALISE %s | %s | %d jours | parametres LIVE appliques." %
                    (sym, STRATEGY_IDS[sid], days))
                root.after(0, refresh_hist)
            except Exception as ex:
                log("HISTORIQUE %s : recalcul apres application impossible : %s" % (sym, str(ex)[:180]))
        threading.Thread(target=_retest_selected_pair, daemon=True).start()

    ttk.Button(labbar, text="LANCER SCORE WHAT-IF", command=run_score_lab).pack(side="left", padx=12)
    ttk.Button(labbar, text="APPLIQUER LES PARAMETRES SELECTIONNES (LIVE)", command=apply_selected_score_scenario).pack(side="left", padx=4)

    # --- Optimisation multi-parametres (train/test) + application live ---
    def run_param_opt():
        if bot.lab_busy:
            messagebox.showinfo("Strategy Lab", "Une simulation est deja en cours."); return
        sym = lab_pair.get().strip().upper()
        sid = {"EMA Pullback":1, "Asian Reintegration":2, "Asian Breakout":3, "Wick Impulse":4}.get(lab_strat.get())
        if not sid: return
        bot.lab_busy = True; lab_opt.clear()
        lab_put(lab_params_txt(sym, sid, "DEPART DE L'OPTIMISATION (params actuels)"))
        lab_status.config(text="Optimisation multi-parametres %s | %s en cours (plusieurs minutes : 1 backtest MT5 par test)..." % (sym, lab_strat.get()))
        def _prog(i, n): root.after(0, lambda: lab_status.config(text="Optimisation %s | %s : test %d / ~%d" % (sym, lab_strat.get(), i, n)))
        def _worker():
            try:
                res = bot.whatif_param_sweep(sym, sid, progress=_prog)
                def _fmt(d): return "%d trades | WR %.1f%% | Net %+.2fR | PF %s | MaxDD %.2fR" % (
                    d["trades"], d["wr"], d["net_r"], ("%.2f" % d["pf"]) if d["pf"] is not None else "--", d["max_dd_r"])
                L = ["OPTIMISATION %s | %s | %s tests | train %s%% / test %s%% (chronologique)" % (sym, STRATEGY_IDS[sid], res.get("evals"), res.get("split_train_pct", "--"), 100 - res.get("split_train_pct", 0))]
                if res["status"] != "ok":
                    L.append(res.get("message", res["status"]))
                else:
                    L += ["BASELINE TRAIN : " + _fmt(res["baseline"]["train"]), "BASELINE TEST  : " + _fmt(res["baseline"]["test"]),
                          "MEILLEUR TRAIN  : " + _fmt(res["best"]["train"]), "MEILLEUR TEST   : " + _fmt(res["best"]["test"]),
                          "VERDICT : " + ("FIABLE (positif en train ET en test)" if res["reliable"] else "NON FIABLE -> " + " ; ".join(res["reasons"]))]
                    if res["best"]["changed"]:
                        L.append("PARAMETRES A CHANGER :")
                        for k, v in res["best"]["changed"].items(): L.append("   %-18s %s  ->  %s" % (k, res["baseline"]["params"][k], v))
                    else:
                        L.append("Aucun changement ne bat les params actuels sur la partie train.")                    # sensibilite : meilleur gain train par parametre
                    sens = {}
                    for t in res["tested"]:
                        if t["objective"] > -1e5: sens[t["param"]] = max(sens.get(t["param"], -1e9), t["train_net"])
                    if sens:
                        L.append("SENSIBILITE (meilleur Net R train atteint en variant seul ce parametre) :")
                        for k, v in sorted(sens.items(), key=lambda x: -x[1])[:8]: L.append("   %-18s %+.2fR" % (k, v))
                    lab_opt.update(dict(sym=sym, sid=sid, res=res))
                path = os.path.join(BASE_DIR, "imara_param_sweep_results.json")
                try:
                    with open(path, "r", encoding="utf-8") as fh: saved = json.load(fh)
                    if not isinstance(saved, list): saved = []
                except (OSError, ValueError, TypeError): saved = []
                saved.append(dict(timestamp=datetime.now().isoformat(timespec="seconds"), result=res))
                with open(path, "w", encoding="utf-8") as fh: json.dump(saved[-50:], fh, ensure_ascii=False, indent=2, default=str)
                def _show():
                    lab_put("\n".join(L)); lab_status.config(text="Optimisation terminee. RIEN n'est applique tant que tu ne cliques pas sur APPLIQUER LE MEILLEUR.")
                    bot.lab_busy = False
                root.after(0, _show)
            except Exception as ex:
                msg = str(ex)
                def _failed():
                    lab_status.config(text="Erreur optimisation : " + msg[:220]); bot.lab_busy = False
                root.after(0, _failed)
        threading.Thread(target=_worker, daemon=True).start()

    def apply_best_params():
        if not lab_opt: messagebox.showinfo("Strategy Lab", "Lance d'abord l'optimisation."); return
        sym, sid, res = lab_opt["sym"], lab_opt["sid"], lab_opt["res"]
        changed = res["best"]["changed"]
        if not changed: messagebox.showinfo("Strategy Lab", "Aucun changement a appliquer."); return
        name = STRATEGY_IDS[sid]; E = bot.engines.get(sym)
        busy = any(x.get("sym") == sym and int(x.get("strat", 0) or 0) == sid for x in bot.live.values()) or \
               bool(E is not None and (any(getattr(getattr(x, "sig", None), "strat", None) == sid for x in getattr(E, "openSims", [])) or (sid == 4 and E.wk.inTrade)))
        if busy:
            messagebox.showwarning("Strategy Lab", "Une position %s %s est ouverte : applique apres sa cloture." % (sym, name)); return
        txt = "\n".join("%s : %s -> %s" % (k, res["baseline"]["params"][k], v) for k, v in changed.items())
        warn = "" if res["reliable"] else "\n\nATTENTION : verdict NON FIABLE (%s)." % " ; ".join(res["reasons"])
        if not messagebox.askyesno("Appliquer au LIVE ?", "Ecrire dans %s | %s :\n%s%s\n\nLe bot utilisera ces valeurs des la prochaine bougie." % (sym, name, txt, warn)): return

        # Append-only audit trail: keep every accepted parameter version.
        try:
            before_params, _before_overrides = bot.lab_effective_params(sym, sid)
            after_params = dict(before_params)
            after_params.update(changed)
            version_path = os.path.join(BASE_DIR, "imara_parameter_versions.json")
            try:
                with open(version_path, "r", encoding="utf-8") as fh:
                    versions = json.load(fh)
                if not isinstance(versions, list):
                    versions = []
            except (OSError, ValueError, TypeError):
                versions = []
            versions.append({
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "pair": sym, "strategy": name,
                "source": "multi_parameter_optimizer",
                "optimizer_status": res.get("status"),
                "optimizer_reliable": bool(res.get("reliable")),
                "optimizer_reasons": list(res.get("reasons", [])),
                "train": res.get("best", {}).get("train"),
                "test": res.get("best", {}).get("test"),
                "params_before": before_params,
                "params_after": after_params,
                "changed": changed
            })
            with open(version_path, "w", encoding="utf-8") as fh:
                json.dump(versions, fh, ensure_ascii=False, indent=2, default=str)
        except Exception as ex:
            messagebox.showerror("Historique des versions", "Impossible de sauvegarder la version des parametres. Rien n'a ete applique.\n\n%s" % str(ex)[:300])
            return

        set_strategy_params(bot.strategy_params, sym, name, changed)
        bot.save_state(); bot.refresh_engine_cfgs()
        log("Strategy Lab : params appliques %s | %s : %s" % (sym, name, json.dumps(changed, default=str)))
        lab_put(lab_params_txt(sym, sid, "PARAMETRES MAINTENANT ACTIFS (live)"))
        try: load_pair_strat()
        except Exception: pass

        # Rebuild the pair's 24-month research history with the newly applied
        # parameters. This isolated backtest does not alter executed trades/orders.
        try:
            hist_load_status.config(text="Recalcul 24 mois : %s | %s..." % (sym, name))
        except Exception:
            pass
        def _retest_after_optimizer_apply():
            try:
                bot.backtest(sym, days=730)
                log("HISTORIQUE 24 MOIS RECALCULE %s | %s | nouveaux parametres. Trades executes inchanges." % (sym, name))
                root.after(0, lambda: (refresh_hist(), hist_load_status.config(text="Historique 24 mois actualise : %s | %s" % (sym, name))))
            except Exception as ex:
                msg = str(ex)[:220]
                log("HISTORIQUE 24 MOIS %s : recalcul apres application impossible : %s" % (sym, msg))
                root.after(0, lambda: hist_load_status.config(text="Echec recalcul historique : " + msg))
        threading.Thread(target=_retest_after_optimizer_apply, daemon=True).start()
    ttk.Button(labbar, text="OPTIMISER TOUS LES PARAMETRES", command=run_param_opt).pack(side="left", padx=4)
    ttk.Button(labbar, text="APPLIQUER LE MEILLEUR (LIVE)", command=apply_best_params).pack(side="left", padx=4)
    ttk.Button(labbar, text="VOIR PARAMS UTILISES", command=lambda: lab_put(lab_params_txt(lab_pair.get().strip().upper(),
        {"EMA Pullback":1, "Asian Reintegration":2, "Asian Breakout":3, "Wick Impulse":4}.get(lab_strat.get(), 1)))).pack(side="left", padx=4)

    # --- parametres ---
    # --- Resultats optimiseur : tableaux lisibles et filtres ---
    optres = ttk.Frame(nb)
    nb.add(optres, text="Resultats optimiser")
    optbar = ttk.Frame(optres)
    optbar.pack(fill="x", padx=8, pady=7)
    ttk.Label(optbar, text="Vue consolidee des propositions et des simulations", font=("Segoe UI", 10, "bold")).pack(side="left")

    opt_summary = ttk.Label(optres, text="PROPOSITIONS : --    |    SIMULATIONS : --", font=("Segoe UI", 10, "bold"))
    opt_summary.pack(fill="x", padx=10, pady=(0, 6))

    ttk.Label(optres, text="1. PROPOSITIONS DE L'OPTIMISEUR", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10)
    prop_frame = ttk.Frame(optres)
    prop_frame.pack(fill="both", expand=True, padx=8, pady=(3, 8))
    prop_cols = ("pair", "strategy", "status", "score", "details")
    prop_tree = ttk.Treeview(prop_frame, columns=prop_cols, show="headings", height=7)
    for c, label, width in [
        ("pair", "Paire", 100), ("strategy", "Strategie", 150), ("status", "Statut", 140),
        ("score", "Score", 90), ("details", "Informations", 650)]:
        prop_tree.heading(c, text=label)
        prop_tree.column(c, width=width, anchor="w" if c in ("strategy", "details") else "center")
    prop_tree.tag_configure("review", background="#3b3420")
    prop_tree.tag_configure("accepted", background="#17402a")
    prop_tree.pack(side="left", fill="both", expand=True)
    prop_scroll = ttk.Scrollbar(prop_frame, orient="vertical", command=prop_tree.yview)
    prop_tree.configure(yscrollcommand=prop_scroll.set)
    prop_scroll.pack(side="right", fill="y")

    ttk.Label(optres, text="2. HISTORIQUE DES SIMULATIONS STRATEGY LAB", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10)
    sim_frame = ttk.Frame(optres)
    sim_frame.pack(fill="both", expand=True, padx=8, pady=(3, 8))
    sim_cols = ("date", "pair", "strategy", "threshold", "trades", "wr", "net", "pf", "dd", "expectancy")
    sim_tree = ttk.Treeview(sim_frame, columns=sim_cols, show="headings", height=9)
    for c, label, width in [
        ("date", "Date", 145), ("pair", "Paire", 85), ("strategy", "Strategie", 145),
        ("threshold", "Seuil", 65), ("trades", "Trades", 65), ("wr", "WR", 75),
        ("net", "Net R", 80), ("pf", "PF", 65), ("dd", "Max DD R", 85), ("expectancy", "Esperance", 90)]:
        sim_tree.heading(c, text=label)
        sim_tree.column(c, width=width, anchor="center")
    sim_tree.tag_configure("positive", background="#17402a")
    sim_tree.tag_configure("negative", background="#4a2428")
    sim_tree.pack(side="left", fill="both", expand=True)
    sim_scroll = ttk.Scrollbar(sim_frame, orient="vertical", command=sim_tree.yview)
    sim_tree.configure(yscrollcommand=sim_scroll.set)
    sim_scroll.pack(side="right", fill="y")

    prop_rows = {}
    def refresh_optimizer_results():
        prop_rows.clear()
        for tree_widget in (prop_tree, sim_tree):
            for item in tree_widget.get_children():
                tree_widget.delete(item)
        proposal_count = 0
        simulation_count = 0
        proposal_path = os.path.join(BASE_DIR, "imara_optimizer_proposals.json")
        try:
            with open(proposal_path, "r", encoding="utf-8") as fh:
                proposals = json.load(fh)
            if isinstance(proposals, dict):
                proposals = proposals.get("proposals", proposals.get("items", [proposals]))
            if not isinstance(proposals, list):
                proposals = []
            for row in proposals[-200:][::-1]:
                if not isinstance(row, dict):
                    continue
                proposal_count += 1
                pair = row.get("symbol", row.get("pair", "--"))
                strategy = row.get("strategy", row.get("strat", "--"))
                status = row.get("status", "--")
                score = row.get("score", row.get("objective", "--"))
                _first = [k for k in ("proposed_params", "test_metrics", "train_metrics") if k in row]
                details = " | ".join("%s=%s" % (k, row[k]) for k in _first + [k for k in row if k not in _first]
                                     if k not in ("symbol", "pair", "strategy", "strat", "status", "score", "objective"))
                tag = "accepted" if str(status).lower() in ("accepted", "approved", "applied") else "review"
                _iid = prop_tree.insert("", "end", values=(pair, strategy, status, score, details[:500]), tags=(tag,))
                prop_rows[_iid] = row
        except (OSError, ValueError, TypeError):
            pass

        try:
            with open(os.path.join(BASE_DIR, "imara_strategy_lab_results.json"), "r", encoding="utf-8") as fh:
                runs = json.load(fh)
            if not isinstance(runs, list):
                runs = []
            for run in runs[-200:][::-1]:
                if not isinstance(run, dict):
                    continue
                stamp = str(run.get("timestamp", "--")).replace("T", " ")
                for row in run.get("results", []):
                    if not isinstance(row, dict):
                        continue
                    simulation_count += 1
                    pf = row.get("profit_factor", float("nan"))
                    sim_tree.insert("", "end", values=(
                        stamp, run.get("pair", "--"), run.get("strategy", "--"),
                        row.get("threshold", "--"), row.get("trades", 0),
                        "%.1f%%" % row.get("wr", 0), "%+.2f" % row.get("net_r", 0),
                        ("%.2f" % pf) if isinstance(pf, (int, float)) and math.isfinite(pf) else "--",
                        "%+.2f" % row.get("max_dd_r", 0), "%+.3f" % row.get("expectancy", 0)),
                        tags=("positive" if row.get("net_r", 0) > 0 else "negative",))
        except (OSError, ValueError, TypeError):
            pass
        opt_summary.config(text="PROPOSITIONS : %d    |    SCENARIOS SIMULES : %d" % (proposal_count, simulation_count))

    ttk.Button(optbar, text="Actualiser", command=refresh_optimizer_results).pack(side="right")

    def apply_selected_proposal():
        sel = prop_tree.selection()
        row = prop_rows.get(sel[0]) if sel else None
        if not row: messagebox.showinfo("Optimiseur", "Selectionne d'abord une proposition."); return
        sym = row.get("symbol"); strat = row.get("strategy"); params = row.get("proposed_params") or {}
        sid = next((k for k, v in STRATEGY_IDS.items() if v == strat), None)
        if not sym or sid is None or not isinstance(params, dict) or not params:
            messagebox.showinfo("Optimiseur", "Proposition vide ou invalide."); return
        valid = validate_proposal_params(strat, params)
        if valid is None: messagebox.showerror("Optimiseur", "Parametres refuses par la validation."); return
        E = bot.engines.get(sym)
        busy = any(x.get("sym") == sym and int(x.get("strat", 0) or 0) == sid for x in bot.live.values()) or \
               bool(E is not None and (any(getattr(getattr(x, "sig", None), "strat", None) == sid for x in getattr(E, "openSims", [])) or (sid == 4 and E.wk.inTrade)))
        if busy: messagebox.showwarning("Optimiseur", "Position ouverte sur %s %s : applique apres sa cloture." % (sym, strat)); return
        if not messagebox.askyesno("Appliquer au LIVE ?", "%s | %s\n%s" % (sym, strat, "\n".join("%s = %s" % kv for kv in valid.items()))): return
        set_strategy_params(bot.strategy_params, sym, strat, valid)
        bot.save_state(); bot.refresh_engine_cfgs()
        row["status"] = "applied"; row["applied_at"] = datetime.now(timezone.utc).isoformat()
        try:
            _pp = os.path.join(BASE_DIR, "imara_optimizer_proposals.json")
            with open(_pp, "r", encoding="utf-8") as fh: _all = json.load(fh)
            for _r in _all:
                if isinstance(_r, dict) and _r.get("data_hash") == row.get("data_hash") and _r.get("symbol") == sym and _r.get("strategy") == strat:
                    _r["status"] = "applied"; _r["applied_at"] = row["applied_at"]
            with open(_pp + ".tmp", "w", encoding="utf-8") as fh: json.dump(_all, fh, ensure_ascii=False, indent=2)
            os.replace(_pp + ".tmp", _pp)
        except Exception: pass
        log("Optimiseur : proposition appliquee %s | %s : %s" % (sym, strat, json.dumps(valid, default=str)))
        refresh_optimizer_results()
        try: load_pair_strat()
        except Exception: pass
    ttk.Button(optbar, text="Appliquer la proposition selectionnee (LIVE)", command=apply_selected_proposal).pack(side="right", padx=8)
    refresh_optimizer_results()

    vars_ = {}
    groups = []
    for g_, *_ in SCHEMA:
        if g_ not in groups: groups.append(g_)
    for g_ in groups:
        fr = ttk.Frame(nb); nb.add(fr, text=g_)
        cv = tk.Canvas(fr, bg="#101826", highlightthickness=0); sb = ttk.Scrollbar(fr, orient="vertical", command=cv.yview)
        inner = ttk.Frame(cv); inner.bind("<Configure>", lambda e, cv=cv: cv.configure(scrollregion=cv.bbox("all")))
        cv.create_window((0, 0), window=inner, anchor="nw"); cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        cv.bind("<Enter>", lambda e, cv=cv: cv.bind_all("<MouseWheel>", lambda ev: cv.yview_scroll(int(-ev.delta / 120), "units")))
        r = 0
        for gg, k, d, lab, opts in SCHEMA:
            if gg != g_: continue
            ttk.Label(inner, text=lab, width=70, anchor="w").grid(row=r, column=0, sticky="w", padx=6, pady=2)
            cur = getattr(C, k)
            if isinstance(d, bool):
                v = tk.BooleanVar(value=cur); w_ = ttk.Checkbutton(inner, variable=v)
            elif opts:
                v = tk.StringVar(value=str(cur)); w_ = ttk.Combobox(inner, textvariable=v, values=opts, state="readonly", width=24)
            else:
                v = tk.StringVar(value=str(cur)); w_ = ttk.Entry(inner, textvariable=v, width=28, show="*" if ("password" in k or "token" in k) else "")
            def on_change(*a, k=k, v=v):
                try: C.set(k, v.get())
                except Exception: pass
            v.trace_add("write", on_change)
            w_.grid(row=r, column=1, sticky="w", padx=6, pady=2); vars_[k] = v; r += 1

        # Matrice complete d'activation locale : toutes les paires x toutes les strategies.
        if g_ == "02 General / Strategies":
            ttk.Separator(inner, orient="horizontal").grid(row=r, column=0, columnspan=6, sticky="ew", padx=6, pady=10); r += 1
            ttk.Label(inner, text="ACTIVATION DES STRATEGIES PAR PAIRE", font=("Segoe UI", 10, "bold")).grid(row=r, column=0, columnspan=6, sticky="w", padx=6, pady=(2, 8)); r += 1

            gp_names = {1: "EMA Pullback", 2: "Asian Reintegration", 3: "Asian Breakout", 4: "Wick Impulse"}
            def gp_all_pairs():
                configured = [x.strip().upper() for x in str(C.symbols).split(",") if x.strip()]
                active = [str(x).strip().upper() for x in bot.engines.keys() if str(x).strip()]
                standard = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"]
                return sorted(set(standard + configured + active))

            gp_switch_vars = {}
            gp_pairs = gp_all_pairs()
            ttk.Label(inner, text="PAIRE", font=("Segoe UI", 9, "bold")).grid(row=r, column=0, sticky="w", padx=6, pady=3)
            for col, sid in enumerate(gp_names, start=1):
                ttk.Label(inner, text=gp_names[sid], font=("Segoe UI", 9, "bold")).grid(row=r, column=col, sticky="w", padx=5, pady=3)
            r += 1

            for sym in gp_pairs:
                ttk.Label(inner, text=sym, width=18, anchor="w").grid(row=r, column=0, sticky="w", padx=6, pady=3)
                for col, sid in enumerate(gp_names, start=1):
                    vv = tk.BooleanVar(value=bot.pair_strategy_enabled(sym, sid))
                    ttk.Checkbutton(inner, variable=vv).grid(row=r, column=col, sticky="w", padx=12, pady=3)
                    gp_switch_vars[(sym, sid)] = vv
                r += 1

            gp_status = ttk.Label(inner, text="Coche = ON / incluse dans les tests et l'historique ; vide = OFF / exclue.")
            gp_status.grid(row=r, column=0, columnspan=6, sticky="w", padx=6, pady=(6, 6)); r += 1

            def gp_save_all():
                for (sym, sid), vv in gp_switch_vars.items():
                    name = STRATEGY_IDS[sid]
                    pair = bot.strategy_switches.setdefault(sym, {})
                    pair[name] = bool(vv.get())
                bot.save_state()
                bot.need_reset = True
                gp_status.config(text="Activations sauvegardees pour %d paires et %d strategies. Historique a recalculer." %
                                 (len(gp_pairs), len(gp_names)))
                try:
                    bot.log("Matrice ON/OFF paire x strategie sauvegardee (%d paires)." % len(gp_pairs))
                except Exception:
                    pass

            def gp_set_column(sid, enabled):
                for (sym, strategy_id), vv in gp_switch_vars.items():
                    if strategy_id == sid:
                        vv.set(enabled)

            controls = ttk.Frame(inner)
            controls.grid(row=r, column=0, columnspan=6, sticky="w", padx=6, pady=5)
            ttk.Button(controls, text="Tout ON", command=lambda: [v.set(True) for v in gp_switch_vars.values()]).pack(side="left", padx=(0, 6))
            ttk.Button(controls, text="Tout OFF", command=lambda: [v.set(False) for v in gp_switch_vars.values()]).pack(side="left", padx=(0, 12))
            for sid, label in gp_names.items():
                ttk.Button(controls, text=label + " ON", command=lambda sid=sid: gp_set_column(sid, True)).pack(side="left", padx=2)
                ttk.Button(controls, text=label + " OFF", command=lambda sid=sid: gp_set_column(sid, False)).pack(side="left", padx=2)
            r += 1
            ttk.Button(inner, text="APPLIQUER TOUTE LA MATRICE PAIRE x STRATEGIE", command=gp_save_all).grid(row=r, column=0, columnspan=6, sticky="w", padx=6, pady=8)


    # --- parametres par PAIRE x STRATEGIE ---
    pf = ttk.Frame(nb); nb.add(pf, text="Params Paire x Strat")
    ptop = ttk.Frame(pf); ptop.pack(fill="x", padx=8, pady=6)
    def pair_list():
        return sorted(set([x.strip() for x in C.symbols.split(",") if x.strip()] + list(bot.engines.keys())))
    sid_by_name = {v: k for k, v in STRAT_NAME.items()}
    pair_var = tk.StringVar(value=(pair_list() or [""])[0]); strat_var = tk.StringVar(value=STRAT_NAME[1])
    ttk.Label(ptop, text="Paire :").pack(side="left")
    pair_cb = ttk.Combobox(ptop, textvariable=pair_var, values=pair_list(), width=14, postcommand=lambda: pair_cb.configure(values=pair_list()))
    pair_cb.pack(side="left", padx=(4, 12))
    ttk.Label(ptop, text="Strategie :").pack(side="left")
    strat_cb = ttk.Combobox(ptop, textvariable=strat_var, values=[STRAT_NAME[i] for i in (1, 2, 3, 4)], state="readonly", width=14)
    strat_cb.pack(side="left", padx=(4, 12))
    pstatus = ttk.Label(ptop, text=""); pstatus.pack(side="right")
    pbtn = ttk.Frame(pf); pbtn.pack(fill="x", padx=8)
    pbody = ttk.Frame(pf); pbody.pack(fill="both", expand=True)
    pcv = tk.Canvas(pbody, bg="#101826", highlightthickness=0); psb = ttk.Scrollbar(pbody, orient="vertical", command=pcv.yview)
    pinner = ttk.Frame(pcv); pinner.bind("<Configure>", lambda e: pcv.configure(scrollregion=pcv.bbox("all")))
    pcv.create_window((0, 0), window=pinner, anchor="nw"); pcv.configure(yscrollcommand=psb.set)
    pcv.pack(side="left", fill="both", expand=True); psb.pack(side="right", fill="y")
    pcv.bind("<Enter>", lambda e: pcv.bind_all("<MouseWheel>", lambda ev: pcv.yview_scroll(int(-ev.delta / 120), "units")))
    pvars = {}
    def load_pair_strat(*_):
        sym = pair_var.get().strip(); sid = sid_by_name.get(strat_var.get(), 1)
        for w_ in pinner.winfo_children(): w_.destroy()
        pvars.clear()
        if not sym: return
        base = bot.pair_cfg(sym); eff = bot.strat_cfg(sym, sid, base)
        pair_store = bot.strategy_params.get(sym, {}); bucket = {}
        if isinstance(pair_store, dict) and isinstance(pair_store.get("by_strategy"), dict):
            bucket = pair_store["by_strategy"].get(STRATEGY_IDS[sid], {}) or {}
        r = 0
        for gg, k, d, lab, opts in strategy_param_schema(sid):
            mark = "●" if k in bucket else " "
            ttk.Label(pinner, text="%s [%s] %s" % (mark, gg[:2], lab), width=88, anchor="w").grid(row=r, column=0, sticky="w", padx=6, pady=2)
            cur = eff.v[k]
            if isinstance(d, bool):
                v = tk.BooleanVar(value=cur); w_ = ttk.Checkbutton(pinner, variable=v)
            elif opts:
                v = tk.StringVar(value=str(cur)); w_ = ttk.Combobox(pinner, textvariable=v, values=opts, state="readonly", width=24)
            else:
                v = tk.StringVar(value=str(cur)); w_ = ttk.Entry(pinner, textvariable=v, width=28)
            w_.grid(row=r, column=1, sticky="w", padx=6, pady=2); pvars[k] = v; r += 1
        pstatus.config(text="%s | %s : %d parametres, %d override(s) actif(s) (●)" % (sym, STRAT_NAME[sid], r, len(bucket)))
    def apply_pair_strat():
        sym = pair_var.get().strip(); sid = sid_by_name.get(strat_var.get(), 1)
        if not sym: return
        base = bot.pair_cfg(sym); over = {}
        for k, v in pvars.items():
            try: val = _cast(base.defaults[k], v.get())
            except Exception: messagebox.showerror("Valeur invalide", "Parametre %s : valeur invalide (%r)" % (k, v.get())); return
            if val != base.v[k]: over[k] = val
        pair_store = bot.strategy_params.setdefault(sym, {})
        if not isinstance(pair_store, dict): pair_store = {}; bot.strategy_params[sym] = pair_store
        by = pair_store.setdefault("by_strategy", {})
        bucket = by.setdefault(STRATEGY_IDS[sid], {})
        for k in strategy_key_set(sid): bucket.pop(k, None)      # remplace uniquement les cles de cette strategie
        bucket.update(over)
        if not bucket: by.pop(STRATEGY_IDS[sid], None)
        if not by: pair_store.pop("by_strategy", None)
        if not pair_store: bot.strategy_params.pop(sym, None)
        bot.save_state(); bot.refresh_engine_cfgs()
        log("Params %s | %s : %d override(s) enregistre(s). Lancement du backtest MT5 avec les nouveaux parametres..." % (sym, STRAT_NAME[sid], len(over)))
        load_pair_strat()
        def _retest_pair():
            try:
                result = bot.backtest(sym)
                log("BACKTEST ACTUALISE %s | %s | resultats recalcules avec les parametres sauvegardes." % (sym, STRAT_NAME[sid]))
                root.after(0, refresh_hist)
            except Exception as ex:
                log("BACKTEST %s : echec du recalcul : %s" % (sym, str(ex)[:180]))
        threading.Thread(target=_retest_pair, daemon=True).start()
    def reset_pair_strat():
        sym = pair_var.get().strip(); sid = sid_by_name.get(strat_var.get(), 1)
        pair_store = bot.strategy_params.get(sym, {})
        if isinstance(pair_store, dict) and isinstance(pair_store.get("by_strategy"), dict):
            bucket = pair_store["by_strategy"].get(STRATEGY_IDS[sid], {})
            if isinstance(bucket, dict):
                for k in strategy_key_set(sid): bucket.pop(k, None)
                if not bucket: pair_store["by_strategy"].pop(STRATEGY_IDS[sid], None)
            if not pair_store["by_strategy"]: pair_store.pop("by_strategy", None)
            if not pair_store: bot.strategy_params.pop(sym, None)
        bot.save_state(); bot.refresh_engine_cfgs()
        log("Params %s | %s : retour aux valeurs de la paire / globales." % (sym, STRAT_NAME[sid]))
        load_pair_strat()
    ttk.Button(pbtn, text="Appliquer (cette paire + strategie)", command=apply_pair_strat).pack(side="left", padx=4, pady=4)
    ttk.Button(pbtn, text="Reinitialiser (heriter du global)", command=reset_pair_strat).pack(side="left", padx=4, pady=4)
    ttk.Button(pbtn, text="Recharger", command=load_pair_strat).pack(side="left", padx=4, pady=4)
    pair_cb.bind("<<ComboboxSelected>>", load_pair_strat); pair_cb.bind("<Return>", load_pair_strat); strat_cb.bind("<<ComboboxSelected>>", load_pair_strat)
    load_pair_strat()

    # --- logs ---
    lf = ttk.Frame(nb); nb.add(lf, text="Logs")
    logbox = scrolledtext.ScrolledText(lf, bg="#0b0f17", fg="#cfe3ff", font=("Consolas", 9)); logbox.pack(fill="both", expand=True)

    def fmt_dash():
        L = []
        a = bot.acct
        L.append("BOT : %s | MT5 : %s | Execution : %s | TF %s" % ("ACTIF" if bot.running else "ARRETE", (("%s %s" % (a.login, a.server)) if a else "non connecte"),
                                                                    "ON" if C.execute_trades else "OFF (signaux seuls)", C.chart_tf))
        if bot.running and mt5:
            try:
                ai = mt5.account_info(); L.append("Equity %.2f %s | Balance %.2f | positions bot : %d" % (ai.equity, ai.currency, ai.balance, len(bot.live)))
            except Exception: pass
        f = bot.fonda
        L.append("")
        L.append("FONDA central (maj %s, lecture 30 s) : OR %s | EURUSD %s | USD %s | gate %s | sources %s" % (
            datetime.fromtimestamp(f.upd, Z(C.dispTz)).strftime("%H:%M:%S") if f.upd else "-", f.st["gold"], f.st["eur"], f.st["usd"],
            "ON" if f.gate_enabled else "OFF", f.src))
        nx = [e for e in f.events if e["t"] >= time.time() - C.news_after_min * 60][:3]
        L.append("News a venir : " + (" | ".join("%s %s" % (datetime.fromtimestamp(e["t"], Z(C.dispTz)).strftime("%a %H:%M"), e["title"]) for e in nx) if nx else "-"))

        # Matrice d'activation visible depuis le Dashboard (meme source que les switches).
        dash_pairs = sorted(set(x.strip().upper() for x in str(C.symbols).split(",") if x.strip())
                            | set(bot.strategy_switches.keys()) | set(bot.engines.keys()))
        dash_names = {1: "EMA PB", 2: "ASIAN REINT", 3: "ASIAN BRK", 4: "WICK"}
        active_pairs = []
        active_count = 0
        for dash_sym in dash_pairs:
            enabled_names = [dash_names[sid] for sid in dash_names
                             if bot.pair_strategy_enabled(dash_sym, sid)]
            active_count += len(enabled_names)
            active_pairs.append("%s: %s" % (dash_sym, ", ".join(enabled_names) if enabled_names else "aucune"))
        L.append("")
        L.append("STRATEGIES ACTIVEES | %d couples paire x strategie" % active_count)
        L.extend(active_pairs)

        for sym, E in bot.engines.items():
            d = E.dash
            L.append("")
            if not d: L.append("%s : en attente de donnees" % sym); continue
            L.append("== %s  |  routage : %s  |  fonda %s ==" % (sym, "WICK IMPULSE" + (" + ASIAN" if E.asianExtra else "") if E.wickOn else "EMA PULLBACK + ASIAN", f.direction(sym)))
            L.append("Derniere bougie : %s | Biais H1 : %s | ADX H1 %s | ADX %s %s" % (ldt(d["t"], C.dispTz).strftime("%Y-%m-%d %H:%M"), d["bias"], f2(d["adxH"]), C.chart_tf, f2(d["adxC"])))
            L.append("Asian : %s | range %s pips | Reintegration %s | Breakout %s" % (d["asian"], "-" if d["range"] is None else f2(d["range"]), d["reint"], d["brk"]))
            if E.wickOn: L.append("Wick : biais %s %s | day lock %s | trade sim ouvert %s" % (C.wk_iBiasTF, d["wbias"], "OUI" if d["wlock"] else "non", "oui" if E.wk.inTrade else "non"))
            rows = [r for r in E.history_rows() if bot.pair_strategy_enabled(r.get("sym"), r.get("strat"))]
            L.append("Historique (strategies ON) : " + stats_txt(stats(rows)))
        if bot.live:
            L.append(""); L.append("POSITIONS BOT :")
            for tk_, lt in bot.live.items():
                L.append("  #%s %s %s %s %.2f lot @ %s | mfe %.2fR | %s" % (tk_, lt["sym"], STRAT_NAME[lt["strat"]], "LONG" if lt["side"] == 1 else "SHORT", lt["lots"], lt["entry"], lt["mfe"], lt["last_label"] or "SL initial"))
        return "\n".join(L)

    def refresh_hist():
        # Ne pas dependre de bot.engines : une paire activee peut ne pas encore avoir
        # d'Engine live. Les backtests des paires configurees sont la source prioritaire.
        rows = []
        symbols = set(x.strip().upper() for x in str(C.symbols).split(",") if x.strip())
        symbols.update(bot.strategy_switches.keys())
        symbols.update(bot.engines.keys())
        symbols.update(bot.backtest_history.keys())
        for sym in sorted(symbols):
            pair_rows = bot.backtest_history.get(sym)
            if pair_rows is not None:
                rows.extend(dict(r) for r in pair_rows)
            elif sym in bot.engines:
                rows.extend(dict(r) for r in bot.engines[sym].history_rows())
        # Les trades restent conserves dans backtest_history, mais toutes les vues
        # analytiques de cet onglet portent uniquement sur les couples PAIRE x STRATEGIE ON.
        # Ainsi, desactiver une strategie l'exclut des KPI, recap, heatmap et Governor
        # sans effacer son historique source.
        days = {"1 mois": 30, "3 mois": 90, "6 mois": 183, "12 mois": 365, "24 mois": 730}.get(hist_period.get(), 730)
        cutoff = time.time() - days * 86400
        rows = [r for r in rows
                if int(r.get("open") or 0) >= cutoff
                and bot.pair_strategy_enabled(r.get("sym"), r.get("strat"))]
        rows.sort(key=lambda r: int(r.get("open") or 0)); tree.delete(*tree.get_children())
        for r_ in rows[-10000:][::-1]:
            tag = "open" if r_.get("stat", 0) == 0 else "win" if r_.get("cls") == "W" or float(r_.get("R", 0) or 0) >= 0.5 else "be" if r_.get("cls") == "BE" else "loss"
            tree.insert("", "end", tags=(tag,), values=(r_.get("id", ""), r_.get("sym", ""), STRAT_NAME.get(r_.get("strat"), str(r_.get("strat", ""))),
                ldt(r_.get("open", 0), C.dispTz).strftime("%Y-%m-%d %H:%M"),
                ldt(r_.get("close", 0), C.dispTz).strftime("%Y-%m-%d %H:%M") if r_.get("close") else "-",                "LONG" if r_.get("side") == 1 else "SHORT", r_.get("why", ""),
                r_.get("cls") or "-", f2(r_.get("R", 0)), f2(r_.get("score", 0)),
                "%.5g" % float(r_.get("entry", 0) or 0), "%.5g" % float(r_.get("sl", 0) or 0)))
        overall = stats(rows) if rows else None
        if overall:
            vals = [f2(overall.get("net", 0)), "—" if np.isnan(overall.get("pf", float("nan"))) else f2(overall.get("pf", 0)),
                    "-%s" % f2(overall.get("dd", 0)), "—" if np.isnan(overall.get("recov", float("nan"))) else f2(overall.get("recov", 0)),
                    str(overall.get("closed", 0)), "%.1f%%" % float(overall.get("wr", 0))]
        else:
            vals = ["—"] * 6
        for var, value in zip(kpi_vars, vals): var.set(value)
        if overall:
            kpi_labels[0].configure(foreground="#F87171" if overall.get("net", 0) < 0 else "#4ADE80")
            kpi_labels[2].configure(foreground="#F87171" if overall.get("dd", 0) > 0 else "#FFFFFF")
        else:
            for label in kpi_labels: label.configure(foreground="#FFFFFF")
        hstat.config(text=stats_txt(overall) if overall else "Aucun trade sur la periode / les donnees chargees.")
        rtree.delete(*rtree.get_children())
        mode = {"Par strategie": "strat", "Par paire": "pair", "Paire x strategie": "pair_strat"}.get(recap_mode.get(), "strat")
        for label, st_ in recap_groups(rows, mode):
            tag = "tot" if label == "TOTAL" else ("pos" if st_["net"] > 0 else "neg" if st_["net"] < 0 else "tot")
            rtree.insert("", "end", tags=(tag,), values=(label, st_["n"], st_["w"], st_["be"], st_["l"], "%.1f" % st_["wr"], "%.1f" % st_["wr_all"],
                f2(st_["net"]), f2(st_["avg"]), "-" if np.isnan(st_["pf"]) else f2(st_["pf"]), "-%s" % f2(st_["dd"]),
                "-" if np.isnan(st_["recov"]) else f2(st_["recov"]), st_["ls"], f2(st_["avg_w"]), f2(st_["avg_l"])))

        # Monthly source for heatmap, monthly recap and rolling Governor view.
        mtree.delete(*mtree.get_children())
        monthly = {}
        for r_ in rows:
            if not r_.get("close") or str(r_.get("cls", "")).upper() == "OPEN":
                continue
            month = ldt(int(r_["close"]), C.dispTz).strftime("%Y-%m")
            monthly.setdefault(month, []).append(r_)
        available_months = sorted(monthly, reverse=True)

        # Build a continuous 24-calendar-month axis, including months without trades.
        now_local = datetime.now(Z(C.dispTz))
        month_cursor = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        axis_months = []
        for _ in range(24):
            axis_months.append(month_cursor.strftime("%Y-%m"))
            month_cursor = (month_cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        axis_months.reverse()

        heat_groups = {}
        for month_key in axis_months:
            for trade in monthly.get(month_key, []):
                g = "%s | %s" % (trade.get("sym", "?"), STRAT_NAME.get(trade.get("strat"), "?"))
                heat_groups.setdefault(g, {})[month_key] = heat_groups.setdefault(g, {}).get(month_key, 0.0) + float(trade.get("R", 0.0) or 0.0)

        # Draw each cell separately: a Treeview row tag would colour the entire row.
        heat_canvas.delete("all")
        label_w, cell_w, row_h, head_h = 190, 76, 25, 27
        groups_sorted = sorted(heat_groups)
        total_w = label_w + (len(axis_months) + 1) * cell_w
        total_h = head_h + max(1, len(groups_sorted)) * row_h
        heat_canvas.configure(scrollregion=(0, 0, total_w, total_h))
        heat_canvas.create_rectangle(0, 0, total_w, total_h, fill="#101B2A", outline="")
        heat_canvas.create_rectangle(0, 0, label_w, head_h, fill="#263449", outline="#43536A")
        heat_canvas.create_text(8, head_h/2, text="PAIRE | STRATÉGIE", anchor="w", fill="#FFFFFF", font=("Segoe UI", 9, "bold"))
        for j, month_key in enumerate(axis_months):
            x0 = label_w + j * cell_w
            heat_canvas.create_rectangle(x0, 0, x0 + cell_w, head_h, fill="#263449", outline="#43536A")
            heat_canvas.create_text(x0 + cell_w/2, head_h/2, text=month_key, fill="#FFFFFF", font=("Segoe UI", 8, "bold"))
        x0 = label_w + len(axis_months) * cell_w
        heat_canvas.create_rectangle(x0, 0, x0 + cell_w, head_h, fill="#34445A", outline="#43536A")
        heat_canvas.create_text(x0 + cell_w/2, head_h/2, text="TOTAL", fill="#FFFFFF", font=("Segoe UI", 9, "bold"))
        for i, group in enumerate(groups_sorted):
            y0 = head_h + i * row_h
            heat_canvas.create_rectangle(0, y0, label_w, y0 + row_h, fill="#172536", outline="#43536A")
            heat_canvas.create_text(8, y0 + row_h/2, text=group, anchor="w", fill="#FFFFFF", font=("Segoe UI", 8))
            vals = []
            for j, month_key in enumerate(axis_months):
                value = heat_groups[group].get(month_key)
                vals.append(value)
                if value is None:
                    fill, label = "#1B2939", "—"
                elif value > 0.0001:
                    fill, label = "#17613C", "%+.1f" % value
                elif value < -0.0001:
                    fill, label = "#7A2929", "%+.1f" % value
                else:
                    fill, label = "#34445A", "0.0"
                x0 = label_w + j * cell_w
                heat_canvas.create_rectangle(x0, y0, x0 + cell_w, y0 + row_h, fill=fill, outline="#43536A")
                heat_canvas.create_text(x0 + cell_w/2, y0 + row_h/2, text=label, fill="#FFFFFF", font=("Segoe UI", 8, "bold"))
            total = sum(v for v in vals if v is not None)
            x0 = label_w + len(axis_months) * cell_w
            heat_canvas.create_rectangle(x0, y0, x0 + cell_w, y0 + row_h,
                                         fill="#17613C" if total > 0 else "#7A2929" if total < 0 else "#34445A",
                                         outline="#43536A")
            heat_canvas.create_text(x0 + cell_w/2, y0 + row_h/2, text="%+.1f" % total, fill="#FFFFFF", font=("Segoe UI", 8, "bold"))

        # Main Governor diagnostic: rolling 3/6/12-month performance, advisory only.
        gov_tree.delete(*gov_tree.get_children())
        close_now = int(time.time())
        gov_symbols = sorted(set(x.strip().upper() for x in str(C.symbols).split(",") if x.strip())
                             | set(str(r.get("sym", "?")) for r in rows))
        for sym in gov_symbols:
            for sid, strat_name in STRAT_NAME.items():
                pair_rows = [r for r in rows if str(r.get("sym", "?")) == sym and int(r.get("strat", 0)) == sid
                             and int(r.get("close") or 0) > 0 and int(r.get("stat", 0)) != 0]
                windows = {}
                for months_n in (3, 6, 12):
                    cutoff_ts = close_now - months_n * 30 * 86400
                    sample = [r for r in pair_rows if int(r.get("close") or 0) >= cutoff_ts]
                    windows[months_n] = (sample, stats(sample))
                sample12, st12 = windows[12]
                st3, st6 = windows[3][1], windows[6][1]
                if st12["closed"] < 25:
                    state, reason, tag = "INSUFFICIENT", "Moins de 25 trades sur 12 mois", "sample"
                elif st3["closed"] >= 5 and st6["closed"] >= 10 and st3["net"] < 0 and st6["net"] < 0:
                    state, reason, tag = "WATCH", "Dégradation confirmée sur 3 et 6 mois", "watch"
                elif st12["net"] > 0 and (np.isnan(st12["pf"]) or st12["pf"] >= 1.0) and st3["net"] >= 0:
                    state, reason, tag = "ON · INDICATIF", "Edge 12 mois positif, dynamique 3 mois non négative", "on"
                else:
                    state, reason, tag = "REVIEW", "Résultats mixtes : validation manuelle", "review"
                gov_tree.insert("", "end", tags=(tag,), values=(
                    "%s | %s" % (sym, strat_name), windows[3][1]["closed"], f2(st3["net"]),
                    windows[6][1]["closed"], f2(st6["net"]), st12["closed"], f2(st12["net"]),
                    "—" if np.isnan(st12["pf"]) else f2(st12["pf"]), "-%s" % f2(st12["dd"]), state, reason))
        # Seasonal evidence: compare the same calendar month across available years.
        seasonal_tree.delete(*seasonal_tree.get_children())
        target_month = int(seasonal_month.get() or datetime.now().strftime("%m"))
        seasonal_groups = {}
        for trade in rows:
            if not trade.get("close") or str(trade.get("cls", "")).upper() == "OPEN":
                continue
            close_dt = ldt(int(trade["close"]), C.dispTz)
            if close_dt.month != target_month:
                continue
            key = (str(trade.get("sym", "?")), STRAT_NAME.get(trade.get("strat"), "?"))
            seasonal_groups.setdefault(key, []).append((close_dt.year, trade))
        for key, items in sorted(seasonal_groups.items()):
            subset = [item[1] for item in items]
            st_season = stats(subset)
            years = sorted(set(item[0] for item in items))
            enough = len(subset) >= 20 and len(years) >= 2
            if not enough:
                advice, risk, tag = "ÉCHANTILLON FAIBLE", "—", "sample"
            elif st_season["net"] < 0 and st_season["dd"] >= 3.0:
                advice, risk, tag = "WATCH · à valider", "0.5x suggéré", "watch"
            else:
                advice, risk, tag = "PAS D'ALERTE", "1.0x indicatif", "ok"
            seasonal_tree.insert("", "end", values=("%s | %s" % key, ", ".join(str(y) for y in years),
                st_season["closed"], f2(st_season["net"]), "-%s" % f2(st_season["dd"]),
                "—" if np.isnan(st_season["pf"]) else f2(st_season["pf"]), advice, risk), tags=(tag,))
        current_months = ["Tous les mois"] + available_months
        hist_month_cb.configure(values=current_months)
        if hist_month.get() not in current_months:
            hist_month.set("Tous les mois")
        selected_month = hist_month.get()
        for month in available_months:
            if selected_month != "Tous les mois" and month != selected_month:
                continue
            mrows = monthly[month]
            groups = [("TOTAL", mrows)]
            by_pair_strat = {}
            for r_ in mrows:
                key = (str(r_.get("sym", "?")), STRAT_NAME.get(r_.get("strat"), "?"))
                by_pair_strat.setdefault(key, []).append(r_)
            groups.extend(("%s | %s" % key, val) for key, val in sorted(by_pair_strat.items()))
            for label, subset in groups:
                st_ = stats(subset)
                tag = "tot" if label == "TOTAL" else ("pos" if st_["net"] > 0 else "neg" if st_["net"] < 0 else "tot")
                mtree.insert("", "end", tags=(tag,), values=(month, label, st_["closed"], st_["w"], st_["be"], st_["l"],
                    f2(st_["net"]), "-%s" % f2(st_["dd"]), "-" if np.isnan(st_["recov"]) else f2(st_["recov"]),
                    "-" if np.isnan(st_["pf"]) else f2(st_["pf"])))

    recap_cb.bind("<<ComboboxSelected>>", lambda e: refresh_hist())
    hist_month_cb.bind("<<ComboboxSelected>>", lambda e: refresh_hist())
    seasonal_month_cb.bind("<<ComboboxSelected>>", lambda e: refresh_hist())

    def tick():
        try:
            while True:
                m = logq.get_nowait(); logbox.insert("end", m + "\n"); logbox.see("end")
        except queue.Empty:
            pass
        try:
            dtxt.delete("1.0", "end"); dtxt.insert("1.0", fmt_dash())
        except Exception as ex:
            dtxt.delete("1.0", "end"); dtxt.insert("1.0", "dashboard: %s" % ex)
        root.after(2000, tick)
    root.after(500, tick)
    def loop_hist():
        try: refresh_hist()
        except Exception: pass
        root.after(5000, loop_hist)
    loop_hist()
    def on_close():
        try: C.save()
        except Exception: pass
        bot.stop(); root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    log("App prete. Renseigne MT5 + Telegram dans les onglets, puis DEMARRER. Utilise un compte DEMO.")
    root.mainloop()

# =====================================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--headless", action="store_true"); ap.add_argument("--backtest", metavar="SYMBOLE"); ap.add_argument("--params", default=PARAMS_FILE)
    a = ap.parse_args()
    C = Cfg(); C.load(a.params)
    if not os.path.exists(a.params): C.save(a.params)
    if a.backtest:
        b = Bot(C); b.connect(); b.backtest(a.backtest); return
    if a.headless:
        b = Bot(C); b.start()
        try:
            while True: time.sleep(1)
        except KeyboardInterrupt:
            b.stop(); time.sleep(2)
        return
    run_gui(C)

if __name__ == "__main__":
    main()