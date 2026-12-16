import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:dio/dio.dart';
import '../core/api_client.dart';

String? materialError(Object error) {
  if (error is! DioException) return null;
  switch (error.response?.statusCode) {
    case 404:
      return '材料不可用，请重新选择';
    case 409:
      return '版本或对话已变更，请重新选择后发送';
    case 422:
      return '请检查引用的版本、片段和材料长度';
    default:
      return null;
  }
}

typedef MaterialSelection = ({String label, Map<String, dynamic> ref});

class MaterialBar extends StatelessWidget {
  const MaterialBar(
      {super.key,
      required this.api,
      required this.value,
      required this.onChanged});
  final ApiClient api;
  final List<MaterialSelection> value;
  final ValueChanged<List<MaterialSelection>>? onChanged;

  @override
  Widget build(BuildContext context) => SizedBox(
      height: 40,
      child: ListView(
        scrollDirection: Axis.horizontal,
        children: [
          TextButton.icon(
              icon: const Icon(Icons.bookmarks_outlined, size: 16),
              label: const Text('引用材料'),
              onPressed: onChanged == null || value.length >= 12
                  ? null
                  : () async {
                      final selection =
                          await showModalBottomSheet<MaterialSelection>(
                              context: context,
                              builder: (_) => _Picker(api: api));
                      if (selection != null &&
                          context.mounted &&
                          !value.any((s) => mapEquals(s.ref, selection.ref))) {
                        onChanged?.call([...value, selection]);
                      }
                    }),
          for (final item in value)
            InputChip(
                deleteIcon: const Icon(Icons.cancel),
                label: Text(item.label),
                onDeleted: onChanged == null
                    ? null
                    : () => onChanged?.call([...value]..remove(item))),
        ],
      ));
}

class _Picker extends StatefulWidget {
  const _Picker({required this.api});
  final ApiClient api;
  @override
  State<_Picker> createState() => _PickerState();
}

class _PickerState extends State<_Picker> {
  void load(Future<Map<String, dynamic>> next) {
    setState(() {
      result = next;
    });
  }

  late Future<Map<String, dynamic>> library = widget.api.listSavedCourseware();
  late Future<Map<String, dynamic>> result = library;

  void more(Map<String, dynamic> current) {
    final cursor = current['next_cursor'] as String;
    final next = widget.api.listSavedCourseware(cursor).then((page) {
      final items = {
        for (final item in [...current['items'], ...page['items']])
          item['artifact_id']: item,
      };
      return <String, dynamic>{
        ...page,
        'items': items.values.toList(),
        if (page['next_cursor'] == cursor) 'next_cursor': null,
      };
    });
    library = next;
    load(next);
  }

  @override
  Widget build(BuildContext context) => SafeArea(
          child: FutureBuilder<Map<String, dynamic>>(
        future: result,
        builder: (context, state) {
          if (state.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (state.hasError) return const Center(child: Text('材料不可用，请重新选择'));
          final data = state.data!;
          if (data['items'] != null) {
            final items = data['items'] as List;
            return ListView(children: [
              const ListTile(title: Text('引用已保存的材料')),
              if (items.isEmpty) const ListTile(title: Text('当前页暂无可引用的材料')),
              for (final row in items)
                ListTile(
                    title: Text(row['title']),
                    onTap: () =>
                        load(widget.api.materialOptions(row['artifact_id']))),
              if (data['next_cursor'] != null)
                TextButton(
                    onPressed: () => more(data), child: const Text('下一页')),
            ]);
          }
          Widget option(String label, Map raw) => ListTile(
              title: Text(label),
              onTap: () {
                final selection = (
                  label:
                      "${data['title']} · v${data['version']} · ${label.characters.take(16)}",
                  ref: Map<String, dynamic>.from(raw)
                );
                Navigator.pop(context, selection);
              });
          return ListView(children: [
            ListTile(
                title: Text(data['title']),
                leading: BackButton(onPressed: () => load(library)),
                trailing: DropdownButton<int>(
                    value: data['version'],
                    items: [
                      for (final v in {...data['versions'], data['version']})
                        DropdownMenuItem<int>(value: v, child: Text('v$v'))
                    ],
                    onChanged: (v) => load(
                        widget.api.materialOptions(data['ref']['ref_id'], v)))),
            if (data['parts'].isNotEmpty) option('全文', data['ref']),
            for (final part in data['parts'])
              option(part['preview'], part['ref']),
            for (final image in data['images'])
              option("原图 ${image['page']}", image['ref']),
          ]);
        },
      ));
}

class MaterialSources extends StatelessWidget {
  const MaterialSources(
      {super.key,
      required this.api,
      required this.id,
      required this.version,
      this.sources});
  final ApiClient api;
  final String id;
  final int version;
  final List<Map<String, dynamic>>? sources;

  @override
  Widget build(BuildContext context) => IconButton(
      tooltip: '查看来源',
      icon: const Icon(Icons.link),
      onPressed: () {
        final requests = <(String, int?), Future<Map<String, dynamic>>>{};
        Future<Map<String, dynamic>> read(String id, int? version) => requests
            .putIfAbsent((id, version), () => api.materialOptions(id, version));
        final root = sources == null
            ? read(id, version)
            : Future<Map<String, dynamic>>.value({'sources': sources});
        showModalBottomSheet<void>(
            context: context,
            builder: (_) => FutureBuilder<Map<String, dynamic>>(
                future: root,
                builder: (context, state) {
                  if (state.hasError) return const Center(child: Text('材料不可用'));
                  if (!state.hasData) {
                    return const Center(child: CircularProgressIndicator());
                  }
                  final sources = state.data!['sources'] as List? ?? [];
                  return SafeArea(
                      child: ListView(children: [
                    if (sources.isEmpty) const ListTile(title: Text('没有记录来源')),
                    for (final source in sources)
                      FutureBuilder<Map<String, dynamic>>(
                          future: read(
                              source['ref_id'],
                              source['ref_type'] == 'artifact'
                                  ? source['version']
                                  : null),
                          builder: (_, original) {
                            if (original.hasError) {
                              return const ListTile(title: Text('材料不可用'));
                            }
                            if (!original.hasData) {
                              return const LinearProgressIndicator();
                            }
                            final info = original.data!;
                            final image = source['ref_type'] == 'attachment';
                            final matches =
                                (info[image ? 'images' : 'parts'] as List)
                                    .where((item) =>
                                        item['ref']['version'] ==
                                            source['version'] &&
                                        (source['anchor_id'] == null
                                            ? item['is_paragraph'] != true
                                            : item['ref']['anchor_id'] ==
                                                source['anchor_id']));
                            if (matches.isEmpty) {
                              return const ListTile(title: Text('材料不可用'));
                            }
                            return ListTile(
                                title: Text(image
                                    ? info['title']
                                    : "${info['title']} · v${info['version']}"),
                                subtitle: Text(matches
                                    .map((item) => image
                                        ? "原图 ${item['page']}"
                                        : item['preview'])
                                    .join('\n')));
                          }),
                  ]));
                }));
      });
}
