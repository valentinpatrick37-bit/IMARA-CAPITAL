import 'dart:async';
import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class TradesTab extends StatefulWidget {
  const TradesTab({super.key});
  @override
  State<TradesTab> createState() => _TradesTabState();
}

class _TradesTabState extends State<TradesTab> {
  bool loading = true;
  String? error;
  Rows trades = [];
  Rows shadowRows = [];
  int historyMonths = 3;
  Rows openPositions = [];
  Rows dailyPnl = [];
  Rows signals = [];
  Rows accounts = [];
  Timer? _openPositionsTimer;
  int seg = 0;
  String historySource = 'live';
  DateTime month = DateTime(DateTime.now().year, DateTime.now().month, 1);

  @override
  void initState() {
    super.initState();
    refreshTick.addListener(_tick);
    load();
    _openPositionsTimer = Timer.periodic(const Duration(seconds: 5), (_) => loadOpenPositions());
  }

  @override
  void dispose() {
    refreshTick.removeListener(_tick);
    _openPositionsTimer?.cancel();
    super.dispose();
  }

  void _tick() => load();

  Future<void> load() async {
    try {
      final r = await Future.wait<dynamic>([
        Repo.trades(months: historyMonths), Repo.signals(), Repo.accounts(), Repo.openPositions(), Repo.dailyPnl(),
        historySource.startsWith('shadow_')
            ? Repo.shadowTrades(mode: historySource == 'shadow_raw' ? 'RAW' : 'LIVE-MIRROR', months: historyMonths)
            : Future.value(<Map<String, dynamic>>[]),
      ]);
      if (!mounted) return;
      setState(() {
        trades = r[0] as Rows;
        signals = r[1] as Rows;
        accounts = r[2] as Rows;
        openPositions = r[3] as Rows;
        dailyPnl = r[4] as Rows;
        shadowRows = r[5] as Rows;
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

  Future<void> loadOpenPositions() async {
    try {
      final rows = await Repo.openPositions();
      if (!mounted) return;
      setState(() => openPositions = rows);
    } catch (_) {
      // Keep the last successful snapshot visible; manual refresh reports errors.
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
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
                        const Padding(
                          padding: EdgeInsets.only(bottom: 9, left: 2),
                          child: Text(AppLanguage.tr('ACTIVITÉ DE TRADING'),
                              style: TextStyle(color: Palette.gold, fontSize: 11,
                                  fontWeight: FontWeight.w800, letterSpacing: 1.5)),
                        ),
                        SizedBox(
                          width: double.infinity,
                          child: SegmentedButton<int>(
                            segments: const [
                              ButtonSegment(value: 0, label: Text(AppLanguage.tr('Réels'))),
                              ButtonSegment(value: 1, label: Text(AppLanguage.tr('Signaux'))),
                              ButtonSegment(value: 2, label: Text(AppLanguage.tr('PnL'))),
                            ],
                            selected: {seg},
                            onSelectionChanged: (s) => setState(() => seg = s.first),
                          ),
                        ),
                        const SizedBox(height: 12),
                        if (seg != 1) AccountPicker(accounts: accounts),
                        if (seg == 0) ...[
                          const SizedBox(height: 8),
                          SingleChildScrollView(
                            scrollDirection: Axis.horizontal,
                            child: SegmentedButton<String>(
                            showSelectedIcon: false,
                            segments: const [
                              ButtonSegment(value: 'live', label: Text(AppLanguage.tr('Live'))),
                              ButtonSegment(value: 'backfill', label: Text(AppLanguage.tr('Backfill'))),
                              ButtonSegment(value: 'all', label: Text(AppLanguage.tr('All'))),
                              ButtonSegment(value: 'shadow_raw', label: Text(AppLanguage.tr('Shadow RAW'))),
                              ButtonSegment(value: 'shadow_live', label: Text(AppLanguage.tr('Shadow LIVE'))),
                            ],
                            selected: {historySource},
                            onSelectionChanged: (s) { setState(() => historySource = s.first); load(); },
                          ),
                          ),
                        ],
                        if (seg == 0) ...[
                          const SizedBox(height: 8),
                          Row(children: [
                            Text(AppLanguage.tr('Période'), style: TextStyle(color: Palette.muted)),
                            const SizedBox(width: 10),
                            DropdownButton<int>(
                              value: historyMonths,
                              items: const [3, 6, 9, 12].map((m) => DropdownMenuItem(value: m, child: Text(AppLanguage.tr('$m mois')))).toList(),
                              onChanged: (m) { if (m != null) { setState(() => historyMonths = m); load(); } },
                            ),
                          ]),
                        ],
                        ..._body(acc),
                      ],
                    ),
                  ),
                ),
    );
  }

  List<Widget> _body(String? acc) {
    if (seg == 1) return _signals();
    if (seg == 2) {
      final rows = dailyPnl.where((p) => acc == null || p['account_id'] == acc).toList();
      return [_pnlCalendar(rows)];
    }

    if (historySource.startsWith('shadow_')) {
      final rows = shadowRows.where((t) => acc == null || t['account_id'] == acc).toList();
      if (rows.isEmpty) return [const EmptyBox(icon: Icons.query_stats, title: AppLanguage.tr('Aucun trade Shadow'), text: AppLanguage.tr('Les simulations apparaîtront après publication par le bot et application de la migration Supabase.'))];
      return [Panel(padding: const EdgeInsets.all(12), child: Text(AppLanguage.tr('${historySource == ')shadow_raw' ? 'SHADOW RAW' : 'SHADOW LIVE-MIRROR'} · ${rows.length} trades · $historyMonths mois', style: const TextStyle(color: Palette.muted, fontWeight: FontWeight.w800))), ...rows.map(_shadowTile)];
    }
    final positions = openPositions.where((p) => acc == null || p['account_id'] == acc).toList();
    final closed = trades.where((t) {
      final accountMatches = acc == null || t['account_id'] == acc;
      final isClosed = t['close_time'] != null;
      final source = t['source'] ?? 'manual';
      final sourceMatches = historySource == 'all' ||
          (historySource == 'backfill' ? source == 'backfill' : source != 'backfill');
      return accountMatches && isClosed && sourceMatches;
    }).toList();
    final manualOpen = trades
        .where((t) => (acc == null || t['account_id'] == acc) &&
            t['close_time'] == null && t['source'] != 'mt5')
        .toList();
    if (positions.isEmpty && manualOpen.isEmpty && closed.isEmpty) {
      return [
        const EmptyBox(
          icon: Icons.show_chart,
          title: AppLanguage.tr('Aucun trade'),
          text: AppLanguage.tr('Les positions ouvertes apparaîtront automatiquement via TradeSync. Les trades clôturés restent dans l’historique.'),
        ),
      ];
    }
    return [
      if (positions.isNotEmpty) _openPositionsPanel(positions),
      ...manualOpen.map(_tradeTile),
      ...closed.map(_tradeTile),
    ];
  }

  Widget _openPositionsPanel(Rows positions) {
    final totals = <String, double>{};
    for (final p in positions) {
      final account = accounts.where((a) => a['id'] == p['account_id']).toList();
      final currency = account.isEmpty ? '—' : '${account.first['currency'] ?? 'USD'}';
      final net = (toD(p['profit']) ?? 0) + (toD(p['commission']) ?? 0) + (toD(p['swap']) ?? 0);
      totals[currency] = (totals[currency] ?? 0) + net;
    }
    String money(String currency, double value) =>
        '$currency ${value > 0 ? '+' : ''}${value.toStringAsFixed(2)}';

    return Panel(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(AppLanguage.tr('POSITIONS OUVERTES'), style: TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
              ),
              Pill('${positions.length} LIVE', Palette.green),
            ],
          ),
          const SizedBox(height: 8),
          for (final entry in totals.entries)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(AppLanguage.tr('PnL total · ${money(entry.key, entry.value)}'),
                  style: TextStyle(color: rColor(entry.value), fontWeight: FontWeight.w900)),
            ),
          const Divider(height: 12),
          for (final p in positions)
            Builder(builder: (context) {
              final account = accounts.where((a) => a['id'] == p['account_id']).toList();
              final currency = account.isEmpty ? '—' : '${account.first['currency'] ?? 'USD'}';
              final net = (toD(p['profit']) ?? 0) + (toD(p['commission']) ?? 0) + (toD(p['swap']) ?? 0);
              final opened = toDt(p['open_time']);
              return Padding(
                padding: const EdgeInsets.symmetric(vertical: 6),
                child: Row(
                  children: [
                    Container(width: 4, height: 38, color: p['side'] == 'LONG' ? Palette.green : Palette.red),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(AppLanguage.tr('${p[')symbol']} · ${p['side']}', style: const TextStyle(fontWeight: FontWeight.w800)),
                          Text(AppLanguage.tr('Vol. ${p[')volume'] ?? '—'} · ${opened == null ? '—' : fmtDateTime(opened)}',
                              style: const TextStyle(color: Palette.muted, fontSize: 11)),
                        ],
                      ),
                    ),
                    Text(money(currency, net),
                        style: TextStyle(color: rColor(net), fontWeight: FontWeight.w900)),
                  ],
                ),
              );
            }),
        ],
      ),
    );
  }

  Widget _shadowTile(Map<String, dynamic> t) {
    final r = toD(t['net_r']);
    final side = '${t['side']}' == 'BUY' ? 'LONG' : 'SHORT';
    final when = toDt(t['close_time']);
    return Panel(padding: const EdgeInsets.all(14), child: Row(children: [
      Container(width: 4, height: 42, color: side == 'LONG' ? Palette.green : Palette.red),
      const SizedBox(width: 12),
      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(AppLanguage.tr('${t[')symbol']} · $side', style: const TextStyle(fontWeight: FontWeight.w800)),
        const SizedBox(height: 3),
        Text(AppLanguage.tr('${when == null ? ')—' : fmtDateTime(when)} · ${t['strategy'] ?? '—'}', style: const TextStyle(color: Palette.muted, fontSize: 12)),
      ])),
      Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
        Text(r == null ? '—' : fmtR(r), style: TextStyle(color: r == null ? Palette.muted : rColor(r), fontWeight: FontWeight.w900, fontSize: 16)),
        const SizedBox(height: 3),
        Pill('${t['status'] ?? 'SHADOW'}', r == null ? Palette.muted : rColor(r)),
      ]),
    ]));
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
                Text(AppLanguage.tr('${t[')symbol']} · $side', style: const TextStyle(fontWeight: FontWeight.w800)),
                const SizedBox(height: 3),
                Text(AppLanguage.tr('${when != null ? fmtDateTime(when) : ')—'} · ${t['strategy'] ?? '—'}',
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
              Pill(t['source'] == 'backfill' ? 'BACKFILL' : (t['source'] == 'mt5' ? 'MT5' : 'MANUEL'), t['source'] == 'backfill' ? Palette.amber : (t['source'] == 'mt5' ? Palette.gold : Palette.muted)),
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
          title: AppLanguage.tr('Aucun signal'),
          text: AppLanguage.tr('Importe ton log Pine (Plus → Importer le log Pine) ou ajoute un signal avec +.'),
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
          Text(AppLanguage.tr('RÉSULTATS SIMULÉS PAR LE PINE'), style: TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
          const SizedBox(height: 8),
          for (final e in byStrat.entries)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Expanded(child: Text(AppLanguage.tr('${e.key} · ${e.value.length}'))),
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
                    Text(AppLanguage.tr('${s[')strategy']} · ${s['side']}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 3),
                    Text(AppLanguage.tr('${t != null ? fmtDateTime(t) : ')—'} · Q${s['quality_score'] ?? '—'} · ${s['session'] ?? '—'}',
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

  Widget _pnlCalendar(Rows rows) {
    final perDay = <int, Map<String, double>>{};
    final monthTotals = <String, double>{};
    for (final row in rows) {
      final rawDate = row['trade_date']?.toString();
      if (rawDate == null) continue;
      final date = DateTime.tryParse(rawDate);
      if (date == null || date.year != month.year || date.month != month.month) continue;
      final currency = '${row['currency'] ?? '—'}';
      final pnl = toD(row['net_pnl']) ?? 0;
      perDay.putIfAbsent(date.day, () => <String, double>{});
      perDay[date.day]![currency] = (perDay[date.day]![currency] ?? 0) + pnl;
      monthTotals[currency] = (monthTotals[currency] ?? 0) + pnl;
    }
    final daysInMonth = DateTime(month.year, month.month + 1, 0).day;
    final offset = (DateTime(month.year, month.month, 1).weekday + 6) % 7;
    const heads = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
    String money(String currency, double value) =>
        '$currency ${value > 0 ? '+' : ''}${value.toStringAsFixed(0)}';
    Color dayColor(int day) {
      final values = perDay[day]?.values.toList() ?? [];
      if (values.isEmpty) return Palette.surface2;
      if (values.every((value) => value > 0)) return const Color(0x332EC27E);
      if (values.every((value) => value < 0)) return const Color(0x33E5484D);
      return Palette.surface2;
    }
    final cells = <Widget>[
      for (final h in heads)
        Center(child: Text(h, style: const TextStyle(color: Palette.muted, fontWeight: FontWeight.w700))),
      for (var i = 0; i < offset; i++) const SizedBox.shrink(),
      for (var d = 1; d <= daysInMonth; d++)
        Container(
          margin: const EdgeInsets.all(2),
          decoration: BoxDecoration(
            color: dayColor(d),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(AppLanguage.tr('$d'), style: const TextStyle(color: Palette.muted, fontSize: 10)),
              if (perDay.containsKey(d))
                for (final entry in perDay[d]!.entries.take(2))
                  Text(money(entry.key, entry.value),
                      maxLines: 1,
                      overflow: TextOverflow.clip,
                      style: TextStyle(color: rColor(entry.value), fontWeight: FontWeight.w800, fontSize: 9)),
            ],
          ),
        ),
    ];
    const months = ['Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin', 'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre'];
    return Panel(
      padding: const EdgeInsets.all(14),
      child: Column(
        children: [
          Row(
            children: [
              const Icon(Icons.calendar_month_rounded, color: Palette.gold, size: 19),
              const SizedBox(width: 8),
              const Expanded(child: Text(AppLanguage.tr('CALENDRIER P&L'),
                  style: TextStyle(color: Palette.muted, fontSize: 10,
                      fontWeight: FontWeight.w800, letterSpacing: 1.1))),
              IconButton(
                icon: const Icon(Icons.chevron_left),
                onPressed: () => setState(() => month = DateTime(month.year, month.month - 1, 1)),
              ),
              Expanded(
                child: Column(
                  children: [
                    Text(AppLanguage.tr('${months[month.month - 1]} ${month.year}'),
                        style: const TextStyle(fontWeight: FontWeight.w900, fontSize: 15)),
                    const SizedBox(height: 3),
                    for (final entry in monthTotals.entries)
                      Text(money(entry.key, entry.value),
                          style: TextStyle(color: rColor(entry.value), fontWeight: FontWeight.w900, fontSize: 13)),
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
