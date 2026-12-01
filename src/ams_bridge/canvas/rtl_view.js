'use strict';
const scopes = JSON.parse($('rtl-data').textContent);
const sources = JSON.parse($('source-data').textContent);
const waveRoot = $('wave-root');
const initialWaveRoot = JSON.parse($('wave-root-data').textContent);
if (waveRoot) waveRoot.value = initialWaveRoot;
const currentWaveRoot = () => waveRoot ? waveRoot.value.trim() : initialWaveRoot;
const sourceViewer = new SourceViewer();
let current;
let logicHistory = [];
const recordingState = name => waveformView.state(name, scopes[0].path, currentWaveRoot());
const canvas = new ArchitectureCanvas(names => {
  probe(names);
  const scope = selectedModule();
  $('module-source').hidden = !sourceOf(scope);
  const signal = names.length === 1 && !current.children.length && canvas.selection?.kind === 'pin' ? names[0] : '';
  $('logic-selection').hidden = !signal;
  if (signal) {
    showLogic(signal);
    $('logic-panel').open = true;
  }
}, recordingState);

function text(tag, value) {
  const element = document.createElement(tag);
  element.textContent = value;
  return element;
}

function local(name) {
  const prefix = current.path + '.';
  return name.startsWith(prefix) ? name.slice(prefix.length) : name;
}

function sourceOf(scope) {
  return scope && sources[scope.module + '@' + scope.location];
}

function selectedModule() {
  if (canvas.selection?.kind !== 'module') return null;
  const module = canvas.modules.get(canvas.selection.id);
  if (module.kind === 'boundary') return null;
  return module.href ? scopes[Number(module.href.slice(2))] : current;
}

function openSource(scope, location) {
  const source = sourceOf(scope);
  if (!source) return;
  const line = location?.file === source.file ? location.line : source.line;
  sourceViewer.open(scope.module, source, line);
}

function dependencyRow(label, dependencies) {
  const row = document.createElement('div');
  row.className = 'logic-deps';
  row.append(text('span', label));
  dependencies.forEach(([signal, prefix]) => {
    const button = text('button', prefix + local(signal));
    button.type = 'button';
    button.className = 'logic-dep';
    button.title = signal;
    button.dataset.samples = recordingState(signal);
    button.onclick = () => showLogic(signal);
    row.append(button);
  });
  return row;
}

function showLogic(signal, follow = true) {
  const select = $('logic-signal');
  if (signal && ![...select.options].some(option => option.value === signal)) {
    select.add(new Option(local(signal), signal));
  }
  if (follow && signal && logicHistory.at(-1) !== signal) logicHistory.push(signal);
  select.value = signal;
  $('logic-back').disabled = logicHistory.length < 2;
  const drivers = current.drivers[signal] || [];
  const container = $('logic-drivers');
  if (!drivers.length) {
    const input = current.ports.some(p => p.dir === 'input' && current.path + '.' + p.name === signal);
    const note = text('p', !signal ? 'Select a pin or signal to trace its upstream RTL.'
      : input ? 'This signal enters through an input pin.' : 'No explicit RTL assignment found for this signal in the current scope.');
    note.className = 'muted';
    container.replaceChildren(note);
    return;
  }
  container.replaceChildren(...drivers.map(driver => {
    const card = document.createElement('article');
    card.className = 'logic-driver';
    const head = document.createElement('div');
    head.className = 'toolbar logic-heading';
    const location = text('button', 'Source line ' + driver.line);
    location.title = driver.file + ':' + driver.line;
    location.onclick = () => openSource(current, driver);
    head.append(text('strong', driver.kind[0].toUpperCase() + driver.kind.slice(1)), location);
    card.append(head);
    if (driver.mux) {
      const mux = document.createElement('dl');
      mux.className = 'logic-mux';
      for (const [name, value] of [['Select', driver.mux.condition], ['True', driver.mux.true], ['False', driver.mux.false]]) {
        mux.append(text('dt', name), text('dd', value));
      }
      card.append(mux);
    } else if (driver.expr) card.append(text('pre', driver.expr));
    if (driver.reads.length) card.append(dependencyRow('Data', driver.reads.map(s => [s, ''])));
    if (driver.controls.length) card.append(dependencyRow('Condition', driver.controls.map(s => [s, ''])));
    if (driver.events.length) card.append(dependencyRow('Event', driver.events.map(([s, edge]) => [s, edge + ' '])));
    return card;
  }));
}

function resetLogic() {
  const panel = $('logic-panel');
  panel.open = false;
  panel.hidden = current.children.length > 0;
  logicHistory = [];
  const names = new Set([...Object.keys(current.nets), ...Object.keys(current.drivers),
    ...current.ports.map(p => current.path + '.' + p.name)]);
  $('logic-signal').replaceChildren(new Option('Choose a signal…', ''),
    ...[...names].sort().map(name => new Option(local(name), name)));
  showLogic('', false);
}

function table() {
  const records = [
    ...current.ports.map(p => ['This scope', p.name, p.dir, p.type, '', '']),
    ...current.children.flatMap(c => c.ports.map(p => {
      const link = text('a', c.name);
      link.href = '#s' + c.index;
      return [link, p.port, p.direction, !p.connected ? 'Open' : p.resolved ? `${p.expr} → ${p.resolved}` : p.expr || 'Expression',
        p.reads.map(local).join(', '), p.writes.map(local).join(', ')];
    })),
  ];
  const term = $('filter').value.toLowerCase();
  const rows = records.filter(values => values.some(v => String(v.textContent ?? v).toLowerCase().includes(term)))
    .map(values => {
      const tr = document.createElement('tr');
      tr.append(...values.map(value => {
        const td = text('td', typeof value === 'string' ? value || '—' : '');
        if (value instanceof Node) td.append(value);
        return td;
      }));
      return tr;
    });
  if (!rows.length) {
    const row = document.createElement('tr');
    const td = text('td', term ? 'No matching ports.' : 'No ports in this scope.');
    td.colSpan = 6;
    row.append(td);
    rows.push(row);
  }
  $('rows').replaceChildren(...rows);
}

function probe(names) {
  const status = $('probe-status');
  const pinStatus = $('pin-wave-status');
  const view = $('plot-selection');
  view.hidden = true;
  if (!names.length) {
    status.textContent = pinStatus.textContent = '';
    return;
  }
  const { count, diagnostics } = waveformView.probe(names, scopes[0].path, currentWaveRoot());
  view.hidden = count === 0;
  pinStatus.textContent = diagnostics.join(' ');
  status.textContent = [count ? count + (count === 1 ? ' recorded trace selected.' : ' recorded traces selected.') : '', ...diagnostics]
    .filter(Boolean).join(' ');
}

async function attachWave(event) {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const match = (await file.text()).match(/<script id="wave-data" type="application\/json">([\s\S]*?)<\/script>/);
    if (!match) throw new Error('Choose an HTML report generated by AMS Canvas.');
    const data = JSON.parse(match[1]);
    if (!data.curves?.length) throw new Error('This report contains no waveforms.');
    waveformView.load({ ...data, source: data.source || file.name });
    probe(canvas.signalNames());
    canvas.draw();
    showLogic($('logic-signal').value, false);
  } catch (error) {
    $('probe-status').textContent = error.message;
  } finally {
    event.target.value = '';
  }
}

function navigate() {
  const match = location.hash.match(/^#s(\d+)$/);
  document.querySelector('.tree [aria-current]')?.removeAttribute('aria-current');
  current = scopes[Number(match?.[1])] || scopes[0];
  document.querySelector(`.tree a[href="#s${current.index}"]`).setAttribute('aria-current', 'true');
  $('scope').textContent = current.path === current.module ? current.path : current.path + ' · ' + current.module;
  $('source').textContent = current.location;
  $('scope-source').hidden = !sourceOf(current);
  $('filter').value = '';
  resetLogic();
  canvas.mount(current);
  table();
}

const showWave = () => $('wave-panel').scrollIntoView({ block: 'start', behavior: 'smooth' });
$('show-wave').onclick = showWave;
$('plot-selection').onclick = () => { probe(canvas.signalNames()); showWave(); };
if (waveRoot) {
  $('load-wave').onclick = () => $('wave-file').click();
  $('wave-file').onchange = attachWave;
  waveRoot.onchange = () => {
    probe(canvas.signalNames());
    canvas.draw();
    showLogic($('logic-signal').value, false);
  };
}
$('scope-source').onclick = () => openSource(current);
$('module-source').onclick = () => openSource(selectedModule());
$('logic-selection').onclick = () => $('logic-panel').scrollIntoView({ block: 'start', behavior: 'smooth' });
$('logic-signal').onchange = event => showLogic(event.target.value);
$('logic-back').onclick = () => {
  logicHistory.pop();
  showLogic(logicHistory.at(-1), false);
};
$('filter').oninput = table;
window.addEventListener('hashchange', navigate);
navigate();
