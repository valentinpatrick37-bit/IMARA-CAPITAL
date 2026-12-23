import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class CalendarTab extends StatefulWidget {
  const CalendarTab({super.key});
  @override
  State<CalendarTab> createState() => _CalendarTabState();
}

class _CalendarTabState extends State<CalendarTab> {
  bool loading = true;
  String? error;
  Rows events = [];
  String impact = 'medium';

  @override
  void initState() {
    super.initState();
    refreshTick.addListener(_tick);
    load();
  }

  @override
  void dispose() {
    refreshTick.removeListener(_tick);
    super.dispose();
  }

  void _tick() => load();

  Future<void> load() async {
    try {
      final r = await Repo.upcomingEvents();
      if (!mounted) return;
      setState(() {
        events = r;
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      floatingActionButton: FloatingActionButton(
        onPressed: () => showAddEventSheet(context),
        child: const Icon(Icons.add),
      ),
      body: loading
          ? const LoadingBox()
          : error != null
              ? ErrorBox(message: error!, onRetry: load)
              : RefreshIndicator(color: Palette.gold, onRefresh: load, child: _list()),
    );
  }

  Widget _list() {
    final now = DateTime.now().toUtc();
    final filtered = events.where((e) {
      final imp = '${e['impact']}';
      if (impact == 'high') return imp == 'high';
      return imp == 'high' || imp == 'medium';
    }).toList()
      ..sort((a, b) => DateTime.parse('${a['event_time']}').toUtc()
          .compareTo(DateTime.parse('${b['event_time']}').toUtc()));

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 90),
      children: [
        const Padding(
          padding: EdgeInsets.only(left: 2, bottom: 10),
          child: Text(AppLanguage.tr('AGENDA MACROÉCONOMIQUE'), style: TextStyle(color: Palette.gold, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 1.4)),
        ),
        SizedBox(
          width: double.infinity,
          child: SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'high', label: Text(AppLanguage.tr('Impact fort'))),
              ButtonSegment(value: 'medium', label: Text(AppLanguage.tr('Fort + moyen'))),
            ],
            selected: {impact},
            onSelectionChanged: (s) => setState(() => impact = s.first),
          ),
        ),
        const SizedBox(height: 14),
        if (filtered.isEmpty)
          const EmptyBox(
            icon: Icons.event_busy,
            title: AppLanguage.tr('Aucun événement'),
            text: AppLanguage.tr('Ajoute les événements avec +. Le moteur fonda v1.3 les alimentera automatiquement.'),
          )
        else
          for (final e in filtered) _tile(e, now),
      ],
    );
  }

  DateTime _lisbonTime(DateTime utc) {
    final year = utc.year;
    DateTime lastSunday(int month) {
      final last = DateTime.utc(year, month + 1, 0);
      return DateTime.utc(year, month, last.day - (last.weekday % 7));
    }

    final dstStart = DateTime.utc(year, 3, lastSunday(3).day, 1);
    final dstEnd = DateTime.utc(year, 10, lastSunday(10).day, 1);
    final isDst = !utc.isBefore(dstStart) && utc.isBefore(dstEnd);
    return utc.add(Duration(hours: isDst ? 1 : 0));
  }

  Widget _tile(Map<String, dynamic> e, DateTime nowUtc) {
    final utc = DateTime.parse(e['event_time'].toString()).toUtc();
    final t = _lisbonTime(utc);
    final diff = utc.difference(nowUtc);
    final soon = diff.inMinutes >= -5 && diff.inMinutes < 60;
    final high = e['impact'] == 'high';
    final mine = e['user_id'] == Repo.uid;
    String v(String k) => (e[k] == null || '${e[k]}'.isEmpty) ? '—' : '${e[k]}';
    return Panel(
      accent: soon ? Palette.amber : null,
      padding: const EdgeInsets.all(12),
      onLongPress: mine ? () => _confirmDelete(e) : null,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 8,
                height: 8,
                decoration: BoxDecoration(shape: BoxShape.circle, color: high ? Palette.red : Palette.amber),
              ),
              const SizedBox(width: 8),
              Pill('${e['country']}', Palette.gold),
              const SizedBox(width: 8),
              Expanded(child: Text(fmtDateTime(t), style: const TextStyle(color: Palette.muted, fontSize: 12))),
              Text(fmtCountdown(diff),
                  style: TextStyle(color: soon ? Palette.amber : Palette.muted, fontWeight: FontWeight.w700, fontSize: 12)),
            ],
          ),
          const SizedBox(height: 8),
          Text(AppLanguage.tr('${e[')title']}', style: const TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 4),
          Text(AppLanguage.tr('Précédent ${v(')previous')} · Prévu ${v('forecast')} · Réel ${v('actual')}',
              style: const TextStyle(color: Palette.muted, fontSize: 12)),
        ],
      ),
    );
  }

  Future<void> _confirmDelete(Map<String, dynamic> e) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(AppLanguage.tr('Supprimer cet événement ?')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(AppLanguage.tr('Annuler'))),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: Text(AppLanguage.tr('Supprimer'))),
        ],
      ),
    );
    if (ok == true) {
      await Repo.deleteEvent('${e['id']}');
      bump();
    }
  }
}

Future<void> showAddEventSheet(BuildContext context) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    backgroundColor: Palette.surface,
    builder: (ctx) => Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.of(ctx).viewInsets.bottom),
      child: const _EventForm(),
    ),
  );
}

class _EventForm extends StatefulWidget {
  const _EventForm();
  @override
  State<_EventForm> createState() => _EventFormState();
}

class _EventFormState extends State<_EventForm> {
  final title = TextEditingController();
  final forecast = TextEditingController();
  final previous = TextEditingController();
  String country = 'US';
  String impact = 'high';
  DateTime when = DateTime.now().add(const Duration(hours: 1));
  bool busy = false;
  String? error;

  Future<void> save() async {
    if (title.text.trim().isEmpty) {
      setState(() => error = 'Titre requis');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await Repo.addEvent({
        'event_time': when.toUtc().toIso8601String(),
        'country': country,
        'title': title.text.trim(),
        'impact': impact,
        'forecast': forecast.text.trim().isEmpty ? null : forecast.text.trim(),
        'previous': previous.text.trim().isEmpty ? null : previous.text.trim(),
      });
      bump();
      if (mounted) Navigator.pop(context);
    } catch (e) {
      if (mounted) {
        setState(() {
          error = e.toString().contains('23505') ? 'Événement déjà enregistré' : e.toString();
          busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(AppLanguage.tr('Nouvel événement'), style: TextStyle(color: Palette.gold, fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(height: 14),
          TextField(controller: title, decoration: const InputDecoration(labelText: AppLanguage.tr('Titre (ex. US CPI m/m)'))),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: SegmentedButton<String>(
                  segments: const [ButtonSegment(value: 'US', label: Text(AppLanguage.tr('US'))), ButtonSegment(value: 'EU', label: Text(AppLanguage.tr('EU')))],
                  selected: {country},
                  onSelectionChanged: (s) => setState(() => country = s.first),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'high', label: Text(AppLanguage.tr('Fort'))),
              ButtonSegment(value: 'medium', label: Text(AppLanguage.tr('Moyen'))),
              ButtonSegment(value: 'low', label: Text(AppLanguage.tr('Faible'))),
            ],
            selected: {impact},
            onSelectionChanged: (s) => setState(() => impact = s.first),
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            icon: const Icon(Icons.schedule),
            label: Text(fmtDateTime(when)),
            onPressed: () async {
              final d = await pickDateTime(context, when);
              if (d != null) setState(() => when = d);
            },
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: TextField(controller: previous, decoration: const InputDecoration(labelText: AppLanguage.tr('Précédent')))),
              const SizedBox(width: 10),
              Expanded(child: TextField(controller: forecast, decoration: const InputDecoration(labelText: AppLanguage.tr('Prévu')))),
            ],
          ),
          if (error != null) ...[
            const SizedBox(height: 10),
            Text(error!, style: const TextStyle(color: Palette.red)),
          ],
          const SizedBox(height: 14),
          ElevatedButton(onPressed: busy ? null : save, child: Text(AppLanguage.tr('AJOUTER'))),
        ],
      ),
    );
  }
}
