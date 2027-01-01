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
let pickerToken = null;
function setStagePicker(token) {
  pickerToken = token;
  document.querySelector('iframe').contentWindow.postMessage({type:'mathstage:picker',enabled:!!token},'*');
}
function readStage(token,control) {
  const channel = new MessageChannel();
  const port = channel.port1;
  const timer = setTimeout(() => port.close(), 250);
  port.onmessage = e => {
    clearTimeout(timer);
    port.close();
    const d=e.data;
    if (control ? d?.status!=='applied' : ![1,2].includes(d?.version)) return;
    const raw = JSON.stringify({type:control?'control':'snapshot', token,
      guideIndex:d.guideIndex,view:d.view,subquestionId:d.subquestionId,currentStep:d.currentStep,progress:d.progress,
      parameters:control?{}:d.parameters,observations:!control&&d.version===2?d.observations:undefined});
    if (raw.length < 3072) StageEvents.postMessage(raw);
  };
  document.querySelector('iframe').contentWindow.postMessage(control?{...control,type:'mathstage:control'}:{type:'mathstage:read'},'*',[channel.port2]);
}
addEventListener('message',e=>{
 const frame=document.querySelector('iframe');
 if(!frame || e.source!==frame.contentWindow || e.origin!=='null')return;
 const m=e.data;
 if(m?.type==='mathstage:selected'){
   if(!pickerToken || Object.keys(m).length>8 ||
      Object.values(m).some(v=>typeof v!=='string'||v.length>600))return;
   const raw=JSON.stringify({token:pickerToken,selection:m});
   if(raw.length<=3072) StageEvents.postMessage(raw);
   return;
 }
 if(m?.type==='mathstage:ready' && pickerToken)setStagePicker(pickerToken);
 if(!m||!['mathstage:ready','mathstage:size','mathstage:heartbeat','mathstage:error','mathstage:interaction'].includes(m.type))return;
 StageEvents.postMessage(JSON.stringify({type:m.type,height:Number(m.height)||0}));
});</script><iframe sandbox="allow-scripts" srcdoc="$source"></iframe>''';
}

typedef StageValues = Map<String, dynamic>;

class StageSelection {
  const StageSelection._(this.selector, this.text, this.anchor);
  final String selector, text;
  final String? anchor;

  static StageSelection? parse(Map data, String html) {
    const limits = {
      'type': 32,
      'selector': 256,
      'tag': 32,
      'textExcerpt': 160,
      'htmlExcerpt': 600,
      'anchorId': 64,
      'blockId': 64,
      'anchorKind': 16,
    };
    if (data['type'] != 'mathstage:selected' ||
        data.entries.any((e) =>
            e.value is! String || e.value.length > (limits[e.key] ?? -1))) {
      return null;
    }
    final selector = data['selector'] as String? ?? '';
    final anchor = data['anchorId'] as String? ?? '';
    final block = data['blockId'] as String? ?? '';
    final id = RegExp(r'^[a-zA-Z0-9_-][a-zA-Z0-9_.:-]*$');
    if (selector.trim().isEmpty ||
        RegExp(r'[\x00-\x1f\x7f]').hasMatch(selector) ||
        (data.containsKey('tag') &&
            !RegExp(r'^[a-z][a-z0-9:-]*$').hasMatch(data['tag'])) ||
        (data.containsKey('anchorKind') &&
            !const {'block', 'formula', 'svg', 'stage', 'text'}
                .contains(data['anchorKind'])) ||
        (block.isNotEmpty && !id.hasMatch(block))) {
      return null;
    }
    if (anchor.isNotEmpty) {
      if (!id.hasMatch(anchor) || selector != '#$anchor') return null;
      final attribute = RegExp(
          '''\\sdata-duxue-(?:node|block)-id\\s*=\\s*["']${RegExp.escape(anchor)}["']''');
      if (!attribute.hasMatch(html)) return null;
    }
    return StageSelection._(
        selector, data['textExcerpt'] ?? '', anchor.isEmpty ? null : anchor);
  }
}

/// The opaque frame sees only the enabled flag, never the native channel token.
class StagePicker {
  StagePicker(this.onSelect);
  final ValueChanged<StageSelection> onSelect;
  final String _token = _newToken();
  bool _consumed = false;
  @visibleForTesting
  String get testToken => _token;
}

String _newToken() {
  final random = Random.secure();
  return base64Url.encode(List.generate(16, (_) => random.nextInt(256)));
}

/// Reads are disposable. The response token never crosses into the untrusted iframe.
class StageReader {
  StageReader({Future<void> Function(String)? request}) : _request = request;

  Future<void> Function(String)? _request;
  Future<void> Function(String, StageValues)? sendControl;
  VoidCallback? onInteraction;
  StageReader? _commands;

  Future<StageValues?> control(StageValues action) {
    final send = sendControl;
    if (send == null) return Future.value();
    final commands = _commands ??= StageReader();
    commands._request = (key) => send(key, action);
    return commands.read();
  }

  Completer<StageValues?>? _pending;
  String? _token;

  void cancel() {
    _commands?.cancel();
    _token = null;
    _pending?.complete(null);
    _pending = null;
  }

  Future<StageValues?> read() async {
    _pending?.complete(null);
    _pending = null;
    _token = null;
    final send = _request;
    if (send == null) return null;
    final pending = _pending = Completer<StageValues?>();
    final token = _token = _newToken();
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
    final snapshot = <String, dynamic>{};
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
    final empty = snapshot.values.every((v) => (v as Map).isEmpty);
    if (data['guideIndex'] case final int i when data['type'] == 'control') {
      if (i >= 0 && i < 32) snapshot['guide_index'] = i;
    }
    final id = data['subquestionId'],
        index = data['currentStep'],
        progress = data['progress'];
    if (['view', 'subquestionId', 'currentStep', 'progress']
        .any(data.containsKey)) {
      if (data['view'] != 'walkthrough' ||
          id is! String ||
          !RegExp(r'^[\p{L}\p{N}_.:-]{1,64}$', unicode: true).hasMatch(id) ||
          index is! int ||
          index < 0 ||
          index >= 64 ||
          (data.containsKey('progress') &&
              (progress is! num ||
                  !progress.isFinite ||
                  progress < 0 ||
                  progress > 1))) {
        cancel();
        return;
      }
      snapshot.addAll({
        'view': 'walkthrough',
        'subquestion_id': id,
        'current_step': index,
        if (progress != null) 'progress': progress
      });
    }
    _pending!.complete(
        empty && index == null && data['type'] != 'control' ? null : snapshot);
    _pending = null;
  }
}

typedef StageSurface = Widget Function(String html, ValueChanged<String> event);

class MathStageHost extends StatefulWidget {
  const MathStageHost(
      {super.key,
      required this.html,
      this.reader,
      this.picker,
      this.onStageFailed,
      this.summary,
      this.screenshot,
      this.surface});

  final String html;
  final StageReader? reader;
  final StagePicker? picker;
  final VoidCallback? onStageFailed;
  final String? summary, screenshot;
  final StageSurface? surface;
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
    widget.onStageFailed?.call();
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
    if (!mounted || error != null || message.length > 3072) return;
    Object? data;
    try {
      data = jsonDecode(message);
    } on FormatException {
      return;
    }
    if (data is! Map) return;
    final picker = widget.picker;
    if (data['selection'] case final Map selection) {
      if (!active ||
          picker == null ||
          picker._consumed ||
          data.length != 2 ||
          data['token'] != picker._token) {
        return;
      }
      final selected = StageSelection.parse(selection, widget.html);
      if (selected == null) return;
      picker._consumed = true;
      picker.onSelect(selected);
      return;
    }
    switch (data['type']) {
      case 'mathstage:interaction':
        widget.reader?.onInteraction?.call();
      case 'control':
        if (active) widget.reader?._commands?._receive(data);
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
              child: widget.surface == null
                  ? _WebStage(
                      widget.html, receive, widget.reader, widget.picker)
                  : widget.surface!(widget.html, receive)));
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

class _WebStage extends StatefulWidget {
  const _WebStage(this.html, this.event, this.reader, this.picker);
  final StageReader? reader;
  final StagePicker? picker;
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

  Future<void> control(String token, StageValues action) async {
    await controller?.runJavaScript(
        'readStage(${jsonEncode(token)},${jsonEncode(action)})');
  }

  Future<void> request(String token) async {
    await controller?.runJavaScript('readStage(${jsonEncode(token)})');
  }

  @override
  void didUpdateWidget(_WebStage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.picker != oldWidget.picker) unawaited(syncPicker());
  }

  Future<void> syncPicker() async {
    try {
      await controller?.runJavaScript(
          'window.setStagePicker && setStagePicker(${jsonEncode(widget.picker?._token)})');
    } catch (_) {
      if (mounted) widget.event('{"type":"mathstage:error"}');
    }
  }

  @override
  void dispose() {
    if (widget.reader?._request == request) {
      widget.reader?.cancel();
      widget.reader?._request = null;
      widget.reader?.sendControl = null;
    }
    super.dispose();
  }

  Future<void> open() async {
    try {
      final view = WebViewController();
      await view.setJavaScriptMode(JavaScriptMode.unrestricted);
      await view.setNavigationDelegate(NavigationDelegate(
          onPageFinished: (_) {
            if (mounted && widget.picker != null) unawaited(syncPicker());
          },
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
        widget.reader?.sendControl = control;
        setState(() => controller = view);
        if (widget.picker != null) unawaited(syncPicker());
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
