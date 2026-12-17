import 'learning_contribution.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../providers.dart';
import '../shared/app_ui.dart';

final eveningReportProvider = FutureProvider.autoDispose.family<
    Map<String, dynamic>,
    ({String wardId, DateTime date, int? version})>((ref, key) async {
  return ref
      .watch(apiProvider)
      .eveningReport(key.wardId, key.date, version: key.version);
});

const observationActivityNames = {
  'writing': '书写',
  'reading_material': '阅读材料',
  'handling_material': '整理材料',
  'still_with_material': '面对材料静止',
  'other_visible_activity': '其他可见活动',
  'away': '离座',
  'unknown': '无法判断',
  'missing': '缺少图片',
};

class EveningReportCard extends ConsumerStatefulWidget {
  const EveningReportCard(
      {required this.wardId, required this.date, super.key});
  final String wardId;
  final DateTime date;
  @override
  ConsumerState<EveningReportCard> createState() => _EveningReportCardState();
}

class _EveningReportCardState extends ConsumerState<EveningReportCard> {
  int? version;
  int latest = 0;
  @override
  void didUpdateWidget(EveningReportCard old) {
    super.didUpdateWidget(old);
    if (old.wardId != widget.wardId || old.date != widget.date) {
      version = null;
      latest = 0;
    }
  }

  @override
  Widget build(BuildContext context) {
    final key = (wardId: widget.wardId, date: widget.date, version: version);
    return ref.watch(eveningReportProvider(key)).when(
          loading: () => const LinearProgressIndicator(),
          error: (_, __) => TextButton(
              onPressed: () => ref.invalidate(eveningReportProvider(key)),
              child: const Text('重试晚间报告')),
          data: (data) {
            if (data['status'] == 'pending') return const SizedBox.shrink();
            final current = data['version'] as int;
            if (version == null) latest = current;
            final observation = data['observation'] as Map?;
            final totals = observation?['totals'] as Map? ?? {};
            final teaching = data['tutoring'] as Map?;
            final coverage = observation?['coverage'] as Map?;
            final ratio = coverage?['ratio'] as num?;
            return Card(
                margin: EdgeInsets.zero,
                child: Padding(
                    padding: const EdgeInsets.all(18),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('晚间实况 · 第 $current 版',
                            style: const TextStyle(
                                color: brandDeep, fontSize: 18, fontWeight: FontWeight.w700)),
                        if ((data['summary'] as String? ?? '').isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(top: 10),
                            child: Text(data['summary'] as String,
                                style: const TextStyle(fontSize: 16, height: 1.7)),
                          ),
                        const Divider(height: 28),
                        const _ReportLabel('答疑记录'),
                        if (teaching?['verification'] == null && teaching?['verified_count'] == 0)
                          const Text('今日无可核验答疑')
                        else
                          Text(verificationLabel(teaching?['verification'])),
                        for (final entry in (teaching?['contributions'] as Map? ?? {}).entries)
                          if (contributionNames.containsKey(entry.key))
                            Text('${contributionNames[entry.key]} · ${entry.value} 次'),
                        const SizedBox(height: 16),
                        const _ReportLabel('学习观察'),
                        Text('报告截止：${data['cutoff_at']}'),
                        Text(ratio == null
                            ? '采集覆盖率暂不可确定'
                            : '采集覆盖率 ${(ratio * 100).toStringAsFixed(0)}%'),
                        for (final entry in totals.entries)
                          Text(
                              '${observationActivityNames[entry.key] ?? '其他'}：约 ${((entry.value as num) ~/ 60)} 分钟'),
                        if ((data['creation_footprints'] as List? ?? [])
                            .isNotEmpty)
                          const Padding(
                            padding: EdgeInsets.only(top: 16),
                            child: _ReportLabel('好奇心与创作足迹'),
                          ),
                        for (final work
                            in data['creation_footprints'] as List? ?? [])
                          Text(work['title'] as String),
                        if (data['status'] == 'partial')
                          Container(
                            margin: const EdgeInsets.only(top: 16),
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                                color: brandSoft,
                                borderRadius: BorderRadius.circular(14)),
                            child: const Text('部分证据缺失；不将缺失时段算作不专注。',
                                style: TextStyle(color: brandDeep, height: 1.6)),
                          ),
                        if (latest > 1)
                          DropdownButton<int>(
                              value: current,
                              items: [
                                for (var number = latest; number >= 1; number--)
                                  DropdownMenuItem(
                                      value: number,
                                      child: Text('第 $number 版')),
                              ],
                              onChanged: (value) =>
                                  setState(() => version = value)),
                      ],
                    )));
          },
        );
  }
}

class _ReportLabel extends StatelessWidget {
  const _ReportLabel(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Text(label,
          style: const TextStyle(
              color: brandDeep, fontWeight: FontWeight.w700, fontSize: 15)));
}
