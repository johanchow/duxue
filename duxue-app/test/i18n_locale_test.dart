import 'package:dio/dio.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/locale_provider.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/guardian_report_view.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _MemoryTokenStorage extends TokenStorage {
  const _MemoryTokenStorage();
  @override
  Future<String?> get access async => null;
}

class _CapturingAdapter implements HttpClientAdapter {
  RequestOptions? lastOptions;
  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    lastOptions = options;
    return ResponseBody.fromString('{"status":"ok"}', 200, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    });
  }
}

void main() {
  test('AppLocaleNotifier defaults by region and toggles between zh-CN and en-US', () async {
    expect(defaultLocaleForRegion('cn'), const Locale('zh', 'CN'));
    expect(defaultLocaleForRegion('us'), const Locale('en', 'US'));
    expect(defaultLocaleForRegion('sg'), const Locale('en', 'US'));

    final notifier = AppLocaleNotifier(initial: const Locale('zh', 'CN'));
    expect(notifier.acceptLanguageTag, 'zh-CN');

    await notifier.toggle();
    expect(notifier.state, const Locale('en', 'US'));
    expect(notifier.acceptLanguageTag, 'en-US');

    await notifier.toggle();
    expect(notifier.state, const Locale('zh', 'CN'));
  });

  test('ApiClient injects Accept-Language header from active locale', () async {
    final notifier = AppLocaleNotifier(initial: const Locale('en', 'US'));
    final client = ApiClient(
      baseUrl: 'https://us.duxuelai.xyz/api',
      tokens: const _MemoryTokenStorage(),
      acceptLanguage: () => notifier.acceptLanguageTag,
    );
    final adapter = _CapturingAdapter();
    client.dio.httpClientAdapter = adapter;

    await client.dio.get('/health');
    expect(adapter.lastOptions?.headers['Accept-Language'], 'en-US');
  });

  test('guardianToday returns calendar date in local timezone without hardcoded UTC+8', () {
    final sample = DateTime(2026, 12, 14, 15, 30);
    expect(guardianToday(now: sample), DateTime(2026, 12, 14));
  });
}
