'use strict';

const verilogKeywords = new Set((
  'always always_comb always_ff always_latch and assert assign automatic begin bind bit break buf byte case casex casez ' +
  'class clocking const continue cover default disable do else end endcase endclass endclocking endfunction endgenerate ' +
  'endinterface endmodule endpackage endprimitive endprogram endproperty endsequence endtask enum event export extends ' +
  'final for force foreach forever fork function generate genvar if iff import inout input inside int integer interface ' +
  'join join_any join_none local localparam logic longint macromodule modport module negedge new nor not null or output ' +
  'package packed parameter posedge primitive priority program property rand real realtime ref reg release repeat return ' +
  'sequence shortint signed static string struct supply0 supply1 task time tran tri type typedef union unique unique0 ' +
  'unsigned var virtual void wait wand while wire wor xor'
).split(/\s+/));

const verilogTokens = /(?<comment>\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|(?<string>"(?:\\[\s\S]|[^"\\\n])*")|\\[^\s]+|(?<directive>\x60[a-zA-Z_]\w*|\$[a-zA-Z_]\w*)|(?<number>(?:\d[\d_]*)?'[sS]?[bBoOdDhH][\da-fA-F_xXzZ?]+|'[01xXzZ]|\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?[\d_]+)?(?:[munpf]?s)?)|(?<word>[a-zA-Z_][\w$]*)/g;

function sourceLines(source) {
  const lines = [[]];
  function add(text, style) {
    text.split('\n').forEach((piece, i) => {
      if (i) lines.push([]);
      if (piece) lines.at(-1).push({ text: piece, style });
    });
  }
  let end = 0;
  for (const token of source.matchAll(verilogTokens)) {
    const { comment, string, directive, number, word } = token.groups;
    const style = comment ? 'comment' : string ? 'string' : directive ? 'directive' :
      number ? 'number' : verilogKeywords.has(word) ? 'keyword' : '';
    add(source.slice(end, token.index), '');
    add(token[0], style);
    end = token.index + token[0].length;
  }
  add(source.slice(end), '');
  return lines;
}

class SourceViewer {
  constructor() {
    this.dialog = $('source-dialog');
    this.code = $('source-code');
    this.query = $('source-query');
    this.previous = $('source-prev');
    this.next = $('source-next');
    this.query.oninput = () => this.search();
    $('source-case').onchange = () => this.search();
    this.previous.onclick = () => this.step(-1);
    this.next.onclick = () => this.step(1);
    this.dialog.addEventListener('keydown', event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'f') {
        event.preventDefault();
        this.query.focus();
        this.query.select();
      } else if (event.target === this.query && event.key === 'Enter') {
        event.preventDefault();
        this.step(event.shiftKey ? -1 : 1);
      }
    });
  }

  open(title, source, line) {
    this.firstLine = source.line;
    this.focusLine = line;
    this.lines = sourceLines(source.text.replaceAll('\r\n', '\n'));
    $('source-title').textContent = title;
    $('source-location').textContent = source.file + ':' + line + (source.exact ? '' : ' · Expanded source');
    this.query.value = '';
    this.search();
    this.dialog.showModal();
    this.code.scrollTop = 0;
    this.code.scrollLeft = 0;
    this.code.querySelector('.source-focus')?.scrollIntoView({ block: 'center', inline: 'nearest' });
  }

  search() {
    const literal = this.query.value;
    const escaped = literal.replace(/[\\^$.*+?()[\]{}|]/g, '\\$&');
    const matcher = literal ? new RegExp(escaped, $('source-case').checked ? 'gu' : 'giu') : null;
    this.matches = 0;
    this.active = -1;
    const scroll = this.code.scrollTop;
    this.code.replaceChildren(...this.lines.map((tokens, i) => {
      const content = tokens.map(token => token.text).join('');
      const hits = matcher ? [...content.matchAll(matcher)].map(hit => ({
        start: hit.index, end: hit.index + hit[0].length, index: this.matches++,
      })) : [];
      const row = document.createElement('span');
      row.className = 'source-line';
      row.dataset.line = this.firstLine + i;
      row.classList.toggle('source-focus', this.firstLine + i === this.focusLine);
      this.renderLine(row, tokens, hits);
      return row;
    }));
    this.code.scrollTop = scroll;
    this.previous.disabled = this.next.disabled = this.matches === 0;
    $('source-count').textContent = literal ? '0 matches' : '';
    if (this.matches) this.step(1);
  }

  renderLine(row, tokens, hits) {
    let offset = 0, index = 0;
    for (const token of tokens) {
      const tokenStart = offset;
      let start = tokenStart;
      offset += token.text.length;
      while (start < offset) {
        while (hits[index]?.end <= start) index++;
        const hit = hits[index];
        const inMatch = hit && hit.start <= start;
        const end = hit ? Math.min(offset, inMatch ? hit.end : hit.start) : offset;
        const value = token.text.slice(start - tokenStart, end - tokenStart);
        if (inMatch || token.style) {
          const span = document.createElement(inMatch ? 'mark' : 'span');
          if (token.style) span.classList.add('syntax-' + token.style);
          if (inMatch) span.dataset.sourceHit = hit.index;
          span.textContent = value;
          row.append(span);
        } else row.append(value);
        start = end;
      }
    }
  }

  step(direction) {
    if (!this.matches) return;
    this.code.querySelectorAll('.source-hit-current').forEach(mark => mark.classList.remove('source-hit-current'));
    this.active = (this.active + direction + this.matches) % this.matches;
    const marks = this.code.querySelectorAll('[data-source-hit="' + this.active + '"]');
    marks.forEach(mark => mark.classList.add('source-hit-current'));
    marks[0].scrollIntoView({ block: 'center', inline: 'nearest' });
    $('source-count').textContent = (this.active + 1) + ' / ' + this.matches;
  }
}

if (typeof module !== 'undefined') module.exports = { sourceLines };
