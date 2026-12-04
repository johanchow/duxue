/// Translate the common formula and reaction syntax inside a TeX ce command.
/// Leave unsupported syntax intact so Math.tex can display its source fallback.
String chemistryTex(String tex) =>
    tex.replaceAllMapped(RegExp(r'\\ce\{((?:[^{}]|\{[^{}]*\})*)\}'), (match) {
      final body = match[1]!;
      final out = StringBuffer();
      final token = RegExp(
          r'<=>|<->|->|<-|\^\{[0-9]*[+-]\}|\^[0-9]*[+-]|[A-Z][a-z]?|\((?:aq|s|l|g)\)|\d+|\s+|[()+\-\[\]=]');
      var index = 0;
      var afterAtom = false;
      while (index < body.length) {
        final found = token.matchAsPrefix(body, index);
        if (found == null) return match[0]!;
        final part = found[0]!;
        index = found.end;
        final arrow = const {
          '->': r'\rightarrow ',
          '<-': r'\leftarrow ',
          '<=>': r'\rightleftharpoons ',
          '<->': r'\leftrightarrow '
        }[part];
        if (arrow != null) {
          out.write(arrow);
        } else if (part.startsWith('^')) {
          out.write('^{${part.substring(1).replaceAll(RegExp('[{}]'), '')}}');
        } else if (part.trim().isEmpty) {
          out.write(' ');
        } else if (int.tryParse(part) != null) {
          out.write(afterAtom ? '_{$part}' : part);
        } else if (part == '+' || part == '-') {
          final nextIsReactant =
              index < body.length && RegExp(r'[A-Z0-9(]').hasMatch(body[index]);
          out.write(afterAtom && !nextIsReactant ? '^{$part}' : part);
        } else if (part.length > 1 || RegExp('[A-Z]').hasMatch(part)) {
          out.write('\\mathrm{$part}');
        } else {
          out.write(part);
        }
        afterAtom = RegExp(r'^[A-Z]|^[)\]]$').hasMatch(part) ||
            (int.tryParse(part) != null && afterAtom);
      }
      return out.toString();
    });
