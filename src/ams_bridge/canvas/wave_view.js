'use strict';
const waveformView = (() => {
const byId = id => document.getElementById(id);
const data = byId('wave-data');
let curves = [], axisLabel = '';
let coverage, aliases, saved, empty, failed;
const stateLabels = { recorded: 'Samples loaded', saved: 'Saved, no samples loaded',
  empty: 'No samples in the read', failed: 'Waveform read failed',
  missing: 'Unrecorded', unknown: 'Recording coverage unknown', partial: 'Mixed waveform coverage' };
const checked = new Set();
const recordings = new Map();
const plot = byId('chart');
const series = byId('series');
const pageSize = 100;
let page = 0;

function text(tag, value) {
  const element = document.createElement(tag);
  element.textContent = value;
  return element;
}

function filteredSignals() {
  const term = byId('find').value.toLowerCase();
  const labels = curves.flatMap((curve, i) => {
    const details = [...new Set([curve.kind, curve.source_id, curve.analysis].filter(Boolean))].join(' · ');
    if (!(`${curve.name} ${details}`).toLowerCase().includes(term)) return [];
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = checked.has(i);
    input.disabled = !curve.rows.length;
    input.onchange = () => {
      if (input.checked) {
        if (!checked.size) {
          series.value = i;
          page = 0;
        }
        checked.add(i);
      }
      else checked.delete(i);
      draw();
      if (checked.size) rawTable();
    };
    const caption = text('span', curve.name);
    caption.append(text('small', curve.rows.length ? details : details + ' · No recorded samples'));
    label.append(input, caption);
    return [label];
  });
  byId('signals').replaceChildren(...labels);
}

function draw() {
  const selected = curves.filter((_, i) => checked.has(i));
  const note = byId('plot-note');
  byId('wave-plot-panel').hidden = byId('wave-raw-panel').hidden = !selected.length;
  if (!selected.length) {
    Plotly.purge(plot);
    plot.replaceChildren();
    note.textContent = '';
    byId('samples').replaceChildren();
    byId('metadata').textContent = '';
    return;
  }
  const traces = [];
  const layout = {
    height: Math.max(205, 110 * selected.length + 60),
    margin: { l: 65, r: 26, t: 18, b: 55 },
    showlegend: false, hovermode: 'closest', uirevision: 'time',
    grid: { rows: selected.length, columns: 1, pattern: 'independent', ygap: 0.32 },
    font: { color: '#24364d' }, annotations: [],
  };
  selected.forEach((curve, i) => {
    const index = i ? String(i + 1) : '';
    const digital = curve.kind === 'digital';
    const wide = digital && curve.width > 52;
    const scalar = digital && curve.width === 1;
    const unknown = value => /z/i.test(value) && !/x/i.test(value) ? -2 : -1;
    const ys = curve.rows.map(([, value]) => {
      if (!digital) return Number(value);
      if (!/^[01]+$/.test(value)) return unknown(value);
      return wide ? 0 : parseInt(value, 2);
    });
    const x = 'x' + index;
    const y = 'y' + index;
    const rawUnit = curve.time_unit === 'tick' ? 'tick' : curve.time_unit;
    const hold = curve.hold !== undefined;
    const last = curve.rows.at(-1);
    traces.push({
      x: hold ? [...curve.x, curve.hold] : curve.x,
      y: hold ? [...ys, ys.at(-1)] : ys, xaxis: x, yaxis: y, type: 'scatter',
      mode: digital || ys.length === 1 ? 'lines+markers' : 'lines',
      marker: { size: hold ? [...ys.map(() => 5), 0] : 5 },
      customdata: hold ? [...curve.rows, ['Last event: ' + last[0], last[1]]] : curve.rows,
      line: { shape: digital ? 'hv' : 'linear', color: ['#207997', '#864694', '#257450', '#bd561f'][i % 4] },
      hovertemplate: `%{customdata[0]} ${rawUnit}<br>%{customdata[1]}<extra></extra>`,
    });
    layout['xaxis' + index] = {
      matches: i ? 'x' : undefined, showticklabels: i === selected.length - 1,
      title: { text: i === selected.length - 1 ? axisLabel : '' },
      showexponent: 'all', exponentformat: 'SI',
    };
    const axis = { automargin: true, title: { text: digital ? '' : curve.unit || '' } };
    if (scalar || wide) {
      axis.tickvals = wide ? [-2, -1, 0] : [-2, -1, 0, 1];
      axis.ticktext = wide ? ['Z', 'X', 'Bus'] : ['Z', 'X', '0', '1'];
      axis.range = wide ? [-2.3, 0.3] : [-2.3, 1.3];
    }
    layout['yaxis' + index] = axis;
    const label = curve.name.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
    layout.annotations.push({
      xref: 'paper', x: 0, yref: y + ' domain', y: 1, xanchor: 'left', yanchor: 'bottom',
      showarrow: false, text: label, font: { size: 13 },
    });
  });
  Plotly.react(plot, traces, layout, { responsive: true, displaylogo: false, scrollZoom: true });
  const notes = [];
  if (selected.some(c => c.kind === 'digital')) notes.push('Digital X and Z are plotted at −1 and −2. Mixed unknown words use X or Z; hover or view the raw bits. Buses wider than 52 bits use an event lane.');
  note.textContent = notes.join(' ');
}

function rawTable() {
  if (!checked.size) return;
  const curve = curves[Number(series.value)];
  const { rows } = curve;
  const start = page * pageSize;
  const end = Math.min(rows.length, start + pageSize);
  byId('samples').replaceChildren(...rows.slice(start, end).map(row => {
    const tr = document.createElement('tr');
    tr.append(...row.map(value => text('td', value)));
    return tr;
  }));
  const timescale = curve.timescale ? ` (${curve.timescale.magnitude} ${curve.timescale.unit}/tick)` : '';
  const coverage = curve.coverage.length ? ` · Source coverage ${curve.coverage.join(' to ')} ${curve.time_unit}` : '';
  byId('metadata').textContent = [
    curve.name, curve.source_id, curve.analysis, `Time in ${curve.time_unit}${timescale}`,
    curve.kind === 'digital' ? `${curve.width} bit` : curve.unit,
  ].filter(Boolean).join(' · ') + coverage;
  byId('page').textContent = rows.length ? `${start + 1}–${end} of ${rows.length}` : '0 samples';
  byId('previous').disabled = page === 0;
  byId('next').disabled = end >= rows.length;
  byId('csv').disabled = !rows.length;
}

function load(payload, persist = true) {
  if (!Array.isArray(payload.curves) || typeof payload.axisLabel !== 'string' ||
      !payload.curves.every(c => typeof c.name === 'string' && Array.isArray(c.rows) && Array.isArray(c.x))) {
    throw new Error('This HTML does not contain an AMS Canvas waveform dataset.');
  }
  ({ curves, axisLabel, coverage, aliases } = payload);
  saved = new Set(coverage?.saved);
  empty = new Set(coverage?.empty);
  failed = new Set(coverage?.failed);
  recordings.clear();
  curves.forEach((curve, i) => {
    if (!curve.rows.length) return;
    if (!recordings.has(curve.name)) recordings.set(curve.name, []);
    recordings.get(curve.name).push(i);
  });
  byId('wave-content').hidden = !curves.length;
  byId('wave-status').textContent = curves.length || payload.job
    ? [payload.source, ...(payload.status || [])].filter(Boolean).join(' · ')
    : 'Load an AMS Canvas waveform HTML to probe signals from the schematic.';
  byId('wave-errors').replaceChildren(...(payload.errors || []).map(error => text('li', error)));
  byId('wave-errors').hidden = !payload.errors?.length;
  if (persist) data.textContent = JSON.stringify(payload).replaceAll('<', '\\u003c');
  checked.clear();
  if (!payload.job) curves.flatMap((curve, i) => curve.rows.length ? [i] : []).slice(0, 6).forEach(i => checked.add(i));
  series.replaceChildren(...curves.map((curve, i) => {
    const option = text('option', [curve.name, curve.source_id, curve.analysis].filter(Boolean).join(' · '));
    option.value = i;
    option.disabled = !curve.rows.length;
    return option;
  }));
  byId('find').value = '';
  page = 0;
  if (checked.size) series.value = checked.values().next().value;
  filteredSignals();
  draw();
  rawTable();
}

function waveName(name, top, root) {
  if (aliases && Object.hasOwn(aliases, name)) return aliases[name];
  return root && name.startsWith(top + '.') ? root + name.slice(top.length) : name;
}

function state(expected) {
  if (recordings.has(expected)) return 'recorded';
  if (failed.has(expected)) return 'failed';
  if (empty.has(expected)) return 'empty';
  if (saved.has(expected)) return 'saved';
  return coverage && !coverage.complete ? 'unknown' : 'missing';
}

function probe(names, top, root) {
  const missing = new Map();
  const matches = names.flatMap(name => {
    const expected = waveName(name, top, root);
    const matching = recordings.get(expected) || [];
    if (!matching.length) {
      const status = state(expected);
      if (!missing.has(status)) missing.set(status, new Set());
      missing.get(status).add(expected);
    }
    return matching;
  });
  checked.clear();
  matches.forEach(i => checked.add(i));
  byId('find').value = '';
  if (matches.length) series.value = matches[0];
  page = 0;
  filteredSignals();
  draw();
  rawTable();
  const diagnostics = [...missing].map(([status, names]) =>
    (status === 'missing' && !coverage ? 'No recorded samples for ' : stateLabels[status] + ' for ') +
    [...names].join(', ') + '.');
  return { count: checked.size, diagnostics };
}

byId('find').oninput = filteredSignals;
series.onchange = () => { page = 0; rawTable(); };
byId('previous').onclick = () => { page--; rawTable(); };
byId('next').onclick = () => { page++; rawTable(); };
byId('csv').onclick = () => {
  const curve = curves[Number(series.value)];
  const units = curve.timescale ? `tick @ ${curve.timescale.magnitude} ${curve.timescale.unit}` : curve.time_unit;
  const lines = [[`time (${units})`, curve.unit ? `value (${curve.unit})` : 'value', 'source_order'], ...curve.rows];
  const csv = lines.map(row => row.map(value => '"' + value.replaceAll('"', '""') + '"').join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = curve.name.replace(/[^\w.\-]+/g, '_') + '.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
load(JSON.parse(data.textContent), false);
return { load, probe, stateLabels, state: (name, top, root) => state(waveName(name, top, root)) };
})();
