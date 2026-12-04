import 'package:flutter/material.dart';
import '../logo.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
import 'calendar_tab.dart';
import 'dashboard_tab.dart';
import 'fonda_tab.dart';
import 'live_tab.dart';
import 'more_tab.dart';
import 'trades_tab.dart';

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});
  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int idx = 0;

  @override
  void initState() {
    super.initState();
    Notifier.instance.start();
  }

  @override
  void dispose() {
    Notifier.instance.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 16,
        title: const Row(
          children: [
            ImaraMark(size: 30),
            SizedBox(width: 10),
            Text('IMARA CAPITAL',
                style: TextStyle(color: Palette.gold, fontSize: 17, fontWeight: FontWeight.w800, letterSpacing: 3)),
          ],
        ),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: bump),
        ],
      ),
      body: IndexedStack(
        index: idx,
        children: const [DashboardTab(), LiveTab(), TradesTab(), FondaTab(), CalendarTab(), MoreTab()],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: idx,
        onDestinationSelected: (i) => setState(() => idx = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.dashboard_outlined), selectedIcon: Icon(Icons.dashboard), label: 'Accueil'),
          NavigationDestination(icon: Icon(Icons.bolt_outlined), selectedIcon: Icon(Icons.bolt), label: 'En cours'),
          NavigationDestination(icon: Icon(Icons.show_chart), label: 'Trades'),
          NavigationDestination(icon: Icon(Icons.account_balance_outlined), selectedIcon: Icon(Icons.account_balance), label: 'Fonda'),
          NavigationDestination(icon: Icon(Icons.event_note_outlined), selectedIcon: Icon(Icons.event_note), label: 'Calendrier'),
          NavigationDestination(icon: Icon(Icons.more_horiz), label: 'Plus'),
        ],
      ),
    );
  }
}