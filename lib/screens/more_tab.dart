import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
import '../widgets.dart';
import 'forms.dart';
import 'import_screen.dart';
import 'notif_settings.dart';
import 'strategy_center.dart';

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
        tile(Icons.notifications_active_outlined, 'Notifications de trades', 'Son, vibration, ON/OFF',
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotifSettingsScreen()))),
        tile(Icons.auto_graph, 'Optimiseur & Gouverneur', 'Paramètres proposés, états AUTO / ON / OFF',
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const StrategyCenterScreen()))),
        tile(Icons.logout, 'Se déconnecter', 'Fermer la session', () async {
          await Notifier.instance.stop();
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
  final _risk = TextEditingController();
  final _daily = TextEditingController();
  final _drawdown = TextEditingController();
  final _positions = TextEditingController();
  final _openRisk = TextEditingController();
  final _riskEma = TextEditingController();
  final _riskBreakout = TextEditingController();
  final _riskReintegration = TextEditingController();
  final _riskWick = TextEditingController();
  final _tradesPerDay = TextEditingController();
  final _pairRiskEma = TextEditingController();
  final _pairRiskReintegration = TextEditingController();
  final _pairRiskBreakout = TextEditingController();
  final _pairRiskWick = TextEditingController();
  static const List<String> _pairOptions = ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY'];
  final Set<String> _symbols = {'XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY'};
  final Map<String, dynamic> _pairRules = {};
  final Map<String, bool> _pairStrats = {'ema': true, 'asian_reint': true, 'asian_brk': true, 'wick': true};
  String _selectedPair = 'XAUUSD';
  bool _pairRuleDirty = false;
  List<Map<String, dynamic>> _accounts = [];
  String? _selectedAccountId;
  bool _executionEnabled = false;
  bool _fondaEnabled = true;
  bool _killSwitch = true;
  static const Map<String, String> _stratLabels = {'ema': 'EMA Pullback', 'asian_reint': 'Asian Range · réintégration', 'asian_brk': 'Asian Range · breakout', 'wick': 'Wick Scalp'};
  final Map<String, bool> _strats = {'ema': false, 'asian_reint': false, 'asian_brk': false, 'wick': false};
  bool _stratsDefined = false;
  bool _stratsTouched = false;
  bool _loading = true;
  bool _saving = false;

  @override
  void initState() { super.initState(); _load(); }
  @override
  void dispose() {
    _risk.dispose(); _daily.dispose(); _drawdown.dispose(); _positions.dispose(); _openRisk.dispose();
    _riskEma.dispose(); _riskBreakout.dispose(); _riskReintegration.dispose(); _riskWick.dispose(); _tradesPerDay.dispose();
    _pairRiskEma.dispose(); _pairRiskReintegration.dispose(); _pairRiskBreakout.dispose(); _pairRiskWick.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      _accounts = await Repo.accounts();
      final mt5Accounts = _accounts.where((a) => a['mt5_login'] != null && a['mt5_server'] != null).toList();
      _accounts = mt5Accounts;
      if (_accounts.isNotEmpty) {
        _selectedAccountId = _accounts.first['id']?.toString();
        await _loadSelectedPolicy();
      }
    } catch (e) { if (mounted) toast(context, 'Chargement impossible : $e'); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _loadSelectedPolicy() async {
    final id = _selectedAccountId;
    if (id == null) return;
    final p = await Repo.accountPolicy(id);
    _risk.text = '${p['risk_per_trade_pct'] ?? 0.50}';
    _daily.text = '${p['max_daily_loss_pct'] ?? 2.00}';
    _drawdown.text = '${p['max_drawdown_pct'] ?? 4.00}';
    _positions.text = '${p['max_simultaneous_positions'] ?? 5}';
    _openRisk.text = '${p['max_open_risk_pct'] ?? 2.00}';
    _riskEma.text = '${p['risk_ema_pullback_pct'] ?? p['risk_per_trade_pct'] ?? 0.50}';
    _riskBreakout.text = '${p['risk_asian_range_breakout_pct'] ?? p['risk_per_trade_pct'] ?? 0.50}';
    _riskReintegration.text = '${p['risk_asian_range_reintegration_pct'] ?? p['risk_per_trade_pct'] ?? 0.50}';
    _riskWick.text = '${p['risk_wick_impulse_pct'] ?? p['risk_per_trade_pct'] ?? 0.50}';
    _tradesPerDay.text = '${p['max_trades_per_day'] ?? 5}';
    _symbols..clear()..addAll((p['allowed_symbols'] is List) ? List<String>.from(p['allowed_symbols']) : _pairOptions);
    _pairRules.clear();
    final rawPairRules = p['pair_rules'];
    if (rawPairRules is Map) {
      for (final entry in rawPairRules.entries) {
        if (entry.value is Map) {
          _pairRules[entry.key.toString().toUpperCase()] = Map<String, dynamic>.from(entry.value as Map);
        }
      }
    }
    _executionEnabled = p['execution_enabled'] == true;
    _fondaEnabled = p['fonda_enabled'] != false;
    _killSwitch = p['kill_switch'] != false;
    final st = p['strategies'];
    _stratsDefined = st is Map;
    _stratsTouched = false;
    for (final k in _strats.keys.toList()) { _strats[k] = (st is Map && st[k] == true); }
    _loadPairEditor();
    if (mounted) setState(() {});
  }

  double _pairRiskFallback(String baseRisk) {
    final base = double.tryParse(baseRisk.replaceAll(',', '.')) ?? 0.50;
    final ceiling = double.tryParse(_risk.text.replaceAll(',', '.')) ?? base;
    return base < ceiling ? base : ceiling;
  }

  String _pairRiskValue(dynamic value, String baseRisk) {
    final parsed = value is num ? value.toDouble() : double.tryParse('$value'.replaceAll(',', '.'));
    if (parsed == null) return _pairRiskFallback(baseRisk).toStringAsFixed(2);
    final ceiling = double.tryParse(_risk.text.replaceAll(',', '.')) ?? parsed;
    return (parsed < ceiling ? parsed : ceiling).toString();
  }

  void _loadPairEditor() {
    final raw = _pairRules[_selectedPair];
    final rule = raw is Map ? Map<String, dynamic>.from(raw) : <String, dynamic>{};
    final rawStrats = rule['strategies'];
    final strats = rawStrats is Map ? rawStrats : <String, dynamic>{};
    for (final key in _pairStrats.keys.toList()) {
      _pairStrats[key] = strats.containsKey(key)
          ? strats[key] == true
          : (_stratsDefined ? (_strats[key] ?? true) : true);
    }
    final rawRisks = rule['strategy_risk_pct'];
    final risks = rawRisks is Map ? rawRisks : <String, dynamic>{};
    _pairRiskEma.text = _pairRiskValue(risks['ema'], _riskEma.text);
    _pairRiskReintegration.text = _pairRiskValue(risks['asian_reint'], _riskReintegration.text);
    _pairRiskBreakout.text = _pairRiskValue(risks['asian_brk'], _riskBreakout.text);
    _pairRiskWick.text = _pairRiskValue(risks['wick'], _riskWick.text);
    _pairRuleDirty = false;
  }

  bool _storePairEditor({bool force = false}) {
    if (!_pairRuleDirty && !force) return true;
    final ema = double.tryParse(_pairRiskEma.text.replaceAll(',', '.'));
    final reint = double.tryParse(_pairRiskReintegration.text.replaceAll(',', '.'));
    final breakout = double.tryParse(_pairRiskBreakout.text.replaceAll(',', '.'));
    final wick = double.tryParse(_pairRiskWick.text.replaceAll(',', '.'));
    final values = [ema, reint, breakout, wick];
    if (values.any((v) => v == null || v <= 0 || v > 2)) {
      toast(context, 'Risque par paire invalide : chaque valeur doit être strictement supérieure à 0 % et ne pas dépasser 2,00 %.');
      return false;
    }
    _pairRules[_selectedPair] = {
      'strategies': Map<String, bool>.from(_pairStrats),
      'strategy_risk_pct': {
        'ema': ema,
        'asian_reint': reint,
        'asian_brk': breakout,
        'wick': wick,
      },
    };
    _pairRuleDirty = false;
    return true;
  }

  Future<void> _save() async {
    final risk = double.tryParse(_risk.text.replaceAll(',', '.'));
    final daily = double.tryParse(_daily.text.replaceAll(',', '.'));
    final dd = double.tryParse(_drawdown.text.replaceAll(',', '.'));
    final positions = int.tryParse(_positions.text);
    final openRisk = double.tryParse(_openRisk.text.replaceAll(',', '.'));
    final riskEma = double.tryParse(_riskEma.text.replaceAll(',', '.'));
    final riskBreakout = double.tryParse(_riskBreakout.text.replaceAll(',', '.'));
    final riskReintegration = double.tryParse(_riskReintegration.text.replaceAll(',', '.'));
    final riskWick = double.tryParse(_riskWick.text.replaceAll(',', '.'));
    final tradesPerDay = int.tryParse(_tradesPerDay.text);
    if (_selectedAccountId == null) { toast(context, 'Ajoute d’abord un compte MT5.'); return; }
    if (risk == null || daily == null || dd == null || positions == null || openRisk == null ||
        riskEma == null || riskBreakout == null || riskReintegration == null || riskWick == null || tradesPerDay == null ||
        risk <= 0 || risk > 2 || daily <= 0 || daily > 10 || dd <= 0 || dd > 20 ||
        positions < 1 || positions > 20 || openRisk <= 0 || openRisk > 10 ||
        [riskEma, riskBreakout, riskReintegration, riskWick].any((v) => v <= 0 || v > 2) ||
        tradesPerDay < 1 || tradesPerDay > 50 || _symbols.isEmpty) {
      toast(context, 'Valeurs invalides. Vérifie les limites et sélectionne au moins un instrument.'); return;
    }
    if (!_storePairEditor(force: true)) return;
    for (final entry in _pairRules.entries) {
      final raw = entry.value;
      final values = raw is Map && raw['strategy_risk_pct'] is Map
          ? (raw['strategy_risk_pct'] as Map).values
          : const <dynamic>[];
      if (values.any((v) => v is! num || !v.isFinite || v <= 0 || v > 2)) {
        toast(context, 'Risque invalide dans la configuration de ${entry.key}.');
        return;
      }
    }
    setState(() => _saving = true);
    try {
      await Repo.saveAccountPolicy(_selectedAccountId!, {
        'risk_per_trade_pct': risk, 'max_daily_loss_pct': daily,
        'max_drawdown_pct': dd, 'max_simultaneous_positions': positions,
        'max_open_risk_pct': openRisk, 'allowed_symbols': _symbols.toList()..sort(),
        'pair_rules': Map<String, dynamic>.from(_pairRules),
        'risk_ema_pullback_pct': riskEma,
        'risk_asian_range_breakout_pct': riskBreakout,
        'risk_asian_range_reintegration_pct': riskReintegration,
        'risk_wick_impulse_pct': riskWick,
        'max_trades_per_day': tradesPerDay,
        'fonda_enabled': _fondaEnabled,
        'execution_enabled': _executionEnabled, 'kill_switch': _killSwitch,
        if (_stratsDefined || _stratsTouched) 'strategies': Map<String, bool>.from(_strats),
      });
      if (_stratsTouched) { _stratsDefined = true; _stratsTouched = false; }
      if (mounted) toast(context, 'Paramètres enregistrés. Ils seront récupérés par TradeSync au prochain contrôle.');
    } catch (e) { if (mounted) toast(context, 'Erreur d’enregistrement : $e'); }
    if (mounted) setState(() => _saving = false);
  }

  Widget _number(String label, TextEditingController c, String suffix, {VoidCallback? onChanged}) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextField(controller: c, keyboardType: const TextInputType.numberWithOptions(decimal: true),
      onChanged: (_) => onChanged?.call(),
      decoration: InputDecoration(labelText: label, suffixText: suffix)),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('TradeSync Execution')),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text('Ces paramètres sont enregistrés sur le compte IMARA et synchronisés avec les bots Python MT5 et l’EA MT5. Les changements restent soumis aux contrôles de sécurité du compte.')),
      const SectionTitle('Compte MT5 concerné'),
      if (_accounts.isEmpty) const Panel(child: Text('Aucun compte MT5 enregistré. Ajoute d’abord ton compte dans Comptes.'))
      else DropdownButtonFormField<String>(value: _selectedAccountId, decoration: const InputDecoration(labelText: 'Compte'), items: [for (final a in _accounts) DropdownMenuItem(value: a['id'].toString(), child: Text('${a['name']} · ${a['kind']} · ${a['mt5_login']}'))], onChanged: (v) async { setState(() => _selectedAccountId = v); await _loadSelectedPolicy(); }),
      const SectionTitle('Gestion du risque'),
      _number('Risque maximum par trade', _risk, '%'),
      _number('Perte quotidienne maximale', _daily, '%'),
      _number('Drawdown maximal', _drawdown, '%'),
      _number('Positions simultanées maximum', _positions, 'positions'),
      _number('Risque cumulé maximum des positions ouvertes', _openRisk, '%'),
      const SectionTitle('Risque par stratégie'),
      const Text('Risques de base par stratégie. Le bot Python et TradeSync les utilisent comme valeurs de repli ; le risque final reste plafonné par le risque maximum du compte.' , style: TextStyle(color: Palette.muted, fontSize: 12)),
      _number('EMA Pullback', _riskEma, '%'),
      _number('Asian Range · breakout', _riskBreakout, '%'),
      _number('Asian Range · réintégration', _riskReintegration, '%'),
      _number('Wick Impulse', _riskWick, '%'),
      _number('Nombre maximum de trades par jour', _tradesPerDay, 'trades'),
      const SectionTitle('Configuration par paire'),
      Panel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        DropdownButtonFormField<String>(
          value: _selectedPair,
          decoration: const InputDecoration(labelText: 'Paire à configurer'),
          items: [for (final pair in _pairOptions) DropdownMenuItem(value: pair, child: Text(pair))],
          onChanged: (value) {
            if (value == null || value == _selectedPair) return;
            if (!_storePairEditor()) { setState(() {}); return; }
            setState(() { _selectedPair = value; _loadPairEditor(); });
          },
        ),
        const SizedBox(height: 8),
        const Text('Ces interrupteurs et risques par paire s’appliquent au bot Python multi-stratégie. L’EA TradeSync Execution MQL5 conserve les limites de compte et les risques de base par stratégie, mais n’utilise pas encore les surcharges pair/stratégie. Les règles Python ne peuvent pas réactiver une stratégie désactivée au niveau du compte. Le risque choisi reste plafonné par le risque maximum par trade du compte. Enregistrer cette paire l’ajoute au démarrage du bot si elle est autorisée et reconnue chez le broker.',
          style: TextStyle(color: Palette.muted, fontSize: 12)),
        const SizedBox(height: 8),
        for (final entry in _stratLabels.entries)
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(entry.value),
            value: _pairStrats[entry.key] ?? true,
            onChanged: (value) => setState(() { _pairStrats[entry.key] = value; _pairRuleDirty = true; }),
          ),
        _number('EMA Pullback · risque sur $_selectedPair', _pairRiskEma, '%', onChanged: () => setState(() => _pairRuleDirty = true)),
        _number('Asian · réintégration · risque sur $_selectedPair', _pairRiskReintegration, '%', onChanged: () => setState(() => _pairRuleDirty = true)),
        _number('Asian · breakout · risque sur $_selectedPair', _pairRiskBreakout, '%', onChanged: () => setState(() => _pairRuleDirty = true)),
        _number('Wick Impulse · risque sur $_selectedPair', _pairRiskWick, '%', onChanged: () => setState(() => _pairRuleDirty = true)),
      ])),
      const SectionTitle('Instruments autorisés'),
      Panel(child: Column(children: [for (final symbol in _pairOptions) CheckboxListTile(
        contentPadding: EdgeInsets.zero, title: Text(symbol), value: _symbols.contains(symbol),
        onChanged: (v) => setState(() { if (v == true) { _symbols.add(symbol); } else { _symbols.remove(symbol); } }),
      )])),
      const SectionTitle('Stratégies actives (ce compte)'),
      Panel(child: Column(children: [
        for (final e in _stratLabels.entries)
          SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(e.value), value: _strats[e.key] ?? false, onChanged: (v) => setState(() { _strats[e.key] = v; _stratsTouched = true; })),
        if (!_stratsDefined && !_stratsTouched)
          const Text('Non défini dans l’app : le bot garde son réglage local tant que tu ne modifies pas ces interrupteurs. Dès que tu en modifies un, les quatre sont enregistrés tels qu’affichés.', style: TextStyle(color: Palette.muted, fontSize: 12)),
      ])),
      const SectionTitle('FONDA par compte'),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('FONDA activé'), subtitle: const Text('Le réglage est enregistré par compte, mais il n’est pas encore branché au filtre macro qui autorise les entrées. Il ne bloque donc pas encore les trades. Les protections de risque restent actives.'), value: _fondaEnabled, onChanged: (v) => setState(() => _fondaEnabled = v)),
      ])),
      const SectionTitle('Contrôles d’exécution'),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Autoriser les nouvelles exécutions démo'), subtitle: const Text('Ne désactive pas le verrou local de l’EA ni l’approbation serveur.'), value: _executionEnabled, onChanged: (v) => setState(() => _executionEnabled = v)),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Kill switch d’urgence'), subtitle: const Text('Activé = aucune nouvelle position ne peut être ouverte.'), value: _killSwitch, onChanged: (v) => setState(() => _killSwitch = v)),
      ])),
      const SizedBox(height: 16),
      FilledButton.icon(onPressed: _saving || _accounts.isEmpty ? null : _save, icon: const Icon(Icons.save), label: Text(_saving ? 'Enregistrement…' : 'Enregistrer les paramètres')),
      const SizedBox(height: 10),
      const Text('Sécurité : les modifications depuis l’application ne permettent pas de passer un compte live en mode exécution. Les tests démo et l’approbation serveur restent obligatoires.', style: TextStyle(color: Palette.muted, fontSize: 12)),
    ]),
  );
}