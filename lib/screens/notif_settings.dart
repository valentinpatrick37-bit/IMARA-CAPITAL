import 'package:flutter/material.dart';
import '../notifier.dart';
import '../theme.dart';
import '../widgets.dart';

class NotifSettingsScreen extends StatefulWidget {
  const NotifSettingsScreen({super.key});
  @override
  State<NotifSettingsScreen> createState() => _NotifSettingsScreenState();
}

class _NotifSettingsScreenState extends State<NotifSettingsScreen> {
  final n = Notifier.instance;
  bool _loading = true;

  @override
  void initState() { super.initState(); _load(); }

  Future<void> _load() async {
    await n.init();
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _apply(VoidCallback change) async {
    setState(change);
    await n.savePrefs();
    if (n.on) { await n.start(); } else { await n.stop(); }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Notifications de trades')),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text('Alertes de trading, décisions du Governor et résultats de l’Optimizer. Les événements arrivent en temps réel tant que l’application est connectée ; Android peut retarder les alertes en arrière-plan ou application fermée. Les alertes arrivent tant que l’application est ouverte ou active en arrière-plan ; app fermée ou téléphone en veille profonde, elles peuvent être retardées ou manquées.')),
      const SizedBox(height: 12),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Notifications de trades'), subtitle: const Text('Interrupteur général'), value: n.on, onChanged: (v) => _apply(() => n.on = v)),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Son'), value: n.sound, onChanged: n.on ? (v) => _apply(() => n.sound = v) : null),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Vibration'), value: n.vibrate, onChanged: n.on ? (v) => _apply(() => n.vibrate = v) : null),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Alertes Governor'), subtitle: const Text('WATCH, OFF, probation et reprise ACTIVE'), value: n.governorOn, onChanged: n.on ? (v) => _apply(() => n.governorOn = v) : null),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Alertes Optimizer'), subtitle: const Text('Fin d’analyse, nouvelle proposition et application'), value: n.optimizerOn, onChanged: n.on ? (v) => _apply(() => n.optimizerOn = v) : null),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Trades bloqués'), subtitle: const Text('Aussi notifier quand le RiskGuard refuse un trade'), value: n.blocked, onChanged: n.on ? (v) => _apply(() => n.blocked = v) : null),
      ])),
      const SizedBox(height: 12),
      OutlinedButton.icon(onPressed: () async { await n.test(); if (context.mounted) toast(context, 'Notification de test envoyée'); }, icon: const Icon(Icons.notifications_active_outlined), label: const Text('Envoyer une notification de test')),
      const SizedBox(height: 10),
      const Text('Si le son ou la vibration ne changent pas, vérifie aussi les réglages Android de l’app (Notifications > Trades IMARA).', style: TextStyle(color: Palette.muted, fontSize: 12)),
    ]),
  );
}