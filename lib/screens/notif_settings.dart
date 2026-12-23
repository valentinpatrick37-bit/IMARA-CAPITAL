import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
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
    appBar: AppBar(title: Text(AppLanguage.tr('Notifications de trades'))),
    body: _loading ? const LoadingBox() : ListView(padding: const EdgeInsets.all(16), children: [
      const Panel(child: Text(AppLanguage.tr('Alertes de trading, décisions du Governor et résultats de l’Optimizer. Les événements arrivent en temps réel tant que l’application est connectée ; Android peut retarder les alertes en arrière-plan ou application fermée.'))),
      const SizedBox(height: 12),
      Panel(child: Column(children: [
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Notifications de trades')), subtitle: Text(AppLanguage.tr('Interrupteur général')), value: n.on, onChanged: (v) => _apply(() => n.on = v)),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Son')), value: n.sound, onChanged: n.on ? (v) => _apply(() => n.sound = v) : null),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Vibration')), value: n.vibrate, onChanged: n.on ? (v) => _apply(() => n.vibrate = v) : null),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Alertes Governor')), subtitle: Text(AppLanguage.tr('WATCH, OFF, probation et reprise ACTIVE')), value: n.governorOn, onChanged: n.on ? (v) => _apply(() => n.governorOn = v) : null),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Alertes Optimizer')), subtitle: Text(AppLanguage.tr('Fin d’analyse, nouvelle proposition et application')), value: n.optimizerOn, onChanged: n.on ? (v) => _apply(() => n.optimizerOn = v) : null),
        const Divider(),
        SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(AppLanguage.tr('Trades bloqués')), subtitle: Text(AppLanguage.tr('Aussi notifier quand le RiskGuard refuse un trade')), value: n.blocked, onChanged: n.on ? (v) => _apply(() => n.blocked = v) : null),
      ])),
      const SizedBox(height: 12),
      OutlinedButton.icon(onPressed: () async { await n.test(); if (context.mounted) toast(context, 'Notification de test envoyée'); }, icon: const Icon(Icons.notifications_active_outlined), label: Text(AppLanguage.tr('Envoyer une notification de test'))),
      const SizedBox(height: 10),
      Text(AppLanguage.tr('Si le son ou la vibration ne changent pas, vérifie aussi les réglages Android de l’app (Notifications > Trades IMARA).'), style: TextStyle(color: Palette.muted, fontSize: 12)),
    ]),
  );
}