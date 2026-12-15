import 'package:flutter/material.dart';
import '../core/api_client.dart';
import '../shared/app_ui.dart';

const contributionNames = {
  'oral_expression': '口语练习',
  'prediction': '我的预测',
  'observation': '我的观察',
};

String verificationLabel(Object? value) => switch (value) {
      'verified_step' => '仅部分步骤已核验',
      'unverified' => '已尝试，尚未核验',
      'source_unavailable' => '学习记录暂不可用',
      'not_observed' => '未观察到后续尝试',
      _ => '核验状态未知',
    };

class ContributionMenu extends StatelessWidget {
  const ContributionMenu(
      {super.key,
      required this.api,
      required this.value,
      required this.onChanged});
  final ApiClient api;
  final String? value;
  final ValueChanged<String?>? onChanged;

  @override
  Widget build(BuildContext context) => PopupMenuButton<String>(
        enabled: onChanged != null,
        tooltip: '标记本次表达或设置口语反馈',
        onSelected: (key) {
          if (key == 'feedback') {
            _feedback(context);
          } else {
            onChanged?.call(key == 'clear' ? null : key);
          }
        },
        itemBuilder: (_) => [
          for (final entry in contributionNames.entries)
            PopupMenuItem(value: entry.key, child: Text(entry.value)),
          if (value != null)
            const PopupMenuItem(value: 'clear', child: Text('取消本次标记')),
          const PopupMenuDivider(),
          const PopupMenuItem(value: 'feedback', child: Text('口语纠正偏好')),
        ],
        child: Padding(
            padding: const EdgeInsets.all(8),
            child: Text(contributionNames[value] ?? '本次表达 ▾')),
      );

  Future<void> _feedback(BuildContext context) async {
    const choices = {
      'after_speaking': '说完再纠正',
      'immediate': '即时纠正',
      'withdraw': '撤回偏好'
    };
    try {
      final saved = await api.feedbackPreference();
      if (!context.mounted) return;
      final choice = await showDialog<String>(
        context: context,
        builder: (dialog) => SimpleDialog(
          title: const Text('口语纠正偏好'),
          children: [
            const Padding(
                padding: EdgeInsets.symmetric(horizontal: 24),
                child: Text('选择后会记住，仅用于标记为口语练习的对话。你随时可以更改或撤回。')),
            for (final entry in choices.entries)
              if (entry.key != 'withdraw' || saved['timing'] != null)
                SimpleDialogOption(
                    onPressed: () => Navigator.pop(dialog, entry.key),
                    child: Text(
                        '${entry.value}${entry.key == saved["timing"] ? "（当前）" : ""}')),
          ],
        ),
      );
      if (choice == null || !context.mounted) return;
      await api.setFeedbackPreference(
          choice == 'withdraw' ? null : choice, saved['version'] as int);
      if (context.mounted) {
        showMessage(context, choice == 'withdraw' ? '已撤回偏好' : '已记住口语纠正偏好');
      }
    } catch (_) {
      if (context.mounted) showMessage(context, '偏好未更新，请重新打开后再试');
    }
  }
}
