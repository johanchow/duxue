import 'package:flutter/material.dart';
import '../core/live_talk.dart';

class LiveTalkRateButton extends StatefulWidget {
  const LiveTalkRateButton(
      {super.key, required this.initialRate, required this.ready});
  final double initialRate;
  final bool ready;

  @override
  State<LiveTalkRateButton> createState() => _LiveTalkRateButtonState();
}

class _LiveTalkRateButtonState extends State<LiveTalkRateButton> {
  late double rate = widget.initialRate;
  bool sending = false;
  String? feedback;

  Future<void> change(double value) async {
    if (sending || !widget.ready || value == rate) return;
    setState(() {
      sending = true;
      feedback = null;
    });
    // Both SDKs acknowledge submission, not the audible result.
    bool accepted;
    try {
      accepted = await liveTalkChannel
              .invokeMethod<bool>('speechRate', value)
              .timeout(const Duration(seconds: 5)) ==
          true;
    } on Exception {
      accepted = false;
    }
    if (!mounted) return;
    setState(() {
      sending = false;
      if (accepted) rate = value;
      feedback = accepted ? '已提交' : '未确认，请重试';
    });
  }

  @override
  Widget build(BuildContext context) => PopupMenuButton<double>(
        tooltip: widget.ready ? '调整 AI 语速' : '等待调速通道就绪',
        enabled: widget.ready && !sending,
        initialValue: rate,
        onSelected: change,
        itemBuilder: (_) => [
          for (final value in liveTalkRates)
            PopupMenuItem(value: value, child: Text('$value×')),
        ],
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 8),
          child: SizedBox(
            height: 48,
            child:
                Column(mainAxisAlignment: MainAxisAlignment.center, children: [
              Text('语速 $rate×',
                  style: TextStyle(
                      color: widget.ready ? Colors.white : Colors.white54)),
              if (sending || feedback != null || !widget.ready)
                Semantics(
                    liveRegion: true,
                    child: Text(
                      sending ? '提交中…' : feedback ?? '等待连接',
                      style:
                          const TextStyle(fontSize: 11, color: Colors.white70),
                    )),
            ]),
          ),
        ),
      );
}

class LiveTalkRoom extends StatelessWidget {
  const LiveTalkRoom(
      {super.key,
      required this.connected,
      required this.agentTalking,
      required this.localTalking,
      required this.caption,
      required this.messages,
      required this.controls,
      required this.composer,
      required this.error});
  final bool connected, agentTalking, localTalking;
  final String caption;
  final List<String> messages;
  final Widget controls, composer;
  final String? error;
  static const mint = Color(0xff65efd0);
  static const dark = Color(0xff101b28);
  @override
  Widget build(BuildContext context) {
    return Scaffold(
        backgroundColor: dark,
        body: SafeArea(child: LayoutBuilder(builder: (context, size) {
          final wide = size.maxWidth >= 720;
          final compact = size.maxHeight < 490;
          final stage = DecoratedBox(
              decoration: const BoxDecoration(
                  gradient: RadialGradient(
                      radius: 1, colors: [Color(0xff233e48), dark])),
              child: Column(children: [
                if (!compact)
                  Padding(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 10),
                      child: Row(children: [
                        const Icon(Icons.graphic_eq, color: mint, size: 20),
                        const SizedBox(width: 8),
                        const Text('实时对谈',
                            style: TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w600)),
                        const Spacer(),
                        Text(connected ? '正在对谈' : '正在连接…',
                            style: const TextStyle(
                                color: Colors.white70, fontSize: 12))
                      ])),
                Expanded(
                    child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Column(children: [
                          AnimatedContainer(
                              duration: const Duration(milliseconds: 180),
                              margin: const EdgeInsets.all(18),
                              width: wide ? 164 : 110,
                              height: wide ? 164 : 110,
                              decoration: BoxDecoration(
                                  shape: BoxShape.circle,
                                  color: const Color(0xff26505a),
                                  border: Border.all(
                                      width: 2,
                                      color:
                                          agentTalking ? mint : Colors.white12),
                                  boxShadow: agentTalking
                                      ? const [
                                          BoxShadow(
                                              color: Color(0x554df4ce),
                                              blurRadius: 20,
                                              spreadRadius: 9)
                                        ]
                                      : []),
                              child: Icon(Icons.smart_toy_rounded,
                                  size: wide ? 95 : 64,
                                  color: const Color(0xffd4fff8))),
                          const Text('读学 AI',
                              style: TextStyle(
                                  color: Colors.white,
                                  fontSize: 20,
                                  fontWeight: FontWeight.bold)),
                          Text(
                              !connected
                                  ? '正在连接…'
                                  : agentTalking
                                      ? '正在说话'
                                      : localTalking
                                          ? '正在听你说'
                                          : '正在聆听',
                              style: const TextStyle(color: Colors.white70)),
                        ]))),
                if (caption.isNotEmpty || error != null)
                  Padding(
                      padding: const EdgeInsets.all(6),
                      child: Text(error ?? caption,
                          maxLines: compact ? 1 : 3,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              color: error == null
                                  ? Colors.white
                                  : Colors.orangeAccent))),
                if (!compact) const SizedBox(height: 14)
              ]));
          final panel = ColoredBox(
              color: Theme.of(context).colorScheme.surface,
              child: Column(children: [
                if (!compact)
                  const Padding(
                      padding: EdgeInsets.fromLTRB(16, 12, 16, 6),
                      child: Row(children: [
                        Icon(Icons.chat_bubble_outline,
                            size: 18, color: Color(0xff13776b)),
                        SizedBox(width: 8),
                        Text('对话面板',
                            style: TextStyle(fontWeight: FontWeight.w600))
                      ])),
                Expanded(
                    child: messages.isEmpty
                        ? const Center(
                            child: Text('双方分享的重点会显示在这里',
                                style: TextStyle(fontSize: 13)))
                        : ListView.builder(
                            reverse: true,
                            padding: const EdgeInsets.symmetric(horizontal: 12),
                            itemCount: messages.length,
                            itemBuilder: (context, i) {
                              final text = messages[messages.length - 1 - i];
                              final mine = text.startsWith('我　');
                              return Align(
                                  alignment: mine
                                      ? Alignment.centerRight
                                      : Alignment.centerLeft,
                                  child: Container(
                                      margin: const EdgeInsets.symmetric(
                                          vertical: 5),
                                      padding: const EdgeInsets.all(12),
                                      decoration: BoxDecoration(
                                          color: mine
                                              ? const Color(0xffdcf6ed)
                                              : const Color(0xffeff4f6),
                                          borderRadius:
                                              BorderRadius.circular(14)),
                                      child: SelectableText(text,
                                          style: const TextStyle(
                                              color: Color(0xff152e34),
                                              height: 1.5))));
                            })),
                Padding(
                    padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
                    child: composer)
              ]));
          final bar = Material(
              color: dark,
              child: IconTheme(
                  data: const IconThemeData(color: Colors.white),
                  child: DefaultTextStyle(
                      style: const TextStyle(color: Colors.white),
                      child: controls)));
          if (wide) {
            return Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(
                      flex: 2,
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [Expanded(child: stage), bar])),
                  Expanded(child: panel)
                ]);
          }
          return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(flex: compact ? 1 : 5, child: stage),
                Expanded(flex: compact ? 2 : 6, child: panel),
                bar
              ]);
        })));
  }
}
