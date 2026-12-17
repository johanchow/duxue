import 'dart:convert';
import 'dart:typed_data';

class DeliveryRequest {
  const DeliveryRequest(this.id, this.version,
      {this.mode = 'prepare',
      this.audience = 'teacher',
      this.approved = const [],
      this.stage = false,
      this.reveal = 0});
  final bool stage;
  final String id, mode, audience;
  final int version, reveal;
  final List<String> approved;
  String get path => '/v1/artifacts/$id/versions/$version/delivery';
  Map<String, dynamic> get params => {
        'audience': audience,
        'mode': mode,
        if (stage) 'stage': 'study',
        if (approved.isNotEmpty) 'approved': approved.join(','),
        if (reveal > 0) 'reveal': reveal,
      };

  DeliveryView parse(Map<String, dynamic> data) {
    if (data['artifact_id'] != id ||
        data['version'] != version ||
        data['policy'] != 'delivery-1' ||
        data['mode'] != mode ||
        data['audience'] != audience ||
        !const ['ready', 'static', 'blocked']
            .contains(data['delivery_grade']) ||
        (mode != 'prepare' && data.containsKey('candidates'))) {
      throw const FormatException('Invalid delivery');
    }
    if (stage || data.containsKey('stage')) {
      final entry = data['stage'];
      if (!stage ||
          mode != 'study' ||
          audience != 'student' ||
          data['delivery_grade'] != 'ready' ||
          entry is! Map ||
          entry['html'] is! String ||
          (entry['html'] as String).isEmpty) {
        throw const FormatException('Invalid study stage');
      }
      return DeliveryView(data['title'] as String, const [], const [], const [],
          html: entry['html'] as String);
    }
    final blocked = data['delivery_grade'] == 'blocked';
    final candidates = mode == 'prepare';
    final items = (data[candidates ? 'candidates' : 'blocks'] as List).map((b) {
      final key = candidates ? b['id'] as String : null;
      if (key != null && !RegExp(r'^[a-f0-9]{24}$').hasMatch(key)) {
        throw const FormatException();
      }
      switch (b['kind']) {
        case 'text':
          return DeliveryBlock(key, text: b['text'] as String);
        case 'write_space':
          return DeliveryBlock(key);
        case 'image_asset':
          const prefix = 'data:image/png;base64,';
          final url = b['data_url'] as String;
          if (!url.startsWith(prefix)) throw const FormatException();
          return DeliveryBlock(key,
              image: base64Decode(url.substring(prefix.length)));
        default:
          throw const FormatException('Unknown block');
      }
    }).toList();
    return DeliveryView(
        data['title'] as String,
        blocked ? [] : items,
        List<String>.from(data['warnings']),
        blocked ? [] : List<String>.from(data['allowed_actions']));
  }
}

class DeliveryBlock {
  const DeliveryBlock(this.id, {this.text, this.image});
  final String? id, text;
  final Uint8List? image;
}

class DeliveryView {
  const DeliveryView(this.title, this.items, this.warnings, this.actions,
      {this.html});
  final String? html;
  final String title;
  final List<DeliveryBlock> items;
  final List<String> warnings, actions;
}
