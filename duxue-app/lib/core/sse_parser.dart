class SseFrame {
  const SseFrame({this.event, required this.data});

  final String? event;
  final String data;
}

/// Incremental SSE parser supporting CRLF/LF line endings, multi-line `data:`
/// frames, comment lines starting with `:`, and arbitrary chunk boundaries.
class SseParser {
  SseParser(this._onFrame);

  final void Function(SseFrame frame) _onFrame;
  String _buffer = '';
  String? _eventName;
  final List<String> _dataLines = <String>[];

  void feed(String chunk) {
    _buffer += chunk;
    var newlineIndex = _buffer.indexOf('\n');
    while (newlineIndex != -1) {
      final line = _buffer.substring(0, newlineIndex);
      _buffer = _buffer.substring(newlineIndex + 1);
      _processLine(line);
      newlineIndex = _buffer.indexOf('\n');
    }
  }

  void close() {
    if (_buffer.isNotEmpty) {
      _processLine(_buffer);
      _buffer = '';
    }
    _flushFrame();
  }

  void _processLine(String rawLine) {
    final line =
        rawLine.endsWith('\r') ? rawLine.substring(0, rawLine.length - 1) : rawLine;
    if (line.isEmpty) {
      _flushFrame();
      return;
    }
    if (line.startsWith(':')) return;
    final colon = line.indexOf(':');
    final field = colon == -1 ? line : line.substring(0, colon);
    var value = colon == -1 ? '' : line.substring(colon + 1);
    if (value.startsWith(' ')) value = value.substring(1);
    if (field == 'data') {
      _dataLines.add(value);
    } else if (field == 'event') {
      _eventName = value;
    }
  }

  void _flushFrame() {
    if (_dataLines.isEmpty) {
      _eventName = null;
      return;
    }
    final frame = SseFrame(event: _eventName, data: _dataLines.join('\n'));
    _eventName = null;
    _dataLines.clear();
    _onFrame(frame);
  }
}
