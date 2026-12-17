import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:liquid_glass_renderer/liquid_glass_renderer.dart';
import 'app_ui.dart';

/// The lens only samples local art. Never composite over a lesson WebView.
class StudyIllustration extends StatefulWidget {
  const StudyIllustration(
      {required this.label, required this.onPressed, super.key});
  final String label;
  final VoidCallback? onPressed;

  @override
  State<StudyIllustration> createState() => _StudyIllustrationState();
}

class _StudyIllustrationState extends State<StudyIllustration>
    with SingleTickerProviderStateMixin {
  late final _rise = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2200),
  );
  bool _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context) ||
        MediaQuery.highContrastOf(context)) {
      _rise.value = 1;
    } else if (!_started) {
      _rise.forward();
    }
    _started = true;
  }

  @override
  void dispose() {
    _rise.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final glass =
        const bool.fromEnvironment('DUXUE_GLASS', defaultValue: true) &&
            ui.ImageFilter.isShaderFilterSupported &&
            !MediaQuery.highContrastOf(context) &&
            !MediaQuery.disableAnimationsOf(context);
    final action = Tooltip(
      message: '专注挑战',
      child: FilledButton.icon(
        style: FilledButton.styleFrom(
          minimumSize: const Size(0, 52),
          backgroundColor: glass ? const Color(0x4dffffff) : brandPrimary,
          foregroundColor: glass ? appInk : Colors.white,
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
        ),
        onPressed: widget.onPressed,
        icon: const Icon(Icons.local_fire_department_outlined),
        label: Text(widget.label,
            textAlign: TextAlign.center,
            style: const TextStyle(fontWeight: FontWeight.w700)),
      ),
    );
    return ConstrainedBox(
      constraints: BoxConstraints(
          maxWidth:
              (MediaQuery.sizeOf(context).height - 390).clamp(190.0, 320.0)),
      child: Stack(alignment: Alignment.bottomCenter, children: [
        AspectRatio(
          aspectRatio: 320 / 232,
          child: CustomPaint(painter: _MountainSunrise(_rise)),
        ),
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: glass
              ? LiquidGlassLayer(
                  settings: const LiquidGlassSettings(
                      refractionHeight: 15,
                      refractionAmount: 32,
                      frost: 1.4,
                      dispersion: .22,
                      highlight: .85),
                  child: LiquidGlass(
                    shape: const LiquidRoundedRectangle(borderRadius: 30),
                    child: action,
                  ),
                )
              : action,
        ),
      ]),
    );
  }
}

/// Layered ridges fade into the page and continue behind the glass button.
class _MountainSunrise extends CustomPainter {
  _MountainSunrise(this.rise) : super(repaint: rise);
  final Animation<double> rise;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 320, size.height / 232);
    final ink = Paint();
    void wash(Path path, Color color) {
      ink.shader = LinearGradient(
        colors: [color.withAlpha(0), color, color, color.withAlpha(0)],
        stops: const [0, .34, .66, 1],
      ).createShader(const Rect.fromLTWH(0, 0, 320, 232));
      canvas.drawPath(path, ink);
    }

    final t = Curves.easeOutCubic.transform(rise.value);
    final sun = Offset(167, 83 + 35 * (1 - t));
    ink.shader = ui.Gradient.radial(
        sun,
        112,
        const [Color(0xffffdda3), Color(0x62ffcb8c), Color(0x00ffcb8c)],
        const [0, .55, 1]);
    canvas.drawCircle(sun, 112, ink);
    ink.shader = ui.Gradient.linear(
        sun - const Offset(0, 48),
        sun + const Offset(0, 48),
        const [Color(0xffff994c), Color(0xffffe0b6)]);
    canvas.drawCircle(sun, 48, ink);

    void ridge(Path path, Color color, double depth) {
      canvas.save();
      canvas.translate((1 - t) * depth, (1 - t) * depth * .44);
      wash(path, color);
      canvas.restore();
    }

    ridge(
        Path()
          ..moveTo(0, 129)
          ..cubicTo(45, 120, 78, 66, 126, 107)
          ..cubicTo(182, 155, 214, 89, 267, 105)
          ..lineTo(320, 126)
          ..lineTo(320, 161)
          ..lineTo(0, 165)
          ..close(),
        const Color(0xffd9d4ed),
        5);
    ridge(
        Path()
          ..moveTo(0, 146)
          ..cubicTo(88, 102, 124, 159, 199, 117)
          ..cubicTo(240, 94, 268, 87, 320, 124)
          ..lineTo(320, 160)
          ..quadraticBezierTo(180, 186, 0, 146),
        const Color(0xffacade4),
        -9);
    ridge(
        Path()
          ..moveTo(0, 143)
          ..cubicTo(83, 96, 116, 143, 184, 151)
          ..quadraticBezierTo(266, 160, 320, 116)
          ..quadraticBezierTo(248, 198, 0, 160),
        const Color(0xff8286d0),
        14);
    ridge(
        Path()
          ..moveTo(0, 172)
          ..cubicTo(120, 198, 181, 120, 260, 143)
          ..quadraticBezierTo(291, 150, 320, 139)
          ..cubicTo(265, 187, 172, 200, 0, 172),
        const Color(0xff666abb),
        -18);
    ridge(
        Path()
          ..moveTo(0, 151)
          ..cubicTo(79, 145, 150, 206, 320, 166)
          ..quadraticBezierTo(189, 229, 0, 151),
        const Color(0x9098a1eb),
        20);
    canvas.save();
    canvas.translate(22 * (t - 1), 6 * (1 - t));
    final bird = Paint()
      ..color = brandDeep
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.8
      ..strokeCap = StrokeCap.round;
    canvas.drawPath(
        Path()
          ..moveTo(87, 56)
          ..quadraticBezierTo(94, 54, 99, 60)
          ..quadraticBezierTo(101, 51, 110, 49)
          ..moveTo(114, 39)
          ..quadraticBezierTo(118, 38, 122, 41)
          ..quadraticBezierTo(125, 36, 129, 36),
        bird);
    canvas.restore();
  }

  @override
  bool shouldRepaint(_MountainSunrise oldDelegate) => oldDelegate.rise != rise;
}
