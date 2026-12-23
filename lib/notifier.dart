import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import 'repo.dart';

/// Notifications de trades (ouverture, clôture, kill switch) reçues en temps réel depuis Supabase (table trade_events),
/// alimentée par le bot. Fonctionne tant que l'application est ouverte ou active en arrière-plan.
class Notifier {
  Notifier._();
  static final Notifier instance = Notifier._();

  final FlutterLocalNotificationsPlugin _plugin = FlutterLocalNotificationsPlugin();
  RealtimeChannel? _channel;
  RealtimeChannel? _strategyChannel;
  bool _ready = false;
  int _seq = 1000;
  final Map<String, String> _accountNames = {};

  bool on = true;
  bool sound = true;
  bool vibrate = true;
  bool blocked = false; // notifier aussi les trades bloqués par le RiskGuard
  bool governorOn = true;
  bool optimizerOn = true;

  Future<void> loadPrefs() async {
    final p = await SharedPreferences.getInstance();
    on = p.getBool('notif_on') ?? true;
    sound = p.getBool('notif_sound') ?? true;
    vibrate = p.getBool('notif_vibrate') ?? true;
    blocked = p.getBool('notif_blocked') ?? false;
    governorOn = p.getBool('notif_governor') ?? true;
    optimizerOn = p.getBool('notif_optimizer') ?? true;
  }

  Future<void> savePrefs() async {
    final p = await SharedPreferences.getInstance();
    await p.setBool('notif_on', on);
    await p.setBool('notif_sound', sound);
    await p.setBool('notif_vibrate', vibrate);
    await p.setBool('notif_blocked', blocked);
    await p.setBool('notif_governor', governorOn);
    await p.setBool('notif_optimizer', optimizerOn);
  }

  // Sur Android 8+, le son et la vibration dépendent du canal : un canal par combinaison.
  static String _channelId(bool s, bool v) => 'imara_trades_${s ? 's' : 'x'}${v ? 'v' : 'x'}';
  String get _currentChannel => _channelId(sound, vibrate);

  Future<void> init() async {
    if (_ready || kIsWeb) return;
    await loadPrefs();
    await _plugin.initialize(const InitializationSettings(android: AndroidInitializationSettings('@mipmap/ic_launcher')));
    final android = _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    for (final s in [true, false]) {
      for (final v in [true, false]) {
        await android?.createNotificationChannel(AndroidNotificationChannel(
          _channelId(s, v),
          'Trades IMARA${s ? ' · son' : ''}${v ? ' · vibration' : ''}',
          description: 'Alertes de trades détectés par le bot',
          importance: (s || v) ? Importance.high : Importance.low,
          playSound: s,
          enableVibration: v,
        ));
      }
    }
    await android?.requestNotificationsPermission();
    _ready = true;
  }

  Future<void> start() async {
    try {
      await init();
      await stop();
      await loadPrefs();
      if (!on) return;
      final uid = Repo.uid;
      _channel = Repo.sb
          .channel('imara-trade-events-$uid')
          .onPostgresChanges(
            event: PostgresChangeEvent.insert,
            schema: 'public',
            table: 'trade_events',
            filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
            callback: (payload) => _onEvent(payload.newRecord),
          )
          .subscribe();
      _strategyChannel = Repo.sb
          .channel('imara-strategy-events-$uid')
          .onPostgresChanges(
            event: PostgresChangeEvent.insert,
            schema: 'public',
            table: 'strategy_events',
            filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
            callback: (payload) => _onStrategyEvent(payload.newRecord),
          )
          .subscribe();
    } catch (e) {
      debugPrint('Notifier.start: $e');
    }
  }

  Future<void> stop() async {
    final c = _channel;
    final sc = _strategyChannel;
    _channel = null; _strategyChannel = null;
    if (c != null) { try { await Repo.sb.removeChannel(c); } catch (_) {} }
    if (sc != null) { try { await Repo.sb.removeChannel(sc); } catch (_) {} }
  }

  double? _d(dynamic v) => v == null ? null : (v is num ? v.toDouble() : double.tryParse('$v'));
  String _f(dynamic v, {int dec = 2}) { final d = _d(v); return d == null ? '-' : d.toStringAsFixed(dec); }

  Future<String> _accountName(String? id) async {
    if (id == null) return '';
    if (_accountNames.isEmpty) {
      try { for (final a in await Repo.accounts()) { _accountNames[a['id'].toString()] = '${a['name']}'; } } catch (_) {}
    }
    return _accountNames[id] ?? '';
  }

  Future<void> _onEvent(Map<String, dynamic> e) async {
    final kind = '${e['event']}';
    if (kind == 'blocked' && !blocked) return;
    final acc = await _accountName(e['account_id']?.toString());
    final sym = '${e['symbol'] ?? ''}';
    final side = '${e['side'] ?? ''}';
    String title; String body;
    switch (kind) {
      case 'opened':
        title = '🚀 Trade ouvert · $sym $side';
        body = '${_f(e['volume'])} lot @ ${_f(e['price'], dec: 3)} · SL ${_f(e['sl'], dec: 3)} · TP ${_f(e['tp'], dec: 3)}\n${e['strategy'] ?? ''} · $acc';
        break;
      case 'closed':
        final pr = _d(e['profit']) ?? 0;
        title = '${pr > 0 ? '✅' : pr < 0 ? '🛑' : '⚪'} Trade clos · $sym ${pr >= 0 ? '+' : ''}${pr.toStringAsFixed(2)}';
        body = '${e['message'] ?? ''}\n${e['strategy'] ?? ''} · $acc';
        break;
      case 'killswitch':
        title = '🛑 KILL SWITCH · $acc';
        body = '${e['message'] ?? 'Nouvelles exécutions bloquées'}';
        break;
      default:
        title = '⛔ Trade bloqué · $sym $side';
        body = '${e['message'] ?? ''} · $acc';
    }
    await _show(title, body);
  }

  Future<void> _onStrategyEvent(Map<String, dynamic> e) async {
    final type = '${e['event_type'] ?? ''}';
    if (type.startsWith('OPTIMIZER_') && !optimizerOn) return;
    if (!type.startsWith('OPTIMIZER_') && !governorOn) return;
    final symbol = '${e['symbol'] ?? ''}';
    final strategy = '${e['strategy'] ?? ''}';
    final title = '${e['title'] ?? 'IMARA · Gouverneur'}';
    final message = '${e['message'] ?? ''}';
    final prefix = switch (type) {
      'WATCH' => '⚠️ Surveillance',
      'OFF' => '🛑 Stratégie suspendue',
      'PROBATION' => '🧪 Réactivation en probation',
      'ACTIVE' => '✅ Stratégie active',
      'OPTIMIZER_PROPOSAL' => '🧠 Nouvelle proposition',
      'OPTIMIZER_COMPLETED' => '📊 Analyse Optimizer terminée',
      'OPTIMIZER_APPROVAL_CONFLICT' => '⚠️ Validation Optimizer bloquée',
      'OPTIMIZER_APPLIED' => '✅ Paramètres appliqués',
      'OPTIMIZER_REJECTED' => 'ℹ️ Proposition refusée',
      'BROKER_COST_WARNING' => '⚠️ Coûts broker',
      _ => 'IMARA · Stratégie',
    };
    await _show(prefix + ' · ' + symbol + ' ' + strategy, title + '\n' + message);
  }

  Future<void> _show(String title, String body) async {
    await _plugin.show(
      _seq++, title, body,
      NotificationDetails(android: AndroidNotificationDetails(
        _currentChannel, 'Trades IMARA',
        channelDescription: 'Alertes de trades détectés par le bot',
        importance: Importance.high, priority: Priority.high,
        playSound: sound, enableVibration: vibrate,
        styleInformation: BigTextStyleInformation(body),
      )),
    );
  }

  Future<void> test() async {
    await init();
    await _show('🔔 Test IMARA', 'Si tu vois ceci, les notifications fonctionnent.');
  }
}