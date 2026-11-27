import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../repo.dart';
import '../theme.dart';
import '../widgets.dart';
import 'forms.dart';
import 'import_screen.dart';

class MoreTab extends StatelessWidget {
  const MoreTab({super.key});

  @override
  Widget build(BuildContext context) {
    Widget tile(IconData icon, String title, String sub, VoidCallback onTap) => Panel(
          onTap: onTap,
          child: Row(
            children: [
              Icon(icon, color: Palette.gold),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(title, style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 2),
                    Text(sub, style: const TextStyle(color: Palette.muted, fontSize: 12)),
                  ],
                ),
              ),
              const Icon(Icons.chevron_right, color: Palette.muted),
            ],
          ),
        );

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const SectionTitle('Données'),
        tile(Icons.upload_file, 'Importer le log Pine', 'CSV TradingView, sans doublons',
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ImportScreen()))),
        tile(Icons.sensors, 'Ajouter un signal', 'Saisie manuelle', () => showAddSignalSheet(context)),
        tile(Icons.edit_note, 'Ajouter un trade', 'Saisie manuelle', () => showAddTradeSheet(context)),
        const SectionTitle('Configuration'),
        tile(Icons.account_balance_wallet_outlined, 'Comptes', 'Prop firms, live, démo',
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AccountsScreen()))),
        tile(Icons.tune, 'TradeSync Execution', 'Modifier les limites de risque et les protections',
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ExecutionSettingsScreen()))),
        tile(Icons.logout, 'Se déconnecter', 'Fermer la session', () async {
          await Supabase.instance.client.auth.signOut();
          if (context.mounted) Navigator.of(context).popUntil((r) => r.isFirst);
        }),
        const SizedBox(height: 20),
        const Center(child: Text('IMARA Capital · v1.0 · phase 1', style: TextStyle(color: Palette.muted, fontSize: 11))),
      ],
    );
  }
}

class AccountsScreen extends StatefulWidget {
  const AccountsScreen({super.key});
  @override
  State<AccountsScreen> createState() => _AccountsScreenState();
}

class _AccountsScreenState extends State<AccountsScreen> {
  Rows accounts = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final a = await Repo.accounts();
      if (!mounted) return;
      setState(() {
        accounts = a;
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

  Future<void> add() async {
    final name = TextEditingController();
    final broker = TextEditingController();
    final mt5Login = TextEditingController();
    final mt5Server = TextEditingController();
    var kind = 'prop';
    var currency = 'USD';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: const Text('Nouveau compte'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: name, decoration: const InputDecoration(labelText: 'Nom (ex. The5ers 100K)')),
                const SizedBox(height: 10),
                TextField(controller: broker, decoration: const InputDecoration(labelText: 'Broker / prop firm')),
                const SizedBox(height: 10),
                TextField(controller: mt5Login, keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'MT5 Login (optionnel)')),
                const SizedBox(height: 10),
                TextField(controller: mt5Server,
                    decoration: const InputDecoration(labelText: 'MT5 Server exact (optionnel)')),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  value: kind,
                  dropdownColor: Palette.surface2,
                  decoration: const InputDecoration(labelText: 'Type'),
                  items: const [
                    DropdownMenuItem(value: 'prop', child: Text('Prop firm')),
                    DropdownMenuItem(value: 'live', child: Text('Live')),
                    DropdownMenuItem(value: 'demo', child: Text('Démo')),
                  ],
                  onChanged: (v) => setD(() => kind = v ?? kind),
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  value: currency,
                  dropdownColor: Palette.surface2,
                  decoration: const InputDecoration(labelText: 'Devise'),
                  items: const [
                    DropdownMenuItem(value: 'USD', child: Text('USD')),
                    DropdownMenuItem(value: 'EUR', child: Text('EUR')),
                  ],
                  onChanged: (v) => setD(() => currency = v ?? currency),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annuler')),
            TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Créer')),
          ],
        ),
      ),
    );
    if (ok == true && name.text.trim().isNotEmpty) {
      try {
        await Repo.addAccount(
          name: name.text.trim(),
          kind: kind,
          currency: currency,
          broker: broker.text.trim().isEmpty ? null : broker.text.trim(),
          mt5Login: int.tryParse(mt5Login.text.trim()),
          mt5Server: mt5Server.text.trim().isEmpty ? null : mt5Server.text.trim(),
        );
        bump();
        await load();
      } catch (e) {
        if (mounted) toast(context, 'Erreur : $e');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Comptes')),
      floatingActionButton: FloatingActionButton(onPressed: add, child: const Icon(Icons.add)),
      body: loading
          ? const LoadingBox()
          : error != null
              ? ErrorBox(message: error!, onRetry: load)
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    if (accounts.isEmpty)
                      const EmptyBox(
                        icon: Icons.account_balance_wallet_outlined,
                        title: 'Aucun compte',
                        text: 'Crée un compte par prop firm / broker (Blueberry, The5ers, AquaFunded, TraderScale...).',
                      ),
                    for (final a in accounts)
                      Panel(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('${a['name']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                            const SizedBox(height: 3),
                            Text('${a['kind']} · ${a['currency']}${a['broker'] != null ? ' · ${a['broker']}' : ''}${a['mt5_login'] != null ? ' · MT5 ${a['mt5_login']} / ${a['mt5_server'] ?? ''}' : ''}',
                                style: const TextStyle(color: Palette.muted, fontSize: 12)),
                          ],
                        ),
                      ),
                  ],
                ),
    );
  }
}


class ExecutionSettingsScreen extends StatefulWidget {
  const ExecutionSettingsScreen({super.key});
  @override
  State<ExecutionSettingsScreen> createState() => _ExecutionSettingsScreenState();
}

class _ExecutionSettingsScreenState extends State<ExecutionSettingsScreen> {
  Rows _accounts = [];
  final Map<String, Map<String, dynamic>> _policies = {};
  String? _selectedId;
  final _risk = TextEditingController();
  final _riskEma = TextEditingController();
  final _riskBreakout = TextEditingController();
  final _riskReintegration = TextEditingController();
  final _riskWick = TextEditingController();
  final _daily = TextEditingController();
  final _openRisk = TextEditingController();
  final _drawdown = TextEditingController();
  final _positions = TextEditingController();
  final _tradesDay = TextEditingController();
  final Set<String> _symbols = {};
  bool _executionEnabled = false;
  bool _killSwitch = true;
  bool _fondaEnabled = true;
  bool _loading = true;
  bool _saving = false;

  static const _defaultSymbols = ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY'];

  @override
  void initState() { super.initState(); _load(); }

  @override
  void dispose() {
    _risk.dispose(); _riskEma.dispose(); _riskBreakout.dispose();
    _riskReintegration.dispose(); _riskWick.dispose();
    _daily.dispose(); _openRisk.dispose(); _drawdown.dispose();
    _positions.dispose(); _tradesDay.dispose(); super.dispose();
  }

  Map<String, dynamic> _defaults(String id) => {
    'account_id': id,
    'risk_per_trade_pct': 0.50,
    'risk_ema_pullback_pct': 0.50,
    'risk_asian_range_breakout_pct': 0.50,
    'risk_asian_range_reintegration_pct': 0.50,
    'risk_wick_impulse_pct': 0.50,
    'max_daily_loss_pct': 2.00,
    'max_open_risk_pct': 2.00,
    'max_drawdown_pct': 4.00,
    'max_simultaneous_positions': 5,
    'max_trades_per_day': 5,
    'allowed_symbols': List<String>.from(_defaultSymbols),
    'execution_enabled': false,
    'kill_switch': true,
    'fonda_enabled': true,
  };

  Future<void> _load() async {
    try {
      final results = await Future.wait([Repo.accounts(), Repo.accountPolicies()]);
      _accounts = results[0];
      for (final p in results[1]) {
        final id = p['account_id']?.toString();
        if (id != null) _policies[id] = Map<String, dynamic>.from(p);
      }
      if (_accounts.isNotEmpty) {
        _selectedId = _accounts.first['id'].toString();
        _loadSelected();
      }
    } catch (e) {
      if (mounted) toast(context, 'Chargement impossible : $e');
    }
    if (mounted) setState(() => _loading = false);
  }

  void _loadSelected() {
    final id = _selectedId;
    if (id == null) return;
    final p = {..._defaults(id), ...?_policies[id]};
    _risk.text = '${p['risk_per_trade_pct']}';
    _riskEma.text = '${p['risk_ema_pullback_pct']}';
    _riskBreakout.text = '${p['risk_asian_range_breakout_pct']}';
    _riskReintegration.text = '${p['risk_asian_range_reintegration_pct']}';
    _riskWick.text = '${p['risk_wick_impulse_pct']}';
    _daily.text = '${p['max_daily_loss_pct']}';
    _openRisk.text = '${p['max_open_risk_pct']}';
    _drawdown.text = '${p['max_drawdown_pct']}';
    _positions.text = '${p['max_simultaneous_positions']}';
    _tradesDay.text = '${p['max_trades_per_day']}';
    _symbols..clear()..addAll(List<String>.from(p['allowed_symbols'] ?? _defaultSymbols));
    _executionEnabled = p['execution_enabled'] == true;
    _killSwitch = p['kill_switch'] != false;
    _fondaEnabled = p['fonda_enabled'] != false;
  }

  void _captureSelected() {
    final id = _selectedId;
    if (id == null) return;
    _policies[id] = {
      ..._defaults(id),
      'risk_per_trade_pct': double.tryParse(_risk.text.replaceAll(',', '.')) ?? -1,
      'risk_ema_pullback_pct': double.tryParse(_riskEma.text.replaceAll(',', '.')) ?? -1,
      'risk_asian_range_breakout_pct': double.tryParse(_riskBreakout.text.replaceAll(',', '.')) ?? -1,
      'risk_asian_range_reintegration_pct': double.tryParse(_riskReintegration.text.replaceAll(',', '.')) ?? -1,
      'risk_wick_impulse_pct': double.tryParse(_riskWick.text.replaceAll(',', '.')) ?? -1,
      'max_daily_loss_pct': double.tryParse(_daily.text.replaceAll(',', '.')) ?? -1,
      'max_open_risk_pct': double.tryParse(_openRisk.text.replaceAll(',', '.')) ?? -1,
      'max_drawdown_pct': double.tryParse(_drawdown.text.replaceAll(',', '.')) ?? -1,
      'max_simultaneous_positions': int.tryParse(_positions.text) ?? -1,
      'max_trades_per_day': int.tryParse(_tradesDay.text) ?? -1,
      'allowed_symbols': _symbols.toList()..sort(),
      'execution_enabled': _executionEnabled,
      'kill_switch': _killSwitch,
      'fonda_enabled': _fondaEnabled,
    };
  }

  Future<void> _save() async {
    _captureSelected();
    if (_accounts.isEmpty) return;
    for (final a in _accounts) {
      final id = a['id'].toString();
      _policies.putIfAbsent(id, () => _defaults(id));
    }
    for (final p in _policies.values) {
      final risk = (p['risk_per_trade_pct'] as num).toDouble();
      final strategyRisks = [
        p['risk_ema_pullback_pct'], p['risk_asian_range_breakout_pct'],
        p['risk_asian_range_reintegration_pct'], p['risk_wick_impulse_pct'],
      ].map((v) => (v as num).toDouble()).toList();
      final daily = (p['max_daily_loss_pct'] as num).toDouble();
      final openRisk = (p['max_open_risk_pct'] as num).toDouble();
      final dd = (p['max_drawdown_pct'] as num).toDouble();
      final positions = p['max_simultaneous_positions'] as int;
      final trades = p['max_trades_per_day'] as int;
      final symbols = List<String>.from(p['allowed_symbols'] ?? []);
      if (risk <= 0 || risk > 2 || strategyRisks.any((v) => v <= 0 || v > 2) ||
          daily <= 0 || daily > 10 || openRisk <= 0 || openRisk > 10 ||
          dd <= 0 || dd > 20 || positions < 1 || positions > 20 ||
          trades < 1 || trades > 50 || symbols.isEmpty ||
          symbols.any((s) => !_defaultSymbols.contains(s))) {
        toast(context, 'Valeurs invalides pour le compte sélectionné. Vérifie les limites et les instruments.');
        return;
      }
    }
    setState(() => _saving = true);
    try {
      await Repo.saveAccountPolicies(_policies.values.toList());
      if (mounted) toast(context, 'Paramètres enregistrés pour tous les comptes.');
    } catch (e) {
      if (mounted) toast(context, 'Erreur d’enregistrement : $e');
    }
    if (mounted) setState(() => _saving = false);
  }

  Widget _number(String label, TextEditingController controller, String suffix) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextField(
      controller: controller,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      decoration: InputDecoration(labelText: label, suffixText: suffix),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('TradeSync · Par compte')),
    body: _loading
      ? const LoadingBox()
      : _accounts.isEmpty
        ? const EmptyBox(icon: Icons.account_balance_wallet_outlined, title: 'Aucun compte', text: 'Ajoute d’abord tes comptes MT5 dans Comptes.')
        : ListView(padding: const EdgeInsets.all(16), children: [
          const Panel(child: Text('Chaque compte possède ses propres limites et son propre interrupteur FONDA. Sélectionne un compte, modifie ses réglages, puis passe au suivant. Le bouton Enregistrer sauvegarde les réglages de tous les comptes en une seule fois.')),
          const SectionTitle('Compte à configurer'),
          DropdownButtonFormField<String>(
            value: _selectedId,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Compte MT5'),
            items: _accounts.map((a) => DropdownMenuItem<String>(
              value: a['id'].toString(),
              child: Text('${a['name']} · ${a['kind']}'),
            )).toList(),
            onChanged: (v) => setState(() {
              _captureSelected();
              _selectedId = v;
              _loadSelected();
            }),
          ),
          const SizedBox(height: 18),
          const SectionTitle('Risque par stratégie'),
          const Text('Chaque stratégie possède son propre risque sur ce compte. Le moteur rejette tout ordre dont la stratégie est absente ou inconnue.'),
          _number('EMA Pullback', _riskEma, '%'),
          _number('Asian Range Breakout', _riskBreakout, '%'),
          _number('Asian Range Reintegration', _riskReintegration, '%'),
          _number('Wick Impulse', _riskWick, '%'),
          const SectionTitle('Limites globales du compte'),
          _number('Risque global historique (compatibilité)', _risk, '%'),
          _number('Perte quotidienne maximale', _daily, '%'),
          _number('Risque ouvert cumulé maximum', _openRisk, '%'),
          _number('Drawdown maximal', _drawdown, '%'),
          _number('Positions simultanées maximum', _positions, 'positions'),
          _number('Trades maximum par jour', _tradesDay, 'trades'),
          const SectionTitle('Instruments autorisés'),
          Panel(child: Column(children: [
            for (final symbol in _defaultSymbols)
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(symbol),
                value: _symbols.contains(symbol),
                onChanged: (v) => setState(() {
                  if (v == true) { _symbols.add(symbol); } else { _symbols.remove(symbol); }
                }),
              ),
          ])),
          const SectionTitle('Automatisation et sécurité'),
          Panel(child: Column(children: [
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('FONDA activé pour ce compte'),
              subtitle: const Text('Active ou désactive FONDA pour ce compte. Ce réglage est enregistré séparément ; le raccordement du filtre macro au moteur qui crée les ordres reste à finaliser. Les limites de risque restent actives.'),
              value: _fondaEnabled,
              onChanged: (v) => setState(() => _fondaEnabled = v),
            ),
            const Divider(),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Autoriser les nouvelles exécutions démo'),
              subtitle: const Text('Ne contourne ni l’approbation serveur ni le verrou local de l’EA.'),
              value: _executionEnabled,
              onChanged: (v) => setState(() => _executionEnabled = v),
            ),
            const Divider(),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Kill switch d’urgence'),
              subtitle: const Text('Activé = aucune nouvelle position ne peut être ouverte.'),
              value: _killSwitch,
              onChanged: (v) => setState(() => _killSwitch = v),
            ),
          ])),
          const SizedBox(height: 16),
          FilledButton.icon(
            onPressed: _saving ? null : _save,
            icon: const Icon(Icons.save),
            label: Text(_saving ? 'Enregistrement…' : 'Enregistrer tous les comptes'),
          ),
          const SizedBox(height: 10),
          const Text('Sécurité : l’exécution reste DEMO-only dans cette version. Les tests démo, l’approbation serveur, le kill switch local et les baselines de risque restent obligatoires.', style: TextStyle(color: Palette.muted, fontSize: 12)),
        ]),
  );
}
