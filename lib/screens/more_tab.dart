import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../app_language.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
import '../widgets.dart';
import 'import_screen.dart';
import 'notif_settings.dart';
import 'strategy_center.dart';

class MoreTab extends StatelessWidget {
  const MoreTab({super.key});

  @override
  Widget build(BuildContext context) {
    Widget tile(IconData icon, String title, String sub, VoidCallback onTap) => Panel(
          onTap: onTap,
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
          child: Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: const Color(0x1FE7BD58),
                  borderRadius: BorderRadius.circular(10),
                ),
                alignment: Alignment.center,
                child: Icon(icon, color: Palette.gold, size: 19),
              ),
              const SizedBox(width: 12),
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
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        const Padding(
          padding: EdgeInsets.only(left: 2, bottom: 8),
          child: Text(AppLanguage.tr('CENTRE DE CONFIGURATION'), style: TextStyle(color: Palette.gold, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 1.4)),
        ),
        SectionTitle(AppLanguage.text('Données & outils', 'Data & tools')),
        tile(Icons.language, 'Langue / Language', AppLanguage.text('Langue actuelle : Français', 'Current language: English'), () async {
          final selected = await showDialog<String>(
            context: context,
            builder: (ctx) => AlertDialog(
              title: Text(AppLanguage.tr('Language / Langue')),
              content: Column(mainAxisSize: MainAxisSize.min, children: [
                RadioListTile<String>(value: 'fr', groupValue: AppLanguage.code.value, title: Text(AppLanguage.tr('Français')), onChanged: (v) => Navigator.pop(ctx, v)),
                RadioListTile<String>(value: 'en', groupValue: AppLanguage.code.value, title: Text(AppLanguage.tr('English')), onChanged: (v) => Navigator.pop(ctx, v)),
              ]),
            ),
          );
          if (selected != null) await AppLanguage.set(selected);
        }),
        tile(Icons.upload_file, AppLanguage.text('Importer le log Pine', 'Import Pine log'), AppLanguage.text('CSV TradingView, sans doublons', 'TradingView CSV, no duplicates'),
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ImportScreen()))),
        SectionTitle(AppLanguage.text('Configuration du système', 'System settings')),
        tile(Icons.account_balance_wallet_outlined, AppLanguage.text('Comptes', 'Accounts'), AppLanguage.text('Prop firms, live, démo', 'Prop firms, live, demo'),
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AccountsScreen()))),
        tile(Icons.tune, 'TradeSync Execution', AppLanguage.text('Modifier les limites de risque et les protections', 'Edit risk limits and protections'),
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ExecutionSettingsScreen()))),
        tile(Icons.notifications_active_outlined, AppLanguage.text('Notifications de trades', 'Trade notifications'), AppLanguage.text('Son, vibration, ON/OFF', 'Sound, vibration, ON/OFF'),
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotifSettingsScreen()))),
        tile(Icons.auto_graph, AppLanguage.text('Optimiseur & Gouverneur', 'Optimizer & Governor'), AppLanguage.text('Paramètres proposés, états AUTO / ON / OFF', 'Proposed settings, AUTO / ON / OFF states'),
            () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const StrategyCenterScreen()))),
        tile(Icons.logout, AppLanguage.text('Se déconnecter', 'Sign out'), AppLanguage.text('Fermer la session', 'End your session'), () async {
          await Notifier.instance.stop();
          await Supabase.instance.client.auth.signOut();
          if (context.mounted) Navigator.of(context).popUntil((r) => r.isFirst);
        }),
        const SizedBox(height: 20),
        Center(child: Text(AppLanguage.tr('IMARA Capital · v1.0 · phase 1'), style: TextStyle(color: Palette.muted, fontSize: 11))),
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
          title: Text(AppLanguage.tr('Nouveau compte')),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: name, decoration: const InputDecoration(labelText: AppLanguage.tr('Nom (ex. The5ers 100K)'))),
                const SizedBox(height: 10),
                TextField(controller: broker, decoration: const InputDecoration(labelText: AppLanguage.tr('Broker / prop firm'))),
                const SizedBox(height: 10),
                TextField(controller: mt5Login, keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: AppLanguage.tr('MT5 Login (optionnel)'))),
                const SizedBox(height: 10),
                TextField(controller: mt5Server,
                    decoration: const InputDecoration(labelText: AppLanguage.tr('MT5 Server exact (optionnel)'))),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  value: kind,
                  dropdownColor: Palette.surface2,
                  decoration: const InputDecoration(labelText: AppLanguage.tr('Type')),
                  items: const [
                    DropdownMenuItem(value: 'prop', child: Text(AppLanguage.tr('Prop firm'))),
                    DropdownMenuItem(value: 'live', child: Text(AppLanguage.tr('Live'))),
                    DropdownMenuItem(value: 'demo', child: Text(AppLanguage.tr('Démo'))),
                  ],
                  onChanged: (v) => setD(() => kind = v ?? kind),
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  value: currency,
                  dropdownColor: Palette.surface2,
                  decoration: const InputDecoration(labelText: AppLanguage.tr('Devise')),
                  items: const [
                    DropdownMenuItem(value: 'USD', child: Text(AppLanguage.tr('USD'))),
                    DropdownMenuItem(value: 'EUR', child: Text(AppLanguage.tr('EUR'))),
                  ],
                  onChanged: (v) => setD(() => currency = v ?? currency),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(AppLanguage.tr('Annuler'))),
            TextButton(onPressed: () => Navigator.pop(ctx, true), child: Text(AppLanguage.tr('Créer'))),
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
      appBar: AppBar(title: Text(AppLanguage.tr('Comptes'))),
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
                        title: AppLanguage.tr('Aucun compte'),
                        text: AppLanguage.tr('Crée un compte par prop firm / broker (Blueberry, The5ers, AquaFunded, TraderScale...).'),
                      ),
                    for (final a in accounts)
                      Panel(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(AppLanguage.tr('${a[')name']}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                            const SizedBox(height: 3),
                            Text(AppLanguage.tr('${a[')kind']} · ${a['currency']}${a['broker'] != null ? ' · ${a['broker']}' : ''}${a['mt5_login'] != null ? ' · MT5 ${a['mt5_login']} / ${a['mt5_server'] ?? ''}' : ''}',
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
  static const List<String> _pairSymbols = ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY'];
  static const Map<String, String> _pairStrategies = {
    'auto': 'AUTO · routage actuel',
    'off': 'OFF · aucune nouvelle entrée',
    'ema': 'EMA Pullback uniquement',
    'asian_reint': 'Asian Range · réintégration',
    'asian_brk': 'Asian Range · breakout',
    'wick': 'Wick Impulse uniquement',
  };
  final Set<String> _symbols = {'XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY'};
  final Map<String, String> _pairModes = {};
  final Map<String, Map<String, TextEditingController>> _pairRisk = {};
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
  void initState() {
    super.initState();
    for (final symbol in _pairSymbols) {
      _pairModes[symbol] = 'auto';
      _pairRisk[symbol] = {
        for (final strategy in _stratLabels.keys) strategy: TextEditingController(),
      };
    }
    _load();
  }
  @override
  void dispose() {
    _risk.dispose(); _daily.dispose(); _drawdown.dispose(); _positions.dispose();
    _openRisk.dispose(); _riskEma.dispose(); _riskBreakout.dispose();
    _riskReintegration.dispose(); _riskWick.dispose(); _tradesPerDay.dispose();
    for (final pair in _pairRisk.values) {
      for (final controller in pair.values) { controller.dispose(); }
    }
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
    _symbols..clear()..addAll((p['allowed_symbols'] is List) ? List<String>.from(p['allowed_symbols']) : ['XAUUSD','EURUSD','GBPUSD','USDJPY']);
    final modes = p['symbol_strategies'];
    final pairRisks = p['risk_by_symbol_strategy_pct'];
    for (final symbol in _pairSymbols) {
      final mode = modes is Map ? modes[symbol] : null;
      _pairModes[symbol] = _pairStrategies.containsKey(mode) ? mode.toString() : 'auto';
      final values = pairRisks is Map ? pairRisks[symbol] : null;
      for (final strategy in _stratLabels.keys) {
        final value = values is Map ? values[strategy] : null;
        _pairRisk[symbol]![strategy]!.text = value is num ? value.toString() : '';
      }
    }
    _executionEnabled = p['execution_enabled'] == true;
    _fondaEnabled = p['fonda_enabled'] != false;
    _killSwitch = p['kill_switch'] != false;
    final st = p['strategies'];
    _stratsDefined = st is Map;
    _stratsTouched = false;
    for (final k in _strats.keys.toList()) { _strats[k] = (st is Map && st[k] == true); }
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
    final pairRiskValues = <String, Map<String, double>>{};
    var pairRiskInvalid = false;
    for (final symbol in _pairSymbols) {
      final values = <String, double>{};
      for (final strategy in _stratLabels.keys) {
        final raw = _pairRisk[symbol]![strategy]!.text.trim().replaceAll(',', '.');
        if (raw.isEmpty) continue; // vide = hériter du risque global de cette stratégie
        final value = double.tryParse(raw);
        if (value == null || value < 0.01 || value > 2 || !value.isFinite) {
          pairRiskInvalid = true;
        } else {
          values[strategy] = value;
        }
      }
      if (values.isNotEmpty) pairRiskValues[symbol] = values;
    }
    if (_selectedAccountId == null) { toast(context, 'Ajoute d’abord un compte MT5.'); return; }
    if (risk == null || daily == null || dd == null || positions == null || openRisk == null ||
        riskEma == null || riskBreakout == null || riskReintegration == null || riskWick == null || tradesPerDay == null ||
        risk <= 0 || risk > 2 || daily <= 0 || daily > 10 || dd <= 0 || dd > 20 ||
        positions < 1 || positions > 20 || openRisk <= 0 || openRisk > 10 ||
        [riskEma, riskBreakout, riskReintegration, riskWick].any((v) => v <= 0 || v > 2) ||
        tradesPerDay < 1 || tradesPerDay > 50 || _symbols.isEmpty || pairRiskInvalid) {
      toast(context, 'Valeurs invalides. Vérifie les limites et sélectionne au moins un instrument.'); return;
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
        'symbol_strategies': Map<String, String>.from(_pairModes),
        'risk_by_symbol_strategy_pct': pairRiskValues,
        'fonda_enabled': _fondaEnabled,
        'execution_enabled': _executionEnabled, 'kill_switch': _killSwitch,
        if (_stratsDefined || _stratsTouched) 'strategies': Map<String, bool>.from(_strats),
      });
      if (_stratsTouched) { _stratsDefined = true; _stratsTouched = false; }
      if (mounted) toast(context, 'Paramètres enregistrés. Ils seront récupérés par TradeSync au prochain contrôle.');
    } catch (e) { if (mounted) toast(context, 'Erreur d’enregistrement : $e'); }
    if (mounted) setState(() => _saving = false);
  }

  Widget _number(String label, TextEditingController c, String suffix) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextField(controller: c, keyboardType: const TextInputType.numberWithOptions(decimal: true),
      decoration: InputDecoration(labelText: label, suffixText: suffix)),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(AppLanguage.tr('TradeSync Execution'))),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text(AppLanguage.tr('Ces paramètres sont enregistrés dans ton compte IMARA et synchronisés avec l’EA MT5. Les changements restent soumis aux contrôles de sécurité du compte.'))),
      const SectionTitle(AppLanguage.tr('Compte MT5 concerné')),
      if (_accounts.isEmpty) const Panel(child: Text(AppLanguage.tr('Aucun compte MT5 enregistré. Ajoute d’abord ton compte dans Comptes.')))
      else DropdownButtonFormField<String>(value: _selectedAccountId, decoration: const InputDecoration(labelText: AppLanguage.tr('Compte')), items: [for (final a in _accounts) DropdownMenuItem(value: a['id'].toString(), child: Text(AppLanguage.tr('${a[')name']} · ${a['kind']} · ${a['mt5_login']}'))], onChanged: (v) async { setState(() => _selectedAccountId = v); await _loadSelectedPolicy(); }),
      const SectionTitle(AppLanguage.tr('Gestion du risque')),
      _number('Risque maximum par trade', _risk, '%'),
      _number('Perte quotidienne maximale', _daily, '%'),
      _number('Drawdown maximal', _drawdown, '%'),
      _number('Positions simultanées maximum', _positions, 'positions'),
      _number('Risque cumulé maximum des positions ouvertes', _openRisk, '%'),
      const SectionTitle(AppLanguage.tr('Risque par stratégie · défaut du compte')),
      Text(AppLanguage.tr('Ces valeurs servent de risque par défaut. Les champs renseignés dans la section « Réglages par paire » les remplacent pour la paire et la stratégie concernées. Le plafond général du compte reste prioritaire.'), style: TextStyle(color: Palette.muted, fontSize: 12)),
      _number('EMA Pullback', _riskEma, '%'),
      _number('Asian Range · breakout', _riskBreakout, '%'),
      _number('Asian Range · réintégration', _riskReintegration, '%'),
      _number('Wick Impulse', _riskWick, '%'),
      _number('Nombre maximum de trades par jour', _tradesPerDay, 'trades'),
      const SectionTitle(AppLanguage.tr('Instruments autorisés')),
      Panel(child: Column(children: [for (final symbol in _pairSymbols) CheckboxListTile(
        contentPadding: EdgeInsets.zero, title: Text(symbol), value: _symbols.contains(symbol),
        onChanged: (v) => setState(() { if (v == true) { _symbols.add(symbol); } else { _symbols.remove(symbol); } }),
      )])),
      const SectionTitle(AppLanguage.tr('Réglages par paire')),
      Text(AppLanguage.tr('Choisis la stratégie à exécuter sur chaque instrument. AUTO conserve le routage historique du bot. Laisse un risque vide pour hériter du risque par défaut de la stratégie ci-dessus.'), style: TextStyle(color: Palette.muted, fontSize: 12)),
      for (final symbol in _pairSymbols)
        Panel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(symbol, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            value: _pairModes[symbol] ?? 'auto',
            dropdownColor: Palette.surface2,
            decoration: const InputDecoration(labelText: AppLanguage.tr('Stratégie de cette paire')),
            items: [for (final e in _pairStrategies.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
            onChanged: (v) => setState(() => _pairModes[symbol] = v ?? 'auto'),
          ),
          const SizedBox(height: 8),
          Text(AppLanguage.tr('Risque par stratégie (%) · vide = défaut du compte'), style: TextStyle(color: Palette.muted, fontSize: 12)),
          for (final e in _stratLabels.entries)
            _number(e.value, _pairRisk[symbol]![e.key]!, '%'),
        ])),
      const SectionTitle(AppLanguage.tr('Stratégies actives (ce compte)')),
      Panel(child: Column(children: [
        for (final e in _stratLabels.entries)
          SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(e.value), value: _strats[e.key] ?? false, onChanged: (v) => setState(() { _strats[e.key] = v; _stratsTouched = true; })),
        if (!_stratsDefined && !_stratsTouched)
          Text(AppLanguage.tr('Non défini dans l’app : le bot garde son réglage local tant que tu ne modifies pas ces interrupteurs. Dès que tu en modifies un, les quatre sont enregistrés tels qu’affichés.'), style: TextStyle(color: Palette.muted, fontSize: 12)),
      ])),
      const SectionTitle(AppLanguage.tr('FONDA par compte')),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('FONDA activé')), subtitle: Text(AppLanguage.tr('Le réglage est enregistré par compte, mais il n’est pas encore branché au filtre macro qui autorise les entrées. Il ne bloque donc pas encore les trades. Les protections de risque restent actives.')), value: _fondaEnabled, onChanged: (v) => setState(() => _fondaEnabled = v)),
      ])),
      const SectionTitle(AppLanguage.tr('Contrôles d’exécution')),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Autoriser les nouvelles exécutions démo')), subtitle: Text(AppLanguage.tr('Ne désactive pas le verrou local de l’EA ni l’approbation serveur.')), value: _executionEnabled, onChanged: (v) => setState(() => _executionEnabled = v)),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Kill switch d’urgence')), subtitle: Text(AppLanguage.tr('Activé = aucune nouvelle position ne peut être ouverte.')), value: _killSwitch, onChanged: (v) => setState(() => _killSwitch = v)),
      ])),
      const SizedBox(height: 16),
      FilledButton.icon(onPressed: _saving || _accounts.isEmpty ? null : _save, icon: const Icon(Icons.save), label: Text(_saving ? 'Enregistrement…' : 'Enregistrer les paramètres')),
      const SizedBox(height: 10),
      Text(AppLanguage.tr('Sécurité : les modifications depuis l’application ne permettent pas de passer un compte live en mode exécution. Les tests démo et l’approbation serveur restent obligatoires.'), style: TextStyle(color: Palette.muted, fontSize: 12)),
    ]),
  );
}