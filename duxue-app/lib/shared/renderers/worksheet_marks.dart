import 'dart:typed_data';
import 'package:flutter/material.dart';

class WorksheetMark {
  const WorksheetMark(
      this.status, this.label, this.detail, this.anchor, this.badge);
  final String status, label, detail;
  final List<double>? anchor;
  final int? badge;

  static List<double>? point(Object? raw) {
    if (raw is! List ||
        raw.length != 2 ||
        !raw.every((v) => v is num && v >= 0 && v <= 1)) {
      return null;
    }
    return raw.cast<num>().map((v) => v.toDouble()).toList();
  }

  factory WorksheetMark.student(Map row) => WorksheetMark(
      row['status'] as String,
      '第 ${row["number"]} 题',
      row['hint'] as String,
      point(row['mark_anchor']),
      row['badge_no'] as int?);

  (String, Color) get style => switch (status) {
        'correct' => ('✓', const Color(0xff087347)),
        'incorrect' => ('✗', const Color(0xffbc2338)),
        'partial' => ('△', const Color(0xffac5000)),
        _ => ('?', const Color(0xff475569)),
      };
  String get symbol => '${style.$1}${badge ?? ""}';
}

class WorksheetImage extends StatelessWidget {
  const WorksheetImage(
      {super.key,
      required this.image,
      required this.marks});
  final Widget image;
  final List<WorksheetMark> marks;

  @override
  Widget build(BuildContext context) =>
      Stack(clipBehavior: Clip.none, children: [
        image,
        for (final mark in marks)
          if (mark.anchor case final List<double> anchor)
            Positioned.fill(
                child: Align(
              alignment: FractionalOffset(anchor[0], anchor[1]),
              child: FractionalTranslation(
                translation: Offset(anchor[0] - .5, anchor[1] - .5),
                child: Semantics(
                    label: mark.label,
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                            color: const Color(0xf5ffffff),
                            border: Border.all(color: mark.style.$2),
                            borderRadius: BorderRadius.circular(20)),
                        child: Padding(
                            padding: const EdgeInsets.symmetric(
                                horizontal: 3, vertical: 1),
                            child: Text(mark.symbol,
                                textScaler: TextScaler.noScaling,
                                style: TextStyle(
                                    fontSize: 12,
                                    color: mark.style.$2,
                                    fontWeight: FontWeight.bold))),
                      ),
                    ),
              ),
            )),
      ]);
}

class WorksheetPage extends StatefulWidget {
  const WorksheetPage({super.key, required this.load, required this.marks});
  final Future<Uint8List> Function() load;
  final List<WorksheetMark> marks;
  @override
  State<WorksheetPage> createState() => _WorksheetPageState();
}

class _WorksheetPageState extends State<WorksheetPage> {
  late final Future<Uint8List> bytes = widget.load();

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      FutureBuilder<Uint8List>(future: bytes, builder: (_, snapshot) {
        if (snapshot.hasError) return const Text('原图暂时不可用');
        if (!snapshot.hasData) return const LinearProgressIndicator();
        return WorksheetImage(image: Image.memory(snapshot.data!, width: double.infinity),
          marks: widget.marks);
      }),
      for (final mark in widget.marks)
        if (mark.status != 'correct')
          Padding(padding: const EdgeInsets.only(top: 8),
            child: Text('${mark.symbol} · ${mark.label}　${mark.detail}')),
    ],
  );
}
