import 'package:flutter/material.dart';
import '../core/api_client.dart';

Future<void> showWardContext(BuildContext context, ApiClient api, String thread) async {
  final wards = await api.wards();
  if (!context.mounted) return;
  final choice = await showDialog<String>(context: context, builder: (ctx) =>
    SimpleDialog(title: const Text('关联学生'), children: [
      for (final ward in wards) SimpleDialogOption(onPressed: () => Navigator.pop(ctx, ward.id),
        child: Text(ward.displayName)),
      SimpleDialogOption(onPressed: () => Navigator.pop(ctx, ''), child: const Text('解除关联')),
    ]));
  if (choice == null || !context.mounted) return;
  await api.setConversationWard(thread, choice.isEmpty ? null : choice);
  if (choice.isEmpty || !context.mounted) return;
  final summary = await api.conversationWardSummary(thread);
  if (!context.mounted) return;
  final rows = (summary['recent_learning_events'] as List? ?? []).whereType<Map>();
  await showDialog<void>(context: context, builder: (ctx) => AlertDialog(
    title: const Text('近期学习记录'), content: SingleChildScrollView(child: Column(
      mainAxisSize: MainAxisSize.min, children: [
        if (rows.isEmpty) const Text('暂无学习记录'),
        for (final row in rows) ListTile(title: Text(row['summary'] as String? ?? ''),
          subtitle: Text(row['occurred_at'] as String? ?? '')),
      ])), actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('关闭'))]));
}
