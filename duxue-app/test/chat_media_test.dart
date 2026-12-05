import 'dart:convert';
import 'dart:typed_data';

import 'package:duxue_app/core/api/models/chat_media.dart';
import 'package:duxue_app/shared/renderers/chat_media_gallery.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

// Minimal valid 1x1 PNG
final _tinyPngBase64 = base64Encode(Uint8List.fromList([
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D,
  0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
  0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4, 0x89, 0x00, 0x00, 0x00,
  0x0A, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0x00, 0x01, 0x00, 0x00,
  0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4, 0x00, 0x00, 0x00, 0x00, 0x49,
  0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
]));

void main() {
  test('ChatMediaItem parses image/audio/video/unknown and filters unsafe urls', () {
    final items = ChatMediaItem.parseList([
      {
        'kind': 'image',
        'url': 'data:image/png;base64,$_tinyPngBase64',
        'title': '深圳地铁线路图',
        'source_title': '深圳地铁官网',
        'source_url': 'https://example.org/metro',
      },
      {
        'kind': 'audio',
        'url': 'https://cdn.example.org/read.mp3',
        'title': '课文朗读',
        'duration_ms': 9000,
      },
      {
        'kind': 'video',
        'url': 'https://cdn.example.org/exp.mp4',
        'title': '物理实验',
      },
      {
        'kind': '3d_scene',
        'source_url': 'https://example.org/3d',
        'title': '未来类型',
      },
      {
        'kind': 'image',
        'url': 'javascript:alert(1)',
      },
    ]);
    expect(items.map((e) => e.kind).toList(), [
      ChatMediaKind.image,
      ChatMediaKind.audio,
      ChatMediaKind.video,
      ChatMediaKind.unknown,
    ]);
    expect(items[0].imageBytes, isNotNull);
    expect(items[1].durationMs, 9000);
    expect(items[3].rawKind, '3d_scene');
  });

  testWidgets('ChatMediaGallery renders image card with title and source',
      (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ChatMediaGallery(
            media: [
              {
                'kind': 'image',
                'url': 'data:image/png;base64,$_tinyPngBase64',
                'title': '深圳地铁线路图',
                'source_title': '深圳地铁官网',
              },
            ],
          ),
        ),
      ),
    );
    expect(find.byType(Image), findsOneWidget);
    expect(find.text('深圳地铁线路图'), findsOneWidget);
    expect(find.text('来源：深圳地铁官网'), findsOneWidget);
  });
}
