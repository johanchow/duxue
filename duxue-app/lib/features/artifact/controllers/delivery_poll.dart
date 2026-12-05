import 'dart:async';

/// Serial polling for the visible conversation. Replacing the conversation or
/// starting a new turn invalidates in-flight snapshots.
class DeliveryPoll {
  Timer? _timer;
  int _generation = 0;

  void cancel() {
    _generation++;
    _timer?.cancel();
  }

  void schedule({
    required Future<List<Map<String, dynamic>>> Function() fetch,
    required void Function(List<Map<String, dynamic>>) apply,
    required bool Function() active,
  }) {
    cancel();
    final generation = _generation;
    void next() {
      if (generation != _generation || !active()) return;
      _timer = Timer(const Duration(milliseconds: 1800), () async {
        try {
          final snapshot = await fetch();
          if (generation == _generation && active()) apply(snapshot);
        } catch (_) {
          // Preserve visible cards and retry a transient read failure.
        }
        next();
      });
    }

    next();
  }

  static Iterable<Map> _references(Map message) sync* {
    final refs = message['artifacts'];
    if (refs is List && refs.isNotEmpty) {
      yield* refs.whereType<Map>();
    } else if (message['artifact_id'] != null) {
      yield message;
    }
  }

  static bool pending(Map ref) =>
      ref['delivery_status'] == 'drafting' ||
      ref['delivery_status'] == 'revising';

  static bool hasPending(List<Map<String, dynamic>> messages) =>
      messages.any((message) => _references(message).any(pending));

  static bool merge(List<Map<String, dynamic>> messages,
      List<Map<String, dynamic>> snapshot) {
    final updates = <(Object?, String), Map>{};
    for (final row in snapshot) {
      for (final item in _references(row)) {
        if (item['artifact_id'] case final String id) {
          updates[(row['message_id'] ?? row['turn_id'], id)] = item;
        }
      }
    }
    var changed = false;
    for (final row in messages) {
      for (final item in _references(row).where(pending)) {
        final update =
            updates[(row['message_id'] ?? row['turn_id'], item['artifact_id'])];
        if (update == null) continue;
        for (final key in [
          'delivery_status',
          'verification_status',
          'version'
        ]) {
          if (update.containsKey(key) && item[key] != update[key]) {
            item[key] = update[key];
            changed = true;
          }
        }
      }
    }
    return changed;
  }
}
