import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../providers.dart';
import '../../core/api/models/artifact_ref.dart';
import '../artifact_destination.dart';

class CoursewareLibraryPage extends ConsumerStatefulWidget {
  const CoursewareLibraryPage({super.key});
  @override
  ConsumerState<CoursewareLibraryPage> createState() => _LibraryState();
}

class _LibraryState extends ConsumerState<CoursewareLibraryPage> {
  List<Map<String, dynamic>> rows = [];
  String? next, error, type;
  bool busy = false;
  final thumbnails = <String, Uint8List>{};
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load({bool more = false}) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final data = await ref
          .read(apiProvider)
          .listSavedCourseware(more ? next : null, type);
      if (!mounted) return;
      final incoming = List<Map<String, dynamic>>.from(data['items'] as List);
      if (!more) thumbnails.clear();
      for (final row in incoming) {
        final id = ArtifactRef.parse(row)?.id;
        final encoded = row['thumbnail'];
        if (id != null && encoded is String) {
          try {
            thumbnails[id] = base64Decode(encoded);
          } on FormatException {
            thumbnails.remove(id);
          }
        }
      }
      setState(() {
        rows = [if (more) ...rows, ...incoming];
        next = data['next_cursor'] as String?;
      });
    } catch (_) {
      if (mounted) setState(() => error = '读取失败，请重试');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> edit(Map<String, dynamic> row, String action) async {
    String title = (row['title'] as String? ?? '').trim();
    final rename = action == 'rename';
    final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
                title: Text(rename ? '重命名资源' : '删除这份资源？'),
                content: rename
                    ? TextFormField(
                        initialValue: title,
                        maxLength: 80,
                        onChanged: (v) => title = v.trim())
                    : Text(title),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(ctx),
                      child: const Text('取消')),
                  TextButton(
                      onPressed: () => Navigator.pop(ctx, true),
                      child: Text(rename ? '保存' : '删除'))
                ]));
    if (ok != true || !mounted || (rename && title.isEmpty)) return;
    try {
      if (ArtifactRef.parse(row)?.type != ArtifactType.courseware) {
        await ref.read(apiProvider).manageDocument(row['artifact_id'] as String,
            action, row['state_revision'] as int, title);
      } else {
        await ref.read(apiProvider).changeSavedCourseware(
            row['courseware_id'] as String,
            action,
            row['state_revision'] as int,
            title: rename ? title : null);
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('操作失败，请刷新重试')));
      }
    }
    if (mounted) await load();
  }

  Widget menuFor(Map<String, dynamic> row) => PopupMenuButton<String>(
      onSelected: (v) => edit(row, v),
      itemBuilder: (_) => const [
            PopupMenuItem(value: 'rename', child: Text('重命名')),
            PopupMenuItem(value: 'delete', child: Text('删除'))
          ]);

  bool _titleFromQuestion(Map<String, dynamic> row) {
    final title = (row['title'] as String? ?? '').trim();
    final question = row['question_text'] as String? ?? '';
    return title.isNotEmpty && (title == question ||
        (title.runes.length == 80 && question.startsWith(title)));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
      appBar: AppBar(title: const Text('我的资源库')),
      body: RefreshIndicator(
          onRefresh: load,
          child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              children: [
                Wrap(children: [
                  for (final entry in const {
                    'all': '全部',
                    'interactive_courseware': '课件',
                    'grading_report': '批改诊断',
                    'lesson_pack': '备课包',
                    'creative_work': '图解与创作'
                  }.entries)
                    ChoiceChip(
                        label: Text(entry.value),
                        selected: (type ?? 'all') == entry.key,
                        onSelected: busy
                            ? null
                            : (_) {
                                setState(() {
                                  type = entry.key == 'all' ? null : entry.key;
                                  rows = [];
                                  next = null;
                                });
                                load();
                              }),
                ]),
                if (busy) const LinearProgressIndicator(),
                if (error != null)
                  TextButton(onPressed: load, child: Text(error!)),
                if (!busy && error == null && rows.isEmpty)
                  const ListTile(title: Text('还没有保存的资源')),
                for (final r in rows)
                  if (ArtifactRef.parse(r)?.type != ArtifactType.courseware)
                    ListTile(
                        title: Text(r['title'] as String? ?? '教学资源'),
                        subtitle:
                            Text(ArtifactRef.parse(r)?.type?.label ?? '未知资源'),
                        trailing: menuFor(r),
                        onTap: ArtifactRef.parse(r) == null
                            ? null
                            : () async {
                                await Navigator.push(
                                    context,
                                    MaterialPageRoute(
                                        builder: (_) => artifactDestination(
                                            ArtifactRole.guardian,
                                            ArtifactRef.parse(r)!)));
                                if (mounted) await load();
                              })
                  else
                    ListTile(
                        leading: switch (thumbnails[ArtifactRef.parse(r)?.id]) {
                          final bytes? => Image.memory(bytes,
                              width: 48,
                              height: 48,
                              cacheWidth: 96,
                              fit: BoxFit.cover),
                          null => null,
                        },
                        title: Text(
                            (_titleFromQuestion(r)
                                ? r['question_text']
                                : r['title']) as String? ?? '教学资源',
                            maxLines: 3,
                            overflow: TextOverflow.ellipsis),
                        subtitle: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (r['question_text'] is String &&
                                  !_titleFromQuestion(r))
                                Text(r['question_text'] as String,
                                    maxLines: 3,
                                    overflow: TextOverflow.ellipsis),
                              Text([
                                if (r['subject'] != null &&
                                    r['subject'] != 'general')
                                  r['subject'],
                                (r['updated_at'] as String).split('T').first
                              ].join(' · ')),
                            ]),
                        onTap: () async {
                          await Navigator.push(
                              context,
                              MaterialPageRoute<void>(
                                  builder: (_) => artifactDestination(
                                      ArtifactRole.guardian,
                                      ArtifactRef.parse(r)!)));
                          if (mounted) await load();
                        },
                        trailing: menuFor(r)),
                if (next != null)
                  TextButton(
                      onPressed: busy ? null : () => load(more: true),
                      child: const Text('加载更多'))
              ])));
}
