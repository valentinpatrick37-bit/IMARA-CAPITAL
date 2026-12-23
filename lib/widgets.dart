import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'app_language.dart';
import 'repo.dart';
import 'theme.dart';

class Panel extends StatelessWidget {
  final Widget child;
  final EdgeInsets padding;
  final VoidCallback? onTap;
  final VoidCallback? onLongPress;
  final Color? accent;
  const Panel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(13),
    this.onTap,
    this.onLongPress,
    this.accent,
  });

  @override
  Widget build(BuildContext context) {
    final box = Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 9),
      padding: padding,
      decoration: BoxDecoration(
        color: Palette.surface,
        borderRadius: BorderRadius.circular(11),
        border: Border.all(color: accent ?? Palette.border),
      ),
      child: child,
    );
    if (onTap == null && onLongPress == null) return box;
    return GestureDetector(
      onTap: onTap,
      onLongPress: onLongPress,
      behavior: HitTestBehavior.opaque,
      child: box,
    );
  }
}

class SectionTitle extends StatelessWidget {
  final String text;
  const SectionTitle(this.text, {super.key});
  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(2, 8, 2, 8),
      child: Text(
        text.toUpperCase(),
        style: const TextStyle(
          color: Palette.gold,
          fontSize: 12,
          fontWeight: FontWeight.w800,
          letterSpacing: 2,
        ),
      ),
    );
  }
}

class Kpi extends StatelessWidget {
  final String label;
  final String value;
  final Color? color;
  const Kpi(this.label, this.value, {super.key, this.color});
  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 1)),
        const SizedBox(height: 4),
        Text(value, style: TextStyle(color: color ?? Palette.text, fontSize: 18, fontWeight: FontWeight.w800)),
      ],
    );
  }
}

class Pill extends StatelessWidget {
  final String text;
  final Color color;
  const Pill(this.text, this.color, {super.key});
  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color.withOpacity(0.15),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: color.withOpacity(0.6)),
      ),
      child: Text(text, style: TextStyle(color: color, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 0.8)),
    );
  }
}

class LoadingBox extends StatelessWidget {
  const LoadingBox({super.key});
  @override
  Widget build(BuildContext context) =>
      const Center(child: CircularProgressIndicator(color: Palette.gold));
}

class ErrorBox extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;
  const ErrorBox({super.key, required this.message, required this.onRetry});
  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.error_outline, color: Palette.red, size: 40),
            const SizedBox(height: 12),
            Text(message, textAlign: TextAlign.center, style: const TextStyle(color: Palette.muted)),
            const SizedBox(height: 16),
            OutlinedButton(onPressed: onRetry, child: Text(AppLanguage.tr('Réessayer'))),
          ],
        ),
      ),
    );
  }
}

class EmptyBox extends StatelessWidget {
  final IconData icon;
  final String title;
  final String text;
  const EmptyBox({super.key, required this.icon, required this.title, required this.text});
  @override
  Widget build(BuildContext context) {
    return Panel(
      child: Column(
        children: [
          Icon(icon, color: Palette.gold, size: 32),
          const SizedBox(height: 10),
          Text(title, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
          const SizedBox(height: 6),
          Text(text, textAlign: TextAlign.center, style: const TextStyle(color: Palette.muted)),
        ],
      ),
    );
  }
}

class AccountPicker extends StatelessWidget {
  final Rows accounts;
  const AccountPicker({super.key, required this.accounts});
  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<String?>(
      valueListenable: selectedAccountId,
      builder: (context, v, _) {
        final value = accounts.any((a) => a['id'] == v) ? v : null;
        return Container(
          margin: const EdgeInsets.only(bottom: 12),
          padding: const EdgeInsets.symmetric(horizontal: 14),
          decoration: BoxDecoration(
            color: Palette.surface,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: Palette.border),
          ),
          child: DropdownButtonHideUnderline(
            child: DropdownButton<String?>(
              value: value,
              isExpanded: true,
              dropdownColor: Palette.surface2,
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text(AppLanguage.tr('Tous les comptes'))),
                for (final a in accounts)
                  DropdownMenuItem<String?>(value: a['id'] as String, child: Text(AppLanguage.tr('${a[')name'] ?? ''}')),
              ],
              onChanged: (x) => selectedAccountId.value = x,
            ),
          ),
        );
      },
    );
  }
}

class EquityChart extends StatelessWidget {
  final List<double> values;
  final double height;
  const EquityChart({super.key, required this.values, this.height = 140});
  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: height,
      width: double.infinity,
      child: CustomPaint(painter: _EqPainter(values)),
    );
  }
}

class _EqPainter extends CustomPainter {
  final List<double> v;
  _EqPainter(this.v);

  @override
  void paint(Canvas c, Size s) {
    if (v.length < 2) return;
    final minV = v.reduce(math.min);
    final maxV = v.reduce(math.max);
    final span = (maxV - minV) == 0 ? 1.0 : (maxV - minV);
    const pad = 6.0;
    Offset pt(int i) => Offset(
          pad + (s.width - 2 * pad) * i / (v.length - 1),
          s.height - pad - (s.height - 2 * pad) * ((v[i] - minV) / span),
        );
    final path = Path()..moveTo(pt(0).dx, pt(0).dy);
    for (var i = 1; i < v.length; i++) {
      path.lineTo(pt(i).dx, pt(i).dy);
    }
    final fill = Path.from(path)
      ..lineTo(pt(v.length - 1).dx, s.height)
      ..lineTo(pt(0).dx, s.height)
      ..close();
    c.drawPath(
      fill,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x33E2B857), Color(0x00E2B857)],
        ).createShader(Offset.zero & s),
    );
    if (minV < 0 && maxV > 0) {
      final y = s.height - pad - (s.height - 2 * pad) * ((0 - minV) / span);
      c.drawLine(Offset(pad, y), Offset(s.width - pad, y), Paint()..color = Palette.border..strokeWidth = 1);
    }
    c.drawPath(
      path,
      Paint()
        ..color = Palette.gold
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..strokeJoin = StrokeJoin.round,
    );
  }

  @override
  bool shouldRepaint(covariant _EqPainter old) => old.v != v;
}

Future<DateTime?> pickDateTime(BuildContext context, DateTime initial) async {
  final d = await showDatePicker(
    context: context,
    initialDate: initial,
    firstDate: DateTime(2020),
    lastDate: DateTime(2100),
  );
  if (d == null) return null;
  if (!context.mounted) return null;
  final t = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(initial));
  if (t == null) return null;
  return DateTime(d.year, d.month, d.day, t.hour, t.minute);
}

void toast(BuildContext context, String msg) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
}
