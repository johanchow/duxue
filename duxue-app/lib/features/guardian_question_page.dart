import 'adult_tasks.dart';
import '../core/live_talk.dart';
import 'live_talk_page.dart';
import 'material_picker.dart';
import 'artifact/controllers/delivery_poll.dart';
import 'conversation_ward_context.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show Clipboard, ClipboardData, PlatformException;
import '../core/api/models/artifact_ref.dart';
import 'artifact_destination.dart';
import 'artifact/interactive_stage.dart' show StageReply;
import 'chat_image_viewer.dart';
import '../shared/chat_image_source.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../core/speech_playback.dart';
import '../core/user_error_message.dart';
import '../providers.dart';
import '../core/conversation_latency.dart';
import '../shared/app_ui.dart';
import '../shared/renderers/chat_markdown.dart';
import '../shared/renderers/chat_media_gallery.dart';
import '../shared/reply_progress.dart';
import '../shared/voice_composer.dart';
import 'conversation_picker.dart';
import 'guardian_courseware/guardian_courseware_page.dart';
import 'guardian_courseware/library_page.dart';
import 'pronunciation_player.dart';
import '../shared/renderers/visual_block.dart';

typedef _PickedPicture = ({Uint8List bytes, String extension, String? key});

class _PerspectiveSession {
  final messages = <Map<String, dynamic>>[];
  List<MaterialSelection> selections = const [];
  final pictures = <_PickedPicture>[];
  String draftText = '';
  String? stateToken, error, pendingQuestion, commandId, commandPayload;
  final stages = <ReplyStage>[];
  List<Uint8List> pendingPictures = const [];
  List<String>? retryKeys;
  String? retryStartToken;
  Map<String, dynamic>? retryObservation;
  Map<String, dynamic>? retryActiveArtifact;
  bool retryStage = false;
  bool busy = false, expired = false;
  int generation = 0;
  ConversationTurn? timing;

  void clear() {
    timing?.finish('cancelled');
    generation++;
    messages.clear();
    pictures.clear();
    selections = const [];
    draftText = '';
    stateToken = null;
    commandId = null;
    commandPayload = null;
    error = null;
    pendingQuestion = null;
    stages.clear();
    pendingPictures = const [];
    retryKeys = null;
    retryStartToken = null;
    retryObservation = null;
    retryActiveArtifact = null;
    retryStage = false;
    busy = false;
    expired = false;
  }
}

class GuardianQuestionPage extends ConsumerStatefulWidget {
  const GuardianQuestionPage({required this.active, super.key});
  final bool active;
  @override
  ConsumerState<GuardianQuestionPage> createState() =>
      _GuardianQuestionPageState();
}

class _GuardianQuestionPageState extends ConsumerState<GuardianQuestionPage> with WidgetsBindingObserver {
  static const _studentMode = 'student_guide';
  static const _mentorMode = 'guardian_explain';
  static const deliveryLabels = {'drafting':'制作中','revising':'修订中','ready':'已就绪','failed':'未完成','unavailable':'不可用'};
  static const verificationLabels = {'verified':'已核验','needs_manual_review':'待人工复核','partial_needs_review':'待人工复核','creative':'创作内容','low_confidence':'待人工复核','unverified_custom':'未核验'};
  static const _exampleQuestion = '3/4 和 2/3 哪个大？';
  static const _mentorStarters = <({String label, String prompt})>[
    (
      label: '备一节勾股定理讲义',
      prompt: '为初二学生备一节 15 分钟的勾股定理复习讲义，附 2 道巩固变式题。',
    ),
    (
      label: '把难题做成互动课件',
      prompt: '把直角三角形勾股定理做成可拖拽边长的动态互动课件，方便讲解。',
    ),
    (
      label: '创作「二十四节气」记忆儿歌',
      prompt: '帮我给小学三年级创作一首《二十四节气》韵律记忆儿歌，带拍手节奏和记忆要点。',
    ),
  ];

  final input = TextEditingController();
  final focus = FocusNode();
  final scroll = ScrollController();
  Map<String, _PerspectiveSession> _emptySessions() => {
    _studentMode: _PerspectiveSession(),
    _mentorMode: _PerspectiveSession(),
  };
  late Map<String, _PerspectiveSession> _sessions = _emptySessions();
  final _cached = <String, Map<String, _PerspectiveSession>>{};
  String? _threadId, _threadError;
  final _reporting = <String>{};
  final _reported = <String>{};

  Future<void> _reportAnswer(String thread, String message) async {
    if (_reporting.contains(message) || _reported.contains(message)) return;
    setState(() => _reporting.add(message));
    try {
      await ref.read(apiProvider).reportAnswer(thread, message);
      if (mounted) setState(() => _reported.add(message));
    } catch (_) {
      if (mounted && thread == _threadId) showMessage(context, '标错未提交，请重试');
    } finally {
      if (mounted) setState(() => _reporting.remove(message));
    }
  }

  int _navigation = 0;
  bool _loading = true;
  final _delivery = DeliveryPoll();
  bool _resumed = true;

  void _scheduleDelivery() {
    final thread = _threadId;
    if (thread == null) { _delivery.cancel(); return; }
    final session = _sessions[_mentorMode]!;
    _delivery.schedule(
      active: () => mounted && !_loading && widget.active && _resumed &&
        mode == _mentorMode && !session.busy && DeliveryPoll.hasPending(session.messages),
      fetch: () async {
        final page = await ref.read(apiProvider).conversationMessages(thread);
        return List<Map<String,dynamic>>.from(page['items'] as List);
      },
      apply: (rows) {
        if (DeliveryPoll.merge(session.messages, rows)) setState(() {});
      },
    );
  }
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _resumed = state == AppLifecycleState.resumed;
    _scheduleDelivery();
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (widget.active) unawaited(_openThread());
  }

  Future<void> _openThread([String? requested]) async {
    _delivery.cancel();
    final epoch = ++_navigation;
    _cur.draftText = input.text;
    setState(() { _loading = true; _threadError = null; });
    try {
      final api = ref.read(apiProvider);
      var id = requested;
      if (id == null || id.isEmpty) {
        final rows = await api.conversations();
        final row = rows.isEmpty ? await api.createConversation() : rows.first;
        id = row['thread_id'] as String;
      }
      final saved = await api.conversationMessages(id);
      if (!mounted || epoch != _navigation) return;
      final sessions = _cached.putIfAbsent(id, _emptySessions);
      for (final entry in sessions.entries) {
        if (entry.value.busy || entry.key == _studentMode) continue;
        entry.value.messages
          ..clear()
          ..addAll((saved['items'] as List).whereType<Map>().where((m) => m['mode'] == entry.key).map((m) => Map<String,dynamic>.from(m)));
      }
      setState(() {
        _threadId = id;
        _paper = null;
        _sessions = sessions;
        input.text = _cur.draftText;
        _loading = false;
      });
      _scheduleDelivery();
      _bottom();
    } catch (_) {
      if (mounted && epoch == _navigation) setState(() { _loading = false; _threadError = '对话加载失败，点击重试'; });
    }
  }

  Future<void> _tasks([Map<String, dynamic>? preview]) async {
    final id = await Navigator.push<String>(context, MaterialPageRoute(
      builder: (_) => AdultTasks(api: ref.read(apiProvider), threadId: _threadId, preview: preview),
    ));
    if (mounted && id != null) await _openThread(id);
  }

  Future<void> _pickThread() async {
    final id = await Navigator.push<String>(context, MaterialPageRoute(builder: (_) =>
      ConversationPicker(api: ref.read(apiProvider), current: _threadId, adult: true)));
    if (mounted && id != null) await _openThread(id);
  }
  String mode = _mentorMode;
  bool keyboard = false;
  SpeechPlayback? _playback;
  SpeechPlayback get playback => _playback ??= DeviceSpeechPlayback();

  _PerspectiveSession get _cur => _sessions[mode]!;

  @override
  void didUpdateWidget(GuardianQuestionPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.active != widget.active) _scheduleDelivery();
    if (widget.active && !oldWidget.active && _threadId == null) unawaited(_openThread());
    if (!widget.active) {
      focus.unfocus();
      _playback?.stop();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _delivery.cancel();
    for (final s in _sessions.values) {
      s.timing?.finish('cancelled');
      s.generation++;
    }
    input.dispose();
    focus.dispose();
    scroll.dispose();
    _playback?.dispose();
    super.dispose();
  }

  void _bottom({bool onlyIfNearBottom = false}) {
    if (onlyIfNearBottom &&
        (!scroll.hasClients || scroll.position.extentAfter > 32)) {
      return;
    }
    final currentMode = mode;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          !widget.active ||
          mode != currentMode ||
          !scroll.hasClients) {
        return;
      }
      final end = scroll.position.maxScrollExtent;
      if (MediaQuery.disableAnimationsOf(context)) {
        scroll.jumpTo(end);
      } else {
        scroll.animateTo(end,
            duration: const Duration(milliseconds: 220), curve: Curves.easeOut);
      }
    });
  }

  void _switchMode(String nextMode) {
    if (mode == nextMode) return;
    _paper = null;
    _cur.draftText = input.text;
    _playback?.stop();
    focus.unfocus();
    setState(() {
      mode = nextMode;
      final restored = _cur.draftText;
      input.value = TextEditingValue(
        text: restored,
        selection: TextSelection.collapsed(offset: restored.length),
      );
    });
    _scheduleDelivery();
    _bottom();
  }

  Future<void> _clear() async {
    final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
                title: const Text('重新开始问答？'),
                content: const Text('将清空本对话的消息，已保存的课件仍可打开。'),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('取消')),
                  TextButton(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('重新开始')),
                ]));
    if (!mounted || confirmed != true) return;
    try {
      final id = _threadId;
      if (id == null) return;
      _delivery.cancel();
      if (mode == _mentorMode) await ref.read(apiProvider).clearConversation(id);
      if (!mounted || id != _threadId) return;
    } catch (_) {
      if (mounted) showMessage(context, '清空失败，请重试');
      return;
    }
    _playback?.stop();
    setState(() {
      _cur.clear();
      input.clear();
    });
  }

  Future<void> _pick() async {
    final session = _cur;
    final remaining = 8 - session.pictures.length;
    if (session.busy || remaining <= 0) return;
    final epoch = session.generation;
    try {
      final source = await chooseChatImageSource(context);
      if (!mounted || source == null || epoch != session.generation) return;
      final picker = ImagePicker();
      final List<XFile> picked;
      if (source == ImageSource.gallery && remaining >= 2) {
        picked = await picker.pickMultiImage(
          maxWidth: 1920,
          imageQuality: 85,
          limit: remaining,
        );
      } else {
        final file = await picker.pickImage(
            source: source, maxWidth: 1920, imageQuality: 85);
        picked = file == null ? const [] : [file];
      }
      if (picked.isEmpty) return;
      final added = <_PickedPicture>[];
      for (final file in picked.take(remaining)) {
        final bytes = await file.readAsBytes();
        if (!mounted || epoch != session.generation) return;
        final extension =
            file.name.toLowerCase().endsWith('.png') ? 'png' : 'jpg';
        added.add((bytes: bytes, extension: extension, key: null));
      }
      if (added.isEmpty) return;
      setState(() => session.pictures.addAll(added));
    } catch (e) {
      if (mounted && epoch == session.generation) {
        showMessage(context, '暂时无法拍照：${userErrorMessage(e)}');
      }
    }
  }

  Map<String, dynamic>? _lastStudentUserQuestion() {
    final list = _sessions[_studentMode]!.messages;
    final originId = list.lastOrNull?['mentor_origin_turn_id'];
    if (originId != null) {
      for (var i = list.length - 2; i >= 0; i--) {
        if (list[i]['role'] == 'user' && list[i]['turn_id'] == originId) {
          return list[i];
        }
      }
    }
    for (var i = list.length - 1; i >= 0; i--) {
      if (list[i]['role'] == 'user') return list[i];
    }
    return null;
  }

  Future<void> _revealInMentor() async {
    final source = _lastStudentUserQuestion();
    if (source == null) return;
    final mentorSession = _sessions[_mentorMode]!;
    if (mentorSession.busy) {
      _switchMode(_mentorMode);
      return;
    }
    final questionText = (source['content'] as String? ?? '').trim();
    final sourcePictures =
        (source['pictures'] as List? ?? const []).cast<Uint8List>();
    final sourceKeys =
        (source['attachment_keys'] as List? ?? const []).cast<String>();
    _switchMode(_mentorMode);
    await _dispatchTurn(
      targetMode: _mentorMode,
      content: questionText,
      startToken: _sessions[_studentMode]!.messages.last['mentor_start_token'] as String?,
      preUploadedPictures: sourcePictures,
      preUploadedKeys: sourceKeys,
      useComposerDraft: false,
    );
  }

  Future<void> _send([String? spoken]) async {
    final session = _cur;
    if (session.busy || session.expired) return;
    if (_paperSending) return;
    if (mode == _mentorMode && _editingPaper && _paper != null && MediaQuery.sizeOf(context).width >= 860) {
      if (session.selections.isNotEmpty) { showMessage(context, '引用材料请使用普通对话'); return; }
      if (session.pictures.isNotEmpty) { showMessage(context, '修订当前产物请使用文字要求'); return; }
      await _revisePaper(_paper!, (spoken ?? input.text).trim());
      return;
    }
    if (spoken == null &&
        input.text.trim().isEmpty &&
        session.pictures.isEmpty &&
        session.retryKeys != null &&
        (session.pendingQuestion ?? '').isNotEmpty) {
      await _dispatchTurn(
        targetMode: mode,
        content: session.pendingQuestion!,
        startToken: session.retryStartToken,
        stageObservation: session.retryObservation,
        activeArtifact: session.retryActiveArtifact,
        fromStage: session.retryStage,
        preUploadedPictures: session.pendingPictures,
        preUploadedKeys: session.retryKeys,
        useComposerDraft: false,
      );
      return;
    }
    final content = (spoken ?? input.text).trim();
    if (content.isEmpty && session.pictures.isEmpty) return;
    input.clear();
    session.draftText = '';
    focus.unfocus();
    await _dispatchTurn(
      targetMode: mode,
      content: content,
      useComposerDraft: true,
    );
  }

  Future<void> _askPicked(String thread, String text, Map<String,dynamic> activeArtifact) =>
      _askStage(thread, text, null, activeArtifact: activeArtifact);

  Future<StageReply?> _askStage(String thread, String text, Map<String,dynamic>? observation,
      {Map<String,dynamic>? activeArtifact}) async {
    if (!mounted || _threadId != thread || mode != _mentorMode || _cur.busy) return null;
    if (ModalRoute.of(context)?.isCurrent == false) Navigator.of(context).pop();
    await _dispatchTurn(targetMode: _mentorMode, content: text, useComposerDraft: false,
      activeArtifact: activeArtifact,
      preUploadedKeys: const [], preUploadedPictures: const [], fromStage: true, stageObservation: observation);
    return null;
  }

  Future<void> _dispatchTurn({
    Map<String,dynamic>? activeArtifact,
    Map<String,dynamic>? stageObservation,
    bool fromStage = false,
    required String targetMode,
    required String content,
    String? startToken,
    List<Uint8List>? preUploadedPictures,
    List<String>? preUploadedKeys,
    required bool useComposerDraft,
  }) async {
    final session = _sessions[targetMode]!;
    final threadId = _threadId;
    if (threadId == null) return;
    if (session.busy || (session.expired && useComposerDraft)) return;
    final timing = ref.read(conversationLatencyProvider).start('guardian');
    session.timing = timing;
    final epoch = session.generation;
    final displayPictures = preUploadedPictures ??
        [for (final picture in session.pictures) picture.bytes];
    final uploadsImages = preUploadedKeys == null &&
        session.pictures.any((picture) => picture.key == null);
    setState(() {
      _delivery.cancel();
      session.busy = true;
      session.stages
        ..clear()
        ..add(uploadsImages ? ReplyStage.uploading : ReplyStage.preparing);
      session.error = null;
      session.pendingQuestion = content;
      session.pendingPictures = displayPictures;
      session.retryKeys = preUploadedKeys;
      session.retryStartToken = startToken;
      session.retryObservation = stageObservation;
      session.retryActiveArtifact = activeArtifact;
      session.retryStage = fromStage;
    });
    _bottom();
    try {
      final api = ref.read(apiProvider);
      final List<String> attachmentKeys;
      if (preUploadedKeys != null) {
        attachmentKeys = preUploadedKeys;
      } else {
        for (var i = 0; i < session.pictures.length; i++) {
          final picture = session.pictures[i];
          if (picture.key != null) continue;
          final key = await api.uploadGuardianExperienceImage(
              picture.bytes, picture.extension);
          if (!mounted || epoch != session.generation) return;
          session.pictures[i] =
              (bytes: picture.bytes, extension: picture.extension, key: key);
        }
        attachmentKeys = [for (final picture in session.pictures) picture.key!];
      }
      if (uploadsImages) {
        if (_threadId == threadId && mode == targetMode) _bottom(onlyIfNearBottom: true);
        setState(() => session.stages.add(ReplyStage.preparing));
      }
      final refs = [if (!fromStage) for (final s in session.selections) s.ref];
      final payload = jsonEncode([content, attachmentKeys, startToken, refs, stageObservation, activeArtifact]);
      if (session.commandPayload != payload) {
        session.commandPayload = payload;
        session.commandId = null;
      }
      final response = await timing.request(() => api.guardianExperienceTurn(
            content: content,
            stateToken: useComposerDraft ? (targetMode == _studentMode ? session.stateToken : null) : startToken,
            threadId: targetMode == _mentorMode ? threadId : null,
            commandId: session.commandId ??= DateTime.now().microsecondsSinceEpoch.toString(),
            attachmentKeys: attachmentKeys,
            materialRefs: refs, stageObservation: stageObservation,
            activeArtifact: activeArtifact,
            mode: targetMode,
            onStage: (stage) {
              final nextStage = ReplyStage.fromWire(stage);
              if (mounted &&
                  epoch == session.generation &&
                  identical(session.timing, timing) &&
                  session.busy &&
                  nextStage != null &&
                  session.stages.last != nextStage) {
                if (_threadId == threadId && mode == targetMode) _bottom(onlyIfNearBottom: true);
                setState(() => session.stages.add(nextStage));
              }
            },
          ));
      if (!mounted || epoch != session.generation) return;
      if (_threadId == threadId && mode == targetMode) _bottom(onlyIfNearBottom: true);
      setState(() {
        session.messages.add({
          'role': 'user',
          'turn_id': response['turn_id'],
          'content': content,
          'pictures': displayPictures,
          'attachment_keys': attachmentKeys,
        });
        session.messages.add({
          'role': 'assistant',
          'source_prompt': content,
          'source_keys': attachmentKeys,
          ...response,
        });
        if (!fromStage) session.selections = const [];
        session.stateToken = response['state_token'] as String?;
        if (useComposerDraft) {
          session.pictures.clear();
          if (_threadId == threadId && mode == targetMode) input.clear();
        }
        session.commandId = null;
        session.retryKeys = null;
        session.retryStartToken = null;
        session.retryObservation = null;
        session.retryActiveArtifact = null;
        session.retryStage = false;
        session.expired = false;
        session.pendingPictures = const [];
      });
      timing.finish('success');
    } catch (e) {
      timing.fail(e);
      if (!mounted || epoch != session.generation) return;
      if (_threadId == threadId && mode == targetMode) _bottom(onlyIfNearBottom: true);
      final detailCode = e is DioException &&
              e.response?.data is Map &&
              (e.response!.data as Map)['detail'] is Map
          ? ((e.response!.data as Map)['detail'] as Map)['code']
          : null;
      setState(() {
        if (useComposerDraft) {
          session.draftText = content;
          if (_threadId == threadId && mode == targetMode) input.text = content;
        }
        session.expired = detailCode == 'experience_expired';
        if (session.expired) {
          session.error = '本轮对话已过期，请重新开始。';
        } else if (detailCode == 'mentor_rate_limited') {
          session.error = '导师深度解析请求较频繁，请稍后再试或切换学生视角体验。';
        } else {
          session.error = (session.selections.isEmpty ? null : materialError(e)) ?? '这次没能发送成功，请重试。';
        }
      });
    } finally {
      if (mounted && epoch == session.generation) {
        setState(() {
          session.busy = false;
          if (session.error == null) {
            session.pendingQuestion = null;
          }
        });
        _scheduleDelivery();
      }
    }
  }

  ArtifactRef? _paper;
  bool _editingPaper = true;
  bool _paperSending = false;
  int _paperEpoch = 0;
  String? _paperSignature, _paperCommand;
  int? _baseRevision, _baseVersion;
  Future<void> _revisePaper(ArtifactRef paper, String instruction) async {
    final thread = _threadId;
    if (_paperSending || thread == null || instruction.isEmpty) return;
    final signature = jsonEncode([thread,paper.id,paper.version,instruction]);
    final api = ref.read(apiProvider);
    setState(() => _paperSending = true);
    try {
      final courseware = paper.type == ArtifactType.courseware;
      if (_paperSignature != signature) {
        final view = courseware ? await api.getMentorCourseware(paper.id) :
            await api.educationDocument(paper.id);
        if (!mounted || thread != _threadId || !identical(paper, _paper)) return;
        final version = view['active_version'] ?? view['version'] ?? view['current_version']?['version_no'];
        if (version is! int || (paper.version != null && paper.version != version)) {
          showMessage(context, '请打开当前版本后再修订');
          return;
        }
        _baseVersion = version;
        _baseRevision = view['state_revision'] as int;
        _paperCommand = DateTime.now().microsecondsSinceEpoch.toString();
        _paperSignature = signature;
      }
      await api.reviseConversationArtifact(thread:thread, id:paper.id, courseware:courseware,
        selectedVersion:paper.version, commandId:_paperCommand!, instruction:instruction,
        revision:_baseRevision!, version:_baseVersion!);
      if (!mounted || thread != _threadId || !identical(paper, _paper)) return;
      final history = await api.conversationMessages(thread);
      if (!mounted || thread != _threadId || !identical(paper, _paper)) return;
      setState(() {
        _paper = ArtifactRef(paper.id,paper.type,null);
        _paperEpoch++;
        _paperSignature = null;
        if (input.text.trim() == instruction) { input.clear(); _cur.draftText = ''; }
        _sessions[_mentorMode]!.messages
          ..clear()..addAll((history['items'] as List).whereType<Map>().where((m) => m['mode'] == _mentorMode)
              .map((m) => Map<String,dynamic>.from(m)));
      });
      _scheduleDelivery();
    } catch (e) {
      if (e is DioException && e.response?.statusCode == 409) _paperSignature = null;
      if (mounted && thread == _threadId) showMessage(context,'修订未完成，请刷新版本后重试');
    } finally {
      if (mounted) setState(() => _paperSending = false);
    }
  }

  void _openResource(ArtifactRef resource) {
    if (MediaQuery.sizeOf(context).width >= 860) {
      setState(() { _paper = resource; _editingPaper = true; });
    } else {
      Navigator.push(context, MaterialPageRoute(builder: (_) =>
        artifactDestination(ArtifactRole.guardian, resource, threadId: _threadId, onAsk: _askStage, onPickedAsk: _askPicked)));
    }
  }

  Widget _photo(Uint8List bytes, int count, int index, Future<Uint8List> Function(int) load) =>
    GestureDetector(onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) =>
      ChatImageViewer(imageCount: count, initialIndex: index, loadImage: load))),
      child: Image.memory(bytes, width: 160, height: 160, cacheWidth: 320, fit: BoxFit.cover));

  Widget _modeChip({
    required String value,
    required String label,
    required IconData icon,
  }) {
    final selected = mode == value;
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      button: true,
      selected: selected,
      child: InkWell(
        key: ValueKey('mode-$value'),
        borderRadius: BorderRadius.circular(999),
        onTap: () => _switchMode(value),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(
            color: selected ? scheme.primaryContainer : Colors.transparent,
            borderRadius: BorderRadius.circular(999),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(icon,
                size: 15,
                color: selected ? scheme.onPrimaryContainer : Colors.blueGrey),
            const SizedBox(width: 4),
            Text(label,
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                  color: selected ? scheme.onPrimaryContainer : Colors.blueGrey,
                )),
          ]),
        ),
      ),
    );
  }

  bool get _canRevealInMentor {
    if (mode != _studentMode) return false;
    final session = _sessions[_studentMode]!;
    if (session.busy || session.messages.isEmpty) return false;
    final last = session.messages.last;
    if (last['role'] != 'assistant') return false;
    final act = last['act'] as String?;
    return act != 'safety' &&
        act != 'unavailable' &&
        _lastStudentUserQuestion() != null;
  }

  @override
  Widget build(BuildContext context) {
    final session = _cur;
    final isMentor = mode == _mentorMode;
    if (!widget.active && _loading) return const SizedBox.shrink();
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (_threadError != null) return Center(child: TextButton(onPressed: () => _openThread(), child: Text(_threadError!)));
    final chat = Column(children: [
      Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 2),
          child: Wrap(
            alignment: WrapAlignment.center,
            spacing: 12,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
            Container(
              padding: const EdgeInsets.all(2),
              decoration: BoxDecoration(
                color: const Color(0xfff1f5f9),
                borderRadius: BorderRadius.circular(22),
              ),
              child: Wrap(alignment: WrapAlignment.center, children: [
                _modeChip(
                  value: _studentMode,
                  label: '体验孩子怎么学',
                  icon: Icons.school_outlined,
                ),
                _modeChip(
                  value: _mentorMode,
                  label: '看导师怎么讲',
                  icon: Icons.auto_awesome_outlined,
                ),
              ]),
            ),
            Row(mainAxisSize: MainAxisSize.min, children: [
            if (isMentor)
              IconButton(tooltip: '任务', icon: const Icon(Icons.schedule), onPressed: () => _tasks()),
            if (isMentor && _threadId != null)
              IconButton(tooltip: '关联学生', icon: const Icon(Icons.person_search_outlined),
                onPressed: session.busy ? null : () async {
                  try { await showWardContext(context, ref.read(apiProvider), _threadId!); }
                  catch (_) { if (context.mounted) showMessage(context, '学生关联或学情读取失败，请重试'); }
                }),
            if (_threadId != null)
              IconButton(tooltip: '实时对谈', icon: const Icon(Icons.graphic_eq),
                onPressed: session.busy ? null : () async {
                  final id = _threadId!;
                  final api = LiveTalkApi(ref.read(apiProvider), id);
                  await Navigator.push(context, MaterialPageRoute(builder: (_) => LiveTalkPage(api: api)));
                  if (mounted && id == _threadId) await _openThread(id);
                }),
            IconButton(tooltip: '历史对话', icon: const Icon(Icons.forum_outlined), onPressed: _pickThread),
            IconButton(tooltip:'我的资源库',icon:const Icon(Icons.folder_outlined),
              onPressed:()=>Navigator.of(context).push(MaterialPageRoute<void>(builder:(_)=>const CoursewareLibraryPage()))),
            if (session.messages.isNotEmpty ||
                session.busy ||
                session.error != null)
              IconButton(
                  tooltip: '重新开始问答',
                  onPressed: _clear,
                  icon: const Icon(Icons.add_comment_outlined)),
            ]),
          ])),
      Expanded(
          child: ListView(
              controller: scroll,
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
              children: [
            if (session.messages.isEmpty &&
                !session.busy &&
                session.error == null) ...[
              const SizedBox(height: 24),
              Text(
                  isMentor
                      ? '说说你想做什么，或拍张照片开始。'
                      : '拍一道题，或说出题目，看看 AI 怎么一步步引导孩子。',
                  style: Theme.of(context).textTheme.titleLarge),
              if (!keyboard && session.pictures.isEmpty) ...[
                const SizedBox(height: 14),
                if (isMentor)
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      ActionChip(
                        label: const Text('用一道示例题'),
                        onPressed: session.expired
                            ? null
                            : () => _send(_exampleQuestion),
                      ),
                      for (final starter in _mentorStarters)
                        ActionChip(
                          label: Text(starter.label),
                          onPressed: session.expired
                              ? null
                              : () {
                                  setState(() {
                                    keyboard = true;
                                    session.draftText = starter.prompt;
                                    input.value = TextEditingValue(
                                      text: starter.prompt,
                                      selection: TextSelection.collapsed(
                                        offset: starter.prompt.length,
                                      ),
                                    );
                                  });
                                  focus.requestFocus();
                                },
                        ),
                    ],
                  )
                else
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton(
                      onPressed: session.expired
                          ? null
                          : () => _send(_exampleQuestion),
                      child: const Text('用一道示例题'),
                    ),
                  ),
              ],
            ],
            for (var index = 0; index < session.messages.length; index++)
              _message(session.messages[index], index),
            if (session.busy || session.error != null)
              _message({
                'role': 'user',
                'content': session.pendingQuestion ?? input.text,
                'pictures': session.pendingPictures.isNotEmpty
                    ? session.pendingPictures
                    : [for (final picture in session.pictures) picture.bytes]
              }, session.messages.length),
            if (session.busy && widget.active)
              ReplyProgress(
                key: ObjectKey(session),
                stages: session.stages,
                onRevealed: () => _bottom(onlyIfNearBottom: true),
              ),
            if (session.error != null)
              Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Row(children: [
                    Expanded(
                        child: Text(session.error!,
                            style: TextStyle(
                                color: Theme.of(context).colorScheme.error))),
                    TextButton(
                        onPressed: session.expired ? _clear : () => _send(),
                        child: Text(session.expired ? '重新开始' : '重试')),
                  ])),
            if (_canRevealInMentor)
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: _revealInMentor,
                    child: const Text('看这道题的完整讲解'),
                  ),
                ),
              ),
          ])),
      if (mode == _mentorMode)
        MaterialBar(api: ref.read(apiProvider), value: session.selections,
            onChanged: session.busy ? null : (items) => setState(() => session.selections = items)),
      if (session.pictures.isNotEmpty && !session.busy)
        SizedBox(
            height: 90,
            child: ListView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 16),
                children: [
                  for (var i = 0; i < session.pictures.length; i++)
                    Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: Stack(children: [
                          ClipRRect(
                              borderRadius: BorderRadius.circular(10),
                              child: Image.memory(session.pictures[i].bytes,
                                  width: 80, height: 80, fit: BoxFit.cover)),
                          if (i > 0)
                            Positioned(left: 0, bottom: 0, child: IconButton.filledTonal(
                              tooltip: '前移一页', icon: const Icon(Icons.arrow_back, size: 16),
                              onPressed: session.busy ? null : () => setState(() {
                                final moved = session.pictures.removeAt(i);
                                session.pictures.insert(i - 1, moved);
                              }))),
                          Positioned(
                              right: 0,
                              top: 0,
                              child: IconButton.filledTonal(
                                  tooltip: '移除照片',
                                  onPressed: session.busy
                                      ? null
                                      : () => setState(
                                          () => session.pictures.removeAt(i)),
                                  icon: const Icon(Icons.close, size: 16)))
                        ])),
                ])),
      Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
          child: keyboard
              ? Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  IconButton(
                      tooltip: '切换语音',
                      onPressed: session.busy
                          ? null
                          : () {
                              focus.unfocus();
                              setState(() => keyboard = false);
                            },
                      icon: const Icon(Icons.mic_none)),
                  Expanded(
                      child: TextField(
                          controller: input,
                          focusNode: focus,
                          enabled: !session.busy && !session.expired,
                          minLines: 1,
                          maxLines: 4,
                          maxLength: 2400,
                          onChanged: (val) => session.draftText = val,
                          textInputAction: TextInputAction.newline,
                          decoration: InputDecoration(
                              hintText:
                                  isMentor ? '输入备课、批改、出题或创作需求' : '输入你的问题',
                              counterText: '',
                              isDense: true))),
                  IconButton(
                      tooltip: '拍照',
                      onPressed: session.busy ||
                              session.expired ||
                              session.pictures.length >= 8
                          ? null
                          : _pick,
                      icon: const Icon(Icons.camera_alt_outlined)),
                  IconButton.filled(
                      tooltip: '发送问题',
                      onPressed:
                          session.busy || session.expired ? null : () => _send(),
                      icon: const Icon(Icons.arrow_upward, size: 20)),
                ])
              : !widget.active
                  ? const SizedBox(height: 52)
                  : VoiceComposer(
                      baseUrl: apiBaseUrl,
                      tokens: ref.read(tokenStorageProvider),
                      telemetry: ref.read(telemetryProvider),
                      enabled:
                          widget.active && !session.busy && !session.expired,
                      onVoiceFinal: _send,
                      onPickImage: _pick,
                      helperText: session.pictures.isEmpty
                          ? '轻点打字 · 按住说话'
                          : '轻点打字，或按住说说想做什么',
                      onTap: () {
                        setState(() => keyboard = true);
                        focus.requestFocus();
                      })),
      if (session.pictures.isNotEmpty && !keyboard)
        TextButton(
            onPressed: session.busy || session.expired ? null : () => _send(),
            child: const Text('发送照片')),
    ]);
    final paper = _paper;
    if (paper == null || MediaQuery.sizeOf(context).width < 860) return chat;
    return Row(children: [
      Expanded(child: chat),
      const VerticalDivider(width: 1),
      Expanded(child: Column(children: [
        Row(children: [
          Expanded(child: SegmentedButton<bool>(
            segments: const [
              ButtonSegment(value: true, label: Text('修订当前产物')),
              ButtonSegment(value: false, label: Text('普通对话')),
            ], selected: {_editingPaper},
            onSelectionChanged: (value) => setState(() => _editingPaper = value.first))),
          IconButton(tooltip: '关闭资源', icon: const Icon(Icons.close),
            onPressed: () => setState(() => _paper = null)),
        ]),
        Expanded(child: KeyedSubtree(key: ValueKey('${paper.id}/${paper.version}/$_paperEpoch'),
          child: artifactDestination(ArtifactRole.guardian, paper, threadId: _threadId, onAsk: _askStage, onPickedAsk: _askPicked))),

      ])),
    ]);
  }

  Widget _verificationBadge(Map<String, dynamic> verification) {
    final status = verification['status'] as String?;
    final confidence = verification['confidence'] as String?;
    final needsConfirm = verification['needs_condition_confirmation'] == true;
    final verified = verification['draft_reviewed'] == true && !needsConfirm &&
        status == 'ready' &&
        (confidence == 'high' || confidence == 'medium');
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(
          color: verified ? const Color(0xffecfdf5) : const Color(0xfffffbeb),
          borderRadius: BorderRadius.circular(8),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(
            verified ? Icons.verified_outlined : Icons.info_outline,
            size: 14,
            color: verified ? brandPrimary : const Color(0xffb45309),
          ),
          const SizedBox(width: 6),
          Flexible(
            child: Text(
              verified ? '解析已复核' : '导师视角 · 思路参考（建议核对原题条件）',
              style: TextStyle(
                fontSize: 12,
                color: verified
                    ? brandPrimary
                    : const Color(0xffb45309),
              ),
            ),
          ),
        ]),
      ),
    );
  }

  Widget _message(Map<String, dynamic> message, int index) {
    final mine = message['role'] == 'user';
    final text = message['content'] as String? ?? '';
    return Align(
        alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
            key: ValueKey('experience-message-$mode-$index'),
            constraints: BoxConstraints(
                maxWidth: MediaQuery.sizeOf(context).width * (mine ? 0.78 : 1)),
            margin: const EdgeInsets.only(top: 16),
            padding: mine
                ? const EdgeInsets.all(14)
                : const EdgeInsets.symmetric(vertical: 8),
            decoration: mine
                ? BoxDecoration(
                    color: const Color(0xffe8eef8),
                    borderRadius: BorderRadius.circular(14))
                : null,
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (!mine && message['verification'] is Map)
                _verificationBadge(
                    Map<String, dynamic>.from(message['verification'] as Map)),
              if (message['pictures'] case final List pictures)
                for (var i = 0; i < pictures.length; i++)
                  if (pictures[i] case final Uint8List bytes)
                    _photo(bytes, pictures.length, i, (index) async => pictures[index] as Uint8List),
              if (mine && message['pictures'] == null && message['message_id'] is String)
                for (var i = 0; i < (message['attachment_keys'] as List? ?? const []).length; i++)
                  FutureBuilder<Uint8List>(
                    future: (message['photo-$i'] ??= ref.read(apiProvider)
                      .conversationImage(_threadId!, message['message_id'] as String, i)) as Future<Uint8List>,
                    builder: (_, snapshot) => snapshot.hasData
                      ? _photo(snapshot.data!, (message['attachment_keys'] as List).length, i,
                          (index) => ref.read(apiProvider).conversationImage(_threadId!, message['message_id'], index))
                      : Text(snapshot.hasError ? '题图加载失败' : '正在加载题图'),
                  ),
              if (message['task_proposal'] case final Map<String, dynamic> preview)
                TextButton(onPressed: () => _tasks(preview), child: const Text('查看任务提案')),
              if (text.isNotEmpty)
                if (message['role'] == 'assistant')
                  Semantics(
                    onLongPressHint: '复制回复',
                    child: GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      onLongPress: () async {
                        try {
                          await Clipboard.setData(ClipboardData(text: text));
                          if (mounted) showMessage(context, '回复已复制');
                        } on PlatformException {
                          if (mounted) showMessage(context, '复制失败，请重试');
                        }
                      },
                      child: ChatMarkdownBody(text: text),
                    ),
                  )
                else
                  ChatMarkdownBody(text: text),
              if (message['role'] == 'assistant' && _threadId != null && message['message_id'] is String)
                Builder(builder: (context) {
                  final id = message['message_id'] as String;
                  final done = _reported.contains(id) || message['reported'] == true;
                  final busy = _reporting.contains(id);
                  return TextButton.icon(
                    onPressed: done || busy ? null : () => _reportAnswer(_threadId!, id),
                    icon: Icon(done ? Icons.check : Icons.flag_outlined, size: 16),
                    label: Text(done ? '已标错' : busy ? '提交中…' : '标错'),
                  );
                }),
              if (!mine &&
                  message['media'] is List &&
                  (message['media'] as List).isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: ChatMediaGallery(media: message['media']),
                ),
              if (!mine &&
                  message['artifacts'] is List &&
                  (message['artifacts'] as List).isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: [
                      for (final item
                          in (message['artifacts'] as List).whereType<Map>())
                        if (ArtifactRef.parse(item) case final resource?)
                          OutlinedButton.icon(
                            onPressed: () => _openResource(resource),
                            icon: Icon(switch (resource.type) {
                              ArtifactType.courseware => Icons.slideshow,
                              ArtifactType.grading => Icons.fact_check_outlined,
                              ArtifactType.lesson => Icons.menu_book_outlined,
                              _ => Icons.image_outlined,
                            }, size: 16),
                            label: Text([
                              '打开${resource.type?.label ?? "资源"}${item["title"] is String && item["title"].isNotEmpty ? "：${item["title"]}" : ""}',
                              if (resource.version != null) 'v${resource.version}',
                              if (deliveryLabels[item['delivery_status']] case final String status) status,
                              if (verificationLabels[item['verification_status']] case final String status) status,
                            ].join(' · ')),
                          ),
                    ],
                  ),
                )
              else if (!mine && message['artifact_id'] is String)
                if (ArtifactRef.parse(message) case final resource?)
                  TextButton(onPressed: () => _openResource(resource),
                    child: Text('打开${resource.type?.label ?? "资源"}')),
              if (message['visual'] is Map)
                Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: VisualBlock(
                        visual: Map<String, dynamic>.from(
                            message['visual'] as Map))),
              for (final lesson in message['lessons'] as List? ?? const [])
                Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: PronunciationLessonCard(
                        lesson: Map<String, dynamic>.from(lesson as Map),
                        playback: playback,
                        loadSpeech:
                            ref.read(apiProvider).guardianExperienceSpeech)),
              if (!mine &&
                  mode == _mentorMode &&
                  message['recommend_courseware'] == true)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: FilledButton.tonalIcon(
                    onPressed: () {
                      Navigator.of(context).push(
                        MaterialPageRoute<void>(
                          builder: (_) => GuardianCoursewarePage(
                            threadId: _threadId, onAsk: _askStage, onPickedAsk: _askPicked,
                            sourceMessageId: message['message_id'] as String?,
                            initialCoursewareId: message['courseware_id'] as String?,
                            onCreated: (id) { if(mounted) setState(()=>message['courseware_id']=id); },
                            promptText:
                                (message['courseware_prompt'] as String?) ??
                                    (message['source_prompt'] as String?) ??
                                    text,
                            attachmentKeys:
                                ((message['source_keys'] as List?) ?? const [])
                                    .cast<String>(),
                          ),
                        ),
                      );
                    },
                    icon: const Icon(Icons.auto_awesome, size: 16),
                    label: Text(message['courseware_id']==null?'生成深度课件':'打开深度课件'),
                  ),
                ),
            ])));
  }
}
