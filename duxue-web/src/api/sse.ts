export type SseFrame = {
  event?: string;
  data: string;
};

/**
 * Incremental Server-Sent Events parser compliant with CRLF/LF line endings,
 * multi-line `data:` concatenation, comment lines (`:`), and chunked delivery.
 */
export function createSseParser(onFrame: (frame: SseFrame) => void) {
  let buffer = '';
  let eventName: string | undefined;
  let dataLines: string[] = [];

  const flushFrame = () => {
    if (dataLines.length === 0) {
      eventName = undefined;
      return;
    }
    const frame: SseFrame = {
      ...(eventName ? { event: eventName } : {}),
      data: dataLines.join('\n'),
    };
    eventName = undefined;
    dataLines = [];
    onFrame(frame);
  };

  const processLine = (rawLine: string) => {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine;
    if (line === '') {
      flushFrame();
      return;
    }
    if (line.startsWith(':')) {
      return;
    }
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'data') {
      dataLines.push(value);
    } else if (field === 'event') {
      eventName = value;
    }
  };

  return {
    feed(chunk: string) {
      buffer += chunk;
      let newlineIndex = buffer.indexOf('\n');
      while (newlineIndex !== -1) {
        const line = buffer.slice(0, newlineIndex);
        buffer = buffer.slice(newlineIndex + 1);
        processLine(line);
        newlineIndex = buffer.indexOf('\n');
      }
    },
    end() {
      if (buffer.length > 0) {
        processLine(buffer);
        buffer = '';
      }
      flushFrame();
    },
  };
}
