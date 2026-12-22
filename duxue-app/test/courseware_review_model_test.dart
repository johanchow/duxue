import 'package:duxue_app/core/api/models/courseware_review.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('只认对应版本的人工确认，旧课件无交付标记不误报降级', () {
    final view = {
      'active_version': 3,
      'accepted_version': 2,
      'state_revision': 12,
      'history_controls': {'can_undo': true},
    };
    final active = CoursewareReview.fromView(view, {'version_no': 3});
    expect(active.draft, isFalse);
    expect(active.accepted, isFalse);
    expect(active.canAccept, isTrue);
    final old = CoursewareReview.fromView(view, {'version_no': 2});
    expect(old.accepted, isTrue);
    expect(old.canAccept, isFalse);
    expect(old.current, isFalse);
  });

  test('审校意见为空提供修复指令，长意见按服务端字符上限截断', () {
    final empty = CoursewareReview.fromView({}, {
      'delivery_grade': 'fallback_only',
      'review_notes': [null, '', ' '],
    });
    expect(empty.repairInstruction, contains('修复互动演示'));
    final long = CoursewareReview.fromView({}, {
      'review_notes': ['🌍' * 1600],
    });
    expect(long.repairInstruction.runes.length, 1200);
    expect(long.repairInstruction.endsWith('🌍'), isTrue);
  });
}
