import 'package:flutter/material.dart';
import '../fonda_logic.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class DashboardTab extends StatefulWidget {
  const DashboardTab({super.key});
  @override
  State<DashboardTab> createState() => _DashboardTabState();
}

class _DashboardTabState extends State<DashboardTab> {
  bool loading = true;
  String? error;
  Rows trades = [];
  Rows accounts = [];
  Rows signals = [];
  Rows reports = [];
  Rows fusedScores = [];
  Rows events = [];
  Map<String, dynamic> settings = {};

  @override
  void initState() {
    super.initState();
    refreshTick.addListener(_tick);
    load();
  }

  @override
  void dispose() {
    refreshTick.removeListener(_tick);
    super.dispose();
  }

  void _tick() => load();

  Future<void> load() async {
    try {
      final r = await Future.wait<dynamic>([
        Repo.trades(),
        Repo.accounts(),
        Repo.signals(),
        Repo.fondaReports(limit: 30),
        Repo.settings(),
        Repo.upcomingEvents(),
        Repo.fondaScores(limit: 20),
      ]);
      if (!mounted) return;
      setState(() {
        trades = r[0] as Rows;
        accounts = r[1] as Rows;
        signals = r[2] as Rows;
        reports = r[3] as Rows;
        settings = r[4] as Map<String, dynamic>;
        events = r[5] as Rows;
        fusedScores = r[6] as Rows;
        loading = false;
        error = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e.toString();
        loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingBox();
    if (error != null) return ErrorBox(message: error!, onRetry: load);
    return ValueListenableBuilder<String?>(
      valueListenable: selectedAccountId,
      builder: (context, acc, _) => RefreshIndicator(
        color: Palette.gold,
        onRefresh: load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: _children(acc),
        ),
      ),
    );
  }

  List<Widget> _children(String? acc) {
    final closed = trades
        .where((t) => (acc == null || t['account_id'] == acc) && t['close_time'] != null && toD(t['r_multiple']) != null)
        .toList();
    closed.sort((a, b) => toDt(a['close_time'])!.compareTo(toDt(b['close_time'])!));
    final st = Stats.fromR(closed.map((t) => toD(t['r_multiple'])!).toList());

    final widgets = <Widget>[
      AccountPicker(accounts: accounts),
      const SectionTitle('Track record (trades MT5 + manuels)'),
      Panel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(fmtR(st.total),
                style: TextStyle(color: rColor(st.total), fontSize: 34, fontWeight: FontWeight.w900)),
            const SizedBox(height: 12),
            Wrap(
              spacing: 24,
              runSpacing: 14,
              children: [
                Kpi('TRADES', '${st.n}'),
                Kpi('WINRATE', '${st.winrate.toStringAsFixed(0)}%'),
                Kpi('ESPÉRANCE', fmtR(st.expectancy)),
                Kpi('PROFIT FACTOR', st.profitFactor.isInfinite ? '∞' : st.profitFactor.toStringAsFixed(2)),
                Kpi('DD MAX', '-${st.maxDd.toStringAsFixed(2)}R', color: Palette.red),
              ],
            ),
            const SizedBox(height: 14),
            if (st.n >= 2)
              EquityChart(values: st.equity)
            else
              const Text('La courbe apparaît dès 2 trades clôturés avec un R.',
                  style: TextStyle(color: Palette.muted)),
          ],
        ),
      ),
      ..._fondaPanel(),
      ..._recapPanel(),
      ..._newsPanel(),
      const SectionTitle('Comptes'),
    ];

    if (accounts.isEmpty) {
      widgets.add(const EmptyBox(
        icon: Icons.account_balance_wallet_outlined,
        title: 'Aucun compte',
        text: 'Ajoute tes comptes dans Plus → Comptes. L’EA MT5 les rattachera ensuite à tes trades.',
      ));
    } else {
      for (final a in accounts) {
        final ts = trades.where((t) => t['account_id'] == a['id'] && toD(t['r_multiple']) != null);
        final total = ts.fold<double>(0.0, (s, t) => s + toD(t['r_multiple'])!);
        widgets.add(Panel(
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${a['name']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                    const SizedBox(height: 2),
                    Text('${a['kind']} · ${a['currency']} · ${ts.length} trades',
                        style: const TextStyle(color: Palette.muted, fontSize: 12)),
                  ],
                ),
              ),
              Text(fmtR(total), style: TextStyle(color: rColor(total), fontWeight: FontWeight.w800)),
            ],
          ),
        ));
      }
    }

    final sigR = signals.where((s) => toD(s['r']) != null).fold<double>(0.0, (s, x) => s + toD(x['r'])!);
    widgets.add(const SectionTitle('Signaux Pine importés (simulés)'));
    widgets.add(Panel(
      child: Row(
        children: [
          Expanded(child: Text('${signals.length} signaux', style: const TextStyle(fontWeight: FontWeight.w700))),
          Text(fmtR(sigR), style: TextStyle(color: rColor(sigR), fontWeight: FontWeight.w800)),
        ],
      ),
    ));
    return widgets;
  }

  Map<String, dynamic>? _latestFusion(String symbol) {
    for (final row in fusedScores) {
      if (row['symbol'] != symbol || row['source_bot'] != 'FONDA-IMARA-UNIFIED') continue;
      final created = DateTime.tryParse('${row['created_at'] ?? ''}')?.toUtc();
      if (created == null) continue;
      final age = DateTime.now().toUtc().difference(created);
      if (age < const Duration(minutes: -2) || age > const Duration(minutes: 45)) continue;
      return row;
    }
    return null;
  }

  List<Widget> _fondaPanel() {
    final thr = toD(settings['gate_threshold']) ?? 30.0;
    final gateOn = settings['gate_enabled'] == true;
    final gold = _latestFusion('XAUUSD');
    final eurusd = _latestFusion('EURUSD');

    Widget bias(String name, Map<String, dynamic>? row) {
      final raw = toD(row?['final_score']);
      final score = raw == null ? null : raw * 100.0;
      final direction = score == null ? 'UNAVAILABLE' : biasLabel(score, thr).toUpperCase();
      final color = switch (direction) {
        'BULL' => Palette.green,
        'BEAR' => Palette.red,
        'NEUTRAL' => Palette.muted,
        _ => Palette.amber,
      };
      return Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(name, style: const TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
            const SizedBox(height: 4),
            Text(
              direction == 'UNAVAILABLE' ? 'INDISPONIBLE' : direction,
              style: TextStyle(color: color, fontWeight: FontWeight.w900, fontSize: 22),
            ),
            Text(
              score == null ? '— / 100' : '${score.toStringAsFixed(1)} / 100',
              style: const TextStyle(color: Palette.muted),
            ),
            Text(
              'Macro ${(toD(row?['macro_coverage_pct']) ?? 0).toStringAsFixed(0)}% · ${row?['fusion_quality'] ?? '—'}',
              style: const TextStyle(color: Palette.muted, fontSize: 10),
            ),
          ],
        ),
      );
    }

    final latestTime = [
      gold?['created_at'],
      eurusd?['created_at'],
    ].whereType<String>().map((v) => DateTime.tryParse(v)).whereType<DateTime>().toList()
      ..sort((a, b) => b.compareTo(a));
    final updated = latestTime.isEmpty ? 'Aucun score récent' : latestTime.first.toLocal().toString();

    return [
      const SectionTitle('FONDA final · 60% macro / 40% technique H4'),
      Panel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(children: [bias('XAUUSD', gold), bias('EURUSD', eurusd)]),
            const SizedBox(height: 12),
            Row(
              children: [
                Pill(gateOn ? 'GATE ON · seuil ${thr.round()}' : 'GATE OFF', gateOn ? Palette.gold : Palette.muted),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(updated, style: const TextStyle(color: Palette.muted, fontSize: 11)),
                ),
              ],
            ),
            if (gold == null || eurusd == null) ...[
              const SizedBox(height: 8),
              const Text(
                'Un score final est absent ou périmé. Aucune direction neutre artificielle n’est affichée.',
                style: TextStyle(color: Palette.amber, fontSize: 11),
              ),
            ],
          ],
        ),
      ),
    ];
  }

  List<Widget> _recapPanel() {
    final today = isoDay(DateTime.now());
    final done = reports.where((r) => r['report_date'] == today).map((r) => r['slot']).toSet();
    final now = DateTime.now();
    final chips = <Widget>[];
    for (final s in slots) {
      final passed = now.hour > s.hour || (now.hour == s.hour && now.minute >= s.minute);
      Pill p;
      if (done.contains(s.id)) {
        p = Pill('${s.label} ${s.time} ✓', Palette.green);
      } else if (passed) {
        p = Pill('${s.label} ${s.time} à faire', Palette.amber);
      } else {
        p = Pill('${s.label} ${s.time}', Palette.muted);
      }
      chips.add(p);
    }
    return [
      const SectionTitle('Recap du jour'),
      Panel(child: Wrap(spacing: 8, runSpacing: 8, children: chips)),
    ];
  }

  List<Widget> _newsPanel() {
    final now = DateTime.now();
    final upcoming = events.where((e) {
      final t = toDt(e['event_time']);
      return t != null && t.isAfter(now) && e['impact'] == 'high';
    }).toList();
    if (upcoming.isEmpty) {
      return [
        const SectionTitle('Prochaine news (impact fort)'),
        const Panel(child: Text('Aucune news à fort impact enregistrée.', style: TextStyle(color: Palette.muted))),
      ];
    }
    final e = upcoming.first;
    final t = toDt(e['event_time'])!;
    final soon = t.difference(now).inMinutes < 60;
    return [
      const SectionTitle('Prochaine news (impact fort)'),
      Panel(
        accent: soon ? Palette.amber : null,
        child: Row(
          children: [
            Pill('${e['country']}', Palette.gold),
            const SizedBox(width: 10),
            Expanded(child: Text('${e['title']}', style: const TextStyle(fontWeight: FontWeight.w700))),
            Text(fmtCountdown(t.difference(now)),
                style: TextStyle(color: soon ? Palette.amber : Palette.muted, fontWeight: FontWeight.w700)),
          ],
        ),
      ),
    ];
  }
}
