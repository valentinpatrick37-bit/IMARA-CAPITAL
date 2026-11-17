import 'util.dart';

class ParsedPine {
  final List<Map<String, dynamic>> rows;
  final int badLines;
  final int inFileDuplicates;
  const ParsedPine(this.rows, this.badLines, this.inFileDuplicates);
}

/// Parse une ligne CSV (guillemets et "" gérés).
List<String> parseCsvLine(String line) {
  final out = <String>[];
  final buf = StringBuffer();
  var inQ = false;
  for (var i = 0; i < line.length; i++) {
    final c = line[i];
    if (inQ) {
      if (c == '"') {
        if (i + 1 < line.length && line[i + 1] == '"') {
          buf.write('"');
          i++;
        } else {
          inQ = false;
        }
      } else {
        buf.write(c);
      }
    } else {
      if (c == '"') {
        inQ = true;
      } else if (c == ',') {
        out.add(buf.toString());
        buf.clear();
      } else {
        buf.write(c);
      }
    }
  }
  out.add(buf.toString());
  return out;
}

const Set<String> _core = {
  'id', 'time_utc', 'strategy', 'side', 'entry', 'sl', 'tp', 'rr', 'sl_pips', 'lot_a', 'lot_b',
  'quality_score', 'session', 'hour_utc', 'dow', 'result', 'r', 'bars_to_close', 'mfe_r', 'mae_r',
};

/// Export "Pine Logs" de TradingView : colonnes Date,Message ; Message = ligne CSV de 64 colonnes
/// (la 1re ligne de message est l'en-tête). `Date` = heure de l'export, ignorée. `id` ignoré
/// (compteur de l'export) : la clé anti-doublon est strategy + time_utc + side + entry.
ParsedPine parsePineLog(String text) {
  final lines = text.replaceAll('\uFEFF', '').split(RegExp(r'\r?\n'));
  List<String>? header;
  final byFp = <String, Map<String, dynamic>>{};
  var bad = 0;
  var dup = 0;
  for (final raw in lines) {
    final line = raw.trim();
    if (line.isEmpty) continue;
    final outer = parseCsvLine(line);
    if (outer.length < 2) continue;
    if (outer[0] == 'Date' && outer[1] == 'Message') continue;
    final msg = outer.length == 2 ? outer[1] : outer.sublist(1).join(',');
    final f = parseCsvLine(msg);
    if (f.isNotEmpty && f[0] == 'id') {
      header = f;
      continue;
    }
    if (header == null || f.length != header.length) {
      bad++;
      continue;
    }
    final m = <String, String>{};
    for (var i = 0; i < header.length; i++) {
      m[header[i]] = f[i].trim();
    }
    final row = _toRow(m);
    if (row == null) {
      bad++;
      continue;
    }
    final fp = row['fingerprint'] as String;
    if (byFp.containsKey(fp)) dup++;
    byFp[fp] = row;
  }
  return ParsedPine(byFp.values.toList(), bad, dup);
}

double? _d(Map<String, String> m, String k) {
  final v = double.tryParse(m[k] ?? '');
  if (v == null || !v.isFinite) return null;
  return v;
}

int? _i(Map<String, String> m, String k) {
  final v = _d(m, k);
  return v?.round();
}

Map<String, dynamic>? _toRow(Map<String, String> m) {
  final strategy = m['strategy'] ?? '';
  final side = (m['side'] ?? '').toUpperCase();
  final entry = _d(m, 'entry');
  if (strategy.isEmpty || (side != 'LONG' && side != 'SHORT') || entry == null) return null;
  var iso = (m['time_utc'] ?? '').replaceFirst(' ', 'T');
  if (iso.length == 16) iso = '$iso:00';
  final dt = DateTime.tryParse('${iso}Z');
  if (dt == null) return null;

  final features = <String, dynamic>{};
  m.forEach((k, v) {
    if (_core.contains(k) || v.isEmpty) return;
    final n = double.tryParse(v);
    if (n != null) {
      if (n.isFinite) features[k] = n;
    } else if (v == 'true' || v == 'false') {
      features[k] = v == 'true';
    } else {
      features[k] = v;
    }
  });
  // Division quasi nulle côté Pine (corps du sweep = 0) : on plafonne pour ne pas fausser l'apprentissage.
  final ratio = features['ar_sweep_wick_body_ratio'];
  if (ratio is double && ratio > 20) {
    features['ar_sweep_wick_body_ratio_raw'] = ratio;
    features['ar_sweep_wick_body_ratio'] = 20.0;
  }

  final sessionRaw = m['session'] ?? '';
  return {
    'fingerprint': signalFingerprint(strategy, dt, side, entry),
    'strategy': strategy,
    'time_utc': dt.toUtc().toIso8601String(),
    'side': side,
    'entry': entry,
    'sl': _d(m, 'sl'),
    'tp': _d(m, 'tp'),
    'rr': _d(m, 'rr'),
    'sl_pips': _d(m, 'sl_pips'),
    'lot_a': _d(m, 'lot_a'),
    'lot_b': _d(m, 'lot_b'),
    'quality_score': _i(m, 'quality_score'),
    'session': sessionRaw.isEmpty ? null : sessionRaw,
    'hour_utc': _i(m, 'hour_utc'),
    'dow': _i(m, 'dow'),
    'result': (m['result'] ?? '').isEmpty ? null : m['result'],
    'r': _d(m, 'r'),
    'bars_to_close': _i(m, 'bars_to_close'),
    'mfe_r': _d(m, 'mfe_r'),
    'mae_r': _d(m, 'mae_r'),
    'features': features,
  };
}
