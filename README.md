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

## Fonda
`lib/fonda_logic.dart` : piliers, poids, scores. XAUUSD = score Gold ; EURUSD = (EUR − USD) / 2.
Les piliers EUR n'utilisent pas le DXY (le dollar ne compte pas deux fois).

## Suite prévue
EA MT5 `TradeSync` (lecture seule) → Supabase, moteur fonda v1.3 (EUR + calendrier US/EU) → Supabase, notifications push.


## Phase 2 (development)
See `phase2/README_PHASE2.md`. Run `supabase/phase2_migration.sql` after the Phase 1 schema; Phase 1 functionality remains intact. Phase 2 currently includes API/scoring foundations and open-position TradeSync telemetry. Remote order execution and closed-history reconciliation are explicitly not yet enabled.
