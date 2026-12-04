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


class _LiveTabState extends State<LiveTab> {
  StreamSubscription<List<Map<String, dynamic>>>? _sub;
  StreamSubscription? _authSub;
  Timer? _timer;
  Rows _positions = [];
  Rows _events = [];
  Rows _accounts = [];
  bool _loading = true;
  bool _realtimeConnected = false;
  bool _connectBusy = false;
  String? _error;
  DateTime _lastRealtimeAttempt = DateTime.fromMillisecondsSinceEpoch(0);

  @override
  void initState() {
    super.initState();
    _init();
    refreshTick.addListener(_refreshLiveData);
    _timer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (!mounted) return;
      setState(() {});
      _refreshLiveData();
      _ensureRealtimeAuth();
      if (!_realtimeConnected &&
          DateTime.now().difference(_lastRealtimeAttempt).inSeconds >= 30) {
        _connectRealtime();
      }
    });
    _authSub = Repo.sb.auth.onAuthStateChange.listen(
      (state) async {
        final session = state.session;
        if (session != null) {
          try {
            await Repo.sb.realtime.setAuth(session.accessToken);
          } catch (e) {
            if (mounted) setState(() {
              _realtimeConnected = false;
              _error = 'Renouvellement Realtime en cours : $e';
            });
          }
          if (state.event == AuthChangeEvent.tokenRefreshed ||
              state.event == AuthChangeEvent.signedIn) {
            _connectRealtime();
          }
        }
      },
      onError: (Object error, StackTrace stackTrace) {
        if (mounted) setState(() {
          _realtimeConnected = false;
          _error = 'Événement d’authentification : $error';
        });
      },
    );
  }

  @override
  void dispose() {
    refreshTick.removeListener(_refreshLiveData);
    _timer?.cancel();
    _sub?.cancel();
    _authSub?.cancel();
    super.dispose();
  }

  Future<void> _init() async {
    try {
      _accounts = await Repo.accounts();
      await _ensureRealtimeAuth();
      await Future.wait([_loadPositions(), _loadEvents()]);
      await _connectRealtime();
    } catch (e) {
      if (mounted) setState(() {
        _error = '$e';
        _loading = false;
      });
    }
    if (mounted && _loading) setState(() => _loading = false);
  }

  Future<void> _ensureRealtimeAuth() async {
    try {
      var session = Repo.sb.auth.currentSession;
      if (session == null) return;
      if (session.isExpired) {
        final refreshed = await Repo.sb.auth.refreshSession();
        session = refreshed.session ?? Repo.sb.auth.currentSession;
      }
      if (session != null) {
        await Repo.sb.realtime.setAuth(session.accessToken);
      }
    } catch (e) {
      if (mounted) setState(() {
        _realtimeConnected = false;
        _error = 'Session Supabase à renouveler : $e';
      });
    }
  }

  Future<void> _connectRealtime() async {
    if (_connectBusy || !mounted) return;
    _connectBusy = true;
    _lastRealtimeAttempt = DateTime.now();
    try {
      await _ensureRealtimeAuth();
      await _sub?.cancel();
      if (!mounted) return;

      _sub = Repo.sb
          .from('live_positions')
          .stream(primaryKey: ['account_id', 'ticket'])
          .eq('user_id', Repo.uid)
          .listen(
        (rows) {
          if (!mounted) return;
          setState(() {
            _positions = List<Map<String, dynamic>>.from(rows);
            _loading = false;
            _realtimeConnected = true;
            _error = null;
          });
        },
        onError: (Object error, StackTrace stackTrace) {
          if (!mounted) return;
          setState(() {
            _realtimeConnected = false;
            _error = 'Realtime indisponible (actualisation de secours active) : $error';
          });
        },
        onDone: () {
          if (mounted) setState(() => _realtimeConnected = false);
        },
      );
    } catch (e) {
      if (mounted) setState(() {
        _realtimeConnected = false;
        _error = 'Connexion Realtime impossible (actualisation de secours active) : $e';
      });
    } finally {
      _connectBusy = false;
      if (mounted && _loading) setState(() => _loading = false);
    }
  }

  Future<void> _refreshLiveData() async {
    await Future.wait([_loadPositions(), _loadEvents()]);
  }

  Future<void> _loadPositions() async {
    try {
      final rows = await Repo.sb
          .from('live_positions')
          .select()
          .eq('user_id', Repo.uid)
          .order('updated_at', ascending: false);
      if (mounted) setState(() {
        _positions = List<Map<String, dynamic>>.from(rows);
        _loading = false;
      });
    } catch (e) {
      if (mounted && !_realtimeConnected) setState(() {
        _error = 'Lecture des positions indisponible : $e';
        _loading = false;
      });
    }
  }

  Future<void> _loadEvents() async {
    try {
      final rows = await Repo.sb
          .from('trade_events')
          .select()
          .eq('user_id', Repo.uid)
          .order('created_at', ascending: false)
          .limit(30);
      if (mounted) setState(() => _events = List<Map<String, dynamic>>.from(rows));
    } catch (_) {}
  }

  double? _d(dynamic value) =>
      value == null ? null : (value is num ? value.toDouble() : double.tryParse('$value'));

  String _f(dynamic value, {int dec = 2}) {
    final number = _d(value);
    return number == null ? '-' : number.toStringAsFixed(dec);
  }

  String _accName(dynamic id) {
    for (final account in _accounts) {
      if (account['id'] == id) return '${account['name'] ?? ''}';
    }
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
          onRefresh: _loadEvents,
          child: ListView(padding: const EdgeInsets.all(16), children: [
            AccountPicker(accounts: _accounts),
            if (_error != null)
              Panel(child: Text('Synchronisation temps réel indisponible : $_error\nLes positions restent relues automatiquement toutes les 15 secondes ; vérifie la connexion et la session Supabase.', style: const TextStyle(color: Palette.amber, fontSize: 12))),
            Panel(child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
              Kpi('TRADES EN COURS', '${pos.length}'),
              Kpi('P/L FLOTTANT', '${total >= 0 ? '+' : ''}${total.toStringAsFixed(2)}', color: total >= 0 ? Palette.green : Palette.red),
            ])),
            const SizedBox(height: 12),
            if (pos.isEmpty)
              const EmptyBox(icon: Icons.hourglass_empty, title: 'Aucun trade en cours', text: 'Les positions ouvertes du compte apparaissent ici en temps réel, publiées par le bot.')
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