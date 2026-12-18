import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

/// The trusted outer document only forwards events from its opaque-origin child.
String stageDocument(String html) {
  final source = const HtmlEscape(HtmlEscapeMode.attribute).convert(html);
  return '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; frame-src 'self' about:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<style>*{box-sizing:border-box}html,body,iframe{border:0;margin:0;width:100%;height:100%}</style>
<script>
function readStage(token) {
  const channel = new MessageChannel();
  const port = channel.port1;
  const timer = setTimeout(() => port.close(), 250);
  port.onmessage = e => {
    clearTimeout(timer);
    port.close();
    if (![1,2].includes(e.data?.version)) return;
    const raw = JSON.stringify({type:"snapshot",token,parameters:e.data.parameters,observations:e.data.version===2?e.data.observations:undefined});
    if (raw.length < 3072) StageEvents.postMessage(raw);
  };
  document.querySelector('iframe').contentWindow.postMessage({type:'mathstage:read'},'*',[channel.port2]);
}
addEventListener('message',e=>{
 if(e.source!==document.querySelector('iframe')?.contentWindow)return;
 const m=e.data;if(!m||!['mathstage:ready','mathstage:size','mathstage:heartbeat','mathstage:error'].includes(m.type))return;
 StageEvents.postMessage(JSON.stringify({type:m.type,height:Number(m.height)||0}));
});</script><iframe sandbox="allow-scripts" srcdoc="$source"></iframe>''';
}

typedef StageValues = Map<String, Map<String, num?>>;

/// Reads are disposable. The response token never crosses into the untrusted iframe.
class StageReader {
  StageReader({Future<void> Function(String)? request}) : _request = request;

  Future<void> Function(String)? _request;
  Completer<StageValues?>? _pending;
  String? _token;

  void cancel() {
    _token = null;
    _pending?.complete(null);
    _pending = null;
  }

  Future<StageValues?> read() async {
    cancel();
    final send = _request;
    if (send == null) return null;
    final pending = _pending = Completer<StageValues?>();
    final random = Random.secure();
    final token = _token =
        base64Url.encode(List.generate(16, (_) => random.nextInt(256)));
    try {
      unawaited(send(token).catchError((Object _) {
        if (_token == token) cancel();
      }));
      final result = await pending.future
          .timeout(const Duration(milliseconds: 320), onTimeout: () => null);
      return _token == token ? result : null;
    } catch (_) {
      return null;
    } finally {
      if (_token == token) {
        _pending = null;
        _token = null;
      }
    }
  }

  void _receive(Map data) {
    if (_token == null || data['token'] != _token || _pending == null) return;
    final snapshot = <String, Map<String, num?>>{};
    for (final field in [
      'parameters',
      if (data.containsKey('observations')) 'observations'
    ]) {
      final values = data[field];
      if (values is! Map ||
          values.length > 16 ||
          values.entries.any((e) =>
              e.key is! String ||
              !RegExp(r'^[a-zA-Z][a-zA-Z0-9_]{0,39}$').hasMatch(e.key) ||
              (e.value == null
                  ? field != 'observations'
                  : e.value is! num ||
                      !e.value.isFinite ||
                      e.value.abs() > 1e12))) {
        cancel();
        return;
      }
      snapshot[field] = Map<String, num?>.from(values);
    }
    _pending!
        .complete(snapshot.values.every((v) => v.isEmpty) ? null : snapshot);
    _pending = null;
  }
}

typedef StageSurface = Widget Function(String html, ValueChanged<String> event);

class MathStageHost extends StatefulWidget {
  const MathStageHost(
      {super.key,
      required this.html,
      this.reader,
      this.summary,
      this.screenshot,
      this.surface = _webStage});

  final String html;
  final StageReader? reader;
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
    widget.reader?.cancel();
    timer?.cancel();
    if (mounted) setState(() => error = reason);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    active = state == AppLifecycleState.resumed;
    if (!active) widget.reader?.cancel();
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
      case 'snapshot':
        if (active) widget.reader?._receive(data);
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
    if (oldWidget.html != widget.html || oldWidget.reader != widget.reader) {
      oldWidget.reader?.cancel();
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
    widget.reader?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final token = generation;
    if (error == null) {
      void receive(String raw) {
        if (token == generation) event(raw);
      }

      return SizedBox(
          height: height,
          child: KeyedSubtree(
              key: ValueKey(token),
              child: widget.surface == _webStage
                  ? _WebStage(widget.html, receive, widget.reader)
                  : widget.surface(widget.html, receive)));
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
  const _WebStage(this.html, this.event, [this.reader]);
  final StageReader? reader;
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
    // Unsupported platforms can throw synchronously during WebView creation.
    scheduleMicrotask(() {
      if (mounted) open();
    });
  }

  Future<void> request(String token) async {
    await controller?.runJavaScript('readStage(${jsonEncode(token)})');
  }

  @override
  void dispose() {
    if (widget.reader?._request == request) {
      widget.reader?.cancel();
      widget.reader?._request = null;
    }
    super.dispose();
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
      if (mounted) {
        widget.reader?._request = request;
        setState(() => controller = view);
      }
    } catch (_) {
      if (mounted) widget.event('{"type":"mathstage:error"}');
    }
  }

  @override
  Widget build(BuildContext context) => controller == null
      ? const Center(child: CircularProgressIndicator())
      : WebViewWidget(controller: controller!);
}
