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
import os, sys, json, math, time, re, threading, queue, argparse, traceback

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
from strategy_optimizer import (EXIT_GRIDS, optimize as optimize_parameters, optimize_walk_forward,
                                metrics as optimizer_metrics, validate_proposal_params)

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
P(G, "symbols", "XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY", "Symboles broker, separes par des virgules (ex: XAUUSD,EURUSD,GBPUSD,USDJPY,EURJPY)")
P(G, "chart_tf", "M5", "Timeframe du bot (M5 obligatoire pour Wick Impulse)", ["M5", "M15", "M30"])
P(G, "server_utc_offset_h", 99.0, "Decalage heure serveur broker vs UTC en heures (99 = auto)")
P(G, "pip_override", 0.0, "Taille d'un pip en prix (0 = auto : XAU 0.1, XAG 0.01, forex point*10)")
P(G, "history_bars", 4000, "Bougies chargees au demarrage (warm-up + historique)")
P(G, "execute_trades", True, "Envoyer les ordres sur MT5 (False = signaux + Telegram seulement)")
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
P(G, "rg_trading_on", True, "Trading autorise (False = aucune nouvelle position)")
P(G, "rg_kill_switch", False, "Kill Switch manuel (True = aucune nouvelle position)")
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
P(G, "optimizer_history_bars", 25000, "Historique MT5 utilise par l'optimiseur (bougies fermees)")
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
    profile = broker_profiles.get(str(symbol or ""))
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
    stop_gapped = open_price <= stop if is_long else open_price >= stop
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
        s.cost_r = float(getattr(sig, "cost_r", 0.0) or 0.0)
        s.be = False; s.trail = False; s.fo = False; s.stat = 0; s.R = 0.0; s.bidx = bidx; s.closeT = 0

    def _close(s, stat, R, t):
        s.stat = stat; s.R = R - s.cost_r; s.closeT = t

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
        stop_gapped = (o <= s.stop) if d == 1 else (o >= s.stop)
        if stop_hit and stop_gapped:
            fill = min(o, s.stop) if d == 1 else max(o, s.stop)
            s._close(-1, (fill - e) / r * d, t)
            return

        # A target gapped through at the open receives the better opening fill.
        target_gapped = (o >= s.tp) if d == 1 else (o <= s.tp)
        if target_hit and target_gapped:
            fill = max(o, s.tp) if d == 1 else min(o, s.tp)
            s._close(1, (fill - e) / r * d, t)
            return

        trig = e + d * m.beT * r
        trig_hit = (h >= trig) if d == 1 else (l <= trig)
        if stop_hit:
            s._close(-1, (s.stop - e) / r * d, t)
            return
        if target_hit and not (m.useBE and not s.be and trig_hit):
            s._close(1, s.rr, t)
            return

        # OHLC cannot reveal whether price retraced after triggering BE/trailing.
        # For a conservative replay, assume a newly tightened stop was hit if
        # the same candle's adverse extreme crossed it.
        if not s.be and m.useBE and trig_hit:
            s.stop = e + d * m.beP * r
            s.be = True
            tightened_hit = (l <= s.stop) if d == 1 else (h >= s.stop)
            if tightened_hit:
                s._close(2, (s.stop - e) / r * d, t)
                return
            if target_hit:
                s._close(1, s.rr, t)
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
                    s._close(2, (s.stop - e) / r * d, t)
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
                        s._close(2, (s.stop - e) / r * d, t)

    def label(s):
        if s.stat == 0: return "OPEN"
        if s.fo: tag = "SUIVEUR"
        elif s.trail: tag = "TRAIL"
        elif s.be: tag = "BE"
        else: tag = ""
        if s.R > 0: return (tag + " " if tag else "") + "+" + f2(s.R) + "R"
        if s.R < 0: return (tag + " " if tag else "") + f2(s.R) + "R"
        return tag or "BE"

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
    n = len(rows); w = b = l = o = 0
    be_exit = lock_exit = trail_exit = follow_exit = 0
    net = 0.0; eq = pk = dd = 0.0; gp = gl = 0.0; ls = ms = 0
    for r in rows:
        st = r["stat"]
        if st == 0: o += 1; continue
        R = float(r.get("R", -1.0))
        why = str(r.get("why", "")).upper()
        # Management exit classification is independent from the final R outcome.
        # This prevents profitable BE/lock/trailing exits from being mislabeled as wins only.
        if "SUIVEUR" in why or "FOLLOW" in why: follow_exit += 1
        elif "TRAIL" in why: trail_exit += 1
        elif "LOCK" in why: lock_exit += 1
        elif "BE" in why: be_exit += 1
        net += R; eq += R; pk = max(pk, eq); dd = max(dd, pk - eq)
        if R > 0:
            w += 1; gp += R; ls = 0
        elif R < 0:
            l += 1; gl += abs(R); ls += 1; ms = max(ms, ls)
        else:
            b += 1; ls = 0
    cl = w + b + l
    managed = be_exit + lock_exit + trail_exit + follow_exit
    return dict(n=n, w=w, be=b, be_exit=be_exit, lock_exit=lock_exit, trail_exit=trail_exit,
                follow_exit=follow_exit, managed_exits=managed, l=l, open=o,
                wr=(100.0 * w / cl if cl else 0.0), net=net, dd=dd,
                pf=(gp / gl if gl > 0 else float("nan")), avg=(net / cl if cl else 0.0), ls=ms)

def stats_txt(st):
    return ("%d trades | W %d | BE exact %d | BE exits %d | Lock %d | Trail %d | Follow %d | "
            "L %d | Open %d | WR %.1f%% | Net %sR | MaxDD -%sR | PF %s | R/trade %s | LS %d") % (
        st["n"], st["w"], st["be"], st["be_exit"], st["lock_exit"], st["trail_exit"], st["follow_exit"],
        st["l"], st["open"], st["wr"], f2(st["net"]), f2(st["dd"]),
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
        risk_money = float(s.C.accAEquity) * float(s.C.accARisk) / 100.0
        commission_r = (commission * float(lotsA or 0.0) / risk_money) if risk_money > 0 else 0.0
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
            newSig = s.mk_sig(strat, 1 if arLongUse else -1, t, x["entry"], x["sl"], x["tp"], x["score"], mg(C, "ar", s.wickAuto), info,
                              calc_lots(dist, C.accAEquity, C.accARisk, s.cA, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                              calc_lots(dist, C.accBEquity, C.accBRisk, s.cB, C.accBLotStep, C.accBMinLot, C.accBMaxLot))
            sm_ = Sim(newSig, s.bidx); s.sims.append(sm_); s.openSims.append(sm_); sigs.append(newSig)
        if emaAny and not any(sm.sig.t == t and sm.sig.strat == 1 for sm in s.sims):
            swL = min(s.L[j], s.L[j - 1], s.L[j - 2]); swH = max(s.H[j], s.H[j - 1], s.H[j - 2])
            if sigLong:
                sl_ = swL - C.pbSLBufferPips * pip; tp_ = c + profRR * (c - sl_)
            else:
                sl_ = swH + C.pbSLBufferPips * pip; tp_ = c - profRR * (sl_ - c)
            dist = abs(c - sl_)
            info = dict(depth=(depL if sigLong else depS), lag=(lagL if sigLong else lagS), distEma=abs(c - s.ef[j]) / atr, adxH=adxH)
            newSig = s.mk_sig(1, 1 if sigLong else -1, t, c, sl_, tp_, (qL if sigLong else qS), mg(C, "ema"), info,
                              calc_lots(dist, C.accAEquity, C.accARisk, C.accAContract, C.accALotStep, C.accAMinLot, C.accAMaxLot),
                              calc_lots(dist, C.accBEquity, C.accARisk, C.accBContract, C.accALotStep, C.accBMinLot, C.accBMaxLot))
            sm_ = Sim(newSig, s.bidx); s.sims.append(sm_); s.openSims.append(sm_); sigs.append(newSig)
        if len(s.sims) > 1000: s.sims = s.sims[-1000:]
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
            if gap_or_touch is not None:
                ex, exit_kind = gap_or_touch
                why = (["SL", "BE", "LOCK", "TRAIL"][w.stage] if exit_kind == "SL" else "TP")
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
                risk_money = float(C.accAEquity) * float(C.accARisk) / 100.0
                wick_lots = getattr(w, "lotsA", None)
                if wick_lots is None:
                    wick_lots = (getattr(w, "lots", (0.0, 0.0)) or (0.0, 0.0))[0]
                commission_r = (commission * float(wick_lots or 0.0) / risk_money) if risk_money > 0 else 0.0
                slippage_r = round_turn_slippage_r(getattr(C, "optimizer_slippage_points", 0.0), s.mintick, w.risk)
                rr -= commission_r + slippage_r
                w.closedToday = True
                if rr < -slLossThr: w.slToday += 1
                s.wk_trades.append(dict(id=len(s.wk_trades) + 1, sym=s.sym, strat=4, open=w.tTime, close=t, side=w.dir, stat=(1 if rr > 0.05 else -1 if rr < -0.05 else 2),
                                        R=rr, score=w.score, why=why, entry=w.entry, sl=w.sl0, tp=w.tp, mfe=w.mfe))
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

    # ---------------- historique ----------------
    def history_rows(s):
        rows = []
        for sm in s.sims:
            rows.append(dict(id=sm.sig.id, sym=s.sym, strat=sm.sig.strat, open=sm.sig.t, close=sm.closeT, side=sm.dir, stat=sm.stat, R=sm.R,
                             score=sm.sig.score, why=sm.label(), entry=sm.entry, sl=sm.sl0, tp=sm.sig.tp, mfe=0.0))
        for wt in s.wk_trades:
            r = dict(wt); r["why"] = "%s %+.2fR" % (wt["why"], wt["R"]); rows.append(r)
        if s.wk.inTrade:
            w = s.wk
            rows.append(dict(id=0, sym=s.sym, strat=4, open=w.tTime, close=0, side=w.dir, stat=0, R=0.0, score=w.score, why="OPEN SL %.5g" % w.sl, entry=w.entry, sl=w.sl0, tp=w.tp, mfe=w.mfe))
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
        if changed: s.bot.tg("⚙️ RiskGuard (app) : " + ", ".join("%s=%s" % (k, new[k]) for k in changed))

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
class Bot:
    def __init__(s, C, log=print):
        s.C = C; s.log = log; s.engines = {}; s.fonda = Fonda(s); s.live = {}; s.executed = set()
        s.pair_engine_attempts = set()
        s.governor = StrategyGovernor(C.governor_watch_trades, C.governor_off_trades, C.governor_reactivate_trades, C.governor_probation_trades)
        s.strategy_params = {}; s.optimizer_busy = False; s.optimizer_last_run = 0.0; s.optimizer_thread = None; s.optimizer_seen = set()
        s.shadow_published = {}; s.strategy_control_poll_t = 0.0
        s.running = False; s.started = False; s.thread = None; s.off = 0; s.off_t = 0; s.cur_open = {}; s.need_reset = False
        s.acct = None
        s.remote_t = 0.0; s.remote_busy = False; s.remote_err = None
        s.risk = RiskGuard(s)
        s.sync = LiveSync(s)
        s.load_state()

    # ---------- etat persistant ----------
    def load_state(s):
        try:
            if os.path.exists(STATE_FILE):
                d = json.load(open(STATE_FILE, encoding="utf-8")); s.live = d.get("live", {}); s.executed = set(d.get("executed", [])); s.risk.load(d.get("risk")); s.governor.load(d.get("governor", {})); s.strategy_params = d.get("strategy_params", {}) if isinstance(d.get("strategy_params"), dict) else {}; s.shadow_published = d.get("shadow_published", {}) if isinstance(d.get("shadow_published"), dict) else {}
        except Exception:
            pass
    def save_state(s):
        try:
            json.dump(dict(live=s.live, executed=list(s.executed)[-500:], risk=s.risk.dump(), governor=s.governor.dump(), strategy_params=s.strategy_params, shadow_published=s.shadow_published), open(STATE_FILE, "w", encoding="utf-8"))
        except Exception:
            pass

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
        r = mt5.copy_rates_from_pos(sym, tf_const(tfname), 0, n)
        if r is None or len(r) < 30: return None
        raw = pd.DataFrame(r)
        cols = ["time", "open", "high", "low", "close"]
        if "spread" in raw.columns: cols.append("spread")
        df = raw[cols].copy()
        df["time"] = df["time"].astype("int64") - s.server_offset(sym)
        return df.iloc[:-1].reset_index(drop=True)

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
            for key, value in s.strategy_params.get(sym, {}).items():
                if key in EC.defaults: EC.set(key, value)
            E.C = EC
            E.setup(mt5.symbol_info(sym), s.quote_rate(sym)); s.engines[sym] = E
        return s.engines[sym]

    def load_engine_data(s, E):
        C = s.C; n = int(C.history_bars)
        dc = s.fetch(E.sym, C.chart_tf, n)
        dh = s.fetch(E.sym, C.htfTimeframe, max(1500, n // max(1, TFMIN[C.htfTimeframe] // TFMIN[C.chart_tf]) + 300))
        db = s.fetch(E.sym, C.wk_iBiasTF, 3000); dm = s.fetch(E.sym, "M15", 3000)
        if dc is None or dh is None or db is None or dm is None: return False
        E.update_data(dc, dh, db, dm); return True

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
        eq = mt5.account_info().equity if C.live_equity else C.accAEquity
        risk_pct = s.risk.risk_pct(sym, strat)
        risk_money = eq * risk_pct / 100.0
        pr = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL, sym, 1.0, entry, sl)
        per_lot = abs(pr) if pr else abs(entry - sl) * info.trade_contract_size
        lots = risk_money / per_lot if per_lot > 0 else info.volume_min
        step = info.volume_step
        lots = math.floor(lots / step + 1e-9) * step
        lots = max(max(info.volume_min, C.accAMinLot), min(min(info.volume_max, C.accAMaxLot), lots))
        return round(lots, 2 if step >= 0.01 else 4)

    def send_order(s, sym, side, lots, sl, tp, comment):
        C = s.C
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
        C = s.C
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
                "trade_key":trade_key(r),
                "open_time":datetime.fromtimestamp(int(r.get("open") or 0),timezone.utc).isoformat(),
                "close_time":datetime.fromtimestamp(int(r.get("close") or 0),timezone.utc).isoformat(),
                "side":"BUY" if int(r.get("side",1))>0 else "SELL",
                "status":"WIN" if net>0 else "LOSS" if net<0 else "BE",
                "entry":r.get("entry"),"sl":r.get("sl"),"tp":r.get("tp"),
                "net_r":net,"score":r.get("score"),
                "metadata":{"why":r.get("why"),"mfe":r.get("mfe"),"id":r.get("id")}
            })
        requests.post(url+"/rest/v1/strategy_shadow_trades?on_conflict=account_id,symbol,strategy,trade_key",
            json=payload,headers=dict(headers,Prefer="resolution=ignore-duplicates,return=minimal"),timeout=15).raise_for_status()
        s.shadow_published[scope]=trade_key(new_rows[-1])
        s.save_state()

    def update_governor(s, E, bootstrap=False):
        rows=E.history_rows()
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
                s.strategy_params.setdefault(sym,{}).update(valid)
                if E is not None:
                    for k,v in valid.items(): E.C.set(k,v)
        except Exception as ex:
            s.log("Lecture controles/parametres strategie: %s"%str(ex)[:140])

    # ---------- Optimiseur MT5 : historique natif, sans CSV ----------
    def optimizer_start(s):
        if not s.C.optimizer_on or s.optimizer_busy or mt5 is None: return
        if s.optimizer_thread and s.optimizer_thread.is_alive(): return
        refresh_seconds=max(1,int(s.C.optimizer_refresh_days))*86400
        if s.optimizer_last_run and (time.time()-s.optimizer_last_run)<refresh_seconds: return
        s.optimizer_busy=True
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
            local_path=os.path.join(os.getcwd(),"imara_optimizer_proposals.json")
            try:
                with open(local_path,"r",encoding="utf-8") as fh:
                    local_proposals=json.load(fh)
                if not isinstance(local_proposals,list): local_proposals=[]
            except (OSError,ValueError,TypeError):
                local_proposals=[]
            for sym in [x.strip() for x in s.C.symbols.split(",") if x.strip()]:
                bars=int(max(5000,min(50000,s.C.optimizer_history_bars)))
                dc=s.fetch(sym,s.C.chart_tf,bars)
                if dc is None or len(dc)<1000:
                    s.log("Optimiseur %s : historique MT5 insuffisant (%s bougies)."%(sym,0 if dc is None else len(dc))); continue
                ratio=max(1,TFMIN[s.C.htfTimeframe]//TFMIN[s.C.chart_tf])
                dh=s.fetch(sym,s.C.htfTimeframe,max(1500,bars//ratio+300))
                db=s.fetch(sym,s.C.wk_iBiasTF,5000); dm=s.fetch(sym,"M15",5000)
                if dh is None or db is None or dm is None: continue
                # Evaluate the latest 60 calendar days, using the earlier 30d for
                # candidate selection and the latest 30d as an untouched holdout.
                # The full candle frame is retained above the window for indicator warm-up.
                evaluation_end=int(dc["time"].iloc[-1])
                validation_start=evaluation_end-30*86400
                evaluation_start=evaluation_end-60*86400
                available_start=int(dc["time"].iloc[0])
                if available_start > evaluation_start:
                    s.log("Optimiseur %s : historique trop court pour 60 jours (disponible %.1f jours)."%
                          (sym,(evaluation_end-available_start)/86400.0)); continue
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
                fingerprint="%s|%s|%s|%s|%s|60d|%s|%s"%(aid,broker,sym,len(dc),evaluation_end,candle_digest,cost_signature)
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
                    sid=STRATEGY_IDS[strat]
                    entry_keys={"ema":["qualityM5","tpM5R","pbSLBufferPips"],
                                "asian_reint":["arMinSweep","arMinRatio","arReintRRFixed"],
                                "asian_brk":["arRetestTol","arRetestMax","arBrkRRFixed"],
                                "wick":["wk_iScoreMin","wk_iAtrMult","wk_iTrailR"]}[strat]
                    if strat=="ema":
                        management_grid=EXIT_GRIDS["ema"]
                    elif strat in ("asian_reint","asian_brk"):
                        prefix="arFx" if is_forex(sym) else "ar"
                        management_grid={prefix+k:v for k,v in EXIT_GRIDS["asian"].items()}
                    else:
                        management_grid=EXIT_GRIDS["wick"]
                    keys=entry_keys+list(management_grid)
                    source_cfg=Cfg(); source_cfg.v.update(s.C.v)
                    active_params=dict(s.strategy_params.get(sym,{}))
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
                        result=optimize_walk_forward(strat,base,evaluate,
                            window_start=evaluation_start,window_end=evaluation_end+1,
                            train_days=30,test_days=10,step_days=10,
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
                                       "evaluation_days":60,"training_days":30,"validation_days":30,
                                        "validation_method":"3-fold rolling walk-forward; 30d train / 10d forward test / 10d step",
                                        "walk_forward_folds":result.get("folds",0),
                                        "candidate_count":result.get("candidates",0),
                                        "management_search":"one_parameter_at_a_time",
                                        "fold_test_metrics":best.get("fold_test",[]),
                                       "timeframe":s.C.chart_tf,
                                       "window_30d":best["window_30d"],"window_60d":best["window_60d"],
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
        except Exception as ex:
            s.log("Optimiseur : %s"%(str(ex)[:220]))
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
                s.strategy_params.setdefault(sym,{}).update(valid)
                if E is not None:
                    for k,v in valid.items(): E.C.set(k,v)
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
    def backtest(s, sym):
        C = s.C
        if mt5 is None or not mt5.terminal_info():
            s.connect()
        E = Engine(s, sym)
        if not mt5.symbol_select(sym, True): raise RuntimeError("Symbole introuvable : %s" % sym)
        E.setup(mt5.symbol_info(sym), s.quote_rate(sym))
        if not s.load_engine_data(E): raise RuntimeError("Pas de donnees")
        E.process_new()
        rows = E.history_rows(); st = stats(rows)
        df = pd.DataFrame(rows)
        if len(df):
            df["open"] = df["open"].apply(lambda x: ldt(x, C.dispTz).strftime("%Y-%m-%d %H:%M")); df["strat"] = df["strat"].map(STRAT_NAME)
            df.to_csv("imara_backtest_%s.csv" % sym, index=False)
        out = "BACKTEST %s (%d bougies %s) : %s" % (sym, len(E.T), C.chart_tf, stats_txt(st))
        for k in (1, 2, 3, 4):
            sub = [r for r in rows if r["strat"] == k]
            if sub: out += "\n  %-12s %s" % (STRAT_NAME[k], stats_txt(stats(sub)))
        s.log(out); return out

# =====================================================================================
#  APP (Tkinter) : un onglet par groupe de parametres, dashboard, historique, logs
# =====================================================================================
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
        C.save(); log("Parametres sauvegardes (%s). Appliques a la prochaine bougie." % PARAMS_FILE)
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
    cols = ("id", "sym", "strat", "open", "close", "side", "result", "R", "score", "entry", "sl")
    tree = ttk.Treeview(hf, columns=cols, show="headings", height=28)
    for c_, w_ in zip(cols, (40, 80, 100, 130, 130, 60, 140, 60, 60, 90, 90)):
        tree.heading(c_, text=c_); tree.column(c_, width=w_, anchor="center")
    tree.tag_configure("win", background="#17402a"); tree.tag_configure("loss", background="#4a1d1d"); tree.tag_configure("be", background="#1d3350"); tree.tag_configure("open", background="#3a3a3a")
    tree.pack(fill="both", expand=True, padx=6, pady=6)
    hstat = ttk.Label(hf, text=""); hstat.pack(fill="x", padx=6)

    # --- parametres ---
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
        for sym, E in bot.engines.items():
            d = E.dash
            L.append("")
            if not d: L.append("%s : en attente de donnees" % sym); continue
            L.append("== %s  |  routage : %s  |  fonda %s ==" % (sym, "WICK IMPULSE" + (" + ASIAN" if E.asianExtra else "") if E.wickOn else "EMA PULLBACK + ASIAN", f.direction(sym)))
            L.append("Derniere bougie : %s | Biais H1 : %s | ADX H1 %s | ADX %s %s" % (ldt(d["t"], C.dispTz).strftime("%m-%d %H:%M"), d["bias"], f2(d["adxH"]), C.chart_tf, f2(d["adxC"])))
            L.append("Asian : %s | range %s pips | Reintegration %s | Breakout %s" % (d["asian"], "-" if d["range"] is None else f2(d["range"]), d["reint"], d["brk"]))
            if E.wickOn: L.append("Wick : biais %s %s | day lock %s | trade sim ouvert %s" % (C.wk_iBiasTF, d["wbias"], "OUI" if d["wlock"] else "non", "oui" if E.wk.inTrade else "non"))
            rows = E.history_rows(); L.append("Historique : " + stats_txt(stats(rows)))
        if bot.live:
            L.append(""); L.append("POSITIONS BOT :")
            for tk_, lt in bot.live.items():
                L.append("  #%s %s %s %s %.2f lot @ %s | mfe %.2fR | %s" % (tk_, lt["sym"], STRAT_NAME[lt["strat"]], "LONG" if lt["side"] == 1 else "SHORT", lt["lots"], lt["entry"], lt["mfe"], lt["last_label"] or "SL initial"))
        return "\n".join(L)

    def refresh_hist():
        rows = []
        for E in list(bot.engines.values()): rows += E.history_rows()
        rows.sort(key=lambda r: r["open"]); tree.delete(*tree.get_children())
        for r_ in rows[-300:][::-1]:
            tag = "open" if r_["stat"] == 0 else "win" if r_["stat"] == 1 else "be" if r_["stat"] == 2 else "loss"
            tree.insert("", "end", tags=(tag,), values=(r_["id"], r_["sym"], STRAT_NAME[r_["strat"]], ldt(r_["open"], C.dispTz).strftime("%m-%d %H:%M"),
                        ldt(r_["close"], C.dispTz).strftime("%m-%d %H:%M") if r_["close"] else "-", "LONG" if r_["side"] == 1 else "SHORT", r_["why"], f2(r_["R"]), f2(r_["score"]),
                        "%.5g" % r_["entry"], "%.5g" % r_["sl"]))
        hstat.config(text=stats_txt(stats(rows)) if rows else "")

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