import 'package:flutter/foundation.dart' show defaultTargetPlatform;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

const lightPageBars = SystemUiOverlayStyle(
  statusBarColor: Colors.transparent,
  statusBarIconBrightness: Brightness.dark,
  statusBarBrightness: Brightness.light,
  systemNavigationBarColor: Colors.transparent,
  systemNavigationBarDividerColor: Colors.transparent,
  systemNavigationBarIconBrightness: Brightness.dark,
);

Future<void> prepareSystemBars() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (defaultTargetPlatform == TargetPlatform.android) {
    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  }
  SystemChrome.setSystemUIOverlayStyle(lightPageBars);
}

const brandPrimary = Color(0xff5455d6);
const appSurface = Color(0xfff9f8f5);

const appInk = Color(0xff252334);
const appMuted = Color(0xff636174);
const appLine = Color(0xffe3e1ea);
const brandSoft = Color(0xffefeeff);
const brandWarm = Color(0xffdb8546);
const brandDeep = Color(0xff393a9e);

ThemeData buildAppTheme() {
  final scheme = ColorScheme.fromSeed(seedColor: brandPrimary).copyWith(
    primary: brandPrimary,
    onPrimary: Colors.white,
    primaryContainer: brandSoft,
    onPrimaryContainer: brandDeep,
    secondaryContainer: brandSoft,
    onSecondaryContainer: brandDeep,
    surface: appSurface,
    onSurface: appInk,
    onSurfaceVariant: appMuted,
    outline: const Color(0xff737187),
    outlineVariant: appLine,
  );
  final inputBorder = OutlineInputBorder(
      borderRadius: BorderRadius.circular(14),
      borderSide: const BorderSide(color: appLine));
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: appSurface,
    useMaterial3: true,
    appBarTheme: const AppBarTheme(
        systemOverlayStyle: lightPageBars,
        backgroundColor: appSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        centerTitle: false),
    navigationBarTheme: const NavigationBarThemeData(
        backgroundColor: Colors.white, indicatorColor: brandSoft, elevation: 0),
    cardTheme: CardThemeData(
        color: Colors.white,
        elevation: 0,
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(20),
            side: const BorderSide(color: appLine))),
    inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        border: inputBorder,
        enabledBorder: inputBorder,
        focusedBorder: inputBorder.copyWith(
            borderSide: const BorderSide(color: brandPrimary, width: 2))),
  );
}

class BrandLogo extends StatelessWidget {
  const BrandLogo({required this.size, super.key});
  final double size;

  @override
  Widget build(BuildContext context) => SizedBox.square(
        dimension: size,
        child: ClipRect(
          child: Transform.scale(
            scale: 1.6,
            child: Image.asset('assets/zhiya-logo.png',
                excludeFromSemantics: true),
          ),
        ),
      );
}

class AppCard extends StatelessWidget {
  const AppCard(
      {required this.child,
      super.key,
      this.padding = const EdgeInsets.all(16),
      this.onTap});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) => Card(
        margin: EdgeInsets.zero,
        clipBehavior: Clip.antiAlias,
        child: InkWell(
            onTap: onTap, child: Padding(padding: padding, child: child)),
      );
}

class SectionLabel extends StatelessWidget {
  const SectionLabel(this.text, {super.key});
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 18, bottom: 8),
        child: Text(text.toUpperCase(),
            style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: appMuted,
                fontWeight: FontWeight.w700,
                letterSpacing: 1)),
      );
}

class StatusPill extends StatelessWidget {
  const StatusPill({required this.text, required this.color, super.key});
  final String text;
  final Color color;
  @override
  Widget build(BuildContext context) => DecoratedBox(
        decoration: BoxDecoration(
            color: color.withValues(alpha: .10),
            borderRadius: BorderRadius.circular(99)),
        child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
            child: Text(text,
                style: TextStyle(
                    fontSize: 12, color: color, fontWeight: FontWeight.w600))),
      );
}

void showMessage(BuildContext context, String message) =>
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
