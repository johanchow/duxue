import 'package:dio/dio.dart';
import 'package:duxue_app/core/api_client.dart';
import 'package:duxue_app/core/sse_parser.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('ApiClient.isCredentialInvalidError', () {
    final req = RequestOptions(path: '/auth/refresh');

    test('returns true for 401 and 403 responses', () {
      final err401 = DioException.badResponse(
        statusCode: 401,
        requestOptions: req,
        response: Response(requestOptions: req, statusCode: 401),
      );
      final err403 = DioException.badResponse(
        statusCode: 403,
        requestOptions: req,
        response: Response(requestOptions: req, statusCode: 403),
      );
      expect(ApiClient.isCredentialInvalidError(err401), isTrue);
      expect(ApiClient.isCredentialInvalidError(err403), isTrue);
      expect(ApiClient.isCredentialInvalidError(StateError('No refresh token')),
          isTrue);
    });

    test('returns false for connection errors, timeouts, and 5xx responses', () {
      final connErr = DioException.connectionError(
        requestOptions: req,
        reason: 'offline',
      );
      final timeoutErr = DioException.connectionTimeout(
        timeout: const Duration(seconds: 10),
        requestOptions: req,
      );
      final err503 = DioException.badResponse(
        statusCode: 503,
        requestOptions: req,
        response: Response(requestOptions: req, statusCode: 503),
      );
      expect(ApiClient.isCredentialInvalidError(connErr), isFalse);
      expect(ApiClient.isCredentialInvalidError(timeoutErr), isFalse);
      expect(ApiClient.isCredentialInvalidError(err503), isFalse);
    });
  });

  group('SseParser', () {
    test('handles CRLF, comments, chunked splits, and multi-line data', () {
      final frames = <SseFrame>[];
      final parser = SseParser(frames.add);

      parser.feed(': ping\r\n\r\n');
      parser.feed('event: stage\r\nda');
      parser.feed('ta: line1\r\ndata: line2\r\n\r\n');
      parser.feed('data: {"type":"result","value":{"ok":true}}\n\n');
      parser.close();

      expect(frames.length, 2);
      expect(frames[0].event, 'stage');
      expect(frames[0].data, 'line1\nline2');
      expect(frames[1].data, '{"type":"result","value":{"ok":true}}');
    });
  });
}
