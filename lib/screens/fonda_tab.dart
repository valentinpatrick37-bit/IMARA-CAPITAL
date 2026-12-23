import 'dart:convert';

import 'package:flutter/material.dart';
import '../app_language.dart';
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
  Rows autoReports = [];
  Rows fusedScores = [];
  Map<String, dynamic> settings = {'gate_enabled': true, 'gate_threshold': 30};
  String slot = currentSlotId();
  DateTime day = DateTime.now();
  String asset = 'usd';
  Map<String, Map<String, int>> vals = emptyPillars();
  final Set<String> touchedManual = {};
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
      final r = await Future.wait<dynamic>([
        Repo.fondaReports(limit: 60),
        Repo.fondaAuto(limit: 10),
        Repo.settings(),
        Repo.fondaScores(limit: 20),
      ]);
      if (!mounted) return;
      setState(() {
        reports = r[0] as Rows;
        autoReports = r[1] as Rows;
        settings = r[2] as Map<String, dynamic>;
        fusedScores = r[3] as Rows;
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
    Map<String, dynamic>? autoFor(String reportDate, String reportSlot) {
      for (final row in autoReports) {
        if (row['report_date'] == reportDate && row['slot'] == reportSlot) return row;
      }
      return null;
    }

    if (found != null) {
      vals = decodePillars(found['pillars']);
      touchedManual
        ..clear()
        ..addAll(_manualTouchedFrom(found['pillars'], found['manual_touched']));
      final automatic = autoFor(d, slot);
      if (automatic != null) applyAutoPillars(vals, automatic['auto_pillars']);
      notes.text = '${found['notes'] ?? ''}';
      carried = false;
    } else if (reports.isNotEmpty) {
      final latest = reports.first;
      final reportDate = '${latest['report_date'] ?? ''}';
      final reportSlot = '${latest['slot'] ?? ''}';
      vals = decodePillars(latest['pillars']);
      touchedManual
        ..clear()
        ..addAll(_manualTouchedFrom(latest['pillars'], latest['manual_touched']));
      final automatic = autoFor(reportDate, reportSlot);
      if (automatic != null) applyAutoPillars(vals, automatic['auto_pillars']);
      notes.text = '';
      carried = true;
    } else {
      vals = emptyPillars();
      touchedManual.clear();
      final automatic = autoFor(d, slot);
      if (automatic != null) applyAutoPillars(vals, automatic['auto_pillars']);
      notes.text = '';
      carried = false;
    }
  }

  double get thr => toD(settings['gate_threshold']) ?? 30.0;
  bool get gateOn => settings['gate_enabled'] == true;

  Future<void> save() async {
    setState(() => saving = true);
    try {
      final s = slots.firstWhere((x) => x.id == slot);
      Map<String, dynamic> centralMacroScores = {};
      for (final snapshot in autoReports) {
        if (snapshot['report_date'] == isoDay(day) && snapshot['slot'] == slot) {
          centralMacroScores = _asMap(snapshot['final_scores']);
          break;
        }
      }
      final manualPillars = <String, Map<String, int>>{
        for (final entry in vals.entries)
          entry.key: {
            for (final pillar in entry.value.entries)
              if (!_isAutoPillar(entry.key, pillar.key) &&
                  touchedManual.contains('${entry.key}.${pillar.key}'))
                pillar.key: pillar.value,
          },
      };
      await Repo.saveFonda(
        day: isoDay(day),
        slot: slot,
        slotIdx: s.idx,
        pillars: manualPillars,
        scores: centralMacroScores,
        notes: notes.text.trim(),
        manualTouched: touchedManual.toList(),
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

  Map<String, dynamic> _asMap(dynamic value) {
    if (value is Map) return Map<String, dynamic>.from(value);
    return <String, dynamic>{};
  }

  Set<String> _manualTouchedFrom(dynamic raw, dynamic touchedRaw) {
    if (touchedRaw is List) {
      return touchedRaw
          .whereType<String>()
          .where((key) {
            final parts = key.split('.');
            return parts.length == 2 &&
                !_isAutoPillar(parts[0], parts[1]);
          })
          .toSet();
    }
    // Legacy fallback: before manual_touched existed, zero was the untouched default.
    final touched = <String>{};
    final pillars = _asMap(raw);
    for (final assetEntry in pillars.entries) {
      final assetKey = assetEntry.key;
      final fields = _asMap(assetEntry.value);
      for (final field in fields.entries) {
        if (!_isAutoPillar(assetKey, field.key) &&
            field.value is num && (field.value as num) != 0) {
          touched.add('$assetKey.${field.key}');
        }
      }
    }
    return touched;
  }

  String _signed(dynamic value) {
    final n = toD(value);
    if (n == null) return '—';
    return '${n > 0 ? '+' : ''}${n.toStringAsFixed(0)}';
  }

  Widget _autoPillars(Map<String, dynamic> pillars) {
    if (pillars.isEmpty) {
      return const Text(
        'Aucun pilier automatique disponible.',
        style: TextStyle(color: Palette.muted),
      );
    }

    const assetOrder = ['usd', 'eur', 'gbp', 'jpy', 'gold'];
    final keys = [
      ...assetOrder.where(pillars.containsKey),
      ...pillars.keys.where((k) => !assetOrder.contains(k)),
    ];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final assetKey in keys) ...[
          Text(
            assetKey.toUpperCase(),
            style: const TextStyle(
              fontWeight: FontWeight.w800,
              letterSpacing: 0.8,
            ),
          ),
          const SizedBox(height: 6),
          ..._asMap(pillars[assetKey]).entries.map(
                (entry) => Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          entry.key.replaceAll('_', ' '),
                          style: const TextStyle(color: Palette.muted),
                        ),
                      ),
                      Text(
                        _signed(entry.value),
                        style: TextStyle(
                          fontWeight: FontWeight.w800,
                          color: entry.value == null
                              ? Palette.muted
                              : rColor(toD(entry.value) ?? 0),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
          const SizedBox(height: 10),
        ],
      ],
    );
  }

  Widget _autoScores(Map<String, dynamic> scores) {
    if (scores.isEmpty) {
      return const Text(
        'Scores automatiques indisponibles.',
        style: TextStyle(color: Palette.muted),
      );
    }

    const scoreOrder = ['usd', 'eur', 'gbp', 'jpy', 'gold', 'eurusd', 'gbpusd', 'usdjpy', 'xauusd'];
    final keys = [
      ...scoreOrder.where(scores.containsKey),
      ...scores.keys.where((k) => !scoreOrder.contains(k)),
    ];

    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final key in keys)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            decoration: BoxDecoration(
              color: Palette.surface2,
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              '${key.toUpperCase()}  ${_signed(scores[key])}',
              style: TextStyle(
                fontWeight: FontWeight.w800,
                color: rColor(toD(scores[key]) ?? 0),
              ),
            ),
          ),
      ],
    );
  }

  Map<String, dynamic>? _latestFusion(String symbol, {bool allowStale = false}) {
    for (final row in fusedScores) {
      if (row['symbol'] == symbol && row['source_bot'] == 'FONDA-IMARA-UNIFIED') {
        final created = DateTime.tryParse('${row['created_at'] ?? ''}')?.toUtc();
        if (created == null) continue;
        final age = DateTime.now().toUtc().difference(created);
        if (age < const Duration(minutes: -2)) continue;
        // Keep a last-known display during GitHub Actions delays, but never
        // allow an old score to pass the execution gate.
        if (allowStale ? age > const Duration(hours: 6) : age > const Duration(minutes: 45)) continue;
        return row;
      }
    }
    return null;
  }

  double? _fusionScore100(String symbol) {
    final value = toD(_latestFusion(symbol)?['final_score']);
    return value == null ? null : value * 100.0;
  }

  String _scoreText100(dynamic value) {
    final score = toD(value);
    return score == null ? '—' : (score * 100.0).toStringAsFixed(1);
  }

  Map<String, dynamic>? _latestAutoSnapshot({bool allowStale = false}) {
    if (autoReports.isEmpty) return null;
    final row = autoReports.first;
    final generated = DateTime.tryParse('${row['generated_at'] ?? ''}')?.toUtc();
    if (generated == null) return null;
    final age = DateTime.now().toUtc().difference(generated);
    if (age < const Duration(minutes: -2)) return null;
    if (allowStale ? age > const Duration(hours: 6) : age > const Duration(minutes: 45)) return null;
    return row;
  }

  double? _macroScore100(String assetKey) {
    final row = _latestAutoSnapshot(allowStale: true);
    if (row == null) return null;
    return toD(_asMap(row['final_scores'])[assetKey]);
  }

  String _fusionBias(String symbol) {
    final score = _fusionScore100(symbol);
    return score == null ? 'INDISPONIBLE' : biasLabel(score, thr);
  }

  String _technicalSourceLine(Map<String, dynamic> row) {
    final technical = _asMap(_asMap(row['components'])['technical']);
    final source = '${technical['symbol'] ?? '—'}';
    final timestamp = '${technical['history_as_of'] ?? 'H4 indisponible'}';
    final age = toD(technical['age_hours']);
    return 'Source H4 : $source · clôture $timestamp · âge ${age?.toStringAsFixed(1) ?? '—'} h';
  }

  double? _scoreForGate(
    String symbol, double? xau, double? eur, double? gbp, double? jpy, double? eurjpy,
  ) {
    switch (symbol) {
      case 'xauusd': return xau;
      case 'eurusd': return eur;
      case 'gbpusd': return gbp;
      case 'usdjpy': return jpy;
      case 'eurjpy': return eurjpy;
      default: return null;
    }
  }

  bool _isAutoPillar(String assetKey, String pillarKey) {
    const automatic = {
      'usd': {'inflation', 'labor', 'yields'},
      'eur': {'hicp', 'growth', 'spread'},
      'gold': {'real', 'usd'},
      'gbp': {'inflation', 'labor', 'growth'},
      'jpy': {'inflation', 'labor', 'growth'},
    };
    return automatic[assetKey]?.contains(pillarKey) ?? false;
  }

  Widget _fusionSection() {
    final latest = <String, Map<String, dynamic>>{};
    for (final symbol in ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY']) {
      final row = _latestFusion(symbol, allowStale: true);
      if (row != null) latest[symbol] = row;
    }
    const symbols = ['XAUUSD', 'EURUSD', 'GBPUSD', 'USDJPY', 'EURJPY'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SectionTitle(AppLanguage.tr('FONDA IMARA · moteur central 60% macro / 40% technique H4')),
      Panel(padding: const EdgeInsets.all(14), child: Column(children: [
        for (final symbol in symbols) ...[
          Builder(builder: (context) {
            final row = latest[symbol];
            if (row == null) {
              return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text(symbol, style: const TextStyle(fontWeight: FontWeight.w800))),
                  const Pill('INDISPONIBLE', Palette.muted),
                  const SizedBox(width: 8),
                  Text(AppLanguage.tr('—'), style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900)),
                ]),
                const SizedBox(height: 5),
                Text(AppLanguage.tr('En attente de publication du score FONDA.'), style: TextStyle(color: Palette.muted, fontSize: 12)),
              ]);
            }
            final created = DateTime.tryParse('${row['created_at'] ?? ''}')?.toUtc();
            final age = created == null ? null : DateTime.now().toUtc().difference(created);
            final stale = age == null || age > const Duration(minutes: 45);
            final bias = _fusionBias(symbol);
            return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text(symbol, style: const TextStyle(fontWeight: FontWeight.w800))),
                Pill(stale ? 'ANCIEN' : bias, stale ? Palette.amber :
                  bias == 'BULL' ? Palette.green : bias == 'BEAR' ? Palette.red : Palette.amber),
                const SizedBox(width: 8),
                Text(_scoreText100(row['final_score']), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w900)),
              ]),
              const SizedBox(height: 5),
              Text('Macro ${_scoreText100(row['macro_score'])} · Technique H4 ${_scoreText100(row['technical_score'])} · Couverture macro ${toD(row['macro_coverage_pct'])?.toStringAsFixed(0) ?? '—'}%',
                style: const TextStyle(color: Palette.muted, fontSize: 12)),
              Text('Fusion ${row['fusion_quality'] ?? 'N/D'} · Macro ${row['macro_quality'] ?? 'N/D'} · ${row['created_at'] ?? ''}',
                style: const TextStyle(color: Palette.muted, fontSize: 10)),
              Text(_technicalSourceLine(row), style: const TextStyle(color: Palette.muted, fontSize: 10)),
            ]);
          }),
          if (symbol != symbols.last) const Divider(height: 22),
        ],
      ])),
      const SizedBox(height: 12),
    ]);
  }

  Widget _autoSection() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SectionTitle(AppLanguage.tr('Détail des données macro automatiques')),
        if (autoReports.isEmpty)
          const Panel(
            child: Text(
              'Aucune donnée automatique reçue. Vérifie que le moteur FONDA a bien publié ses données dans fonda_auto.',
              style: TextStyle(color: Palette.muted),
            ),
          )
        else
          for (final row in autoReports)
            Panel(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '${row['report_date'] ?? 'Date inconnue'} · ${row['slot'] ?? 'Créneau inconnu'}',
                          style: const TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                      Pill(
                        '${row['final_quality'] ?? row['quality'] ?? 'N/D'}',
                        row['final_quality'] == 'FULL' ? Palette.green : Palette.amber,
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Moteur ${row['engine_version'] ?? 'version inconnue'} · actualisé ${row['generated_at'] ?? 'heure inconnue'}',
                    style: const TextStyle(
                      color: Palette.muted,
                      fontSize: 11,
                    ),
                  ),
                  const Divider(height: 20),
                  Text(AppLanguage.tr('Scores macro finaux · piliers auto + jugements manuels'), style: TextStyle(color: Palette.muted, fontSize: 11)),
                  _autoScores(_asMap(row['final_scores']).isNotEmpty ? _asMap(row['final_scores']) : _asMap(row['partial_scores'])),
                  const SizedBox(height: 8),
                  Text(
                    'Couverture USD ${toD(_asMap(row['final_coverage_pct'])['usd'])?.toStringAsFixed(0) ?? '—'}% · EUR ${toD(_asMap(row['final_coverage_pct'])['eur'])?.toStringAsFixed(0) ?? '—'}% · GBP ${toD(_asMap(row['final_coverage_pct'])['gbp'])?.toStringAsFixed(0) ?? '—'}% · JPY ${toD(_asMap(row['final_coverage_pct'])['jpy'])?.toStringAsFixed(0) ?? '—'}% · OR ${toD(_asMap(row['final_coverage_pct'])['gold'])?.toStringAsFixed(0) ?? '—'}% · Gate ${row['gate_enabled'] == true ? 'ON' : 'OFF'} / seuil ${toD(row['gate_threshold'])?.toStringAsFixed(0) ?? '—'}',
                    style: const TextStyle(color: Palette.muted, fontSize: 11),
                  ),
                  const SizedBox(height: 14),
                  ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: EdgeInsets.zero,
                    title: const Text(
                      'Détail des piliers automatiques',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                    children: [
                      _autoPillars(_asMap(row['auto_pillars'])),
                    ],
                  ),
                  ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: EdgeInsets.zero,
                    title: const Text(
                      'Piliers FONDA fusionnés (app + moteur)',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                    children: [
                      _autoPillars(_asMap(row['final_pillars'])),
                    ],
                  ),
                  if (_asMap(row['details']).isNotEmpty)
                    ExpansionTile(
                      tilePadding: EdgeInsets.zero,
                      childrenPadding: EdgeInsets.zero,
                      title: const Text(
                        'Explications et sources',
                        style: TextStyle(fontWeight: FontWeight.w700),
                      ),
                      children: [
                        Align(
                          alignment: Alignment.centerLeft,
                          child: SelectableText(
                            const JsonEncoder.withIndent('  ').convert(
                              row['details'],
                            ),
                            style: const TextStyle(
                              color: Palette.muted,
                              fontSize: 11,
                            ),
                          ),
                        ),
                      ],
                    ),
                ],
              ),
            ),
        const SizedBox(height: 12),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingBox();
    if (error != null) return ErrorBox(message: error!, onRetry: load);
    final fusedXau = _fusionScore100('XAUUSD');
    final fusedEur = _fusionScore100('EURUSD');
    final fusedGbp = _fusionScore100('GBPUSD');
    final fusedJpy = _fusionScore100('USDJPY');
    final fusedEurJpy = _fusionScore100('EURJPY');
    final todayStr = isoDay(day);
    final doneSlots = reports
        .where((r) => r['report_date'] == todayStr)
        .map((r) => r['slot'])
        .toSet();

    return RefreshIndicator(
      color: Palette.gold,
      onRefresh: load,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          _fusionSection(),
          _autoSection(),
          const SectionTitle(AppLanguage.tr('Recap fonda')),
          Wrap(
            spacing: 8,
            children: [
              for (final s in slots)
                ChoiceChip(
                  label: Text(
                    '${s.label} ${s.time}${doneSlots.contains(s.id) ? ' ✓' : ''}',
                  ),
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
              if (carried)
                const Pill('REPRIS DU DERNIER RECAP', Palette.amber),
            ],
          ),
          const SizedBox(height: 12),
          Panel(
            padding: const EdgeInsets.all(14),
            child: Column(
              children: [
                const Padding(
                  padding: EdgeInsets.only(bottom: 10),
                  child: Text(
                    'SCORES MACRO CENTRAUX',
                    style: TextStyle(color: Palette.muted, fontSize: 10, letterSpacing: 1),
                  ),
                ),
                Wrap(
                  spacing: 18,
                  runSpacing: 10,
                  children: [
                    for (final item in const [
                      ['USD', 'usd'], ['EUR', 'eur'], ['GBP', 'gbp'],
                      ['JPY', 'jpy'], ['GOLD', 'gold'],
                    ])
                      SizedBox(width: 58, child: _score(item[0], _macroScore100(item[1]))),
                  ],
                ),
                const Divider(height: 24),
                Wrap(
                  spacing: 12,
                  runSpacing: 8,
                  children: [
                    _bias('XAUUSD', fusedXau),
                    _bias('EURUSD', fusedEur),
                    _bias('GBPUSD', fusedGbp),
                    _bias('USDJPY', fusedJpy),
                    _bias('EURJPY', fusedEurJpy),
                  ],
                ),
              ],
            ),
          ),
          SizedBox(
            width: double.infinity,
            child: SegmentedButton<String>(
              segments: [
                for (final e in assetLabels.entries)
                  ButtonSegment(value: e.key, label: Text(e.value)),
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
                      Expanded(
                        child: Text(
                          p.label,
                          style: const TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                      if (_isAutoPillar(asset, p.key))
                        const Padding(
                          padding: EdgeInsets.only(right: 8),
                          child: Pill('AUTO', Palette.gold),
                        )
                      else if (!touchedManual.contains('$asset.${p.key}'))
                        const Padding(
                          padding: EdgeInsets.only(right: 8),
                          child: Pill('NON RENSEIGNÉ', Palette.muted),
                        ),
                      Text(
                        '${p.weight}%',
                        style: const TextStyle(
                          color: Palette.muted,
                          fontSize: 12,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 2),
                  Text(
                    p.hint,
                    style: const TextStyle(
                      color: Palette.muted,
                      fontSize: 11,
                    ),
                  ),
                  const SizedBox(height: 10),
                  _steps(
                    vals[asset]![p.key] ?? 0,
                    _isAutoPillar(asset, p.key)
                        ? null
                        : (v) => setState(() {
                              vals[asset]![p.key] = v;
                              touchedManual.add('$asset.${p.key}');
                            }),
                    showSelected: _isAutoPillar(asset, p.key) ||
                        touchedManual.contains('$asset.${p.key}'),
                  ),
                ],
              ),
            ),
          TextField(
            controller: notes,
            minLines: 2,
            maxLines: 5,
            decoration: const InputDecoration(
              labelText: AppLanguage.tr('Notes du recap (contexte, risques, niveaux)'),
            ),
          ),
          const SizedBox(height: 12),
          ElevatedButton(
            onPressed: saving ? null : save,
            child: saving
                ? const SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : Text(AppLanguage.tr('ENREGISTRER LE RECAP')),
          ),
          const SizedBox(height: 20),
          const SectionTitle(AppLanguage.tr('CONTRÔLE FONDAMENTAL')),
          Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(AppLanguage.tr('Refuser les signaux contre le fonda')),
                  subtitle: const Text(
                    'OFF = tous les signaux sont acceptés',
                    style: TextStyle(color: Palette.muted),
                  ),
                  value: gateOn,
                  activeColor: Palette.gold,
                  onChanged: (v) {
                    setState(() => settings['gate_enabled'] = v);
                    saveSettings();
                  },
                ),
                Text(
                  'Seuil : ${thr.round()} / 100',
                  style: const TextStyle(color: Palette.muted),
                ),
                Slider(
                  value: thr.clamp(10.0, 60.0).toDouble(),
                  min: 10,
                  max: 60,
                  divisions: 10,
                  label: thr.round().toString(),
                  activeColor: Palette.gold,
                  onChanged: (v) =>
                      setState(() => settings['gate_threshold'] = v.round()),
                  onChangeEnd: (_) => saveSettings(),
                ),
                const SizedBox(height: 4),
                for (final sym in const ['xauusd', 'eurusd', 'gbpusd', 'usdjpy', 'eurjpy'])
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Row(
                      children: [
                        SizedBox(
                          width: 80,
                          child: Text(
                            sym.toUpperCase(),
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        for (final side in const ['LONG', 'SHORT']) ...[
                          Pill(
                            _scoreForGate(sym, fusedXau, fusedEur, fusedGbp, fusedJpy, fusedEurJpy) == null && gateOn
                                ? '$side INDISPONIBLE'
                                : '$side ${!gateOn || gateAllows(side, _scoreForGate(sym, fusedXau, fusedEur, fusedGbp, fusedJpy, fusedEurJpy) ?? 0.0, thr) ? 'OK' : 'REFUSÉ'}',
                            !gateOn || (_scoreForGate(sym, fusedXau, fusedEur, fusedGbp, fusedJpy, fusedEurJpy) != null &&
                                gateAllows(side, _scoreForGate(sym, fusedXau, fusedEur, fusedGbp, fusedJpy, fusedEurJpy)!, thr))
                                ? Palette.green
                                : Palette.red,
                          ),
                          const SizedBox(width: 8),
                        ],
                      ],
                    ),
                  ),
              ],
            ),
          ),
          const SectionTitle(AppLanguage.tr('STRATÉGIES ACTIVES')),
          Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final st in const [
                  ['strat_ema', 'EMA Pullback'],
                  ['strat_asian_reint', 'Asian Réintégration'],
                  ['strat_asian_brk', 'Asian Breakout'],
                  ['strat_wick', 'Wick Impulse'],
                ])
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(st[1]),
                    value: settings[st[0]] != false,
                    activeColor: Palette.gold,
                    onChanged: (v) {
                      setState(() => settings[st[0]] = v);
                      saveSettings();
                    },
                  ),
                const SizedBox(height: 4),
                const Text(
                  'OFF = plus de nouveau signal ni de trade pour cette stratégie. '
                  'Les positions déjà ouvertes restent gérées (BE, trailing). '
                  'Le bot relit ce réglage toutes les 30 s.',
                  style: TextStyle(color: Palette.muted, fontSize: 12),
                ),
              ],
            ),
          ),
          const SectionTitle(AppLanguage.tr('HISTORIQUE DES RECAPS')),
          if (reports.isEmpty)
            const Panel(
              child: Text(
                'Aucun recap enregistré.',
                style: TextStyle(color: Palette.muted),
              ),
            )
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
                    Expanded(
                      child: Text(
                        '${r['report_date']} · ${r['slot']}',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                    Builder(builder: (context) {
                      final savedScores = _asMap(r['scores']);
                      final xau = toD(savedScores['xauusd']);
                      final eur = toD(savedScores['eurusd']);
                      final gbp = toD(savedScores['gbpusd']);
                      final jpy = toD(savedScores['usdjpy']);
                      return Text(
                        'XAU ${xau?.toStringAsFixed(0) ?? '—'} · EURUSD ${eur?.toStringAsFixed(0) ?? '—'} · GBPUSD ${gbp?.toStringAsFixed(0) ?? '—'} · USDJPY ${jpy?.toStringAsFixed(0) ?? '—'}',
                        style: const TextStyle(
                          color: Palette.muted,
                          fontSize: 12,
                        ),
                      );
                    }),
                  ],
                ),
              ),
        ],
      ),
    );
  }

  Widget _score(String label, double? v) => Column(
          children: [
            Text(
              label,
              style: const TextStyle(
                color: Palette.muted,
                fontSize: 11,
                letterSpacing: 1,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              v == null ? '—' : v.toStringAsFixed(0),
              style: TextStyle(
                color: v == null ? Palette.muted : rColor(v),
                fontSize: 22,
                fontWeight: FontWeight.w900,
              ),
            ),
          ],
        );

  Widget _bias(String label, double? v) => Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(label, style: const TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
            const SizedBox(height: 4),
            Text(
              v == null ? 'INDISPONIBLE' : biasLabel(v, thr),
              style: TextStyle(
                color: v == null ? Palette.muted : rColor(v.abs() >= thr ? v : 0.0),
                fontSize: 18,
                fontWeight: FontWeight.w900,
              ),
            ),
            Text(v == null ? '—' : '${v.toStringAsFixed(0)}/100',
                style: const TextStyle(color: Palette.muted, fontSize: 12)),
          ],
        );

  Widget _steps(
    int value,
    ValueChanged<int>? onChanged, {
    bool showSelected = true,
  }) {
    return Row(
      children: [
        for (final v in const [-2, -1, 0, 1, 2])
          Expanded(
            child: GestureDetector(
              onTap: onChanged == null ? null : () => onChanged(v),
              child: Opacity(
                opacity: onChanged == null ? 0.62 : 1.0,
                child: Container(
                  margin: const EdgeInsets.symmetric(horizontal: 2),
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: showSelected && value == v
                        ? (v > 0
                            ? Palette.green
                            : (v < 0 ? Palette.red : Palette.amber))
                        : Palette.surface2,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    v > 0 ? '+$v' : '$v',
                    style: TextStyle(
                      color: showSelected && value == v ? Colors.black : Palette.muted,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }
}