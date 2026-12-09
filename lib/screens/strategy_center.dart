import 'package:flutter/material.dart';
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
      final savedStates = asRows(result[0]);
      final policyRow = result[5] is Map ? Map<String,dynamic>.from(result[5] as Map) : <String,dynamic>{};
      final rawPolicy = policyRow['policy'];
      final policy = rawPolicy is Map ? Map<String,dynamic>.from(rawPolicy) : <String,dynamic>{};
      final symbols = policy['allowed_symbols'] is List
          ? List<String>.from(policy['allowed_symbols'])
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
        proposals = asRows(result[1]);
        events = asRows(result[2]);
        controls = asRows(result[3]);
        shadowTrades = asRows(result[4]);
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
  List<Map<String,dynamic>> asRows(dynamic value) => (value as List)
      .map((item) => Map<String,dynamic>.from(item as Map)).toList();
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
    return Panel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [Expanded(child: Text(heading, style: const TextStyle(fontWeight: FontWeight.w800))),
        Text(state, style: TextStyle(color: stateColor(state), fontWeight: FontWeight.w800))]),
      const SizedBox(height: 4),
      Text((row['reason'] ?? '').toString(), style: const TextStyle(color: Palette.muted, fontSize: 12)),
      const SizedBox(height: 5), Text(stats, style: const TextStyle(fontSize: 12)),
      Row(children: [
        const Text('Mode manuel : ', style: TextStyle(color: Palette.muted, fontSize: 12)),
        DropdownButton<String>(value: modeFor(row), items: const [
          DropdownMenuItem(value: 'AUTO', child: Text('AUTO')),
          DropdownMenuItem(value: 'ON', child: Text('ON manuel')),
          DropdownMenuItem(value: 'OFF', child: Text('OFF manuel')),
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
    final baseTest = baseline['test'] is Map ? Map<String,dynamic>.from(baseline['test']) : <String,dynamic>{};
    final window30 = period['window_30d'] is Map ? Map<String,dynamic>.from(period['window_30d']) : test;
    final window60 = period['window_60d'] is Map ? Map<String,dynamic>.from(period['window_60d']) : <String,dynamic>{};
    final base30 = baseline['window_30d'] is Map ? Map<String,dynamic>.from(baseline['window_30d']) : baseTest;
    final base60 = baseline['window_60d'] is Map ? Map<String,dynamic>.from(baseline['window_60d']) : <String,dynamic>{};
    final heading = p['symbol'].toString() + ' · ' + strategyLabel(p['strategy']);
    final folds = period['fold_test_metrics'] is List
        ? (period['fold_test_metrics'] as List).whereType<Map>().map((m) => Map<String,dynamic>.from(m)).toList()
        : <Map<String,dynamic>>[];
    final foldText = folds.isEmpty ? '' : 'Validations successives : ' + folds.asMap().entries.map((e) =>
        'F' + (e.key + 1).toString() + ' ' + fmt(e.value['net_r']) + 'R / DD ' + fmt(e.value['max_dd_r']) + 'R').join(' · ');
    final methodText = (period['validation_method'] ?? '').toString();
    final trainText = 'Entraînement walk-forward (trades uniques) : ' + fmt(train['net_r']) + 'R · DD ' + fmt(train['max_dd_r']) + 'R · PF ' + fmt(train['profit_factor']);
    final testText = 'Validation hors échantillon · 30j : ' + fmt(test['net_r']) + 'R · DD ' + fmt(test['max_dd_r']) + 'R · DD equity@1% ' + fmt(test['max_dd_pct_at_1pct_risk']) + '% · PF ' + fmt(test['profit_factor']);
    final window30Text = 'Optimisé · 30 jours : ' + fmt(window30['net_r']) + 'R · DD ' + fmt(window30['max_dd_r']) + 'R · DD equity@1% ' + fmt(window30['max_dd_pct_at_1pct_risk']) + '% · Exp ' + fmt(window30['expectancy_r']) + 'R';
    final window60Text = 'Optimisé · 60 jours : ' + fmt(window60['net_r']) + 'R · DD ' + fmt(window60['max_dd_r']) + 'R · PF ' + fmt(window60['profit_factor']);
    final baselineText = 'Paramètres actuels · 30j : ' + fmt(base30['net_r']) + 'R / DD ' + fmt(base30['max_dd_r']) +
      'R · 60j : ' + fmt(base60['net_r']) + 'R / DD ' + fmt(base60['max_dd_r']) + 'R';
    final paramsText = params.entries.map((e) => e.key + '=' + e.value.toString()).join(' · ');
    final currentText = current.entries.map((e) => e.key + '=' + e.value.toString()).join(' · ');
    final status = p['status'].toString();
    return Panel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [Expanded(child: Text(heading, style: const TextStyle(fontWeight: FontWeight.w800))),
        Text(status.toUpperCase(), style: const TextStyle(color: Palette.gold, fontWeight: FontWeight.w800))]),
      const SizedBox(height: 5),
      Text((p['broker'] ?? 'Broker').toString() + ' · ' + (p['sample_size'] ?? 0).toString() + ' trades au total',
        style: const TextStyle(color: Palette.muted, fontSize: 11)),
      if (period['cost_model'] != null) Text(period['cost_model'].toString(), style: const TextStyle(color: Palette.muted, fontSize: 10)),
      Text(baselineText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      if (methodText.isNotEmpty) Text('Validation : ' + methodText, style: const TextStyle(color: Palette.muted, fontSize: 10)),
      Text(trainText, style: const TextStyle(fontSize: 12)),
      Text(testText, style: const TextStyle(fontSize: 12)),
      if (foldText.isNotEmpty) Text(foldText, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600)),
      Text(window30Text, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
      Text(window60Text, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
      const SizedBox(height: 5),
      Text('Actuels : ' + currentText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      Text('Proposés : ' + paramsText, style: const TextStyle(color: Palette.muted, fontSize: 11)),
      if (status == 'pending') Row(children: [
        Expanded(child: OutlinedButton(onPressed: () => review(p, 'rejected'), child: const Text('Refuser'))),
        const SizedBox(width: 8),
        Expanded(child: FilledButton(onPressed: () => review(p, 'accepted'), child: const Text('Valider'))),
      ]),
    ]));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Stratégies intelligentes'), actions: [IconButton(onPressed: load, icon: const Icon(Icons.refresh))]),
    body: loading ? const LoadingBox() : error != null ? Center(child: Text('Erreur : ' + error!))
      : accounts.isEmpty ? const Center(child: Text('Ajoute un compte MT5 dans IMARA.'))
      : RefreshIndicator(onRefresh: load, child: ListView(padding: const EdgeInsets.all(16), children: [
        DropdownButtonFormField<String>(
          value: accountId, decoration: const InputDecoration(labelText: 'Compte MT5'),
          items: accounts.map((a) => DropdownMenuItem(value: a['id'].toString(),
            child: Text(a['name'].toString() + ' · ' + (a['broker'] ?? a['mt5_server']).toString()))).toList(),
          onChanged: (v) { setState(() => accountId = v); load(); },
        ),
        const SizedBox(height: 14),
        const SectionTitle('Gouverneur de stratégies'),
        const Text('AUTO laisse le gouverneur décider et respecte aussi les interrupteurs compte/paire de TradeSync. ON et OFF sont des commandes manuelles prioritaires. Le bot continue à suivre les résultats fantômes même en OFF.',
          style: TextStyle(color: Palette.muted, fontSize: 12)),
        const SizedBox(height: 8),
        if (states.isEmpty) const Panel(child: Text('Les états apparaîtront après le démarrage du bot.')),
        ...states.map(stateCard),
        const SizedBox(height: 12),
        const SectionTitle('Propositions de paramètres'),
        if (proposals.isEmpty) const Panel(child: Text('Aucune proposition. L’optimiseur analyse l’historique MT5 au démarrage.')),
        ...proposals.map(proposalCard),
        const SizedBox(height: 12),
        const SectionTitle('Historique fantôme · 100 derniers trades'),
        if (shadowTrades.isEmpty) const Panel(child: Text('Les trades simulés apparaîtront ici au fil des clôtures MT5.')),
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
        const SectionTitle('Journal des décisions'),
        ...events.map((e) => ListTile(contentPadding: EdgeInsets.zero,
          title: Text((e['title'] ?? e['event_type']).toString()),
          subtitle: Text((e['message'] ?? '').toString() + ' · ' + (e['symbol'] ?? '').toString() + ' · ' + (e['strategy'] ?? '').toString()),
          trailing: Text(DateTime.tryParse(e['created_at'].toString())?.toLocal().toString().substring(0,16) ?? '',
            style: const TextStyle(color: Palette.muted, fontSize: 10)),
        )),
      ])),
  );
}
