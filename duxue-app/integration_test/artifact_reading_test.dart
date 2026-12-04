import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/token_storage.dart';
import 'package:duxue_app/features/education_document.dart';
import 'package:duxue_app/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

class _ImageDocument extends ApiClient {
  _ImageDocument(this.images)
      : super(baseUrl: 'http://localhost', tokens: const TokenStorage());
  final List<String> images;
  @override
  Future<Map<String, dynamic>> educationDocument(String id) async => {
        'title': '批注图片',
        'version': 1,
        'active_version': 1,
        'blocks': [
          for (var i = 0; i < images.length; i++)
            {
              'kind': 'image_asset',
              'data_url': images[i],
              'caption': '批注第 ${i + 1} 页',
            }
        ],
      };
}

Future<String> page(int page) async {
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder)..drawColor(Colors.white, BlendMode.src);
  final paint = Paint()
    ..color = Colors.red
    ..strokeWidth = 8;
  for (var i = 0; i < 120; i++) {
    canvas.drawLine(
        Offset(32.0 + page, i * 23.0), Offset(1800.0 - i, i * 23.0 + 8), paint);
  }
  final picture = recorder.endRecording();
  final image = await picture.toImage(2048, 3072);
  final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
  image.dispose();
  picture.dispose();
  return 'data:image/png;base64,${base64Encode(bytes!.buffer.asUint8List())}';
}

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('高清批注图滚动、放大与返回保持可读', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold()));
    await tester.pumpAndSettle();
    final baseline = ProcessInfo.currentRss;
    final images = <String>[];
    const fixture = String.fromEnvironment('READING_FIXTURE_PNG');
    for (var i = 0; i < 4; i++) {
      images.add(fixture.isEmpty ? await page(i) : 'data:image/png;base64,$fixture');
    }
    await tester.pumpWidget(ProviderScope(
        overrides: [
          apiProvider.overrideWithValue(_ImageDocument(images)),
        ],
        child: const MaterialApp(
            home: EducationDocumentPage(id: 'grading-images'))));
    await tester.pumpAndSettle();
    final samples = <int>[ProcessInfo.currentRss];
    for (var i = 0; i < 3; i++) {
      await tester.drag(find.byType(ListView).first, const Offset(0, -400));
      await tester.pumpAndSettle();
      samples.add(ProcessInfo.currentRss);
    }
    await tester.tap(find.byType(Image).hitTestable().first);
    await tester.pumpAndSettle();
    expect(find.byTooltip('关闭图片'), findsOneWidget);
    samples.add(ProcessInfo.currentRss);
    await tester.tap(find.byTooltip('关闭图片'));
    await tester.pumpAndSettle();
    samples.add(ProcessInfo.currentRss);
    binding.reportData = {
      'empty_app_rss_bytes': baseline,
      'generated_on_device': fixture.isEmpty,
      'process_rss_bytes': samples,
      'device': Platform.operatingSystem
    };
  });
}
