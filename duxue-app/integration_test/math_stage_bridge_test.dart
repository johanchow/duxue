import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:webview_flutter/webview_flutter.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets(
      'native WebView forwards size and runtime error from the isolated child',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
      child: MathStageHost(html: """
        <script>
          window.parent.postMessage({type:'mathstage:ready'},'*');
          window.parent.postMessage({type:'mathstage:size',height:365},'*');
          setTimeout(()=>window.parent.postMessage({type:'mathstage:error'},'*'),2000);
        </script>""", summary: '静态讲义'),
    ))));
    final surface = find.byType(WebViewWidget);
    for (var attempt = 0; attempt < 80; attempt++) {
      await tester.pump(const Duration(milliseconds: 100));
      if (surface.evaluate().isNotEmpty &&
          tester.getSize(surface).height == 365) {
        break;
      }
    }
    expect(tester.getSize(surface).height, 365);
    for (var attempt = 0;
        attempt < 40 && find.text('静态讲义').evaluate().isEmpty;
        attempt++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.text('互动舞台运行异常'), findsOneWidget);
    expect(find.text('静态讲义'), findsOneWidget);
  });
}
