const { test } = require('node:test');
const assert = require('node:assert/strict');
const { sourceLines } = require('../src/ams_bridge/canvas/source_view.js');

test('Verilog highlighting preserves text and handles comments across source lines', () => {
  const source = "module example;\n/* always_ff\nendmodule */\n" +
    '$display("value // literal");\nassign \\wire = 8\'h3e;\nendmodule\n';
  const lines = sourceLines(source);
  assert.equal(lines.map(line => line.map(token => token.text).join('')).join('\n'), source);
  assert.equal(lines[0][0].style, 'keyword');
  assert.equal(lines[1][0].style, 'comment');
  assert.equal(lines[2][0].style, 'comment');
  assert.ok(lines[3].some(token => token.style === 'string' && token.text === '"value // literal"'));
  assert.ok(lines[4].some(token => token.style === 'number' && token.text === "8'h3e"));
  assert.ok(lines[4].some(token => token.style === '' && token.text === '\\wire'));
});
