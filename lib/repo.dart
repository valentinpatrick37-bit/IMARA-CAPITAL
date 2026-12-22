import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

typedef Rows = List<Map<String, dynamic>>;

/// Incrémenté après chaque écriture : les onglets se rechargent.
final ValueNotifier<int> refreshTick = ValueNotifier<int>(0);
void bump() => refreshTick.value++;

/// Compte sélectionné (null = tous).
final ValueNotifier<String?> selectedAccountId = ValueNotifier<String?>(null);

class Repo {
  static SupabaseClient get sb => Supabase.instance.client;
  static String get uid => sb.auth.currentUser!.id;

  // ---------- Comptes ----------
  static Future<Rows> accounts() async {
    final r = await sb.from('accounts').select().order('created_at');
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<void> addAccount({
    required String name,
    required String kind,
    required String currency,
    String? broker,
    int? mt5Login,
    String? mt5Server,
  }) async {
    await sb.from('accounts').insert({
      'user_id': uid,
      'name': name,
      'kind': kind,
      'currency': currency,
      'broker': broker,
      if (mt5Login != null) 'mt5_login': mt5Login,
      if (mt5Server != null && mt5Server.trim().isNotEmpty) 'mt5_server': mt5Server.trim(),
    });
  }

  // ---------- TradeSync : politiques par compte ----------
  static Future<Rows> accountPolicies() async {
    final r = await sb.from('mt5_account_policies').select();
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<void> saveAccountPolicies(Rows policies) async {
    if (policies.isEmpty) return;
    final rows = policies.map((p) => {
      ...p,
      'user_id': uid,
      'updated_at': DateTime.now().toUtc().toIso8601String(),
    }).toList();
    await sb.from('mt5_account_policies').upsert(rows, onConflict: 'account_id');
  }

  /// Politique d'exécution enregistrée pour un seul compte MT5.
  static Future<Map<String, dynamic>> accountPolicy(String accountId) async {
    final row = await sb
        .from('mt5_account_policies')
        .select('policy,max_open_risk_pct')
        .eq('account_id', accountId)
        .maybeSingle();
    final raw = row?['policy'];
    final policy = raw is Map
        ? Map<String, dynamic>.from(raw)
        : <String, dynamic>{};
    policy['max_open_risk_pct'] ??= row?['max_open_risk_pct'] ?? 2.0;
    return policy;
  }

  /// Enregistre la politique d'un compte sans toucher aux réglages globaux historiques.
  static Future<void> saveAccountPolicy(
    String accountId,
    Map<String, dynamic> policy,
  ) async {
    final row = <String, dynamic>{
      'account_id': accountId,
      'user_id': uid,
      'policy': Map<String, dynamic>.from(policy),
      'updated_at': DateTime.now().toUtc().toIso8601String(),
      if (policy['max_open_risk_pct'] is num)
        'max_open_risk_pct': policy['max_open_risk_pct'],
    };
    await sb
        .from('mt5_account_policies')
        .upsert(row, onConflict: 'account_id');
  }

  // ---------- Trades réels ----------
  static Future<Rows> trades({int months = 12}) async {
    final cutoff = DateTime.now().toUtc().subtract(Duration(days: months * 31)).toIso8601String();
    final r = await sb
        .from('trades')
        .select()
        .or('close_time.gte.$cutoff,open_time.gte.$cutoff')
        .order('close_time', ascending: false)
        .limit(5000);
    return List<Map<String, dynamic>>.from(r);
  }

  /// Historique des simulations Shadow, isolé par compte, mode et fenêtre temporelle.
  static Future<Rows> shadowTrades({
    required String mode,
    required int months,
    String? accountId,
  }) async {
    final cutoff = DateTime.now().toUtc().subtract(Duration(days: months * 31));
    var query = sb
        .from('strategy_shadow_trades')
        .select('id,account_id,symbol,strategy,mode,open_time,close_time,side,status,net_r,broker')
        .eq('mode', mode)
        .gte('close_time', cutoff.toIso8601String());
    if (accountId != null && accountId.isNotEmpty) {
      query = query.eq('account_id', accountId);
    }
    final r = await query.order('close_time', ascending: false).limit(5000);
    return List<Map<String, dynamic>>.from(r);
  }

  /// Positions MT5 actuellement ouvertes. La table est synchronisée atomiquement par l'API.
  static Future<Rows> openPositions() async {
    // The MT5 bot publishes its live snapshot to live_positions (ticket is
    // the broker position identifier). Do not read the legacy open_positions
    // table here: it is maintained by the separate Phase 2 API pipeline.
    final r = await sb
        .from('live_positions')
        .select()
        .order('updated_at', ascending: false);
    return List<Map<String, dynamic>>.from(r);
  }

  /// PnL net journalier en devise du compte, date calculée en Europe/Lisbon.
  static Future<Rows> dailyPnl() async {
    final r = await sb
        .from('daily_pnl')
        .select('account_id,trade_date,currency,net_pnl,trades_count')
        .order('trade_date', ascending: false)
        .limit(2000);
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<Rows> similarTrades(String symbol, String side, DateTime openUtc) async {
    final u = openUtc.toUtc();
    final a = u.subtract(const Duration(minutes: 10)).toIso8601String();
    final b = u.add(const Duration(minutes: 10)).toIso8601String();
    final r = await sb
        .from('trades')
        .select('id')
        .eq('symbol', symbol)
        .eq('side', side)
        .gte('open_time', a)
        .lte('open_time', b);
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<void> insertTrade(Map<String, dynamic> row) async {
    await sb.from('trades').insert({...row, 'user_id': uid});
  }

  // ---------- Signaux Pine ----------
  static Future<Rows> signals() async {
    final r = await sb
        .from('signals')
        .select('id,fingerprint,strategy,time_utc,side,entry,sl,tp,rr,result,r,session,quality_score,fonda_score')
        .order('time_utc', ascending: false)
        .limit(1000);
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<Map<String, Map<String, dynamic>>> existingSignals(List<String> fps) async {
    final out = <String, Map<String, dynamic>>{};
    for (var i = 0; i < fps.length; i += 60) {
      final chunk = fps.sublist(i, math.min(i + 60, fps.length));
      final r = await sb.from('signals').select('fingerprint,result,r').inFilter('fingerprint', chunk);
      for (final m in r) {
        out[m['fingerprint'] as String] = Map<String, dynamic>.from(m);
      }
    }
    return out;
  }

  static Future<void> upsertSignals(Rows rows) async {
    for (var i = 0; i < rows.length; i += 100) {
      final chunk = rows.sublist(i, math.min(i + 100, rows.length));
      final withUser = chunk.map((r) => {...r, 'user_id': uid}).toList();
      await sb.from('signals').upsert(withUser, onConflict: 'user_id,fingerprint');
    }
  }

  // ---------- Fonda ----------
  static Future<Rows> fondaReports({int limit = 30}) async {
    final r = await sb
        .from('fonda_reports')
        .select()
        .eq('manual_confirmed', true)
        .order('report_date', ascending: false)
        .order('slot_idx', ascending: false)
        .limit(limit);
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<void> saveFonda({
    required String day,
    required String slot,
    required int slotIdx,
    required Map<String, dynamic> pillars,
    required Map<String, dynamic> scores,
    required String notes,
    required List<String> manualTouched,
  }) async {
    await sb.from('fonda_reports').upsert({
      'user_id': uid,
      'report_date': day,
      'slot': slot,
      'slot_idx': slotIdx,
      'pillars': pillars,
      'scores': scores,
      'notes': notes,
      'manual_confirmed': true,
      'manual_touched': manualTouched,
    }, onConflict: 'user_id,report_date,slot');
  }

  // ---------- Piliers FONDA automatiques ----------
  static Future<Rows> fondaAuto({int limit = 10}) async {
    final r = await sb
        .from('fonda_auto')
        .select()
        .order('generated_at', ascending: false)
        .limit(limit);
    return List<Map<String, dynamic>>.from(r);
  }

  // ---------- Scores FONDA fusionnés macro / technique ----------
  static Future<Rows> fondaScores({int limit = 20}) async {
    // Filter the shared FONDA source in Supabase BEFORE applying the limit.
    // Otherwise rows from account-specific/other producers can push the
    // central scores outside the latest 20 rows and make the UI show
    // "FONDA final indisponible" even while the central rows still exist.
    final r = await sb
        .from('fonda_scores')
        .select()
        .eq('source_bot', 'FONDA-IMARA-UNIFIED')
        .order('created_at', ascending: false)
        .limit(limit);
    return List<Map<String, dynamic>>.from(r);
  }

  // ---------- Réglages ----------
  static Future<Map<String, dynamic>> settings() async {
    final r = await sb.from('app_settings').select().eq('user_id', uid).maybeSingle();
    final raw = r?['data'];
    final data = raw is Map ? Map<String, dynamic>.from(raw) : <String, dynamic>{};
    return <String, dynamic>{
      'gate_enabled': true,
      'gate_threshold': 30,
      'strat_ema': true,
      'strat_asian_reint': true,
      'strat_asian_brk': true,
      'strat_wick': true,
      ...data,
    };
  }

  static Future<void> saveSettings(Map<String, dynamic> data) async {
    await sb.from('app_settings').upsert({'user_id': uid, 'data': data}, onConflict: 'user_id');
  }

  // ---------- Calendrier économique ----------
  static Future<Rows> upcomingEvents({int daysAhead = 14}) async {
    final from = DateTime.now().toUtc().subtract(const Duration(hours: 3)).toIso8601String();
    final to = DateTime.now().toUtc().add(Duration(days: daysAhead)).toIso8601String();
    final r = await sb
        .from('calendar_events')
        .select()
        .gte('event_time', from)
        .lte('event_time', to)
        .order('event_time', ascending: true);
    return List<Map<String, dynamic>>.from(r);
  }

  static Future<void> addEvent(Map<String, dynamic> row) async {
    await sb.from('calendar_events').insert({...row, 'user_id': uid});
  }

  static Future<void> deleteEvent(String id) async {
    await sb.from('calendar_events').delete().eq('id', id);
  }
}