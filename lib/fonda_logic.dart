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

const Map<String, String> assetLabels = {'usd': 'USD', 'eur': 'EUR', 'gold': 'GOLD'};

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

/// XAUUSD = score Gold. EURUSD = (EUR - USD) / 2 (le dollar n'est pas compté deux fois :
/// les piliers EUR n'utilisent pas le DXY).
Map<String, double> allScores(Map<String, Map<String, int>> vals) {
  final usd = assetScore('usd', vals['usd']!);
  final eur = assetScore('eur', vals['eur']!);
  final gold = assetScore('gold', vals['gold']!);
  return {'usd': usd, 'eur': eur, 'gold': gold, 'xauusd': gold, 'eurusd': (eur - usd) / 2.0};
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