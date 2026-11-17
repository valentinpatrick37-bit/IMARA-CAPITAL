import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'theme.dart';

/// Marque IMARA dessinée en vectoriel (remplaçable par ton logo officiel).
class ImaraMark extends StatelessWidget {
  final double size;
  const ImaraMark({super.key, this.size = 96});

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: size,
      height: size,
      child: CustomPaint(painter: _MarkPainter()),
    );
  }
}

class _MarkPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size s) {
    final w = s.width;
    final h = s.height;
    final stroke = Paint()
      ..color = Palette.gold
      ..style = PaintingStyle.stroke
      ..strokeWidth = w * 0.028
      ..strokeCap = StrokeCap.round;
    final rect = Rect.fromCircle(center: Offset(w * 0.5, h * 0.5), radius: w * 0.40);
    canvas.drawArc(rect, math.pi * 0.6, math.pi * 0.8, false, stroke);
    canvas.drawArc(rect, math.pi * 1.65, math.pi * 0.18, false, stroke);
    canvas.drawArc(rect, math.pi * 0.17, math.pi * 0.18, false, stroke);

    final gradient = Paint()
      ..shader = const LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [Color(0xFFF7E3A1), Palette.goldDeep, Palette.gold],
      ).createShader(Rect.fromLTWH(0, 0, w, h));
    final bar = Path()
      ..moveTo(w * 0.43, h * 0.10)
      ..lineTo(w * 0.57, h * 0.10)
      ..lineTo(w * 0.535, h * 0.15)
      ..lineTo(w * 0.535, h * 0.85)
      ..lineTo(w * 0.57, h * 0.90)
      ..lineTo(w * 0.43, h * 0.90)
      ..lineTo(w * 0.465, h * 0.85)
      ..lineTo(w * 0.465, h * 0.15)
      ..close();
    canvas.drawPath(bar, gradient);

    final fill = Paint()..color = Palette.gold;
    canvas.drawRect(Rect.fromLTWH(w * 0.30, h * 0.50, w * 0.04, h * 0.16), fill);
    canvas.drawRect(Rect.fromLTWH(w * 0.36, h * 0.42, w * 0.045, h * 0.26), fill);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
