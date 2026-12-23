import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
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
      ]);
      if (!mounted) return;
      setState(() {
        trades = r[0] as Rows;
        accounts = r[1] as Rows;
        signals = r[2] as Rows;
        reports = r[3] as Rows;
        settings = r[4] as Map<String, dynamic>;
        events = r[5] as Rows;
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
    final allClosed = trades
        .where((t) => (acc == null || t['account_id'] == acc) && t['close_time'] != null)
        .toList();
    allClosed.sort((a, b) => toDt(a['close_time'])!.compareTo(toDt(b['close_time'])!));
    // Keep every closed trade visible in the count. R-based statistics only
    // use trades with a verifiable initial risk; never fabricate missing R.
    final closedWithR = allClosed.where((t) => toD(t['r_multiple']) != null).toList();
    final st = Stats.fromR(closedWithR.map((t) => toD(t['r_multiple'])!).toList());

    final widgets = <Widget>[
      AccountPicker(accounts: accounts),
      const SectionTitle(AppLanguage.tr('Track record (trades MT5 + manuels)')),
      Panel(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(AppLanguage.tr('RÉSULTAT CUMULÉ'),
                          style: TextStyle(color: Palette.muted, fontSize: 10, letterSpacing: 1.1)),
                      const SizedBox(height: 5),
                      Text(fmtR(st.total),
                          style: TextStyle(color: rColor(st.total), fontSize: 32, fontWeight: FontWeight.w900)),
                      const SizedBox(height: 3),
                      Text(AppLanguage.tr('${allClosed.length} trades clôturés'),
                          style: const TextStyle(color: Palette.muted, fontSize: 11)),
                    ],
                  ),
                ),
                SizedBox(
                  width: 82,
                  height: 82,
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      SizedBox.expand(
                        child: CircularProgressIndicator(
                          value: (st.winrate / 100).clamp(0.0, 1.0).toDouble(),
                          strokeWidth: 7,
                          backgroundColor: Palette.surface2,
                          valueColor: const AlwaysStoppedAnimation<Color>(Palette.gold),
                          strokeCap: StrokeCap.round,
                        ),
                      ),
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(AppLanguage.tr('${st.winrate.toStringAsFixed(0)}%'),
                              style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w900)),
                          Text(AppLanguage.tr('WINRATE'),
                              style: TextStyle(color: Palette.muted, fontSize: 8, letterSpacing: 0.6)),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            const Divider(height: 1),
            const SizedBox(height: 13),
            Wrap(
              spacing: 18,
              runSpacing: 13,
              children: [
                Kpi('ESPÉRANCE', fmtR(st.expectancy)),
                Kpi('PROFIT FACTOR', st.profitFactor.isInfinite ? '∞' : st.profitFactor.toStringAsFixed(2)),
                Kpi('DD MAX', '-${st.maxDd.toStringAsFixed(2)}R', color: Palette.red),
              ],
            ),
            if (allClosed.length != closedWithR.length)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Text(AppLanguage.tr('${allClosed.length - closedWithR.length} trade(s) sans risque initial vérifiable : exclus des statistiques en R.'),
                    style: const TextStyle(color: Palette.amber, fontSize: 11)),
              ),
            const SizedBox(height: 14),
            if (st.n >= 2)
              EquityChart(values: st.equity, height: 105)
            else
              Text(AppLanguage.tr('La courbe apparaît dès 2 trades clôturés avec un R.'),
                  style: TextStyle(color: Palette.muted)),
          ],
        ),
      ),
      ..._fondaPanel(),
      ..._recapPanel(),
      ..._newsPanel(),
      const SectionTitle(AppLanguage.tr('Comptes')),
    ];

    if (accounts.isEmpty) {
      widgets.add(const EmptyBox(
        icon: Icons.account_balance_wallet_outlined,
        title: AppLanguage.tr('Aucun compte'),
        text: AppLanguage.tr('Ajoute tes comptes dans Plus → Comptes. L’EA MT5 les rattachera ensuite à tes trades.'),
      ));
    } else {
      for (final a in accounts) {
        final accountTrades = trades.where((t) => t['account_id'] == a['id']).toList();
        final ts = accountTrades.where((t) => t['close_time'] != null && toD(t['r_multiple']) != null);
        final closedCount = accountTrades.where((t) => t['close_time'] != null).length;
        final total = ts.fold<double>(0.0, (s, t) => s + toD(t['r_multiple'])!);
        widgets.add(Panel(
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(AppLanguage.tr('${a[')name']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                    const SizedBox(height: 2),
                    Text(AppLanguage.tr('${a[')kind']} · ${a['currency']} · ${closedCount} clôturés · ${ts.length} avec R',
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
    widgets.add(const SectionTitle(AppLanguage.tr('Signaux Pine importés (simulés)')));
    widgets.add(Panel(
      child: Row(
        children: [
          Expanded(child: Text(AppLanguage.tr('${signals.length} signaux'), style: const TextStyle(fontWeight: FontWeight.w700))),
          Text(fmtR(sigR), style: TextStyle(color: rColor(sigR), fontWeight: FontWeight.w800)),
        ],
      ),
    ));
    return widgets;
  }

  List<Widget> _fondaPanel() {
    final thr = toD(settings['gate_threshold']) ?? 30.0;
    final gateOn = settings['gate_enabled'] == true;
    if (reports.isEmpty) {
      return [
        const SectionTitle(AppLanguage.tr('Fonda')),
        const EmptyBox(
          icon: Icons.account_balance_outlined,
          title: AppLanguage.tr('Aucun recap fonda'),
          text: AppLanguage.tr('Remplis ton premier recap dans l’onglet Fonda.'),
        ),
      ];
    }
    final latest = reports.first;
    final sc = latest['scores'] is Map ? Map<String, dynamic>.from(latest['scores'] as Map) : <String, dynamic>{};
    final gold = toD(sc['xauusd']) ?? 0.0;
    final eu = toD(sc['eurusd']) ?? 0.0;
    final gbp = toD(sc['gbpusd']) ?? 0.0;
    final jpy = toD(sc['usdjpy']) ?? 0.0;
    final eurjpy = toD(sc['eurjpy']) ?? 0.0;
    Widget bias(String name, double b) => Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(name, style: const TextStyle(color: Palette.muted, fontSize: 10, letterSpacing: 1)),
              const SizedBox(height: 4),
              Text(biasLabel(b, thr),
                  style: TextStyle(color: rColor(b.abs() >= thr ? b : 0.0), fontWeight: FontWeight.w900, fontSize: 19)),
              const SizedBox(height: 7),
              ClipRRect(
                borderRadius: BorderRadius.circular(5),
                child: LinearProgressIndicator(
                  value: (b.abs() / 100).clamp(0.0, 1.0).toDouble(),
                  minHeight: 5,
                  backgroundColor: Palette.surface2,
                  valueColor: AlwaysStoppedAnimation<Color>(
                    rColor(b.abs() >= thr ? b : 0.0),
                  ),
                ),
              ),
              const SizedBox(height: 4),
              Text(AppLanguage.tr('${b.toStringAsFixed(0)}/100'), style: const TextStyle(color: Palette.muted, fontSize: 10)),
            ],
          ),
        );
    return [
      const SectionTitle(AppLanguage.tr('Fonda')),
      Panel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(children: [bias('XAUUSD', gold), bias('EURUSD', eu)]),
            const SizedBox(height: 12),
            Row(children: [bias('GBPUSD', gbp), bias('USDJPY', jpy)]),
            const SizedBox(height: 12),
            Row(children: [bias('EURJPY', eurjpy)]),
            const SizedBox(height: 12),
            Row(
              children: [
                Pill(gateOn ? 'GATE ON · seuil ${thr.round()}' : 'GATE OFF', gateOn ? Palette.gold : Palette.muted),
                const SizedBox(width: 8),
                Text(AppLanguage.tr('${latest[')report_date']} · ${latest['slot']}',
                    style: const TextStyle(color: Palette.muted, fontSize: 12)),
              ],
            ),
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
      const SectionTitle(AppLanguage.tr('Recap du jour')),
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
        const SectionTitle(AppLanguage.tr('Prochaine news (impact fort)')),
        const Panel(child: Text(AppLanguage.tr('Aucune news à fort impact enregistrée.'), style: TextStyle(color: Palette.muted))),
      ];
    }
    final e = upcoming.first;
    final t = toDt(e['event_time'])!;
    final soon = t.difference(now).inMinutes < 60;
    return [
      const SectionTitle(AppLanguage.tr('Prochaine news (impact fort)')),
      Panel(
        accent: soon ? Palette.amber : null,
        child: Row(
          children: [
            Pill('${e['country']}', Palette.gold),
            const SizedBox(width: 10),
            Expanded(child: Text(AppLanguage.tr('${e[')title']}', style: const TextStyle(fontWeight: FontWeight.w700))),
            Text(fmtCountdown(t.difference(now)),
                style: TextStyle(color: soon ? Palette.amber : Palette.muted, fontWeight: FontWeight.w700)),
          ],
        ),
      ),
    ];
  }
}
