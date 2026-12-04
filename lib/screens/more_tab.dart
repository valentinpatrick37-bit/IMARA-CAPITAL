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
  static const List<String> _pairs = ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY'];
  static const Map<String, String> _strategyLabels = {
    'ema': 'EMA Pullback',
    'asian_reint': 'Asian Range · réintégration',
    'asian_brk': 'Asian Range · breakout',
    'wick': 'Wick Impulse',
  };
  static const Map<String, String> _legacyRiskKeys = {
    'ema': 'risk_ema_pullback_pct',
    'asian_reint': 'risk_asian_range_reintegration_pct',
    'asian_brk': 'risk_asian_range_breakout_pct',
    'wick': 'risk_wick_impulse_pct',
  };

  final _risk = TextEditingController();
  final _daily = TextEditingController();
  final _drawdown = TextEditingController();
  final _positions = TextEditingController();
  final _openRisk = TextEditingController();
  final _tradesPerDay = TextEditingController();

  final Set<String> _symbols = {'XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY'};
  final Map<String, Map<String, bool>> _enabled = {};
  final Map<String, Map<String, TextEditingController>> _risks = {};
  List<Map<String, dynamic>> _accounts = [];
  String? _selectedAccountId;
  bool _executionEnabled = false;
  bool _fondaEnabled = true;
  bool _killSwitch = true;
  bool _loading = true;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _risk.dispose();
    _daily.dispose();
    _drawdown.dispose();
    _positions.dispose();
    _openRisk.dispose();
    _tradesPerDay.dispose();
    _disposePairControllers();
    super.dispose();
  }

  void _disposePairControllers() {
    for (final fields in _risks.values) {
      for (final controller in fields.values) {
        controller.dispose();
      }
    }
    _risks.clear();
    _enabled.clear();
  }

  double _legacyRisk(Map<String, dynamic> policy, String strategy) {
    final rawValue = policy[_legacyRiskKeys[strategy]!] ??
        policy['risk_per_trade_pct'] ?? 0.50;
    final value = double.tryParse(rawValue.toString().replaceAll(',', '.'));
    return value != null && value > 0 && value <= 2 ? value : 0.25;
  }

  Future<void> _load() async {
    try {
      final all = await Repo.accounts();
      _accounts = all
          .where((account) => account['mt5_login'] != null && account['mt5_server'] != null)
          .toList();
      if (_accounts.isNotEmpty) {
        _selectedAccountId = _accounts.first['id']?.toString();
        await _loadSelectedPolicy();
      }
    } catch (e) {
      if (mounted) toast(context, 'Chargement impossible : $e');
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _loadSelectedPolicy() async {
    final id = _selectedAccountId;
    if (id == null) return;
    final policy = await Repo.accountPolicy(id);

    _risk.text = (policy['risk_per_trade_pct'] ?? 0.50).toString();
    _daily.text = (policy['max_daily_loss_pct'] ?? 2.00).toString();
    _drawdown.text = (policy['max_drawdown_pct'] ?? 4.00).toString();
    _positions.text = (policy['max_simultaneous_positions'] ?? 5).toString();
    _openRisk.text = (policy['max_open_risk_pct'] ?? 2.00).toString();
    _tradesPerDay.text = (policy['max_trades_per_day'] ?? 5).toString();

    _symbols
      ..clear()
      ..addAll(policy['allowed_symbols'] is List
          ? List<String>.from(policy['allowed_symbols'])
          : ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY']);

    _executionEnabled = policy['execution_enabled'] == true;
    _fondaEnabled = policy['fonda_enabled'] != false;
    _killSwitch = policy['kill_switch'] != false;

    _disposePairControllers();
    final rawPairPolicy = policy['pair_strategy_policy'];
    final pairPolicy = rawPairPolicy is Map
        ? Map<String, dynamic>.from(rawPairPolicy)
        : null;
    final legacyStrategies = policy['strategies'] is Map
        ? Map<String, dynamic>.from(policy['strategies'])
        : <String, dynamic>{};

    for (final symbol in _pairs) {
      final rawSymbol = pairPolicy != null && pairPolicy[symbol] is Map
          ? Map<String, dynamic>.from(pairPolicy[symbol])
          : <String, dynamic>{};
      _enabled[symbol] = {};
      _risks[symbol] = {};

      for (final strategy in _strategyLabels.keys) {
        final saved = rawSymbol[strategy] is Map
            ? Map<String, dynamic>.from(rawSymbol[strategy])
            : null;
        final legacyOn = pairPolicy == null &&
            _symbols.contains(symbol) &&
            legacyStrategies[strategy] == true;
        _enabled[symbol]![strategy] =
            saved != null ? saved['enabled'] == true : legacyOn;

        final riskValue = saved?['risk_pct'] ?? _legacyRisk(policy, strategy);
        _risks[symbol]![strategy] =
            TextEditingController(text: riskValue.toString());
      }
    }
    if (mounted) setState(() {});
  }

  Map<String, dynamic> _buildPairPolicy() {
    final result = <String, dynamic>{};
    for (final symbol in _pairs) {
      final strategies = <String, dynamic>{};
      for (final strategy in _strategyLabels.keys) {
        strategies[strategy] = {
          'enabled': _enabled[symbol]?[strategy] == true,
          'risk_pct': double.parse(
            _risks[symbol]![strategy]!.text.replaceAll(',', '.'),
          ),
        };
      }
      result[symbol] = strategies;
    }
    return result;
  }

  Future<void> _save() async {
    final risk = double.tryParse(_risk.text.replaceAll(',', '.'));
    final daily = double.tryParse(_daily.text.replaceAll(',', '.'));
    final dd = double.tryParse(_drawdown.text.replaceAll(',', '.'));
    final positions = int.tryParse(_positions.text);
    final openRisk = double.tryParse(_openRisk.text.replaceAll(',', '.'));
    final tradesPerDay = int.tryParse(_tradesPerDay.text);

    if (_selectedAccountId == null) {
      toast(context, 'Ajoute d’abord un compte MT5.');
      return;
    }

    String? invalidPair;
    for (final symbol in _pairs) {
      for (final strategy in _strategyLabels.keys) {
        final value = double.tryParse(
          _risks[symbol]![strategy]!.text.replaceAll(',', '.'),
        );
        if (value == null || value <= 0 || value > 2) {
          invalidPair = '$symbol / ${_strategyLabels[strategy]}';
          break;
        }
      }
      if (invalidPair != null) break;
    }

    if (risk == null || daily == null || dd == null || positions == null ||
        openRisk == null || tradesPerDay == null ||
        risk <= 0 || risk > 2 || daily <= 0 || daily > 10 ||
        dd <= 0 || dd > 20 || positions < 1 || positions > 20 ||
        openRisk <= 0 || openRisk > 10 || tradesPerDay < 1 ||
        tradesPerDay > 50 || _symbols.isEmpty || invalidPair != null) {
      toast(
        context,
        invalidPair != null
            ? 'Risque invalide pour $invalidPair. Maximum : 2 %.'
            : 'Valeurs invalides. Vérifie les limites et sélectionne au moins un instrument.',
      );
      return;
    }

    setState(() => _saving = true);
    try {
      await Repo.saveAccountPolicy(_selectedAccountId!, {
        'risk_per_trade_pct': risk,
        'max_daily_loss_pct': daily,
        'max_drawdown_pct': dd,
        'max_simultaneous_positions': positions,
        'max_open_risk_pct': openRisk,
        'allowed_symbols': _symbols.toList()..sort(),
        'pair_strategy_policy': _buildPairPolicy(),
        'max_trades_per_day': tradesPerDay,
        'fonda_enabled': _fondaEnabled,
        'execution_enabled': _executionEnabled,
        'kill_switch': _killSwitch,
      });
      if (mounted) {
        toast(context, 'Paramètres enregistrés. TradeSync récupérera les règles par paire au prochain contrôle.');
      }
    } catch (e) {
      if (mounted) toast(context, 'Erreur d’enregistrement : $e');
    }
    if (mounted) setState(() => _saving = false);
  }

  Widget _number(String label, TextEditingController controller, String suffix) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextField(
          controller: controller,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: label, suffixText: suffix),
        ),
      );

  Widget _pairPolicyPanel(String symbol) {
    final activeCount = _strategyLabels.keys
        .where((key) => _enabled[symbol]?[key] == true)
        .length;
    final allowed = _symbols.contains(symbol);

    return Panel(
      child: ExpansionTile(
        tilePadding: EdgeInsets.zero,
        childrenPadding: const EdgeInsets.only(top: 8),
        title: Row(
          children: [
            Expanded(
              child: Text(symbol, style: const TextStyle(fontWeight: FontWeight.w800)),
            ),
            Pill(
              allowed ? 'AUTORISÉ' : 'NON AUTORISÉ',
              allowed ? Palette.green : Palette.muted,
            ),
          ],
        ),
        subtitle: Text(
          '$activeCount stratégie(s) active(s) · paramètres propres à cette paire',
          style: const TextStyle(color: Palette.muted, fontSize: 11),
        ),
        children: [
          for (final entry in _strategyLabels.entries)
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(entry.value),
                  value: _enabled[symbol]?[entry.key] == true,
                  onChanged: (value) => setState(() {
                    _enabled[symbol]![entry.key] = value;
                  }),
                ),
                if (_enabled[symbol]?[entry.key] == true)
                  _number(
                    'Risque ${entry.value} sur $symbol',
                    _risks[symbol]![entry.key]!,
                    '%',
                  ),
                const Divider(height: 8),
              ],
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('TradeSync Execution')),
    body: _loading
        ? const LoadingBox()
        : ListView(
            padding: const EdgeInsets.all(16),
            children: [
              const Panel(
                child: Text(
                  'Paramètres séparés par compte MT5. Les stratégies et risques ci-dessous sont définis par paire ; le plafond global, les limites de perte et le kill switch restent communs au compte.',
                ),
              ),
              const SectionTitle('Compte MT5 concerné'),
              if (_accounts.isEmpty)
                const Panel(
                  child: Text('Aucun compte MT5 enregistré. Ajoute d’abord ton compte dans Comptes.'),
                )
              else
                DropdownButtonFormField<String>(
                  value: _selectedAccountId,
                  decoration: const InputDecoration(labelText: 'Compte'),
                  items: [
                    for (final account in _accounts)
                      DropdownMenuItem(
                        value: account['id'].toString(),
                        child: Text(
                          '${account['name']} · ${account['kind']} · ${account['mt5_login']}',
                        ),
                      ),
                  ],
                  onChanged: (value) async {
                    setState(() => _selectedAccountId = value);
                    await _loadSelectedPolicy();
                  },
                ),
              const SectionTitle('Gestion du risque global'),
              _number('Risque maximum par trade', _risk, '%'),
              _number('Perte quotidienne maximale', _daily, '%'),
              _number('Drawdown maximal', _drawdown, '%'),
              _number('Positions simultanées maximum', _positions, 'positions'),
              _number('Risque cumulé maximum des positions ouvertes', _openRisk, '%'),
              _number('Nombre maximum de trades par jour', _tradesPerDay, 'trades'),
              const SectionTitle('Instruments autorisés'),
              Panel(
                child: Column(
                  children: [
                    for (final symbol in _pairs)
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(symbol),
                        subtitle: symbol == 'EURJPY'
                            ? const Text('Nouveau · FONDA JPY prévu dans une prochaine étape')
                            : null,
                        value: _symbols.contains(symbol),
                        onChanged: (value) => setState(() {
                          if (value == true) {
                            _symbols.add(symbol);
                          } else {
                            _symbols.remove(symbol);
                          }
                        }),
                      ),
                  ],
                ),
              ),
              const SectionTitle('Stratégies et risque par paire'),
              const Text(
                'Chaque paire possède ses propres interrupteurs et ses propres risques par stratégie. Une stratégie désactivée sur EURUSD peut rester active sur XAUUSD. Une paire doit aussi être cochée dans Instruments autorisés pour être exécutée.',
                style: TextStyle(color: Palette.muted, fontSize: 12),
              ),
              const SizedBox(height: 8),
              for (final symbol in _pairs) _pairPolicyPanel(symbol),
              const SectionTitle('FONDA par compte'),
              Panel(
                child: SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('FONDA activé'),
                  subtitle: const Text(
                    'Le FONDA unifié est en cours de validation sur XAUUSD et EURUSD. Les paires GBP et JPY seront ajoutées ensuite.',
                  ),
                  value: _fondaEnabled,
                  onChanged: (value) => setState(() => _fondaEnabled = value),
                ),
              ),
              const SectionTitle('Contrôles d’exécution'),
              Panel(
                child: Column(
                  children: [
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Autoriser les nouvelles exécutions démo'),
                      subtitle: const Text(
                        'Le serveur et l’EA exigent toujours un compte démo et une approbation explicite. Les comptes prop/live restent bloqués.',
                      ),
                      value: _executionEnabled,
                      onChanged: (value) => setState(() => _executionEnabled = value),
                    ),
                    const Divider(),
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Kill switch d’urgence'),
                      subtitle: const Text('Activé = aucune nouvelle position ne peut être ouverte.'),
                      value: _killSwitch,
                      onChanged: (value) => setState(() => _killSwitch = value),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              FilledButton.icon(
                onPressed: _saving || _accounts.isEmpty ? null : _save,
                icon: const Icon(Icons.save),
                label: Text(_saving ? 'Enregistrement…' : 'Enregistrer les paramètres'),
              ),
              const SizedBox(height: 10),
              const Text(
                'La matrice par paire sera appliquée par TradeSync Execution après compilation et installation de la version MQL5 mise à jour. Le bot Python recevra également les mêmes réglages via RiskGuard.',
                style: TextStyle(color: Palette.muted, fontSize: 11),
              ),
            ],
          ),
  );
}
