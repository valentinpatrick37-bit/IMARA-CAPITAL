/// Piliers fondamentaux et calcul des scores (saisie manuelle structurée).
/// Valeur d'un pilier : -2 (très baissier pour l'actif) ... +2 (très haussier pour l'actif).
class Pillar {
  final String key;
  final String label;
  final int weight;
  final String hint;
  const Pillar(this.key, this.label, this.weight, this.hint);
}

class Slot {
  final String id;
  final String label;
  final int idx;
  final int hour;
  final int minute;
  const Slot(this.id, this.label, this.idx, this.hour, this.minute);
  String get time => '${hour.toString().padLeft(2, '0')}:${minute.toString().padLeft(2, '0')}';
}

const List<Slot> slots = [
  Slot('morning', 'Matin', 0, 7, 45),
  Slot('midday', 'Midi', 1, 14, 0),
  Slot('evening', 'Soir', 2, 20, 0),
];

String currentSlotId([DateTime? now]) {
  final n = now ?? DateTime.now();
  var id = slots.first.id;
  for (final s in slots) {
    if (n.hour > s.hour || (n.hour == s.hour && n.minute >= s.minute)) id = s.id;
  }
  return id;
}

const Map<String, String> assetLabels = {
  'usd': 'USD', 'eur': 'EUR', 'gold': 'GOLD', 'gbp': 'GBP', 'jpy': 'JPY',
};

const Map<String, List<Pillar>> pillarsByAsset = {
  'usd': [
    Pillar('fed', 'Politique Fed', 30, '+2 très hawkish · -2 très dovish'),
    Pillar('inflation', 'Inflation US (CPI/PCE)', 20, '+2 surprise haussière · -2 baissière'),
    Pillar('labor', 'Emploi & croissance US', 20, '+2 solide · -2 faible'),
    Pillar('yields', 'Rendements US 2Y/10Y', 20, '+2 hausse nette · -2 baisse nette'),
    Pillar('risk', 'Flux refuge / risk-off', 10, '+2 refuge dollar · -2 risk-on'),
  ],
  'eur': [
    Pillar('ecb', 'Politique BCE', 30, '+2 très hawkish · -2 très dovish'),
    Pillar('hicp', 'Inflation zone euro (HICP)', 20, '+2 surprise haussière · -2 baissière'),
    Pillar('growth', 'Croissance & PMI zone euro', 20, '+2 solide · -2 faible'),
    Pillar('spread', 'Écart de taux EUR vs US', 20, '+2 favorable à l’euro · -2 défavorable'),
    Pillar('risk', 'Énergie / politique UE', 10, '+2 favorable euro · -2 défavorable'),
  ],
  'gold': [
    Pillar('real', 'Taux réels US', 35, '+2 taux réels en baisse · -2 en hausse'),
    Pillar('usd', 'Tendance dollar', 25, '+2 dollar faible · -2 dollar fort'),
    Pillar('haven', 'Demande refuge / géopolitique', 20, '+2 forte · -2 nulle'),
    Pillar('flows', 'Flux (ETF, COT, positionnement)', 10, '+2 entrées · -2 sorties'),
    Pillar('cb', 'Achats banques centrales', 10, '+2 forts · -2 faibles'),
  ],
  'gbp': [
    Pillar('policy', 'Politique Banque d’Angleterre', 25, '+2 très hawkish · -2 très dovish'),
    Pillar('inflation', 'Inflation Royaume-Uni (CPI)', 20, '+2 surprise haussière · -2 baissière · AUTO si consensus dispo'),
    Pillar('labor', 'Emploi & salaires britanniques', 15, '+2 solides · -2 faibles · AUTO si consensus dispo'),
    Pillar('growth', 'Croissance & activité UK (PIB/PMI)', 15, '+2 solide · -2 faible · AUTO si consensus dispo'),
    Pillar('spread', 'Différentiel de taux UK-US', 15, '+2 favorable GBP · -2 défavorable'),
    Pillar('risk', 'Risque politique / flux refuge', 10, '+2 favorable GBP · -2 défavorable'),
  ],
  'jpy': [
    Pillar('policy', 'Politique Banque du Japon', 25, '+2 très hawkish · -2 très dovish'),
    Pillar('inflation', 'Inflation japonaise (CPI)', 20, '+2 surprise haussière · -2 baissière · AUTO si consensus dispo'),
    Pillar('labor', 'Emploi & salaires japonais', 15, '+2 solides · -2 faibles · AUTO si consensus dispo'),
    Pillar('growth', 'Croissance & activité japonaise (PIB/PMI)', 15, '+2 solide · -2 faible · AUTO si consensus dispo'),
    Pillar('spread', 'Différentiel de taux US-Japon', 15, '+2 favorable JPY · -2 défavorable'),
    Pillar('risk', 'Demande de yen refuge / carry trade', 10, '+2 yen soutenu · -2 yen délaissé'),
  ],
};

Map<String, Map<String, int>> emptyPillars() {
  final out = <String, Map<String, int>>{};
  pillarsByAsset.forEach((asset, list) {
    out[asset] = {for (final p in list) p.key: 0};
  });
  return out;
}

Map<String, Map<String, int>> decodePillars(dynamic raw) {
  final out = emptyPillars();
  if (raw is Map) {
    for (final asset in out.keys) {
      final m = raw[asset];
      if (m is Map) {
        for (final k in out[asset]!.keys.toList()) {
          final v = m[k];
          if (v is num) {
            final i = v.round();
            out[asset]![k] = i < -2 ? -2 : (i > 2 ? 2 : i);
          }
        }
      }
    }
  }
  return out;
}

/// Écrase les piliers de [base] par les piliers calculés par le moteur (fonda_auto.auto_pillars).
/// Seules les valeurs numériques présentes sont appliquées ; les jugements manuels
/// (Fed, BCE, risk-off, refuge, flux, banques centrales) restent ceux de [base].
/// Retourne true si au moins un pilier a été appliqué.
bool applyAutoPillars(Map<String, Map<String, int>> base, dynamic autoPillars) {
  var applied = false;
  if (autoPillars is! Map) return false;
  for (final asset in base.keys) {
    final m = autoPillars[asset];
    if (m is! Map) continue;
    for (final k in base[asset]!.keys.toList()) {
      final v = m[k];
      if (v is num) {
        final i = v.round();
        base[asset]![k] = i < -2 ? -2 : (i > 2 ? 2 : i);
        applied = true;
      }
    }
  }
  return applied;
}

double assetScore(String asset, Map<String, int> vals) {
  var s = 0.0;
  for (final p in pillarsByAsset[asset]!) {
    s += p.weight * (vals[p.key] ?? 0) / 2.0;
  }
  return s;
}

/// Scores de devises normalisés : XAUUSD = Gold, EURUSD = (EUR - USD) / 2,
/// GBPUSD = (GBP - USD) / 2, USDJPY = (USD - JPY) / 2 et EURJPY = (EUR - JPY) / 2.
Map<String, double> allScores(Map<String, Map<String, int>> vals) {
  final usd = assetScore('usd', vals['usd']!);
  final eur = assetScore('eur', vals['eur']!);
  final gold = assetScore('gold', vals['gold']!);
  final gbp = assetScore('gbp', vals['gbp']!);
  final jpy = assetScore('jpy', vals['jpy']!);
  return {
    'usd': usd, 'eur': eur, 'gold': gold, 'gbp': gbp, 'jpy': jpy,
    'xauusd': gold, 'eurusd': (eur - usd) / 2.0,
    'gbpusd': (gbp - usd) / 2.0, 'usdjpy': (usd - jpy) / 2.0,
    'eurjpy': (eur - jpy) / 2.0,
  };
}

String biasLabel(double b, double thr) {
  if (b >= thr) return 'BULL';
  if (b <= -thr) return 'BEAR';
  return 'NEUTRE';
}

bool gateAllows(String side, double bias, double thr) {
  if (side == 'LONG') return bias > -thr;
  return bias < thr;
}