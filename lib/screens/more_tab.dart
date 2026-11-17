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
  final _risk = TextEditingController();
  final _daily = TextEditingController();
  final _drawdown = TextEditingController();
  final _positions = TextEditingController();
  final Set<String> _symbols = {'XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY'};
  bool _executionEnabled = false;
  bool _killSwitch = true;
  bool _loading = true;
  bool _saving = false;

  @override
  void initState() { super.initState(); _load(); }
  @override
  void dispose() { _risk.dispose(); _daily.dispose(); _drawdown.dispose(); _positions.dispose(); super.dispose(); }

  Future<void> _load() async {
    try {
      final s = await Repo.settings();
      final p = (s['execution_policy'] is Map) ? Map<String, dynamic>.from(s['execution_policy']) : <String, dynamic>{};
      _risk.text = '${p['risk_per_trade_pct'] ?? 0.50}';
      _daily.text = '${p['max_daily_loss_pct'] ?? 2.00}';
      _drawdown.text = '${p['max_drawdown_pct'] ?? 4.00}';
      _positions.text = '${p['max_simultaneous_positions'] ?? 5}';
      _symbols
        ..clear()
        ..addAll((p['allowed_symbols'] is List) ? List<String>.from(p['allowed_symbols']) : ['XAUUSD','EURUSD','GBPUSD','USDJPY']);
      _executionEnabled = p['execution_enabled'] == true;
      _killSwitch = p['kill_switch'] != false;
    } catch (e) { if (mounted) toast(context, 'Chargement impossible : $e'); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _save() async {
    final risk = double.tryParse(_risk.text.replaceAll(',', '.'));
    final daily = double.tryParse(_daily.text.replaceAll(',', '.'));
    final dd = double.tryParse(_drawdown.text.replaceAll(',', '.'));
    final positions = int.tryParse(_positions.text);
    if (risk == null || daily == null || dd == null || positions == null ||
        risk <= 0 || risk > 2 || daily <= 0 || daily > 10 || dd <= 0 || dd > 20 || positions < 1 || positions > 20 || _symbols.isEmpty) {
      toast(context, 'Valeurs invalides. Vérifie les limites et sélectionne au moins un instrument.'); return;
    }
    setState(() => _saving = true);
    try {
      final current = await Repo.settings();
      await Repo.saveSettings({...current, 'execution_policy': {
        'risk_per_trade_pct': risk, 'max_daily_loss_pct': daily,
        'max_drawdown_pct': dd, 'max_simultaneous_positions': positions,
        'allowed_symbols': _symbols.toList()..sort(),
        'execution_enabled': _executionEnabled, 'kill_switch': _killSwitch,
        'updated_at': DateTime.now().toUtc().toIso8601String(),
      }});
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
    appBar: AppBar(title: const Text('TradeSync Execution')),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text('Ces paramètres sont enregistrés dans ton compte IMARA et synchronisés avec l’EA MT5. Les changements restent soumis aux contrôles de sécurité du compte.')),
      const SectionTitle('Gestion du risque'),
      _number('Risque maximum par trade', _risk, '%'),
      _number('Perte quotidienne maximale', _daily, '%'),
      _number('Drawdown maximal', _drawdown, '%'),
      _number('Positions simultanées maximum', _positions, 'positions'),
      const SectionTitle('Instruments autorisés'),
      Panel(child: Column(children: [for (final symbol in ['XAUUSD','EURUSD','GBPUSD','USDJPY']) CheckboxListTile(
        contentPadding: EdgeInsets.zero, title: Text(symbol), value: _symbols.contains(symbol),
        onChanged: (v) => setState(() { if (v == true) { _symbols.add(symbol); } else { _symbols.remove(symbol); } }),
      )])),
      const SectionTitle('Contrôles d’exécution'),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Autoriser les nouvelles exécutions démo'), subtitle: const Text('Ne désactive pas le verrou local de l’EA ni l’approbation serveur.'), value: _executionEnabled, onChanged: (v) => setState(() => _executionEnabled = v)),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Kill switch d’urgence'), subtitle: const Text('Activé = aucune nouvelle position ne peut être ouverte.'), value: _killSwitch, onChanged: (v) => setState(() => _killSwitch = v)),
      ])),
      const SizedBox(height: 16),
      FilledButton.icon(onPressed: _saving ? null : _save, icon: const Icon(Icons.save), label: Text(_saving ? 'Enregistrement…' : 'Enregistrer les paramètres')),
      const SizedBox(height: 10),
      const Text('Sécurité : les modifications depuis l’application ne permettent pas de passer un compte live en mode exécution. Les tests démo et l’approbation serveur restent obligatoires.', style: TextStyle(color: Palette.muted, fontSize: 12)),
    ]),
  );
}
