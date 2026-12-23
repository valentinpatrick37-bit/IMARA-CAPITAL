import 'package:flutter/material.dart';
import '../app_language.dart';
import '../logo.dart';
import '../notifier.dart';
import '../repo.dart';
import '../theme.dart';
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
    return ValueListenableBuilder<String>(
      valueListenable: AppLanguage.code,
      builder: (context, language, _) => Scaffold(
        appBar: AppBar(
          titleSpacing: 16,
          title: const Row(children: [
            ImaraMark(size: 30),
            SizedBox(width: 10),
            Text('IMARA CAPITAL', style: TextStyle(color: Palette.gold, fontSize: 17,
                fontWeight: FontWeight.w800, letterSpacing: 2.4)),
          ]),
          actions: [
            IconButton(
              tooltip: AppLanguage.text('Actualiser', 'Refresh'),
              icon: const Icon(Icons.refresh_rounded),
              onPressed: bump,
            ),
          ],
        ),
        body: IndexedStack(index: idx, children: const [
          HomeGroupTab(), TradesTab(), MarketGroupTab(), MoreTab(),
        ]),
        bottomNavigationBar: NavigationBar(
          selectedIndex: idx,
          onDestinationSelected: (i) => setState(() => idx = i),
          destinations: [
            NavigationDestination(icon: const Icon(Icons.space_dashboard_outlined),
                selectedIcon: const Icon(Icons.space_dashboard_rounded),
                label: AppLanguage.text('Accueil', 'Home')),
            const NavigationDestination(icon: Icon(Icons.swap_horiz_rounded),
                selectedIcon: Icon(Icons.swap_horiz_rounded), label: 'Trades'),
            NavigationDestination(icon: const Icon(Icons.show_chart),
                selectedIcon: const Icon(Icons.show_chart),
                label: AppLanguage.text('Marché', 'Markets')),
            NavigationDestination(icon: const Icon(Icons.tune_rounded),
                selectedIcon: const Icon(Icons.tune_rounded),
                label: AppLanguage.text('Réglages', 'Settings')),
          ],
        ),
      ),
    );
  }
}
