import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../core/api/models/courseware_problem.dart';
import '../../providers.dart';
import '../../shared/renderers/chat_markdown.dart';

class CoursewareProblemCard extends StatelessWidget {
  const CoursewareProblemCard(this.problem,
      {super.key, this.comparing = false});
  final CoursewareProblem problem;
  final bool comparing;

  @override
  Widget build(BuildContext context) {
    final body =
        Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (problem.stem.isNotEmpty) ChatMarkdownBody(text: problem.stem),
      for (final question in problem.questions)
        ChatMarkdownBody(text: question),
      if (problem.photoCount > 0)
        _Photos(
            key: ValueKey((problem.id, problem.version, problem.photoCount)),
            problem: problem),
    ]);
    return Card(
        child: comparing
            ? Padding(padding: const EdgeInsets.all(12), child: body)
            : ExpansionTile(
                initiallyExpanded: true,
                title: const Text('原题对照'),
                childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                children: [body]));
  }
}

class _Photos extends ConsumerStatefulWidget {
  const _Photos({super.key, required this.problem});
  final CoursewareProblem problem;
  @override
  ConsumerState<_Photos> createState() => _PhotosState();
}

class _PhotosState extends ConsumerState<_Photos> {
  late final photos =
      ref.read(apiProvider).savedCoursewarePhotos(widget.problem.id);
  static const unavailable = Text('原题图片暂不可用或已过期。');
  Widget photo(String data) {
    try {
      final bytes = base64Decode(data);
      if (bytes.isEmpty) return unavailable;
      return InteractiveViewer(
          child:
              Image.memory(bytes, errorBuilder: (_, __, ___) => unavailable));
    } on FormatException {
      return unavailable;
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<List<String>>(
      future: photos,
      builder: (_, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const LinearProgressIndicator();
        }
        final images = snapshot.data ?? const [];
        return Column(children: [
          for (final image in images) photo(image),
          if (images.length < widget.problem.photoCount) unavailable,
        ]);
      });
}
