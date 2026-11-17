import 'package:flutter/material.dart';
import 'theme.dart';

String two(int n) => n.toString().padLeft(2, '0');
String fmtDate(DateTime d) => '${two(d.day)}/${two(d.month)}/${d.year}';
String fmtTime(DateTime d) => '${two(d.hour)}:${two(d.minute)}';
String fmtDateTime(DateTime d) => '${fmtDate(d)} ${fmtTime(d)}';
String isoDay(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';
String fmtR(double r, {int dec = 2}) => '${r > 0 ? '+' : ''}${r.toStringAsFixed(dec)}R';

double? toD(dynamic v) {
  if (v == null) return null;
  if (v is num) return v.toDouble();
  return double.tryParse(v.toString());
}

DateTime? toDt(dynamic v) {
  if (v == null) return null;
  final d = DateTime.tryParse(v.toString());
  return d?.toLocal();
}

double? parseNum(String s) => double.tryParse(s.trim().replaceAll(',', '.'));

Color rColor(double r) => r > 0 ? Palette.green : (r < 0 ? Palette.red : Palette.muted);

/// Clé anti-doublon d'un signal Pine (identique à l'import et à la saisie manuelle).
String signalFingerprint(String strategy, DateTime utc, String side, double entry) {
  final u = utc.toUtc();
  return '${strategy}_${u.year}${two(u.month)}${two(u.day)}T${two(u.hour)}${two(u.minute)}_${side}_${entry.toStringAsFixed(2)}';
}

String fmtCountdown(Duration d) {
  if (d.isNegative) return 'en cours';
  if (d.inMinutes < 60) return 'dans ${d.inMinutes} min';
  if (d.inHours < 24) return 'dans ${d.inHours}h ${two(d.inMinutes % 60)}';
  return 'dans ${d.inDays} j';
}

class Stats {
  final int n;
  final double total;
  final double winrate;
  final double expectancy;
  final double profitFactor;
  final double maxDd;
  final List<double> equity;

  const Stats({
    required this.n,
    required this.total,
    required this.winrate,
    required this.expectancy,
    required this.profitFactor,
    required this.maxDd,
    required this.equity,
  });

  factory Stats.fromR(List<double> rs) {
    var total = 0.0;
    var gw = 0.0;
    var gl = 0.0;
    var peak = 0.0;
    var dd = 0.0;
    var wins = 0;
    final eq = <double>[0.0];
    for (final r in rs) {
      total += r;
      if (r > 0) {
        gw += r;
        wins++;
      } else if (r < 0) {
        gl += -r;
      }
      eq.add(total);
      if (total > peak) peak = total;
      if (peak - total > dd) dd = peak - total;
    }
    final n = rs.length;
    final double pf = gl == 0 ? (gw > 0 ? double.infinity : 0.0) : gw / gl;
    return Stats(
      n: n,
      total: total,
      winrate: n == 0 ? 0.0 : wins / n * 100,
      expectancy: n == 0 ? 0.0 : total / n,
      profitFactor: pf,
      maxDd: dd,
      equity: eq,
    );
  }
}
