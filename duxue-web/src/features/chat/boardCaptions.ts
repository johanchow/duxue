// One display-only frame per IMS answer. Subtitle events are deltas, including
// a final empty event. A new sentence must never inherit an unfinished frame.
export class BoardCaptions {
  private sentence?: number;
  private pending = '';
  private seen = new Set<number>();

  read(id: number, text: string, end: boolean): { caption: string; note?: string } {
    if (id !== this.sentence) this.pending = '';
    this.sentence = id;
    const value = this.pending + text;
    this.pending = '';
    const marker = '【板书：';
    const start = value.lastIndexOf('【');
    if (start < 0) return { caption: value };
    const tail = value.slice(start);
    if (!tail.startsWith(marker) && !marker.startsWith(tail)) return { caption: value };
    const close = tail.indexOf('】');
    const before = value.slice(0, start);
    if (close < 0) {
      if (!end && tail.length <= 1200 + marker.length) this.pending = tail;
      return { caption: before };
    }
    const caption = before + tail.slice(close + 1);
    const note = tail.slice(marker.length, close).trim();
    if (!note || note.length > 1200 || this.seen.has(id)) return { caption };
    this.seen.add(id);
    return { caption, note };
  }
}
