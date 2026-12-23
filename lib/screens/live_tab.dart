import 'dart:async';
import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

/// Trades en cours, publiés par le bot dans live_positions (temps réel) + derniers événements (trade_events).
class LiveTab extends StatefulWidget {
  const LiveTab({super.key});
  @override
  State<LiveTab> createState() => _LiveTabState();
}

class _LiveTabState extends State<LiveTab> {
  StreamSubscription<List<Map<String, dynamic>>>? _sub;
  Timer? _timer;
  Rows _positions = [];
  Rows _events = [];
  Rows _accounts = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _init();
    refreshTick.addListener(_refreshAll);
    // Realtime is the fast path; polling is the recovery path if the socket
    // drops, the phone sleeps, or the JWT is refreshed in the background.
    _timer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (mounted) _refreshAll();
    });
  }

  @override
  void dispose() {
    refreshTick.removeListener(_refreshAll);
    _timer?.cancel();
    _sub?.cancel();
    super.dispose();
  }

  Future<void> _init() async {
    try {
      _accounts = await Repo.accounts();
      _sub = Repo.sb
          .from('live_positions')
          .stream(primaryKey: ['account_id', 'ticket'])
          .eq('user_id', Repo.uid)
          .listen(
        (rows) {
          if (mounted) setState(() {
            _positions = List<Map<String, dynamic>>.from(rows);
            _loading = false;
            _error = null;
          });
        },
        onError: (e) {
          if (mounted) setState(() { _error = 'Realtime indisponible : $e'; _loading = false; });
        },
      );
      await _refreshAll();
    } catch (e) {
      if (mounted) setState(() { _error = '$e'; _loading = false; });
    }
    if (mounted && _loading) setState(() => _loading = false);
  }

  Future<void> _refreshAll() async {
    await Future.wait([_loadPositions(), _loadEvents()]);
  }

  Future<void> _loadPositions() async {
    try {
      final r = await Repo.sb
          .from('live_positions')
          .select()
          .eq('user_id', Repo.uid)
          .order('updated_at', ascending: false);
      if (mounted) setState(() {
        _positions = List<Map<String, dynamic>>.from(r);
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (mounted) setState(() { _error = 'Lecture des positions impossible : $e'; _loading = false; });
    }
  }

  Future<void> _loadEvents() async {
    try {
      final r = await Repo.sb.from('trade_events').select().order('created_at', ascending: false).limit(30);
      if (mounted) setState(() => _events = List<Map<String, dynamic>>.from(r));
    } catch (e) {
      if (mounted && _positions.isEmpty) setState(() => _error = 'Événements indisponibles : $e');
    }
  }

  double? _d(dynamic v) => v == null ? null : (v is num ? v.toDouble() : double.tryParse('$v'));
  String _f(dynamic v, {int dec = 2}) { final d = _d(v); return d == null ? '-' : d.toStringAsFixed(dec); }
  String _accName(dynamic id) {
    for (final a in _accounts) { if (a['id'] == id) return '${a['name'] ?? ''}'; }
    return '';
  }

  Widget _card(Map<String, dynamic> p) {
    final profit = _d(p['profit']) ?? 0;
    final buy = '${p['side']}' == 'BUY';
    final upd = DateTime.tryParse('${p['updated_at']}');
    final age = upd == null ? null : DateTime.now().toUtc().difference(upd.toUtc());
    final stale = age != null && age.inSeconds > 60;
    final ageText = age == null ? '' : (age.inSeconds < 60 ? 'live' : 'maj il y a ${age.inMinutes} min');
    return Panel(
      accent: profit >= 0 ? Palette.green : Palette.red,
      padding: const EdgeInsets.all(12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Text(AppLanguage.tr('${p[')symbol']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(width: 8),
          Pill(buy ? 'BUY' : 'SELL', buy ? Palette.green : Palette.red),
          const Spacer(),
          Text(AppLanguage.tr('${profit >= 0 ? ')+' : ''}${profit.toStringAsFixed(2)}', style: TextStyle(color: profit >= 0 ? Palette.green : Palette.red, fontWeight: FontWeight.w800, fontSize: 18)),
        ]),
        const SizedBox(height: 6),
        Text(AppLanguage.tr('${_f(p[')volume'])} lot · entrée ${_f(p['price_open'], dec: 3)} → ${_f(p['price_current'], dec: 3)}', style: const TextStyle(color: Palette.text)),
        const SizedBox(height: 2),
        Text(AppLanguage.tr('SL ${_f(p[')sl'], dec: 3)} · TP ${_f(p['tp'], dec: 3)} · ${p['strategy'] ?? ''}', style: const TextStyle(color: Palette.muted, fontSize: 12)),
        const SizedBox(height: 2),
        Row(children: [
          Expanded(child: Text(_accName(p['account_id']), style: const TextStyle(color: Palette.muted, fontSize: 12))),
          Text(ageText, style: TextStyle(color: stale ? Palette.amber : Palette.green, fontSize: 11)),
        ]),
      ]),
    );
  }

  Widget _eventTile(Map<String, dynamic> e) {
    final kind = '${e['event']}';
    final icon = kind == 'opened' ? Icons.rocket_launch_outlined : kind == 'closed' ? Icons.flag_outlined : kind == 'killswitch' ? Icons.gpp_bad_outlined : Icons.block;
    final color = kind == 'killswitch' ? Palette.red : kind == 'blocked' ? Palette.amber : Palette.gold;
    final t = DateTime.tryParse('${e['created_at']}')?.toLocal();
    final pr = _d(e['profit']);
    final label = kind == 'opened' ? 'Ouvert' : kind == 'closed' ? 'Clos' : kind == 'killswitch' ? 'Kill Switch' : 'Bloqué';
    final detail = [
      if ('${e['symbol'] ?? ''}'.isNotEmpty) '${e['symbol']}',
      if ('${e['side'] ?? ''}'.isNotEmpty) '${e['side']}',
      if (pr != null) '${pr >= 0 ? '+' : ''}${pr.toStringAsFixed(2)}',
      if ('${e['message'] ?? ''}'.isNotEmpty) '${e['message']}',
    ].join(' · ');
    return ListTile(
      dense: true, contentPadding: EdgeInsets.zero,
      leading: Icon(icon, color: color, size: 20),
      title: Text(AppLanguage.tr('$label · $detail'), style: const TextStyle(fontSize: 13)),
      subtitle: Text(AppLanguage.tr('${t == null ? ')' : fmtDateTime(t)} · ${_accName(e['account_id'])}', style: const TextStyle(color: Palette.muted, fontSize: 11)),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) return const LoadingBox();
    return ValueListenableBuilder<String?>(
      valueListenable: selectedAccountId,
      builder: (context, sel, _) {
        final pos = _positions.where((p) => sel == null || p['account_id'] == sel).toList()
          ..sort((a, b) => '${a['symbol']}'.compareTo('${b['symbol']}'));
        final evs = _events.where((e) => sel == null || e['account_id'] == sel).take(15).toList();
        final total = pos.fold<double>(0, (s, p) => s + (_d(p['profit']) ?? 0));
        return RefreshIndicator(
          onRefresh: _refreshAll,
          child: ListView(padding: const EdgeInsets.all(16), children: [
            const Padding(
              padding: EdgeInsets.only(left: 2, bottom: 10),
              child: Text(AppLanguage.tr('POSITIONS & EXÉCUTION LIVE'), style: TextStyle(color: Palette.gold, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 1.4)),
            ),
            AccountPicker(accounts: _accounts),
            if (_error != null)
              Panel(child: Text(AppLanguage.tr('Synchronisation indisponible : $_error\nVérifie que les tables live_positions / trade_events existent (SQL imara_live_sync.sql).'), style: const TextStyle(color: Palette.red, fontSize: 12))),
            Panel(padding: const EdgeInsets.all(12), child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
              Kpi('TRADES EN COURS', '${pos.length}'),
              Kpi('P/L FLOTTANT', '${total >= 0 ? '+' : ''}${total.toStringAsFixed(2)}', color: total >= 0 ? Palette.green : Palette.red),
            ])),
            const SizedBox(height: 12),
            if (pos.isEmpty)
              const EmptyBox(icon: Icons.hourglass_empty, title: AppLanguage.tr('Aucun trade en cours'), text: AppLanguage.tr('Les positions ouvertes du compte apparaissent ici en temps réel, publiées par le bot.'))
            else
              for (final p in pos) _card(p),
            const SectionTitle(AppLanguage.tr('Derniers événements')),
            if (evs.isEmpty) Text(AppLanguage.tr('Aucun événement pour le moment.'), style: TextStyle(color: Palette.muted)) else for (final e in evs) _eventTile(e),
          ]),
        );
      },
    );
  }
}