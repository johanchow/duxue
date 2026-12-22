import 'package:duxue_app/shared/renderers/math_stage_host.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:webview_flutter/webview_flutter.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('picker ignores parent messages, accepts one child selection and disables picking',
      (tester) async {
    final results = <String>[];
    final picker = StagePicker((value) => results.add(value.selector));
    Widget view(StagePicker? current) => MaterialApp(
        home: Scaffold(body: SingleChildScrollView(child: MathStageHost(
          picker: current,
          html: '''
            <script>
              window.addEventListener('message', event => {
                if(event.data.type === 'mathstage:picker') {
                  parent.postMessage({type:'mathstage:size',height:event.data.enabled?366:367},'*');
                }
                if(event.data === 'select') {
                  parent.postMessage({type:'mathstage:selected',selector:'p'},'*');
                }
              });
              parent.postMessage({type:'mathstage:ready'},'*');
              setInterval(()=>parent.postMessage({type:'mathstage:heartbeat'},'*'),1000);
            </script>''',
        ))));
    await tester.pumpWidget(view(picker));
    final surface = find.byType(WebViewWidget);
    await _waitForStage(tester, () => surface.evaluate().length == 1 &&
        tester.getSize(surface).height == 366);
    expect(tester.getSize(surface).height, 366);
    final controller = tester.widget<WebViewWidget>(surface).platform.params.controller;
    await controller.runJavaScript('''
      window.postMessage({type:'mathstage:selected',selector:'div'},'*');
      document.querySelector('iframe').contentWindow.postMessage('select','*');
    ''');
    await _waitForStage(tester, () => results.isNotEmpty);
    expect(results, ['p']);
    await tester.pumpWidget(view(null));
    await _waitForStage(tester, () => tester.getSize(surface).height == 367);
    expect(tester.getSize(surface).height, 367);
  });

  testWidgets('native WebView forwards size and error from the isolated child',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(
          child: MathStageHost(html: '''
            <script>
              window.addEventListener('message', event => {
                if (event.source === window.parent && event.data === 'test:emit-error') {
                  window.parent.postMessage({type:'mathstage:error'}, '*');
                }
              });
              window.parent.postMessage({type:'mathstage:ready'}, '*');
              window.parent.postMessage({type:'mathstage:size', height:365}, '*');
              setInterval(() => window.parent.postMessage({type:'mathstage:heartbeat'}, '*'), 1000);
            </script>''', summary: '静态讲义'),
        ),
      ),
    ));
    final surface = find.byType(WebViewWidget);
    await _waitForStage(
        tester,
        () =>
            surface.evaluate().length == 1 &&
            tester.getSize(surface).height == 365);
    expect(surface, findsOneWidget, reason: _stageState(tester));
    expect(tester.getSize(surface).height, 365);

    final controller =
        tester.widget<WebViewWidget>(surface).platform.params.controller;
    await controller.runJavaScript(
        "document.querySelector('iframe').contentWindow.postMessage('test:emit-error', '*')");
    final error = find.text('互动舞台运行异常');
    await _waitForStage(tester, () => error.evaluate().isNotEmpty);
    expect(error, findsOneWidget, reason: _stageState(tester));
    expect(find.text('静态讲义'), findsOneWidget);
  });
}

Future<void> _waitForStage(WidgetTester tester, bool Function() ready) async {
  final fallback = find.text('静态讲义');
  final time = Stopwatch()..start();
  while (time.elapsed < const Duration(seconds: 15) &&
      !ready() &&
      fallback.evaluate().isEmpty) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

String _stageState(WidgetTester tester) =>
    'Visible text: ${tester.widgetList<Text>(find.byType(Text)).map((text) => text.data).toList()}';
