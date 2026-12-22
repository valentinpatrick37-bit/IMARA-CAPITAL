import 'package:flutter/material.dart';

import '../theme.dart';
import 'calendar_tab.dart';
import 'dashboard_tab.dart';
import 'fonda_tab.dart';
import 'live_tab.dart';

/// Regroupe les écrans existants sans modifier leurs sources de données ni leurs règles.
class HomeGroupTab extends StatefulWidget {
  const HomeGroupTab({super.key});

  @override
  State<HomeGroupTab> createState() => _HomeGroupTabState();
}

class _HomeGroupTabState extends State<HomeGroupTab> {
  int selected = 0;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        _SectionSwitch(
          selected: selected,
          labels: const ['Vue d’ensemble', 'Positions'],
          onChanged: (value) => setState(() => selected = value),
        ),
        Expanded(
          child: IndexedStack(
            index: selected,
            children: const [DashboardTab(), LiveTab()],
          ),
        ),
      ],
    );
  }
}

class MarketGroupTab extends StatefulWidget {
  const MarketGroupTab({super.key});

  @override
  State<MarketGroupTab> createState() => _MarketGroupTabState();
}

class _MarketGroupTabState extends State<MarketGroupTab> {
  int selected = 0;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        _SectionSwitch(
          selected: selected,
          labels: const ['FONDA', 'Calendrier'],
          onChanged: (value) => setState(() => selected = value),
        ),
        Expanded(
          child: IndexedStack(
            index: selected,
            children: const [FondaTab(), CalendarTab()],
          ),
        ),
      ],
    );
  }
}

class _SectionSwitch extends StatelessWidget {
  final int selected;
  final List<String> labels;
  final ValueChanged<int> onChanged;

  const _SectionSwitch({
    required this.selected,
    required this.labels,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 6),
      child: Row(
        children: [
          for (var i = 0; i < labels.length; i++) ...[
            if (i > 0) const SizedBox(width: 8),
            Expanded(
              child: _SectionButton(
                label: labels[i],
                selected: selected == i,
                onTap: () => onChanged(i),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _SectionButton extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;

  const _SectionButton({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: selected ? Palette.gold : Palette.surface,
      borderRadius: BorderRadius.circular(10),
      child: InkWell(
        borderRadius: BorderRadius.circular(10),
        onTap: onTap,
        child: Container(
          height: 40,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(10),
            border: Border.all(
              color: selected ? Palette.gold : Palette.border,
            ),
          ),
          child: Text(
            label,
            style: TextStyle(
              color: selected ? Colors.black : Palette.muted,
              fontSize: 12,
              fontWeight: FontWeight.w800,
              letterSpacing: 0.3,
            ),
          ),
        ),
      ),
    );
  }
}
