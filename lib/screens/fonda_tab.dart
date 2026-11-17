import 'package:flutter/material.dart';
import '../fonda_logic.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class FondaTab extends StatefulWidget {
  const FondaTab({super.key});
  @override
  State<FondaTab> createState() => _FondaTabState();
}

class _FondaTabState extends State<FondaTab> {
  bool loading = true;
  bool saving = false;
  String? error;
  Rows reports = [];
  Map<String, dynamic> settings = {'gate_enabled': true, 'gate_threshold': 30};
  String slot = currentSlotId();
  DateTime day = DateTime.now();
  String asset = 'usd';
  Map<String, Map<String, int>> vals = emptyPillars();
  bool carried = false;
  final notes = TextEditingController();

  @override
  void initState() {
    super.initState();
    refreshTick.addListener(_tick);
    load();
  }

  @override
  void dispose() {
    refreshTick.removeListener(_tick);
    notes.dispose();
    super.dispose();
  }

  void _tick() => load();

  Future<void> load() async {
    try {
      final r = await Future.wait<dynamic>([Repo.fondaReports(limit: 60), Repo.settings()]);
      if (!mounted) return;
      setState(() {
        reports = r[0] as Rows;
        settings = r[1] as Map<String, dynamic>;
        loading = false;
        error = null;
        _apply();
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e.toString();
        loading = false;
      });
    }
  }

  /// Charge le recap (jour, créneau) s'il existe, sinon repart du dernier recap.
  void _apply() {
    final d = isoDay(day);
    Map<String, dynamic>? found;
    for (final r in reports) {
      if (r['report_date'] == d && r['slot'] == slot) {
        found = r;
        break;
      }
    }
    if (found != null) {
      vals = decodePillars(found['pillars']);
      notes.text = '${found['notes'] ?? ''}';
      carried = false;
    } else if (reports.isNotEmpty) {
      vals = decodePillars(reports.first['pillars']);
      notes.text = '';
      carried = true;
    } else {
      vals = emptyPillars();
      notes.text = '';
      carried = false;
    }
  }

  double get thr => toD(settings['gate_threshold']) ?? 30.0;
  bool get gateOn => settings['gate_enabled'] == true;

  Future<void> save() async {
    setState(() => saving = true);
    try {
      final sc = allScores(vals);
      final s = slots.firstWhere((x) => x.id == slot);
      await Repo.saveFonda(
        day: isoDay(day),
        slot: slot,
        slotIdx: s.idx,
        pillars: vals,
        scores: sc,
        notes: notes.text.trim(),
      );
      bump();
      if (mounted) toast(context, 'Recap ${s.label} enregistré');
    } catch (e) {
      if (mounted) toast(context, 'Erreur : $e');
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  Future<void> saveSettings() async {
    try {
      await Repo.saveSettings(settings);
    } catch (e) {
      if (mounted) toast(context, 'Erreur : $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingBox();
    if (error != null) return ErrorBox(message: error!, onRetry: load);
    final sc = allScores(vals);
    final todayStr = isoDay(day);
    final doneSlots = reports.where((r) => r['report_date'] == todayStr).map((r) => r['slot']).toSet();

    return RefreshIndicator(
      color: Palette.gold,
      onRefresh: load,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const SectionTitle('Recap fonda'),
          Wrap(
            spacing: 8,
            children: [
              for (final s in slots)
                ChoiceChip(
                  label: Text('${s.label} ${s.time}${doneSlots.contains(s.id) ? ' ✓' : ''}'),
                  selected: slot == s.id,
                  onSelected: (_) => setState(() {
                    slot = s.id;
                    _apply();
                  }),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              Text(fmtDate(day), style: const TextStyle(color: Palette.muted)),
              const SizedBox(width: 8),
              if (carried) const Pill('REPRIS DU DERNIER RECAP', Palette.amber),
            ],
          ),
          const SizedBox(height: 12),
          Panel(
            child: Column(
              children: [
                Row(
                  children: [
                    _score('USD', sc['usd']!),
                    _score('EUR', sc['eur']!),
                    _score('GOLD', sc['gold']!),
                  ],
                ),
                const Divider(height: 24),
                Row(
                  children: [
                    _bias('XAUUSD', sc['xauusd']!),
                    _bias('EURUSD', sc['eurusd']!),
                  ],
                ),
              ],
            ),
          ),
          SizedBox(
            width: double.infinity,
            child: SegmentedButton<String>(
              segments: [
                for (final e in assetLabels.entries) ButtonSegment(value: e.key, label: Text(e.value)),
              ],
              selected: {asset},
              onSelectionChanged: (s) => setState(() => asset = s.first),
            ),
          ),
          const SizedBox(height: 12),
          for (final p in pillarsByAsset[asset]!)
            Panel(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(p.label, style: const TextStyle(fontWeight: FontWeight.w800))),
                      Text('${p.weight}%', style: const TextStyle(color: Palette.muted, fontSize: 12)),
                    ],
                  ),
                  const SizedBox(height: 2),
                  Text(p.hint, style: const TextStyle(color: Palette.muted, fontSize: 11)),
                  const SizedBox(height: 10),
                  _steps(vals[asset]![p.key] ?? 0, (v) => setState(() => vals[asset]![p.key] = v)),
                ],
              ),
            ),
          TextField(
            controller: notes,
            minLines: 2,
            maxLines: 5,
            decoration: const InputDecoration(labelText: 'Notes du recap (contexte, risques, niveaux)'),
          ),
          const SizedBox(height: 12),
          ElevatedButton(
            onPressed: saving ? null : save,
            child: saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('ENREGISTRER LE RECAP'),
          ),
          const SizedBox(height: 20),
          const SectionTitle('Gate fonda'),
          Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Refuser les signaux contre le fonda'),
                  subtitle: const Text('OFF = tous les signaux sont acceptés', style: TextStyle(color: Palette.muted)),
                  value: gateOn,
                  activeColor: Palette.gold,
                  onChanged: (v) {
                    setState(() => settings['gate_enabled'] = v);
                    saveSettings();
                  },
                ),
                Text('Seuil : ${thr.round()} / 100', style: const TextStyle(color: Palette.muted)),
                Slider(
                  value: thr.clamp(10.0, 60.0).toDouble(),
                  min: 10,
                  max: 60,
                  divisions: 10,
                  label: thr.round().toString(),
                  activeColor: Palette.gold,
                  onChanged: (v) => setState(() => settings['gate_threshold'] = v.round()),
                  onChangeEnd: (_) => saveSettings(),
                ),
                const SizedBox(height: 4),
                for (final sym in const ['xauusd', 'eurusd'])
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Row(
                      children: [
                        SizedBox(width: 80, child: Text(sym.toUpperCase(), style: const TextStyle(fontWeight: FontWeight.w700))),
                        for (final side in const ['LONG', 'SHORT']) ...[
                          Pill(
                            '$side ${!gateOn || gateAllows(side, sc[sym]!, thr) ? 'OK' : 'REFUSÉ'}',
                            !gateOn || gateAllows(side, sc[sym]!, thr) ? Palette.green : Palette.red,
                          ),
                          const SizedBox(width: 8),
                        ],
                      ],
                    ),
                  ),
              ],
            ),
          ),
          const SectionTitle('Historique'),
          if (reports.isEmpty)
            const Panel(child: Text('Aucun recap enregistré.', style: TextStyle(color: Palette.muted)))
          else
            for (final r in reports.take(12))
              Panel(
                padding: const EdgeInsets.all(14),
                onTap: () => setState(() {
                  final p = DateTime.tryParse('${r['report_date']}');
                  if (p != null) day = p;
                  slot = '${r['slot']}';
                  _apply();
                }),
                child: Row(
                  children: [
                    Expanded(child: Text('${r['report_date']} · ${r['slot']}', style: const TextStyle(fontWeight: FontWeight.w700))),
                    Text(
                      'XAU ${(toD((r['scores'] as Map?)?['xauusd']) ?? 0).toStringAsFixed(0)}  EUR ${(toD((r['scores'] as Map?)?['eurusd']) ?? 0).toStringAsFixed(0)}',
                      style: const TextStyle(color: Palette.muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
        ],
      ),
    );
  }

  Widget _score(String label, double v) => Expanded(
        child: Column(
          children: [
            Text(label, style: const TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
            const SizedBox(height: 4),
            Text(v.toStringAsFixed(0), style: TextStyle(color: rColor(v), fontSize: 22, fontWeight: FontWeight.w900)),
          ],
        ),
      );

  Widget _bias(String label, double v) => Expanded(
        child: Column(
          children: [
            Text(label, style: const TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
            const SizedBox(height: 4),
            Text(biasLabel(v, thr),
                style: TextStyle(color: rColor(v.abs() >= thr ? v : 0.0), fontSize: 18, fontWeight: FontWeight.w900)),
            Text('${v.toStringAsFixed(0)}/100', style: const TextStyle(color: Palette.muted, fontSize: 12)),
          ],
        ),
      );

  Widget _steps(int value, ValueChanged<int> onChanged) {
    return Row(
      children: [
        for (final v in const [-2, -1, 0, 1, 2])
          Expanded(
            child: GestureDetector(
              onTap: () => onChanged(v),
              child: Container(
                margin: const EdgeInsets.symmetric(horizontal: 2),
                padding: const EdgeInsets.symmetric(vertical: 10),
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: value == v ? (v > 0 ? Palette.green : (v < 0 ? Palette.red : Palette.amber)) : Palette.surface2,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  v > 0 ? '+$v' : '$v',
                  style: TextStyle(color: value == v ? Colors.black : Palette.muted, fontWeight: FontWeight.w800),
                ),
              ),
            ),
          ),
      ],
    );
  }
}
