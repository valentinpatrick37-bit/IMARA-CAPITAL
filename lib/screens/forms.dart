import 'package:flutter/material.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

const List<String> kStrategies = ['EMA_PULLBACK', 'ASIAN_RANGE', 'WICK_IMPULSE', 'AUTRE'];
const List<String> kSymbols = ['XAUUSD', 'EURUSD'];

Future<void> showAddTradeSheet(BuildContext context) => _sheet(context, const _TradeForm());
Future<void> showAddSignalSheet(BuildContext context) => _sheet(context, const _SignalForm());

Future<void> _sheet(BuildContext context, Widget child) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    backgroundColor: Palette.surface,
    builder: (ctx) => Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.of(ctx).viewInsets.bottom),
      child: child,
    ),
  );
}

bool _isDup(Object e) => e.toString().contains('23505') || e.toString().toLowerCase().contains('duplicate');

// ============================== Trade manuel ==============================
class _TradeForm extends StatefulWidget {
  const _TradeForm();
  @override
  State<_TradeForm> createState() => _TradeFormState();
}

class _TradeFormState extends State<_TradeForm> {
  Rows accounts = [];
  String? accountId;
  String symbol = 'XAUUSD';
  String side = 'LONG';
  String strategy = 'EMA_PULLBACK';
  final entry = TextEditingController();
  final sl = TextEditingController();
  final exit = TextEditingController();
  final notes = TextEditingController();
  DateTime openT = DateTime.now().subtract(const Duration(hours: 1));
  DateTime closeT = DateTime.now();
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    Repo.accounts().then((a) {
      if (!mounted) return;
      setState(() {
        accounts = a;
        final sel = selectedAccountId.value;
        accountId = a.any((x) => x['id'] == sel) ? sel : (a.isNotEmpty ? a.first['id'] as String : null);
      });
    });
  }

  Future<bool> _confirmSimilar() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Trade similaire détecté'),
        content: const Text('Un trade du même symbole et de la même direction existe à ±10 min. L’ajouter quand même ?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annuler')),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Ajouter')),
        ],
      ),
    );
    return ok == true;
  }

  Future<void> save() async {
    final e = parseNum(entry.text);
    final s = parseNum(sl.text);
    final x = parseNum(exit.text);
    if (accountId == null) {
      setState(() => error = 'Crée d’abord un compte (Plus → Comptes)');
      return;
    }
    if (e == null || s == null || x == null) {
      setState(() => error = 'Entrée, SL initial et sortie sont requis');
      return;
    }
    if ((side == 'LONG' && s >= e) || (side == 'SHORT' && s <= e)) {
      setState(() => error = 'SL incohérent avec la direction');
      return;
    }
    final risk = (e - s).abs();
    final r = side == 'LONG' ? (x - e) / risk : (e - x) / risk;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final similar = await Repo.similarTrades(symbol, side, openT);
      if (similar.isNotEmpty && !(await _confirmSimilar())) {
        if (mounted) setState(() => busy = false);
        return;
      }
      final fp = 'manual_${accountId}_${symbol}_${side}_${openT.toUtc().toIso8601String().substring(0, 16)}_${e.toStringAsFixed(2)}';
      await Repo.insertTrade({
        'account_id': accountId,
        'fingerprint': fp,
        'source': 'manual',
        'symbol': symbol,
        'side': side,
        'strategy': strategy,
        'open_time': openT.toUtc().toIso8601String(),
        'close_time': closeT.toUtc().toIso8601String(),
        'entry_price': e,
        'exit_price': x,
        'initial_sl': s,
        'r_multiple': double.parse(r.toStringAsFixed(4)),
        'notes': notes.text.trim().isEmpty ? null : notes.text.trim(),
      });
      bump();
      if (mounted) Navigator.pop(context);
    } catch (err) {
      if (mounted) {
        setState(() {
          error = _isDup(err) ? 'Ce trade est déjà enregistré' : err.toString();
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
          const Text('Trade manuel', style: TextStyle(color: Palette.gold, fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(height: 14),
          if (accounts.isEmpty)
            const Text('Aucun compte : crée-en un dans Plus → Comptes.', style: TextStyle(color: Palette.amber))
          else
            DropdownButtonFormField<String>(
              value: accountId,
              dropdownColor: Palette.surface2,
              decoration: const InputDecoration(labelText: 'Compte'),
              items: [for (final a in accounts) DropdownMenuItem(value: a['id'] as String, child: Text('${a['name']}'))],
              onChanged: (v) => setState(() => accountId = v),
            ),
          const SizedBox(height: 10),
          SegmentedButton<String>(
            segments: [for (final s in kSymbols) ButtonSegment(value: s, label: Text(s))],
            selected: {symbol},
            onSelectionChanged: (s) => setState(() => symbol = s.first),
          ),
          const SizedBox(height: 10),
          SegmentedButton<String>(
            segments: const [ButtonSegment(value: 'LONG', label: Text('LONG')), ButtonSegment(value: 'SHORT', label: Text('SHORT'))],
            selected: {side},
            onSelectionChanged: (s) => setState(() => side = s.first),
          ),
          const SizedBox(height: 10),
          DropdownButtonFormField<String>(
            value: strategy,
            dropdownColor: Palette.surface2,
            decoration: const InputDecoration(labelText: 'Stratégie'),
            items: [for (final s in kStrategies) DropdownMenuItem(value: s, child: Text(s))],
            onChanged: (v) => setState(() => strategy = v ?? strategy),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: _num(entry, 'Entrée')),
              const SizedBox(width: 8),
              Expanded(child: _num(sl, 'SL initial')),
              const SizedBox(width: 8),
              Expanded(child: _num(exit, 'Sortie')),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: () async {
                    final d = await pickDateTime(context, openT);
                    if (d != null) setState(() => openT = d);
                  },
                  child: Text('Ouv. ${fmtDateTime(openT)}', style: const TextStyle(fontSize: 12)),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton(
                  onPressed: () async {
                    final d = await pickDateTime(context, closeT);
                    if (d != null) setState(() => closeT = d);
                  },
                  child: Text('Clôt. ${fmtDateTime(closeT)}', style: const TextStyle(fontSize: 12)),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          TextField(controller: notes, decoration: const InputDecoration(labelText: 'Notes')),
          if (error != null) ...[
            const SizedBox(height: 10),
            Text(error!, style: const TextStyle(color: Palette.red)),
          ],
          const SizedBox(height: 14),
          ElevatedButton(onPressed: busy ? null : save, child: const Text('ENREGISTRER')),
        ],
      ),
    );
  }
}

Widget _num(TextEditingController c, String label) => TextField(
      controller: c,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      decoration: InputDecoration(labelText: label),
    );

// ============================== Signal manuel ==============================
class _SignalForm extends StatefulWidget {
  const _SignalForm();
  @override
  State<_SignalForm> createState() => _SignalFormState();
}

class _SignalFormState extends State<_SignalForm> {
  String strategy = 'EMA_PULLBACK';
  String side = 'LONG';
  String result = 'WIN';
  String? session;
  final entry = TextEditingController();
  final sl = TextEditingController();
  final tp = TextEditingController();
  final rCtl = TextEditingController();
  final quality = TextEditingController();
  DateTime when = DateTime.now();
  bool busy = false;
  String? error;

  Future<void> save() async {
    final e = parseNum(entry.text);
    final s = parseNum(sl.text);
    final t = parseNum(tp.text);
    final r = parseNum(rCtl.text);
    if (e == null || s == null) {
      setState(() => error = 'Entrée et SL requis');
      return;
    }
    if ((side == 'LONG' && s >= e) || (side == 'SHORT' && s <= e)) {
      setState(() => error = 'SL incohérent avec la direction');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final utc = when.toUtc();
      final rr = t == null ? null : (t - e).abs() / (e - s).abs();
      await Repo.upsertSignals([
        {
          'fingerprint': signalFingerprint(strategy, utc, side, e),
          'strategy': strategy,
          'time_utc': utc.toIso8601String(),
          'side': side,
          'entry': e,
          'sl': s,
          'tp': t,
          'rr': rr,
          'quality_score': int.tryParse(quality.text.trim()),
          'session': session,
          'hour_utc': utc.hour,
          'dow': utc.weekday,
          'result': result,
          'r': r,
          'features': <String, dynamic>{},
        }
      ]);
      bump();
      if (mounted) Navigator.pop(context);
    } catch (err) {
      if (mounted) {
        setState(() {
          error = err.toString();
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
          const Text('Signal manuel', style: TextStyle(color: Palette.gold, fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(height: 4),
          const Text('Même clé anti-doublon que l’import : un signal déjà importé est mis à jour, pas dupliqué.',
              style: TextStyle(color: Palette.muted, fontSize: 12)),
          const SizedBox(height: 14),
          DropdownButtonFormField<String>(
            value: strategy,
            dropdownColor: Palette.surface2,
            decoration: const InputDecoration(labelText: 'Stratégie'),
            items: [for (final s in kStrategies) DropdownMenuItem(value: s, child: Text(s))],
            onChanged: (v) => setState(() => strategy = v ?? strategy),
          ),
          const SizedBox(height: 10),
          SegmentedButton<String>(
            segments: const [ButtonSegment(value: 'LONG', label: Text('LONG')), ButtonSegment(value: 'SHORT', label: Text('SHORT'))],
            selected: {side},
            onSelectionChanged: (s) => setState(() => side = s.first),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: _num(entry, 'Entrée')),
              const SizedBox(width: 8),
              Expanded(child: _num(sl, 'SL')),
              const SizedBox(width: 8),
              Expanded(child: _num(tp, 'TP')),
            ],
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
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'WIN', label: Text('WIN')),
              ButtonSegment(value: 'BE', label: Text('BE')),
              ButtonSegment(value: 'LOSS', label: Text('LOSS')),
            ],
            selected: {result},
            onSelectionChanged: (s) => setState(() => result = s.first),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: _num(rCtl, 'R obtenu')),
              const SizedBox(width: 8),
              Expanded(child: _num(quality, 'Qualité')),
            ],
          ),
          const SizedBox(height: 10),
          DropdownButtonFormField<String?>(
            value: session,
            dropdownColor: Palette.surface2,
            decoration: const InputDecoration(labelText: 'Session'),
            items: const [
              DropdownMenuItem<String?>(value: null, child: Text('—')),
              DropdownMenuItem<String?>(value: 'ASIAN', child: Text('ASIAN')),
              DropdownMenuItem<String?>(value: 'LONDON', child: Text('LONDON')),
              DropdownMenuItem<String?>(value: 'NEW_YORK', child: Text('NEW_YORK')),
            ],
            onChanged: (v) => setState(() => session = v),
          ),
          if (error != null) ...[
            const SizedBox(height: 10),
            Text(error!, style: const TextStyle(color: Palette.red)),
          ],
          const SizedBox(height: 14),
          ElevatedButton(onPressed: busy ? null : save, child: const Text('ENREGISTRER')),
        ],
      ),
    );
  }
}
