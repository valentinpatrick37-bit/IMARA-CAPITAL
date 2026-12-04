# IMARA Capital — app mobile (phase 1)

Flutter + Supabase. Contenu : track record, trades (MT5 + manuels), signaux Pine, calendrier PnL,
recap fonda 3x/jour (USD / EUR / Gold), gate fonda, calendrier économique par actif, import Pine sans doublons.

## Mise en route
1. **Supabase** : crée un projet gratuit. SQL Editor → colle `supabase/schema.sql` → Run.
2. Authentication → Users → *Add user* (ton e-mail + mot de passe). Authentication → Providers → Email : **désactive "Allow new users to sign up"** (app privée).
3. Settings → API : note l'**URL** et la clé **anon public** (jamais la clé service_role).
4. **GitHub** : crée un dépôt privé, pousse ce dossier. Settings → Secrets → Actions : ajoute `SUPABASE_URL` et `SUPABASE_ANON_KEY`.
5. Onglet Actions → *Build Android APK* → Run → télécharge l'artefact `imara-capital-apk` → installe l'APK.
   (Sans secrets, l'app demande l'URL et la clé au premier lancement.)
6. Dans l'app : Plus → Comptes (crée tes comptes) → Plus → Importer le log Pine.

## Couleurs / logo
- Couleurs : `lib/theme.dart` (classe `Palette`).
- Logo : `lib/logo.dart` (dessin vectoriel provisoire) — à remplacer par ton logo officiel.

## FONDA unifié — source unique pour l'app et tous les comptes MT5

Le moteur central est `fonda_engine_v1_3_0.py`. Il combine les piliers automatiques vérifiables (Trésor US, FRED, BCE, calendrier économique et clôtures de marché BiQuote) avec les jugements manuels confirmés dans l'app. Il publie une seule photographie par utilisateur dans Supabase.

- Macro : pondération des piliers USD / EUR / Gold, normalisée sur les piliers réellement disponibles. Couverture inférieure à 50 % = score macro indisponible, pas un neutre artificiel.
- Final : 60 % macro + 40 % technique H4 commune. La composante technique reprend la formule du bot : 50 % position du close par rapport à EMA50 normalisée par ATR14 + 50 % écart EMA20/EMA50 normalisé par ATR14. Elle est calculée une seule fois depuis les bougies H4 DXY/EURUSD du flux BiQuote, jamais depuis les symboles MT5 propres à chaque broker. Si une composante manque, la composante disponible est utilisée seule (PARTIAL); si les deux manquent, le résultat est UNAVAILABLE.
- Les deux bots MT5 lisent les mêmes scores Supabase et le même seuil de gate réglé dans l'app. Ils ne recalculent plus le biais depuis les symboles propres à leur broker.
- Les piliers automatiques sont verrouillés dans le formulaire; seuls les piliers manuels (Fed/BCE, risque, refuge, flux, banques centrales) sont enregistrés comme jugement humain. `fonda_reports` reste réservé aux récaps manuels; les publications récurrentes écrivent `fonda_auto` et `fonda_scores` sans écraser les saisies de l'utilisateur. La liste `manual_touched` distingue un 0 explicitement choisi (neutre) d'une valeur 0 laissée par défaut (non renseignée). Les récap automatiques ne deviennent jamais une nouvelle entrée manuelle.
- Les résultats expirent après 45 minutes pour l'affichage et le gate MT5. Une donnée absente ou périmée bloque les nouvelles entrées si le gate FONDA est activé.

Migration additive : `fonda_unified_migration.sql`. Workflow de publication : `.github/workflows/fonda.yml` (toutes les 30 minutes).
`lib/fonda_logic.dart` conserve les poids et la saisie manuelle des piliers dans l'app. XAUUSD = score Gold ; EURUSD = (EUR − USD) / 2.

## Suite prévue
EA MT5 `TradeSync` (lecture seule) → Supabase, moteur fonda v1.3 (EUR + calendrier US/EU) → Supabase, notifications push.


## Phase 2 (development)
See `phase2/README_PHASE2.md`. Run `supabase/phase2_migration.sql` after the Phase 1 schema; Phase 1 functionality remains intact. Phase 2 currently includes API/scoring foundations and open-position TradeSync telemetry. Remote order execution and closed-history reconciliation are explicitly not yet enabled.


## TradeSync — stratégie et risque par paire

La politique de chaque compte MT5 peut contenir une matrice `pair_strategies`, indépendante pour BlackBull et The5ers :

```json
{
  "pair_strategies": {
    "EURJPY": {
      "ema": {"enabled": true, "risk_pct": 0.25},
      "asian_reint": {"enabled": false, "risk_pct": 0.25},
      "asian_brk": {"enabled": true, "risk_pct": 0.35},
      "wick": {"enabled": false, "risk_pct": 0.25}
    }
  }
}
```

Les clés de stratégie sont `ema`, `asian_reint`, `asian_brk` et `wick`. L'ordre est autorisé seulement si l'instrument est dans `allowed_symbols` et si la stratégie est active pour cet instrument. Le risque effectif est `min(pair_strategies[symbol][strategy].risk_pct, risk_per_trade_pct)`. La limite quotidienne, le drawdown, le nombre de positions, le risque ouvert cumulé et le kill switch du compte restent prioritaires.

Univers supporté : XAUUSD, EURUSD, EURJPY, GBPUSD et USDJPY. EURJPY est ajouté au code mais reste décoché/non autorisé par défaut dans les politiques existantes. Les symboles MT5 avec suffixes de broker sont résolus par préfixe.

Le FONDA GBP/JPY n'est pas activé dans cette livraison. Les biais XAUUSD/EURUSD restent le périmètre macro actuel jusqu'à validation d'un modèle dédié aux devises GBP et JPY.
