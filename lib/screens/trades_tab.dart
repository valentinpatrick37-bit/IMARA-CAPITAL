import 'package:flutter/material.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';
import 'forms.dart';

class TradesTab extends StatefulWidget {
  const TradesTab({super.key});
  @override
  State<TradesTab> createState() => _TradesTabState();
}

class _TradesTabState extends State<TradesTab> {
  bool loading = true;
  String? error;
  Rows trades = [];
  Rows signals = [];
  Rows accounts = [];
  int seg = 0;
  DateTime month = DateTime(DateTime.now().year, DateTime.now().month, 1);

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
      final r = await Future.wait<dynamic>([Repo.trades(), Repo.signals(), Repo.accounts()]);
      if (!mounted) return;
      setState(() {
        trades = r[0] as Rows;
        signals = r[1] as Rows;
        accounts = r[2] as Rows;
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
    return Scaffold(
      backgroundColor: Colors.transparent,
      floatingActionButton: seg == 2
          ? null
          : FloatingActionButton(
              onPressed: () => seg == 0 ? showAddTradeSheet(context) : showAddSignalSheet(context),
              child: const Icon(Icons.add),
            ),
      body: loading
          ? const LoadingBox()
          : error != null
              ? ErrorBox(message: error!, onRetry: load)
              : ValueListenableBuilder<String?>(
                  valueListenable: selectedAccountId,
                  builder: (context, acc, _) => RefreshIndicator(
                    color: Palette.gold,
                    onRefresh: load,
                    child: ListView(
                      padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
                      children: [
                        SizedBox(
                          width: double.infinity,
                          child: SegmentedButton<int>(
                            segments: const [
                              ButtonSegment(value: 0, label: Text('Réels')),
                              ButtonSegment(value: 1, label: Text('Signaux')),
                              ButtonSegment(value: 2, label: Text('PnL')),
                            ],
                            selected: {seg},
                            onSelectionChanged: (s) => setState(() => seg = s.first),
                          ),
                        ),
                        const SizedBox(height: 12),
                        if (seg != 1) AccountPicker(accounts: accounts),
                        ..._body(acc),
                      ],
                    ),
                  ),
                ),
    );
  }

  List<Widget> _body(String? acc) {
    if (seg == 1) return _signals();
    final list = trades.where((t) => acc == null || t['account_id'] == acc).toList();
    if (seg == 2) return [_pnlCalendar(list)];
    if (list.isEmpty) {
      return [
        const EmptyBox(
          icon: Icons.show_chart,
          title: 'Aucun trade',
          text: 'Les trades MT5 arriveront via l’EA TradeSync. En attendant, ajoute-les avec le bouton +.',
        ),
      ];
    }
    return list.map(_tradeTile).toList();
  }

  Widget _tradeTile(Map<String, dynamic> t) {
    final r = toD(t['r_multiple']);
    final side = '${t['side']}';
    final when = toDt(t['close_time']) ?? toDt(t['open_time']);
    final isOpen = t['close_time'] == null;
    return Panel(
      padding: const EdgeInsets.all(14),
      child: Row(
        children: [
          Container(width: 4, height: 42, color: side == 'LONG' ? Palette.green : Palette.red),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${t['symbol']} · $side', style: const TextStyle(fontWeight: FontWeight.w800)),
                const SizedBox(height: 3),
                Text(
                  '${when != null ? fmtDateTime(when) : '—'} · ${t['strategy'] ?? '—'}',
                  style: const TextStyle(color: Palette.muted, fontSize: 12),
                ),
              ],
            ),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                isOpen ? 'OUVERT' : (r != null ? fmtR(r) : '—'),
                style: TextStyle(
                  color: isOpen ? Palette.amber : (r != null ? rColor(r) : Palette.muted),
                  fontWeight: FontWeight.w900,
                  fontSize: 16,
                ),
              ),
              const SizedBox(height: 3),
              Pill(t['source'] == 'mt5' ? 'MT5' : 'MANUEL', t['source'] == 'mt5' ? Palette.gold : Palette.muted),
            ],
          ),
        ],
      ),
    );
  }

  List<Widget> _signals() {
    if (signals.isEmpty) {
      return [
        const EmptyBox(
          icon: Icons.sensors,
          title: 'Aucun signal',
          text: 'Importe ton log Pine (Plus → Importer le log Pine) ou ajoute un signal avec +.',
        ),
      ];
    }
    final byStrat = <String, List<double>>{};
    for (final s in signals) {
      final r = toD(s['r']);
      if (r != null) byStrat.putIfAbsent('${s['strategy']}', () => []).add(r);
    }
    final head = Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('RÉSULTATS SIMULÉS PAR LE PINE', style: TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
          const SizedBox(height: 8),
          for (final e in byStrat.entries)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Expanded(child: Text('${e.key} · ${e.value.length}')),
                  Text(fmtR(e.value.fold<double>(0.0, (a, b) => a + b)),
                      style: TextStyle(
                          color: rColor(e.value.fold<double>(0.0, (a, b) => a + b)), fontWeight: FontWeight.w800)),
                ],
              ),
            ),
        ],
      ),
    );
    return [
      head,
      ...signals.map((s) {
        final r = toD(s['r']);
        final res = '${s['result'] ?? ''}';
        final c = res == 'WIN' ? Palette.green : (res == 'LOSS' ? Palette.red : Palette.amber);
        final t = toDt(s['time_utc']);
        return Panel(
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${s['strategy']} · ${s['side']}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 3),
                    Text(
                      '${t != null ? fmtDateTime(t) : '—'} · Q${s['quality_score'] ?? '—'} · ${s['session'] ?? '—'}',
                      style: const TextStyle(color: Palette.muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(r != null ? fmtR(r) : '—', style: TextStyle(color: r != null ? rColor(r) : Palette.muted, fontWeight: FontWeight.w900)),
                  const SizedBox(height: 3),
                  if (res.isNotEmpty) Pill(res, c),
                ],
              ),
            ],
          ),
        );
      }),
    ];
  }

  Widget _pnlCalendar(Rows list) {
    final perDay = <int, double>{};
    var monthTotal = 0.0;
    for (final t in list) {
      final ct = toDt(t['close_time']);
      final r = toD(t['r_multiple']);
      if (ct == null || r == null) continue;
      if (ct.year == month.year && ct.month == month.month) {
        perDay[ct.day] = (perDay[ct.day] ?? 0.0) + r;
        monthTotal += r;
      }
    }
    final daysInMonth = DateTime(month.year, month.month + 1, 0).day;
    final offset = (DateTime(month.year, month.month, 1).weekday + 6) % 7;
    const heads = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
    final cells = <Widget>[
      for (final h in heads)
        Center(child: Text(h, style: const TextStyle(color: Palette.muted, fontWeight: FontWeight.w700))),
      for (var i = 0; i < offset; i++) const SizedBox.shrink(),
      for (var d = 1; d <= daysInMonth; d++)
        Container(
          margin: const EdgeInsets.all(2),
          decoration: BoxDecoration(
            color: perDay.containsKey(d)
                ? (perDay[d]! > 0 ? const Color(0x332EC27E) : (perDay[d]! < 0 ? const Color(0x33E5484D) : Palette.surface2))
                : Palette.surface2,
            borderRadius: BorderRadius.circular(8),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text('$d', style: const TextStyle(color: Palette.muted, fontSize: 10)),
              if (perDay.containsKey(d))
                Text(perDay[d]!.toStringAsFixed(1),
                    style: TextStyle(color: rColor(perDay[d]!), fontWeight: FontWeight.w800, fontSize: 12)),
            ],
          ),
        ),
    ];
    const months = ['Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin', 'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre'];
    return Panel(
      child: Column(
        children: [
          Row(
            children: [
              IconButton(
                icon: const Icon(Icons.chevron_left),
                onPressed: () => setState(() => month = DateTime(month.year, month.month - 1, 1)),
              ),
              Expanded(
                child: Column(
                  children: [
                    Text('${months[month.month - 1]} ${month.year}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    Text(fmtR(monthTotal), style: TextStyle(color: rColor(monthTotal), fontWeight: FontWeight.w900)),
                  ],
                ),
              ),
              IconButton(
                icon: const Icon(Icons.chevron_right),
                onPressed: () => setState(() => month = DateTime(month.year, month.month + 1, 1)),
              ),
            ],
          ),
          const SizedBox(height: 8),
          GridView.count(
            crossAxisCount: 7,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            childAspectRatio: 0.9,
            children: cells,
          ),
        ],
      ),
    );
  }
}
