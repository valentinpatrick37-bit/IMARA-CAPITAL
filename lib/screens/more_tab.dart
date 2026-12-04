import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
import '../widgets.dart';
import 'forms.dart';
import 'import_screen.dart';
import 'notif_settings.dart';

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
  static const List<String> _supportedSymbols = ['XAUUSD', 'EURUSD', 'EURJPY', 'GBPUSD', 'USDJPY'];
  static const Map<String, String> _legacyPairRiskKeys = {
    'ema': 'risk_ema_pullback_pct',
    'asian_reint': 'risk_asian_range_reintegration_pct',
    'asian_brk': 'risk_asian_range_breakout_pct',
    'wick': 'risk_wick_impulse_pct',
  };
  final Set<String> _symbols = {'XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY'};
  final Map<String, Map<String, bool>> _pairEnabled = {};
  final Map<String, Map<String, TextEditingController>> _pairRisk = {};
  bool _pairMatrixDefined = false;
  bool _pairMatrixTouched = false;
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
    for (final pair in _pairRisk.values) {
      for (final controller in pair.values) { controller.dispose(); }
    }
    super.dispose();
  }

  void _loadPairMatrix(Map<String, dynamic> policy) {
    for (final pair in _pairRisk.values) {
      for (final controller in pair.values) { controller.dispose(); }
    }
    _pairRisk.clear();
    _pairEnabled.clear();
    final rawMatrix = policy['pair_strategies'];
    _pairMatrixDefined = rawMatrix is Map;
    _pairMatrixTouched = false;
    final legacyStrategies = policy['strategies'];
    for (final symbol in _supportedSymbols) {
      final rawPair = _pairMatrixDefined ? rawMatrix[symbol] : null;
      final pairRules = rawPair is Map ? rawPair : const <String, dynamic>{};
      _pairEnabled[symbol] = {};
      _pairRisk[symbol] = {};
      for (final key in _stratLabels.keys) {
        final rawRule = pairRules[key];
        final rule = rawRule is Map ? rawRule : const <String, dynamic>{};
        final legacyEnabled = legacyStrategies is Map && legacyStrategies[key] == true;
        final defaultEnabled = !_pairMatrixDefined && _symbols.contains(symbol) && legacyEnabled;
        _pairEnabled[symbol]![key] = rawRule is Map
            ? rule['enabled'] == true
            : defaultEnabled;
        final fallbackRisk = policy[_legacyPairRiskKeys[key]] ?? policy['risk_per_trade_pct'] ?? 0.25;
        _pairRisk[symbol]![key] = TextEditingController(
          text: '${rule['risk_pct'] ?? fallbackRisk}',
        );
      }
    }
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
    _symbols..clear()..addAll((p['allowed_symbols'] is List) ? List<String>.from(p['allowed_symbols']) : ['XAUUSD','EURUSD','GBPUSD','USDJPY']);
    _executionEnabled = p['execution_enabled'] == true;
    _fondaEnabled = p['fonda_enabled'] != false;
    _killSwitch = p['kill_switch'] != false;
    final st = p['strategies'];
    _stratsDefined = st is Map;
    _stratsTouched = false;
    for (final k in _strats.keys.toList()) { _strats[k] = (st is Map && st[k] == true); }
    _loadPairMatrix(p);
    if (mounted) setState(() {});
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

    Map<String, Map<String, Map<String, dynamic>>>? pairMatrix;
    if (_pairMatrixDefined || _pairMatrixTouched) {
      pairMatrix = {};
      for (final symbol in _supportedSymbols) {
        pairMatrix[symbol] = {};
        for (final key in _stratLabels.keys) {
          final pairRisk = double.tryParse(_pairRisk[symbol]![key]!.text.replaceAll(',', '.'));
          if (pairRisk == null || !pairRisk.isFinite || pairRisk <= 0 || pairRisk > 2) {
            toast(context, 'Risque invalide pour $symbol · ${_stratLabels[key]}. Valeur attendue : 0–2 %.');
            return;
          }
          pairMatrix[symbol]![key] = {
            'enabled': _symbols.contains(symbol) && (_pairEnabled[symbol]?[key] ?? false),
            'risk_pct': pairRisk,
          };
        }
      }
    }

    setState(() => _saving = true);
    try {
      await Repo.saveAccountPolicy(_selectedAccountId!, {
        'risk_per_trade_pct': risk, 'max_daily_loss_pct': daily,
        'max_drawdown_pct': dd, 'max_simultaneous_positions': positions,
        'max_open_risk_pct': openRisk, 'allowed_symbols': _symbols.toList()..sort(),
        'risk_ema_pullback_pct': riskEma,
        'risk_asian_range_breakout_pct': riskBreakout,
        'risk_asian_range_reintegration_pct': riskReintegration,
        'risk_wick_impulse_pct': riskWick,
        'max_trades_per_day': tradesPerDay,
        'fonda_enabled': _fondaEnabled,
        'execution_enabled': _executionEnabled, 'kill_switch': _killSwitch,
        if (_stratsDefined || _stratsTouched) 'strategies': Map<String, bool>.from(_strats),
        if (pairMatrix != null) 'pair_strategies': pairMatrix,
      });
      if (_stratsTouched) { _stratsDefined = true; _stratsTouched = false; }
      if (_pairMatrixTouched) { _pairMatrixDefined = true; _pairMatrixTouched = false; }
      if (mounted) toast(context, 'Paramètres enregistrés. Ils seront récupérés par TradeSync au prochain contrôle.');
    } catch (e) { if (mounted) toast(context, 'Erreur d’enregistrement : $e'); }
    if (mounted) setState(() => _saving = false);
  }

  Widget _number(String label, TextEditingController c, String suffix) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextField(controller: c, keyboardType: const TextInputType.numberWithOptions(decimal: true),
      decoration: InputDecoration(labelText: label, suffixText: suffix)),
  );

  Widget _pairMatrixSection() => Panel(
    child: Column(
      children: [
        if (!_pairMatrixDefined && !_pairMatrixTouched)
          const Padding(
            padding: EdgeInsets.only(bottom: 8),
            child: Text(
              'Matrice non encore enregistrée. Les anciens interrupteurs globaux restent appliqués jusqu’à la première modification de cette matrice. À partir du premier enregistrement, chaque paire aura ses propres interrupteurs et ses propres risques.',
              style: TextStyle(color: Palette.muted, fontSize: 12),
            ),
          ),
        for (final symbol in _supportedSymbols)
          ExpansionTile(
            key: PageStorageKey('pair-strategy-$symbol'),
            tilePadding: EdgeInsets.zero,
            title: Row(
              children: [
                Expanded(child: Text(symbol, style: const TextStyle(fontWeight: FontWeight.w800))),
                if (!_symbols.contains(symbol))
                  const Pill('NON AUTORISÉ', Palette.muted),
              ],
            ),
            subtitle: Text(
              _symbols.contains(symbol)
                  ? 'Choisis les stratégies et leur risque'
                  : 'Coche cet instrument dans « Instruments autorisés » pour activer des stratégies',
              style: const TextStyle(color: Palette.muted, fontSize: 11),
            ),
            children: [
              for (final strategy in _stratLabels.entries)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Row(
                    children: [
                      Expanded(
                        child: SwitchListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          title: Text(strategy.value, style: const TextStyle(fontSize: 13)),
                          value: _pairEnabled[symbol]?[strategy.key] ?? false,
                          onChanged: _symbols.contains(symbol)
                              ? (v) => setState(() {
                                  _pairEnabled[symbol]![strategy.key] = v;
                                  _pairMatrixTouched = true;
                                })
                              : null,
                        ),
                      ),
                      const SizedBox(width: 8),
                      SizedBox(
                        width: 92,
                        child: TextField(
                          controller: _pairRisk[symbol]![strategy.key],
                          enabled: _symbols.contains(symbol),
                          keyboardType: const TextInputType.numberWithOptions(decimal: true),
                          onChanged: (_) => _pairMatrixTouched = true,
                          decoration: const InputDecoration(
                            labelText: 'Risque %',
                            isDense: true,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        const SizedBox(height: 4),
        const Text(
          'Le risque appliqué est le minimum entre le risque de cette paire/stratégie et le plafond « Risque maximum par trade » du compte. L’instrument doit aussi être autorisé.',
          style: TextStyle(color: Palette.muted, fontSize: 12),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('TradeSync Execution')),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text('Ces paramètres sont enregistrés dans ton compte IMARA et synchronisés avec l’EA MT5. Les changements restent soumis aux contrôles de sécurité du compte.')),
      const SectionTitle('Compte MT5 concerné'),
      if (_accounts.isEmpty) const Panel(child: Text('Aucun compte MT5 enregistré. Ajoute d’abord ton compte dans Comptes.'))
      else DropdownButtonFormField<String>(value: _selectedAccountId, decoration: const InputDecoration(labelText: 'Compte'), items: [for (final a in _accounts) DropdownMenuItem(value: a['id'].toString(), child: Text('${a['name']} · ${a['kind']} · ${a['mt5_login']}'))], onChanged: (v) async { setState(() => _selectedAccountId = v); await _loadSelectedPolicy(); }),
      const SectionTitle('Gestion du risque'),
      _number('Risque maximum par trade', _risk, '%'),
      _number('Perte quotidienne maximale', _daily, '%'),
      _number('Drawdown maximal', _drawdown, '%'),
      _number('Positions simultanées maximum', _positions, 'positions'),
      _number('Risque cumulé maximum des positions ouvertes', _openRisk, '%'),
      const SectionTitle('Stratégies et risque par paire'),
      _pairMatrixSection(),
      _number('Nombre maximum de trades par jour', _tradesPerDay, 'trades'),
      const SectionTitle('Instruments autorisés'),
      Panel(child: Column(children: [for (final symbol in _supportedSymbols) CheckboxListTile(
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
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('FONDA activé'), subtitle: const Text('Réglage enregistré par compte. Le FONDA multi-paires pour GBP et JPY reste en cours de finalisation ; ce bouton ne constitue pas encore un filtre macro validé pour ces devises.'), value: _fondaEnabled, onChanged: (v) => setState(() => _fondaEnabled = v)),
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