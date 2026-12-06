import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

const _captchaPage = String.fromEnvironment(
  'GUARDIAN_CAPTCHA_URL',
  defaultValue: 'https://create.duxuelai.xyz/auth-captcha',
);

final guardianCaptchaProvider =
    Provider<Future<String?> Function(BuildContext)>(
  (_) => (context) => Navigator.of(context).push<String>(
        MaterialPageRoute(builder: (_) => const _AuthCaptchaPage()),
      ),
);

class _AuthCaptchaPage extends StatefulWidget {
  const _AuthCaptchaPage();

  @override
  State<_AuthCaptchaPage> createState() => _AuthCaptchaPageState();
}

class _AuthCaptchaPageState extends State<_AuthCaptchaPage> {
  late final WebViewController _controller;
  final _url = Uri.parse(_captchaPage);
  bool _failed = false;
  bool _loading = true;
  bool _finished = false;
  bool _configured = false;

  @override
  void initState() {
    super.initState();
    _controller = WebViewController();
    _configure();
  }

  Future<void> _configure() async {
    try {
      await _controller.setJavaScriptMode(JavaScriptMode.unrestricted);
      await _controller.removeJavaScriptChannel('DuxueCaptcha');
      await _controller.addJavaScriptChannel('DuxueCaptcha',
          onMessageReceived: (message) {
        if (!mounted || _finished || ModalRoute.of(context)?.isCurrent != true) {
          return;
        }
        final token = message.message;
        if (token.isEmpty || token.length > 8192) return;
        _finished = true;
        Navigator.of(context).pop(token);
      });
      await _controller.setNavigationDelegate(NavigationDelegate(
        onNavigationRequest: (request) =>
            !request.isMainFrame || Uri.tryParse(request.url) == _url
                ? NavigationDecision.navigate
                : NavigationDecision.prevent,
        onPageFinished: (_) {
          if (mounted) setState(() => _loading = false);
        },
        onWebResourceError: (error) {
          if (error.isForMainFrame == true) _showError();
        },
        onHttpError: (error) {
          if (error.request?.uri == _url) _showError();
        },
      ));
      _configured = true;
      if (mounted) await _load();
    } catch (_) {
      _showError();
    }
  }

  Future<void> _load() async {
    final localDebug =
        kDebugMode && _url.scheme == 'http' && _url.host == '127.0.0.1';
    if ((!localDebug && _url.scheme != 'https') || _url.host.isEmpty) {
      _showError();
      return;
    }
    try {
      await _controller.loadRequest(_url);
    } catch (_) {
      _showError();
    }
  }

  void _showError() {
    if (!mounted) return;
    setState(() {
      _loading = false;
      _failed = true;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('安全验证')),
        body: _failed
            ? Center(
                child: TextButton(
                  onPressed: () {
                    setState(() {
                      _failed = false;
                      _loading = true;
                    });
                    if (_configured) {
                      _load();
                    } else {
                      _configure();
                    }
                  },
                  child: const Text('验证页面加载失败，点击重试'),
                ),
              )
            : Stack(children: [
                WebViewWidget(controller: _controller),
                if (_loading) const LinearProgressIndicator(),
              ]),
      );
}
