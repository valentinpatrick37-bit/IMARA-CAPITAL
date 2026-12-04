import 'dart:async';
import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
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

class _LiveTabState extends State<LiveTab> with WidgetsBindingObserver {
  StreamSubscription<List<Map<String, dynamic>>>? _sub;
  StreamSubscription<AuthState>? _authSub;
  Timer? _timer;
  Rows _positions = [];
  Rows _events = [];
  Rows _accounts = [];
  bool _loading = true;
  bool _restBusy = false;
  bool _realtimeBusy = false;
  String? _error;
  String? _realtimeError;
  DateTime? _lastRestSync;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    refreshTick.addListener(_onRefreshTick);
    _authSub = Repo.sb.auth.onAuthStateChange.listen((state) {
      if (state.event == AuthChangeEvent.tokenRefreshed ||
          state.event == AuthChangeEvent.signedIn) {
        unawaited(_restartRealtime());
      }
    });
    unawaited(_init());
    _timer = Timer.periodic(const Duration(seconds: 15), (_) {
      unawaited(_refreshAll(reconnect: _sub == null || _realtimeError != null));
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    refreshTick.removeListener(_onRefreshTick);
    _timer?.cancel();
    _authSub?.cancel();
    _sub?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(_restartRealtime());
      unawaited(_refreshAll());
    }
  }

  void _onRefreshTick() {
    unawaited(_refreshAll(reconnect: _sub == null || _realtimeError != null));
  }

  Future<void> _init() async {
    try {
      _accounts = await Repo.accounts();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
    await _refreshAll(reconnect: true);
  }

  Future<void> _ensureValidSession() async {
    var session = Repo.sb.auth.currentSession;
    if (session == null) {
      throw StateError('Session IMARA absente. Reconnecte-toi.');
    }
    final expiresAt = session.expiresAt;
    final refreshSoon = expiresAt == null ||
        expiresAt <= DateTime.now().add(const Duration(minutes: 1)).millisecondsSinceEpoch ~/ 1000;
    if (session.isExpired || refreshSoon) {
      final refreshed = await Repo.sb.auth.refreshSession();
      session = refreshed.session;
    }
    if (session == null || session.accessToken.isEmpty) {
      throw StateError('Impossible de renouveler la session IMARA. Reconnecte-toi.');
    }
    await Repo.sb.realtime.setAuth(session.accessToken);
  }

  Future<void> _restartRealtime() async {
    if (_realtimeBusy) return;
    _realtimeBusy = true;
    try {
      await _ensureValidSession();
      await _sub?.cancel();
      _sub = Repo.sb
          .from('live_positions')
          .stream(primaryKey: ['account_id', 'ticket'])
          .eq('user_id', Repo.uid)
          .listen(
        (_) => unawaited(_refreshAll()),
        onError: (e) {
          if (mounted) setState(() => _realtimeError = '$e');
        },
      );
      if (mounted) setState(() => _realtimeError = null);
    } catch (e) {
      if (mounted) setState(() => _realtimeError = '$e');
    } finally {
      _realtimeBusy = false;
    }
  }

  Map<String, dynamic> _normalizeOpenPosition(Map<String, dynamic> row) {
    final rawSide = '${row['side'] ?? ''}'.toUpperCase();
    return {
      ...row,
      'ticket': row['ticket'] ?? row['position_id'],
      'price_open': row['price_open'] ?? row['entry_price'],
      'price_current': row['price_current'] ?? row['current_price'],
      'sl': row['sl'] ?? row['initial_sl'],
      'side': rawSide == 'LONG' ? 'BUY' : rawSide == 'SHORT' ? 'SELL' : rawSide,
      'strategy': row['strategy'] ?? 'MT5',
      'updated_at': row['updated_at'] ?? row['open_time'],
    };
  }

  Map<String, dynamic> _normalizeLivePosition(Map<String, dynamic> row) {
    final rawSide = '${row['side'] ?? ''}'.toUpperCase();
    return {
      ...row,
      'side': rawSide == 'LONG' ? 'BUY' : rawSide == 'SHORT' ? 'SELL' : rawSide,
    };
  }

  String _positionKey(Map<String, dynamic> row) {
    final id = row['ticket'] ?? row['position_id'] ?? row['fingerprint'];
    return '${row['account_id'] ?? ''}|${id ?? '${row['symbol']}|${row['open_time']}'}';
  }

  Future<void> _refreshAll({bool reconnect = false}) async {
    if (_restBusy) return;
    _restBusy = true;
    try {
      await _ensureValidSession();
      if (_accounts.isEmpty) _accounts = await Repo.accounts();
      final openRows = await Repo.openPositions();
      final liveRows = await Repo.livePositions();
      final eventRows = await Repo.liveTradeEvents(limit: 30);

      final merged = <String, Map<String, dynamic>>{};
      for (final raw in openRows) {
        final row = _normalizeOpenPosition(raw);
        merged[_positionKey(row)] = row;
      }
      // Le publisher direct du bot fournit le prix courant; il prime sur le miroir API.
      for (final raw in liveRows) {
        final row = _normalizeLivePosition(raw);
        merged[_positionKey(row)] = row;
      }
      if (mounted) {
        setState(() {
          _positions = merged.values.toList()
            ..sort((a, b) => '${a['symbol']}'.compareTo('${b['symbol']}'));
          _events = eventRows;
          _lastRestSync = DateTime.now();
          _error = null;
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) setState(() { _error = '$e'; _loading = false; });
    } finally {
      _restBusy = false;
    }
    if (reconnect && !_realtimeBusy && (_sub == null || _realtimeError != null)) {
      await _restartRealtime();
    }
  }

  Future<void> _manualRefresh() async {
    try {
      await _ensureValidSession();
      await _restartRealtime();
      await _refreshAll();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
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
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Text('${p['symbol']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(width: 8),
          Pill(buy ? 'BUY' : 'SELL', buy ? Palette.green : Palette.red),
          const Spacer(),
          Text('${profit >= 0 ? '+' : ''}${profit.toStringAsFixed(2)}', style: TextStyle(color: profit >= 0 ? Palette.green : Palette.red, fontWeight: FontWeight.w800, fontSize: 18)),
        ]),
        const SizedBox(height: 6),
        Text('${_f(p['volume'])} lot · entrée ${_f(p['price_open'], dec: 3)} → ${_f(p['price_current'], dec: 3)}', style: const TextStyle(color: Palette.text)),
        const SizedBox(height: 2),
        Text('SL ${_f(p['sl'], dec: 3)} · TP ${_f(p['tp'], dec: 3)} · ${p['strategy'] ?? ''}', style: const TextStyle(color: Palette.muted, fontSize: 12)),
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
      title: Text('$label · $detail', style: const TextStyle(fontSize: 13)),
      subtitle: Text('${t == null ? '' : fmtDateTime(t)} · ${_accName(e['account_id'])}', style: const TextStyle(color: Palette.muted, fontSize: 11)),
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
          onRefresh: _manualRefresh,
          child: ListView(padding: const EdgeInsets.all(16), children: [
            AccountPicker(accounts: _accounts),
            if (_error != null)
              Panel(child: Text('Lecture Supabase indisponible : $_error', style: const TextStyle(color: Palette.red, fontSize: 12))),
            if (_realtimeError != null)
              Panel(child: Text('Temps réel temporairement indisponible ; les positions restent rechargées par REST toutes les 15 secondes. $_realtimeError', style: const TextStyle(color: Palette.amber, fontSize: 12))),
            if (_lastRestSync != null)
              Padding(
                padding: const EdgeInsets.only(top: 6, bottom: 8),
                child: Text('Dernière synchronisation : ${fmtDateTime(_lastRestSync!.toLocal())}',
                    style: const TextStyle(color: Palette.muted, fontSize: 11)),
              ),
            Panel(child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
              Kpi('TRADES EN COURS', '${pos.length}'),
              Kpi('P/L FLOTTANT', '${total >= 0 ? '+' : ''}${total.toStringAsFixed(2)}', color: total >= 0 ? Palette.green : Palette.red),
            ])),
            const SizedBox(height: 12),
            if (pos.isEmpty)
              const EmptyBox(icon: Icons.hourglass_empty, title: 'Aucun trade en cours', text: 'Aucune position ouverte n’a été trouvée dans les synchronisations MT5 ou du bot.')
            else
              for (final p in pos) _card(p),
            const SectionTitle('Derniers événements'),
            if (evs.isEmpty) const Text('Aucun événement pour le moment.', style: TextStyle(color: Palette.muted)) else for (final e in evs) _eventTile(e),
          ]),
        );
      },
    );
  }
}