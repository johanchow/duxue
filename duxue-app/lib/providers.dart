import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'core/api_client.dart';
import 'core/locale_provider.dart';
import 'core/models.dart';
import 'core/token_storage.dart';
import 'core/telemetry.dart';
import 'core/conversation_latency.dart';

/// Compile with `--dart-define=API_BASE_URL=https://api.example.com`.
/// This is intentionally a build-time value: mobile clients cannot read the
/// server's `.env.prod` after they have been installed.
const apiBaseUrl = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://10.0.2.2:8000',
);
final tokenStorageProvider = Provider((_) => const TokenStorage());
final sessionInvalidationProvider = StateProvider<int>((_) => 0);
final telemetryProvider = Provider((ref) => AppTelemetry(
      config: TelemetryConfig.fromEnvironment(apiBaseUrl),
      accessToken: () => ref.read(tokenStorageProvider).access,
    ));
final conversationLatencyProvider = Provider((ref) {
  final storage = ref.watch(tokenStorageProvider);
  final reporter = ConversationLatency(
    TelemetryConfig.fromEnvironment(apiBaseUrl).relayUrl,
    () => storage.access,
    enabled: const bool.fromEnvironment('APP_CONVERSATION_LATENCY_ENABLED',
        defaultValue:
            bool.fromEnvironment('APP_TELEMETRY_ENABLED', defaultValue: true)),
  );
  unawaited(reporter.restore());
  ref.onDispose(reporter.dispose);
  return reporter;
});
final apiProvider = Provider(
  (ref) => ApiClient(
    baseUrl: apiBaseUrl,
    tokens: ref.watch(tokenStorageProvider),
    telemetry: ref.watch(telemetryProvider),
    acceptLanguage: () => ref.read(localeProvider.notifier).acceptLanguageTag,
    onSessionExpired: () async {
      ref.read(sessionInvalidationProvider.notifier).state++;
    },
  ),
);

class AppSession {
  const AppSession.guardian() : wardId = null;
  const AppSession.ward(this.wardId);

  final String? wardId;
  bool get isWard => wardId != null;
}

final authProvider = AsyncNotifierProvider<AuthController, AppSession?>(
  AuthController.new,
);

class AuthController extends AsyncNotifier<AppSession?> {
  @override
  Future<AppSession?> build() async {
    ref.watch(sessionInvalidationProvider);
    final tokens = ref.read(tokenStorageProvider);
    if (await tokens.access == null) return null;
    try {
      await ref.read(apiProvider).restoreSession();
      final wardId = await tokens.wardId;
      return wardId == null
          ? const AppSession.guardian()
          : AppSession.ward(wardId);
    } catch (error) {
      if (ApiClient.isCredentialInvalidError(error)) {
        await tokens.clear();
        return null;
      }
      // Keep the local session on transient network/timeout failures so
      // offline or weak-network cold starts do not force re-login.
      final wardId = await tokens.wardId;
      return wardId == null
          ? const AppSession.guardian()
          : AppSession.ward(wardId);
    }
  }

  Future<void> login(String email, String code) async {
    state = const AsyncLoading();
    try {
      await ref.read(apiProvider).login(email, code);
      state = const AsyncData(AppSession.guardian());
    } catch (_) {
      state = const AsyncData(null);
      rethrow;
    }
  }

  Future<void> register(String name, String email, String code) async {
    state = const AsyncLoading();
    try {
      await ref.read(apiProvider).register(name, email, code);
      state = const AsyncData(AppSession.guardian());
    } catch (_) {
      state = const AsyncData(null);
      rethrow;
    }
  }

  Future<void> logout() async {
    await ref.read(tokenStorageProvider).clear();
    state = const AsyncData(null);
  }

  void enterWard(String wardId) => state = AsyncData(AppSession.ward(wardId));
}

final wardsProvider = FutureProvider<List<Ward>>(
  (ref) => ref.watch(apiProvider).wards(),
);
final devicesProvider = StreamProvider.family<List<Device>, String>((
  ref,
  wardId,
) async* {
  while (true) {
    yield await ref.read(apiProvider).devices(wardId);
    await Future<void>.delayed(const Duration(seconds: 30));
  }
});
final reportProvider = FutureProvider.autoDispose
    .family<DailyReport, ({String wardId, DateTime date})>(
  (ref, key) => ref.watch(apiProvider).report(key.wardId, key.date),
);
final weeklyTrendProvider =
    FutureProvider.family<WeeklyTrend, ({String wardId, DateTime endDate})>(
  (ref, key) => ref.watch(apiProvider).weeklyTrend(key.wardId, key.endDate),
);
final profilesProvider = FutureProvider<List<AnalysisProfile>>(
  (ref) => ref.watch(apiProvider).profiles(),
);
final profileProvider = FutureProvider.family<AnalysisProfile, String>(
  (ref, id) => ref.watch(apiProvider).profile(id),
);
