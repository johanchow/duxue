import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

const _localeStorageKey = 'duxue_app_locale';

/// Compile-time deployment region (`cn` or overseas such as `us` / `sg`).
const appRegion = String.fromEnvironment('APP_REGION', defaultValue: 'cn');

Locale defaultLocaleForRegion([String region = appRegion]) {
  return region.trim().toLowerCase() == 'cn'
      ? const Locale('zh', 'CN')
      : const Locale('en', 'US');
}

String localeToAcceptLanguage(Locale locale) {
  if (locale.languageCode.toLowerCase() == 'en') return 'en-US';
  return 'zh-CN';
}

Locale parseStoredLocale(String? raw, {String region = appRegion}) {
  final value = (raw ?? '').trim().toLowerCase();
  if (value.startsWith('en')) return const Locale('en', 'US');
  if (value.startsWith('zh')) return const Locale('zh', 'CN');
  return defaultLocaleForRegion(region);
}

class AppLocaleNotifier extends StateNotifier<Locale> {
  AppLocaleNotifier({
    Locale? initial,
    FlutterSecureStorage? storage,
  })  : _storage = storage,
        super(initial ?? defaultLocaleForRegion());

  final FlutterSecureStorage? _storage;

  String get acceptLanguageTag => localeToAcceptLanguage(state);

  Future<void> restore() async {
    if (_storage == null) return;
    try {
      final saved = await _storage.read(key: _localeStorageKey);
      if (saved != null && saved.isNotEmpty) {
        state = parseStoredLocale(saved);
      }
    } catch (_) {
      // Ignore secure storage read errors in tests or restricted environments.
    }
  }

  Future<void> setLocale(Locale next) async {
    state = next;
    if (_storage == null) return;
    try {
      await _storage.write(
        key: _localeStorageKey,
        value: localeToAcceptLanguage(next),
      );
    } catch (_) {
      // Ignore secure storage write errors.
    }
  }

  Future<void> toggle() {
    final next = state.languageCode == 'zh'
        ? const Locale('en', 'US')
        : const Locale('zh', 'CN');
    return setLocale(next);
  }
}

final localeProvider = StateNotifierProvider<AppLocaleNotifier, Locale>((ref) {
  final notifier = AppLocaleNotifier(storage: const FlutterSecureStorage());
  notifier.restore();
  return notifier;
});
