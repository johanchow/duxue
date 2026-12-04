import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

/// The trusted outer document only forwards events from its opaque-origin child.
String stageDocument(String html) {
  final source = const HtmlEscape(HtmlEscapeMode.attribute).convert(html);
  return '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; frame-src 'self' about:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<style>*{box-sizing:border-box}html,body,iframe{border:0;margin:0;width:100%;height:100%}</style>
<script>addEventListener('message',e=>{
 if(e.source!==document.querySelector('iframe')?.contentWindow)return;
 const m=e.data;if(!m||!['mathstage:ready','mathstage:size','mathstage:heartbeat','mathstage:error'].includes(m.type))return;
 StageEvents.postMessage(JSON.stringify({type:m.type,height:Number(m.height)||0}));
});</script><iframe sandbox="allow-scripts" srcdoc="$source"></iframe>''';
}

typedef StageSurface = Widget Function(String html, ValueChanged<String> event);

class MathStageHost extends StatefulWidget {
  const MathStageHost(
      {super.key,
      required this.html,
      this.summary,
      this.screenshot,
      this.surface = _webStage});

  final String html;
  final String? summary, screenshot;
  final StageSurface surface;
  @override
  State<MathStageHost> createState() => _MathStageState();
}

class _MathStageState extends State<MathStageHost> with WidgetsBindingObserver {
  Timer? timer;
  bool ready = false, active = true;
  int generation = 0;
  double height = 480;
  String? error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    arm();
  }

  void arm() {
    timer?.cancel();
    if (active && error == null) {
      timer = Timer(Duration(seconds: ready ? 7 : 10),
          () => fail(ready ? '互动舞台失去响应' : '互动舞台启动超时'));
    }
  }

  void fail(String reason) {
    timer?.cancel();
    if (mounted) setState(() => error = reason);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    active = state == AppLifecycleState.resumed;
    arm();
  }

  void event(String message) {
    if (!mounted || error != null) return;
    Object? data;
    try {
      data = jsonDecode(message);
    } on FormatException {
      return;
    }
    if (data is! Map) return;
    switch (data['type']) {
      case 'mathstage:ready':
      case 'mathstage:heartbeat':
        ready = true;
        arm();
      case 'mathstage:error':
        fail('互动舞台运行异常');
      case 'mathstage:size':
        final size = data['height'];
        if (size is num && size.isFinite) {
          setState(() => height = size.clamp(320, 900).toDouble());
        }
    }
  }

  late Uint8List? fallbackPicture = _readScreenshot();

  @override
  void didUpdateWidget(MathStageHost oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.screenshot != widget.screenshot) {
      fallbackPicture = _readScreenshot();
    }
    if (oldWidget.html != widget.html) {
      generation++;
      ready = false;
      error = null;
      height = 480;
      arm();
    }
  }

  Uint8List? _readScreenshot() {
    try {
      final image = Uri.tryParse(widget.screenshot ?? '')?.data;
      if (image != null &&
          image.isBase64 &&
          image.mimeType.startsWith('image/')) {
        return image.contentAsBytes();
      }
    } on FormatException {
      return null;
    }
    return null;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final token = generation;
    if (error == null) {
      return SizedBox(
          height: height,
          child: KeyedSubtree(
              key: ValueKey(token),
              child: widget.surface(widget.html, (raw) {
                if (token == generation) event(raw);
              })));
    }
    return SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
      if (fallbackPicture case final bytes?)
        Image.memory(bytes,
            cacheWidth: 900,
            errorBuilder: (context, error, stack) => const SizedBox.shrink()),
      Text(error!),
      if (widget.summary != null) Text(widget.summary!),
      TextButton(
          onPressed: () {
            setState(() {
              generation++;
              ready = false;
              error = null;
            });
            arm();
          },
          child: const Text('重新加载互动舞台')),
    ]));
  }
}

Widget _webStage(String html, ValueChanged<String> event) =>
    _WebStage(html, event);

class _WebStage extends StatefulWidget {
  const _WebStage(this.html, this.event);
  final String html;
  final ValueChanged<String> event;
  @override
  State<_WebStage> createState() => _SurfaceState();
}

class _SurfaceState extends State<_WebStage> {
  WebViewController? controller;
  @override
  void initState() {
    super.initState();
    open();
  }

  Future<void> open() async {
    try {
      final view = WebViewController();
      await view.setJavaScriptMode(JavaScriptMode.unrestricted);
      await view.setNavigationDelegate(NavigationDelegate(
          onNavigationRequest: (request) =>
              request.url == 'about:blank' || request.url == 'about:srcdoc'
                  ? NavigationDecision.navigate
                  : NavigationDecision.prevent));
      await view.addJavaScriptChannel('StageEvents',
          onMessageReceived: (message) {
        if (mounted) widget.event(message.message);
      });
      await view.loadHtmlString(stageDocument(widget.html));
      if (mounted) setState(() => controller = view);
    } catch (_) {
      if (mounted) widget.event('{"type":"mathstage:error"}');
    }
  }

  @override
  Widget build(BuildContext context) => controller == null
      ? const Center(child: CircularProgressIndicator())
      : WebViewWidget(controller: controller!);
}
