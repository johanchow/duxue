import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'core/locale_provider.dart';
import 'l10n/app_localizations.dart';
import 'features/login_page.dart';
import 'features/report_page.dart';
import 'features/ward_pages.dart';
import 'features/profile_pages.dart';
import 'features/day_story_pages.dart';
import 'providers.dart';
import 'core/telemetry.dart';
import 'shared/app_ui.dart';

Future<void> main() async {
  await prepareSystemBars();
  runApp(const ProviderScope(child: DuxueApp()));
}

String? appRedirect(AppSession? session, String location) {
  const publicLocations = {'/login', '/ward-bind'};
  if (session == null && !publicLocations.contains(location)) return '/login';
  if (session?.isWard ?? false) {
    final wardPath = '/ward-day/${session!.wardId}';
    return location == wardPath ? null : wardPath;
  }
  if (session != null && location == '/login') return '/wards';
  return null;
}

final routerProvider = Provider<GoRouter>((ref) {
  final session =
      ValueNotifier<AppSession?>(ref.read(authProvider).valueOrNull);
  final telemetry = ref.watch(telemetryProvider);
  ref.listen(authProvider, (_, next) => session.value = next.valueOrNull);
  final router = GoRouter(
    initialLocation: '/login',
    refreshListenable: session,
    redirect: (_, state) => appRedirect(session.value, state.matchedLocation),
    observers: [TelemetryRouteObserver(telemetry)],
    routes: [
      GoRoute(path: '/login', builder: (_, __) => const LoginPage()),
      GoRoute(path: '/ward-bind', builder: (_, __) => const WardBindPage()),
      GoRoute(
        path: '/ward-day/:id',
        builder: (_, state) => WardDayPage(wardId: state.pathParameters['id']!),
      ),
      GoRoute(
        path: '/wards',
        builder: (_, __) => const WardListPage(),
        routes: [
          GoRoute(
            path: ':id',
            builder: (_, state) =>
                WardDetailPage(wardId: state.pathParameters['id']!),
            routes: [
              GoRoute(
                path: 'report',
                builder: (_, state) =>
                    ReportPage(wardId: state.pathParameters['id']!),
              ),
              GoRoute(
                path: 'trend',
                builder: (_, state) =>
                    WeeklyTrendPage(wardId: state.pathParameters['id']!),
              ),
              GoRoute(
                path: 'profiles',
                builder: (_, state) =>
                    ProfileListPage(wardId: state.pathParameters['id']!),
              ),
              GoRoute(
                path: 'story',
                builder: (_, state) =>
                    GuardianStoryPage(wardId: state.pathParameters['id']!),
              ),
            ],
          ),
        ],
      ),
    ],
  );
  ref.onDispose(() {
    router.dispose();
    session.dispose();
  });
  return router;
});

class DuxueApp extends ConsumerWidget {
  const DuxueApp({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(
        conversationLatencyProvider); // Resume unacknowledged turns on launch.
    final telemetry = ref.watch(telemetryProvider);
    telemetry.recordEvent('app.startup', attributes: {'platform': 'flutter'});
    FlutterError.onError = (details) {
      telemetry.recordEvent('app.unhandled_error',
          attributes: {'error_kind': 'flutter'});
      FlutterError.presentError(details);
    };
    PlatformDispatcher.instance.onError = (error, stack) {
      telemetry.recordEvent('app.unhandled_error',
          attributes: {'error_kind': 'platform'});
      return false;
    };
    final activeLocale = ref.watch(localeProvider);
    return MaterialApp.router(
      onGenerateTitle: (context) =>
          AppLocalizations.of(context)?.appTitle ?? '知芽',
      locale: activeLocale,
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      theme: buildAppTheme(),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
