import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

class AppLanguage {
  AppLanguage._();
  static final ValueNotifier<String> code = ValueNotifier<String>('fr');
  static Future<void> initialize(SharedPreferences prefs) async {
    final saved = prefs.getString('app_language');
    code.value = saved == 'en' ? 'en' : 'fr';
  }
  static Future<void> set(String value) async {
    final normalized = value == 'en' ? 'en' : 'fr';
    code.value = normalized;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('app_language', normalized);
  }
  static bool get isEnglish => code.value == 'en';
  static String text(String fr, String en) => isEnglish ? en : fr;
  static String tr(String value) => isEnglish ? (_translations[value] ?? value) : value;
  static const Map<String, String> _translations = {
    "RÉSULTAT CUMULÉ": "CUMULATIVE RESULT",
    "trades clôturés": "closed trades",
    "WINRATE": "WIN RATE",
    "ESPÉRANCE": "EXPECTANCY",
    "DD MAX": "MAX DD",
    "trade(s) sans risque initial vérifiable : exclus des statistiques en R.": "trade(s) without verifiable initial risk: excluded from R statistics.",
    "La courbe apparaît dès 2 trades clôturés avec un R.": "The curve appears after 2 closed trades with an R value.",
    "Track record (trades MT5 + manuels)": "Track record (MT5 + manual trades)",
    "Aucun compte": "No account",
    "Ajoute tes comptes dans Plus → Comptes. L’EA MT5 les rattachera ensuite à tes trades.": "Add your accounts under More → Accounts. The MT5 EA will then link them to your trades.",
    "Signaux Pine importés (simulés)": "Imported Pine signals (simulated)",
    "signaux": "signals",
    "Aucun recap fonda": "No fundamental recap",
    "Remplis ton premier recap dans l’onglet Fonda.": "Complete your first recap in the FONDA tab.",
    "Recap du jour": "Today’s recap",
    "Prochaine news (impact fort)": "Next high-impact news",
    "Aucune news à fort impact enregistrée.": "No high-impact news recorded.",
    "ACTIVITÉ DE TRADING": "TRADING ACTIVITY",
    "Réels": "Live trades",
    "Signaux": "Signals",
    "Période": "Period",
    "mois": "months",
    "Aucun trade Shadow": "No Shadow trades",
    "Les simulations apparaîtront après publication par le bot et application de la migration Supabase.": "Simulations will appear after publication by the bot and application of the Supabase migration.",
    "Aucun trade": "No trades",
    "Les positions ouvertes apparaîtront automatiquement via TradeSync. Les trades clôturés restent dans l’historique.": "Open positions will appear automatically via TradeSync. Closed trades remain in history.",
    "POSITIONS & EXÉCUTION LIVE": "LIVE POSITIONS & EXECUTION",
    "TRADES EN COURS": "OPEN TRADES",
    "P/L FLOTTANT": "FLOATING P/L",
    "Aucun événement": "No events",
    "AGENDA MACROÉCONOMIQUE": "MACROECONOMIC CALENDAR",
    "Impact fort": "High impact",
    "Fort + moyen": "High + medium",
    "Ajoute les événements avec +. Le moteur fonda v1.3 les alimentera automatiquement.": "Add events with +. The FONDA v1.3 engine will populate them automatically.",
    "Supprimer cet événement ?": "Delete this event?",
    "Annuler": "Cancel",
    "Supprimer": "Delete",
    "Nouvel événement": "New event",
    "Titre requis": "Title required",
    "Titre (ex. US CPI m/m)": "Title (e.g. US CPI m/m)",
    "Enregistrer": "Save",
    "Configuration": "Setup",
    "Initialisation impossible.": "Initialization failed.",
    "Colle l’URL du projet Supabase et la clé « anon public ». Jamais la clé service_role.": "Paste your Supabase project URL and the “anon public” key. Never use the service_role key.",
    "URL Supabase (https://xxxx.supabase.co)": "Supabase URL (https://xxxx.supabase.co)",
    "Clé anon public": "Anon public key",
    "ENREGISTRER": "SAVE",
    "Connexion": "Sign in",
    "Mot de passe": "Password",
    "SE CONNECTER": "SIGN IN",
    "Importer le log Pine": "Import Pine log",
    "CHOISIR UN FICHIER CSV": "CHOOSE CSV FILE",
    "RIEN À IMPORTER": "NOTHING TO IMPORT",
    "CENTRE DE CONFIGURATION": "CONFIGURATION CENTER",
    "Comptes": "Accounts",
    "TradeSync Execution": "TradeSync Execution",
    "Réglages": "Settings",
    "Marché": "Markets",
    "Accueil": "Home",
    "Vue d’ensemble": "Overview",
    "Calendrier": "Calendar",
    "Positions": "Positions",
    "Données & outils": "Data & tools",
    "Configuration du système": "System settings",
    "Optimiseur & Gouverneur": "Optimizer & Governor",
    "Notifications de trades": "Trade notifications",
    "Se déconnecter": "Sign out",
    "Fermer la session": "End your session",
    "Tous les comptes": "All accounts",
    "Réessayer": "Retry",
    "aucun": "none",
    "Compte": "Account",
    "Langue actuelle : Français": "Current language: French",
  };
}
