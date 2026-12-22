import 'package:flutter/material.dart';
import '../logo.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
import 'dashboard_tab.dart';
import 'grouped_tabs.dart';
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
            Text(
              'IMARA CAPITAL',
              style: TextStyle(
                color: Palette.gold,
                fontSize: 17,
                fontWeight: FontWeight.w800,
                letterSpacing: 2.4,
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Actualiser',
            icon: const Icon(Icons.refresh_rounded),
            onPressed: bump,
          ),
        ],
      ),
      body: IndexedStack(
        index: idx,
        children: const [
          HomeGroupTab(),
          TradesTab(),
          MarketGroupTab(),
          MoreTab(),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: idx,
        onDestinationSelected: (i) => setState(() => idx = i),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.space_dashboard_outlined),
            selectedIcon: Icon(Icons.space_dashboard_rounded),
            label: 'Accueil',
          ),
          NavigationDestination(
            icon: Icon(Icons.swap_horiz_rounded),
            selectedIcon: Icon(Icons.swap_horiz_rounded),
            label: 'Trades',
          ),
          NavigationDestination(
            icon: Icon(Icons.candlestick_chart_outlined),
            selectedIcon: Icon(Icons.candlestick_chart_rounded),
            label: 'Marché',
          ),
          NavigationDestination(
            icon: Icon(Icons.tune_rounded),
            selectedIcon: Icon(Icons.tune_rounded),
            label: 'Réglages',
          ),
        ],
      ),
    );
  }
}
