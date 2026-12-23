import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../repo.dart';
import '../theme.dart';
import '../widgets.dart';

class StrategyCenterScreen extends StatefulWidget {
  const StrategyCenterScreen({super.key});
  @override
  State<StrategyCenterScreen> createState() => _StrategyCenterScreenState();
}
class _StrategyCenterScreenState extends State<StrategyCenterScreen> {
  Rows accounts = [], states = [], proposals = [], events = [], controls = [], shadowTrades = [];
  String? accountId;
  bool loading = true;
  String? error;
  RealtimeChannel? channel;

  @override
  void initState() {
    super.initState();
    load();
    final uid = Repo.uid;
    channel = Repo.sb.channel('imara-strategy-center-$uid')
      .onPostgresChanges(event: PostgresChangeEvent.insert, schema: 'public', table: 'strategy_states',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .onPostgresChanges(event: PostgresChangeEvent.update, schema: 'public', table: 'strategy_states',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .onPostgresChanges(event: PostgresChangeEvent.insert, schema: 'public', table: 'strategy_optimizer_proposals',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .onPostgresChanges(event: PostgresChangeEvent.update, schema: 'public', table: 'strategy_optimizer_proposals',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .onPostgresChanges(event: PostgresChangeEvent.insert, schema: 'public', table: 'strategy_shadow_trades',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .onPostgresChanges(event: PostgresChangeEvent.insert, schema: 'public', table: 'strategy_events',
        filter: PostgresChangeFilter(type: PostgresChangeFilterType.eq, column: 'user_id', value: uid),
        callback: (_) => load())
      .subscribe();
  }

  @override
  void dispose() {
    final c = channel;
    channel = null;
    if (c != null) Repo.sb.removeChannel(c);
    super.dispose();
  }

  Future<void> load() async {
    if (!mounted) return;
    setState(() { loading = true; error = null; });
    try {
      final all = await Repo.accounts();
      final eligible = all.where((a) => a['mt5_login'] != null && a['mt5_server'] != null).toList();
      final selected = accountId ?? (eligible.isNotEmpty ? eligible.first['id'].toString() : null);
      if (selected == null) { if (mounted) setState(() { accounts = eligible; loading = false; }); return; }
      final result = await Future.wait([
        Repo.sb.from('strategy_states').select().eq('account_id', selected).order('symbol'),
        Repo.sb.from('strategy_optimizer_proposals').select().eq('account_id', selected).order('created_at', ascending: false).limit(30),
        Repo.sb.from('strategy_events').select().eq('account_id', selected).order('created_at', ascending: false).limit(30),
        Repo.sb.from('strategy_controls').select().eq('account_id', selected),
        Repo.sb.from('strategy_shadow_trades').select().eq('account_id', selected).order('close_time', ascending: false).limit(100),
        Repo.sb.from('mt5_account_policies').select('policy').eq('account_id', selected).maybeSingle(),
      ]);
      if (!mounted) return;
      // Supabase query results are dynamic; cast each collection explicitly for Dart analysis.
      final savedStates = List<Map<String,dynamic>>.from(result[0] as List);
      final policy = result[5] is Map ? Map<String,dynamic>.from(result[5] as Map) : <String,dynamic>{};
      final policyJson = policy['policy'] is Map
          ? Map<String,dynamic>.from(policy['policy'] as Map)
          : <String,dynamic>{};
      final symbols = policyJson['allowed_symbols'] is List
          ? List<String>.from(policyJson['allowed_symbols'] as List)
          : <String>['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY'];
      final displayStates = savedStates.isNotEmpty ? savedStates : [
        for (final symbol in symbols)
          for (final strategy in ['ema','asian_reint','asian_brk','wick'])
            <String,dynamic>{
              'symbol': symbol, 'strategy': strategy, 'state': 'ACTIVE',
              'reason': 'En attente du premier démarrage du bot',
              'risk_multiplier': 1.0, 'metrics': <String,dynamic>{'trades':0,'net_r':0.0,'max_dd_r':0.0},
            },
      ];
      setState(() {
        accounts = eligible; accountId = selected;
        states = displayStates;
        proposals = List<Map<String,dynamic>>.from(result[1] as List);
        events = List<Map<String,dynamic>>.from(result[2] as List);
        controls = List<Map<String,dynamic>>.from(result[3] as List);
        shadowTrades = List<Map<String,dynamic>>.from(result[4] as List);
        loading = false;
      });
    } catch (e) { if (mounted) setState(() { error = '$e'; loading = false; }); }
  }

  String fmt(dynamic v) => v is num ? v.toStringAsFixed(2) : '-';
  String strategyLabel(dynamic value) => switch (value?.toString()) {
    'ema' => 'EMA Pullback',
    'asian_reint' => 'Asian Reintegration',
    'asian_brk' => 'Asian Breakout',
    'wick' => 'Wick Impulse',
    _ => value?.toString() ?? 'Stratégie',
  };
  String modeFor(Map<String,dynamic> row) {
    final exact = controls.where((c) => c['symbol'] == row['symbol'] && c['strategy'] == row['strategy']);
    if (exact.isNotEmpty) return (exact.first['manual_mode'] ?? 'AUTO').toString();
    final symbol = row['symbol'].toString().toUpperCase();
    final matches = controls.where((c) =>
      c['strategy'] == row['strategy'] &&
      symbol.startsWith(c['symbol'].toString().toUpperCase())).toList()
      ..sort((a,b) => b['symbol'].toString().length.compareTo(a['symbol'].toString().length));
    return matches.isEmpty ? 'AUTO' : (matches.first['manual_mode'] ?? 'AUTO').toString();
  }
  Color stateColor(String s) => switch (s) {
    'ACTIVE' => Palette.green, 'WATCH' => Palette.amber, 'OFF' => Palette.red,
    'PROBATION' => Palette.gold, _ => Palette.muted,
  };

  Future<void> setMode(Map<String,dynamic> row, String mode) async {
    await Repo.sb.from('strategy_controls').upsert({
      'account_id': accountId, 'user_id': Repo.uid,
      'symbol': row['symbol'], 'strategy': row['strategy'], 'manual_mode': mode,
      'updated_at': DateTime.now().toUtc().toIso8601String(),
    }, onConflict: 'account_id,symbol,strategy');
    await load();
  }

  Future<void> review(Map<String,dynamic> p, String status) async {
    // One scenario per optimizer analysis may be approved. Prevent accidental
    // approval of two alternatives from the same What-If run.
    if (status == 'accepted') {
      final period = p['data_period'] is Map
          ? Map<String,dynamic>.from(p['data_period'])
          : <String,dynamic>{};
      final analysisId = period['analysis_id']?.toString();
      if (analysisId != null && analysisId.isNotEmpty) {
        final rows = await Repo.sb.from('strategy_optimizer_proposals')
          .select('id,status,data_period')
          .eq('account_id', accountId!)
          .eq('symbol', p['symbol'])
          .eq('strategy', p['strategy'])
          .inFilter('status', ['accepted','applied']);
        final alreadyChosen = (rows as List).any((row) {
          final data = row['data_period'] is Map
              ? Map<String,dynamic>.from(row['data_period'])
              : <String,dynamic>{};
          return row['id'].toString() != p['id'].toString() &&
              data['analysis_id']?.toString() == analysisId;
        });
        if (alreadyChosen) {
          if (mounted) ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text(AppLanguage.tr('Un scénario de cette analyse est déjà validé ou appliqué.'))));
          await load();
          return;
        }
      }
    }
    await Repo.sb.from('strategy_optimizer_proposals').update({
      'status': status, 'reviewed_at': DateTime.now().toUtc().toIso8601String(),
    }).eq('id', p['id']);
    await load();
  }

  Widget stateCard(Map<String,dynamic> row) {
    final state = (row['state'] ?? 'ACTIVE').toString();
    final m = row['metrics'] is Map ? Map<String,dynamic>.from(row['metrics']) : <String,dynamic>{};
    final heading = row['symbol'].toString() + ' · ' + strategyLabel(row['strategy']);
    final stats = 'Risque × ' + fmt(row['risk_multiplier']) + ' · ' + (m['trades'] ?? 0).toString() +
      ' trades · Net ' + fmt(m['net_r']) + 'R · DD ' + fmt(m['max_dd_r']) + 'R · PF ' +
      fmt(m['profit_factor']) + ' · Exp ' + fmt(m['expectancy_r']) + 'R · Série pertes ' +
      (m['loss_streak'] ?? 0).toString() + '/' + (m['loss_streak_99'] ?? '-').toString();
    return Panel(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [Expanded(child: Text(heading, style: const TextStyle(fontWeight: FontWeight.w800))),
        Text(state, style: TextStyle(color: stateColor(state), fontWeight: FontWeight.w800))]),
      const SizedBox(height: 4),
      Text((row['reason'] ?? '').toString(), style: const TextStyle(color: Palette.muted, fontSize: 12)),
      const SizedBox(height: 5), Text(stats, style: const TextStyle(fontSize: 12)),
      Row(children: [
        Text(AppLanguage.tr('Mode manuel : '), style: TextStyle(color: Palette.muted, fontSize: 12)),
        DropdownButton<String>(value: modeFor(row), items: const [
          DropdownMenuItem(value: 'AUTO', child: Text(AppLanguage.tr('AUTO'))),
          DropdownMenuItem(value: 'ON', child: Text(AppLanguage.tr('ON manuel'))),
          DropdownMenuItem(value: 'OFF', child: Text(AppLanguage.tr('OFF manuel'))),
        ], onChanged: (v) { if (v != null) setMode(row, v); }),
      ]),
    ]));
  }

  Widget proposalCard(Map<String,dynamic> p) {
    final train = p['train_metrics'] is Map ? Map<String,dynamic>.from(p['train_metrics']) : <String,dynamic>{};
    final test = p['test_metrics'] is Map ? Map<String,dynamic>.from(p['test_metrics']) : <String,dynamic>{};
    final params = p['proposed_params'] is Map ? Map<String,dynamic>.from(p['proposed_params']) : <String,dynamic>{};
    final current = p['current_params'] is Map ? Map<String,dynamic>.from(p['current_params']) : <String,dynamic>{};
    final period = p['data_period'] is Map ? Map<String,dynamic>.from(p['data_period']) : <String,dynamic>{};
    final baseline = period['baseline'] is Map ? Map<String,dynamic>.from(period['baseline']) : <String,dynamic>{};
    final baseTrain = baseline['train'] is Map ? Map<String,dynamic>.from(baseline['train']) : <String,dynamic>{};
    final baseTest = baseline['test'] is Map ? Map<String,dynamic>.from(baseline['test']) : <String,dynamic>{};
    final heading = p['symbol'].toString() + ' · ' + strategyLabel(p['strategy']);
    final trainText = 'Train : ' + fmt(train['net_r']) + 'R · DD ' + fmt(train['max_dd_r']) + 'R · PF ' + fmt(train['profit_factor']);
    final testText = 'Test optimisé : ' + fmt(test['net_r']) + 'R · DD ' + fmt(test['max_dd_r']) + 'R · PF ' + fmt(test['profit_factor']);
    final baselineText = 'Actuel : train ' + fmt(baseTrain['net_r']) + 'R / DD ' + fmt(baseTrain['max_dd_r']) +
      'R · test ' + fmt(baseTest['net_r']) + 'R / DD ' + fmt(baseTest['max_dd_r']) + 'R';
    final paramsText = params.entries.map((e) => e.key + '=' + e.value.toString()).join(' · ');
    final currentText = current.entries.map((e) => e.key + '=' + e.value.toString()).join(' · ');
    final status = p['status'].toString();
    return Panel(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [Expanded(child: Text(heading, style: const TextStyle(fontWeight: FontWeight.w800))),
        Text(status.toUpperCase(), style: const TextStyle(color: Palette.gold, fontWeight: FontWeight.w800))]),
      const SizedBox(height: 5),
      Text((p['broker'] ?? 'Broker').toString() + ' · ' + (p['sample_size'] ?? 0).toString() + ' trades au total',
        style: const TextStyle(color: Palette.muted, fontSize: 11)),
      if (period['scenario_rank'] != null)
        Text(AppLanguage.tr('What-If · Scénario ${period[')scenario_rank']}/${period['scenario_count'] ?? 4} · Score ${fmt(period['scenario_score'])}',
          style: const TextStyle(color: Palette.gold, fontSize: 11, fontWeight: FontWeight.w700)),
      if (period['coverage_days'] != null)
        Text(AppLanguage.tr('Historique réel : ${period[')coverage_days']} jours / ${period['requested_days'] ?? 365} demandés · ${period['bars'] ?? 0} bougies',
          style: const TextStyle(color: Palette.muted, fontSize: 10)),
      if (period['from'] != null && period['to'] != null)
        Text(AppLanguage.tr('Période UTC : ${DateTime.fromMillisecondsSinceEpoch((period[')from'] as num).toInt() * 1000, isUtc: true).toIso8601String().substring(0, 10)} → ${DateTime.fromMillisecondsSinceEpoch((period['to'] as num).toInt() * 1000, isUtc: true).toIso8601String().substring(0, 10)}',
          style: const TextStyle(color: Palette.muted, fontSize: 10)),
      if (period['cost_model'] != null) Text(period['cost_model'].toString(), style: const TextStyle(color: Palette.muted, fontSize: 10)),
      Text(baselineText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      Text(trainText, style: const TextStyle(fontSize: 12)),
      Text(testText, style: const TextStyle(fontSize: 12)),
      const SizedBox(height: 5),
      Text(AppLanguage.tr('Actuels : ') + currentText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      Text(AppLanguage.tr('Proposés : ') + paramsText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      if (status == 'pending') Row(children: [
        Expanded(child: OutlinedButton(onPressed: () => review(p, 'rejected'), child: Text(AppLanguage.tr('Refuser')))),
        const SizedBox(width: 8),
        Expanded(child: FilledButton(onPressed: () => review(p, 'accepted'), child: Text(AppLanguage.tr('Valider')))),
      ]),
    ]));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(AppLanguage.tr('Stratégies intelligentes')), actions: [IconButton(onPressed: load, icon: const Icon(Icons.refresh))]),
    body: loading ? const LoadingBox() : error != null ? Center(child: Text(AppLanguage.tr('Erreur : ') + error!))
      : accounts.isEmpty ? const Center(child: Text(AppLanguage.tr('Ajoute un compte MT5 dans IMARA.')))
      : RefreshIndicator(onRefresh: load, child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 24), children: [
        const Padding(
          padding: EdgeInsets.only(left: 2, bottom: 8),
          child: Text(AppLanguage.tr('PILOTAGE DES STRATÉGIES'), style: TextStyle(color: Palette.gold, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 1.4)),
        ),
        DropdownButtonFormField<String>(
          value: accountId, decoration: const InputDecoration(labelText: AppLanguage.tr('Compte MT5')),
          items: accounts.map((a) => DropdownMenuItem(value: a['id'].toString(),
            child: Text(a['name'].toString() + ' · ' + (a['broker'] ?? a['mt5_server']).toString()))).toList(),
          onChanged: (v) { setState(() => accountId = v); load(); },
        ),
        const SizedBox(height: 14),
        const SectionTitle(AppLanguage.tr('Gouverneur de stratégies')),
        Text(AppLanguage.tr('AUTO laisse le gouverneur décider et respecte aussi les interrupteurs compte/paire de TradeSync. ON et OFF sont des commandes manuelles prioritaires. Le bot continue à suivre les résultats fantômes même en OFF.'),
          style: TextStyle(color: Palette.muted, fontSize: 12)),
        const SizedBox(height: 8),
        if (states.isEmpty) const Panel(child: Text(AppLanguage.tr('Les états apparaîtront après le démarrage du bot.'))),
        ...states.map(stateCard),
        const SizedBox(height: 12),
        const SectionTitle(AppLanguage.tr('Propositions de paramètres')),
        if (proposals.isEmpty) const Panel(child: Text(AppLanguage.tr('Aucune proposition. L’optimiseur analyse l’historique MT5 au démarrage.'))),
        ...proposals.map(proposalCard),
        const SizedBox(height: 12),
        const SectionTitle(AppLanguage.tr('Historique fantôme · 100 derniers trades')),
        if (shadowTrades.isEmpty) const Panel(child: Text(AppLanguage.tr('Les trades simulés apparaîtront ici au fil des clôtures MT5.'))),
        ...shadowTrades.map((t) => ListTile(
          dense: true, contentPadding: EdgeInsets.zero,
          leading: Icon(t['status'] == 'WIN' ? Icons.trending_up : t['status'] == 'LOSS' ? Icons.trending_down : Icons.horizontal_rule,
            color: t['status'] == 'WIN' ? Palette.green : t['status'] == 'LOSS' ? Palette.red : Palette.muted),
          title: Text(t['symbol'].toString() + ' · ' + strategyLabel(t['strategy']) + ' · ' + t['side'].toString()),
          subtitle: Text(t['broker'].toString() + ' · ' + (DateTime.tryParse(t['close_time'].toString())?.toLocal().toString().substring(0,16) ?? '')),
          trailing: Text((t['net_r'] is num ? (t['net_r'] as num).toStringAsFixed(2) : '-') + 'R',
            style: const TextStyle(fontWeight: FontWeight.w800)),
        )),
        const SizedBox(height: 12),
        const SectionTitle(AppLanguage.tr('Journal des décisions')),
        ...events.map((e) => ListTile(contentPadding: EdgeInsets.zero,
          title: Text((e['title'] ?? e['event_type']).toString()),
          subtitle: Text((e['message'] ?? '').toString() + ' · ' + (e['symbol'] ?? '').toString() + ' · ' + (e['strategy'] ?? '').toString()),
          trailing: Text(DateTime.tryParse(e['created_at'].toString())?.toLocal().toString().substring(0,16) ?? '',
            style: const TextStyle(color: Palette.muted, fontSize: 10)),
        )),
      ])),
  );
}
