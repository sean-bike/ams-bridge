'use strict';

const $ = id => document.getElementById(id);
const namespace = 'http://www.w3.org/2000/svg';
const defaultFill = { module: '#e8f0fb', boundary: '#f2f7fa', logic: '#f8efd9' };
const GRID = 10;
const PIN_STEM = 12;
const PIN_REACH = PIN_STEM + 7;
const point = (x, y) => ({ x, y });
const snap = p => point(Math.round(p.x / GRID) * GRID, Math.round(p.y / GRID) * GRID);

function svg(tag, attributes = {}, content = '') {
  const element = document.createElementNS(namespace, tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (content) element.textContent = content;
  return element;
}

class ArchitectureCanvas {
  constructor(onSelection, recordingState) {
    this.onSelection = onSelection;
    this.recordingState = recordingState;
    this.graph = $('graph');
    const data = $('graph-data');
    this.models = JSON.parse(data.textContent);
    this.limit = Number(data.dataset.pinLimit);
    this.layout = JSON.parse($('layout-data').textContent);
    this.storageKey = 'ams-schematic:' + location.pathname + ':' + data.dataset.identity;
    try {
      const cached = localStorage.getItem(this.storageKey);
      if (cached) this.layout = JSON.parse(cached);
    } catch { /* file URLs may have storage disabled */ }

    this.graph.onpointerdown = event => this.start(event);
    this.graph.onpointermove = event => this.move(event);
    this.graph.onpointerup = this.graph.onpointercancel = event => this.finish(event);
    this.graph.onkeydown = event => {
      if (event.key === 'Escape') this.cancelAdd();
      const hit = this.hit(event);
      if (hit && ['Enter', ' '].includes(event.key)) {
        event.preventDefault();
        if (this.expandFoldedPin(hit)) return;
        this.select(hit);
        this.draw();
      }
    };
    this.graph.addEventListener('wheel', event => {
      event.preventDefault();
      this.zoom(Math.exp(-event.deltaY * .0014), this.pixel(event));
    }, { passive: false });
    $('fit').onclick = () => this.fit();
    $('smaller').onclick = () => this.zoom(1 / 1.25);
    $('larger').onclick = () => this.zoom(1.25);
    $('save-html').onclick = () => this.saveHtml();
    $('edge-labels').onchange = () => { this.view.labels = $('edge-labels').checked; this.update(); };
    $('node-label').oninput = () => this.editModule({ label: $('node-label').value.trim() });
    $('node-fill').oninput = () => this.editModule({ fill: $('node-fill').value });
    $('fold-pins').onclick = () => {
      this.editModule({ expanded: !this.moduleSettings(this.selection.id).expanded });
      this.showSelection();
    };
    $('choose-pins').onclick = () => this.openPinSettings();
    $('pin-all').onclick = () => this.checkPins(true);
    $('pin-none').onclick = () => this.checkPins(false);
    $('pin-choices').onchange = () => this.countPins();
    $('pin-apply').onclick = () => {
      const visiblePins = [...$('pin-choices').querySelectorAll('input:checked')].map(input => input.value);
      this.editModule({ visiblePins, expanded: false });
      this.showSelection();
      $('pin-dialog').close();
    };
    $('pin-defaults').onclick = () => {
      const state = this.moduleSettings(this.selection.id);
      delete state.visiblePins;
      this.editModule({ expanded: false });
      this.showSelection();
      $('pin-dialog').close();
    };
    $('open-instance').onclick = () => this.open(this.modules.get(this.selection.id));
    $('reset-node').onclick = () => {
      delete this.view.modules[this.selection.id];
      this.update();
      this.showSelection();
    };
    $('wire-route').onchange = () => {
      const wire = this.wires.get(this.selection.id);
      if ($('wire-route').value === 'polyline') this.view.routes[wire.id] = this.defaultBends(wire);
      else delete this.view.routes[wire.id];
      this.cancelAdd();
      this.update();
      this.showSelection();
    };
    $('add-bend').onclick = () => {
      this.adding = !this.adding;
      $('add-bend').textContent = this.adding ? 'Cancel bend' : 'Add bend';
      this.graph.classList.toggle('adding-bend', this.adding);
      this.showSelection();
    };
    $('reset-bends').onclick = () => {
      const wire = this.wires.get(this.selection.id);
      this.view.routes[wire.id] = this.defaultBends(wire);
      this.cancelAdd();
      this.update();
    };
  }

  mount(scope) {
    this.model = this.models[scope.index];
    this.modules = new Map(this.model.symbols.map(module => [module.id, module]));
    this.view = this.layout[scope.path] ??= { modules: {}, routes: {}, labels: false };
    this.camera = { x: 0, y: 0, scale: 1 };
    this.drag = null;
    this.lastClick = null;
    this.cancelAdd();
    this.select(null);
    $('edge-labels').checked = this.view.labels;
    this.draw();
    this.fit();
  }

  moduleSettings(id) {
    return this.view.modules[id] || {};
  }

  editModule(change) {
    Object.assign(this.view.modules[this.selection.id] ??= {}, change);
    this.update();
  }

  visiblePins(module, expanded) {
    const state = this.moduleSettings(module.id);
    if (expanded) return new Set(module.pins.map(pin => pin.id));
    if (state.visiblePins) return new Set(state.visiblePins);
    return new Set(['left', 'right'].flatMap(side => {
      const pins = module.pins.filter(pin => pin.side === side);
      return (pins.length <= this.limit + 1 ? pins : pins.slice(0, this.limit)).map(pin => pin.id);
    }));
  }

  openPinSettings() {
    const module = this.modules.get(this.selection.id);
    const visible = this.visiblePins(module, false);
    $('pin-title').textContent = 'Visible pins · ' + (this.moduleSettings(module.id).label || module.label);
    const groups = ['left', 'right'].flatMap(side => {
      const pins = module.pins.filter(pin => pin.side === side);
      if (!pins.length) return [];
      const group = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = side === 'left' ? 'Left side' : 'Right side';
      group.append(legend);
      for (const pin of pins) {
        const label = document.createElement('label');
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.value = pin.id;
        input.checked = visible.has(pin.id);
        label.title = pin.name;
        label.append(input, pin.label);
        group.append(label);
      }
      return [group];
    });
    $('pin-choices').replaceChildren(...groups);
    this.countPins();
    $('pin-dialog').showModal();
  }

  countPins() {
    const inputs = [...$('pin-choices').querySelectorAll('input')];
    $('pin-count').textContent = inputs.filter(pin => pin.checked).length + ' / ' + inputs.length + ' visible';
  }

  checkPins(checked) {
    $('pin-choices').querySelectorAll('input').forEach(input => { input.checked = checked; });
    this.countPins();
  }

  expandFoldedPin(hit) {
    const pin = hit?.kind === 'pin' && this.pins.get(hit.id);
    if (!pin?.folded) return false;
    this.select({ kind: 'module', id: pin.owner });
    this.editModule({ expanded: true });
    this.showSelection();
    return true;
  }

  sampleState(names) {
    const states = new Set(names.filter(Boolean).map(this.recordingState));
    return states.size > 1 ? 'partial' : states.values().next().value || 'missing';
  }

  draw() {
    this.pins = new Map();
    const visible = new Map();
    const bounds = [];
    const modules = this.model.symbols.map(module => {
      const state = this.moduleSettings(module.id);
      const label = state.label || module.label;
      const position = snap(state.position || module.position);
      const selectedPins = this.visiblePins(module, state.expanded);
      const groups = ['left', 'right'].map(side => {
        const pins = module.pins.filter(pin => pin.side === side);
        const shown = pins.filter(pin => selectedPins.has(pin.id));
        const hidden = pins.filter(pin => !selectedPins.has(pin.id));
        if (!hidden.length) return shown;
        return [...shown, { id: module.id + ':' + side, side,
          label: '+' + hidden.length + (hidden.length === 1 ? ' pin' : ' pins'), folded: hidden, width: 1 }];
      });
      const width = Math.max(module.width, label.length * 7.5 + 40,
        groups.reduce((sum, pins) => sum + Math.max(0, ...pins.map(p => p.label.length * 7)), 40));
      const height = 45 + 22 * Math.max(1, ...groups.map(group => group.length));
      const left = position.x - width / 2, top = position.y - height / 2;
      bounds.push({ id: module.id, left, top, right: left + width, bottom: top + height,
        pinLeft: groups[0].length ? PIN_REACH : 0, pinRight: groups[1].length ? PIN_REACH : 0 });
      const active = this.isSelected('module', module.id);
      const group = svg('g', { 'data-module': module.id, 'data-x': position.x, 'data-y': position.y,
        class: 'module-symbol ' + module.kind + (active ? ' active' : ''),
        role: 'button', tabindex: 0, 'aria-label': label });
      group.append(svg('rect', { x: left, y: top, width, height, rx: 5, fill: state.fill || defaultFill[module.kind] }),
        svg('text', { x: position.x, y: top + 17, class: 'symbol-label', 'text-anchor': 'middle' }, label));
      if (module.subtitle && module.subtitle !== label) {
        group.append(svg('text', { x: position.x, y: top + 31, class: 'symbol-type', 'text-anchor': 'middle' }, module.subtitle));
      }
      for (const pins of groups) pins.forEach((pin, i) => {
        const normal = pin.side === 'left' ? -1 : 1;
        const wall = normal < 0 ? left : left + width;
        const x = wall + normal * PIN_STEM, y = top + 53 + i * 22;
        this.pins.set(pin.id, { ...pin, x, y, normal, owner: module.id });
        for (const original of pin.folded || [pin]) visible.set(original.id, pin.id);
        const members = pin.folded || [pin];
        const selected = this.isSelected('pin', pin.id);
        const highlighted = selected || members.some(p => p.nets.some(name => this.highlightNets.has(name)));
        const classes = ['terminal', pin.width > 1 ? 'bus' : '', highlighted ? 'active' : ''].join(' ');
        const recording = this.sampleState(pin.folded ? pin.folded.map(p => p.name) : [pin.name]);
        const terminal = svg('g', { 'data-pin': pin.id, class: classes, role: 'button', tabindex: 0,
          'aria-label': pin.name || pin.label, 'aria-pressed': selected, 'data-samples': recording });
        terminal.append(svg('title', {}, pin.folded ? pin.folded.map(p => p.label).join('\n')
          : [pin.name, pin.direction, pin.expr, waveformView.stateLabels[recording]].filter(Boolean).join(' · ')),
        svg('line', { x1: wall, y1: y, x2: x, y2: y }),
        ...(highlighted ? [svg('circle', { cx: x, cy: y, r: 8, class: 'pin-halo' })] : []),
        svg('circle', { cx: x, cy: y, r: pin.width > 1 ? 5 : 4.4, class: 'pin-core' }),
        svg('circle', { class: 'pin-hit', cx: x, cy: y, r: 9 }),
        svg('text', { x: wall - normal * 7, y: y + 4, 'text-anchor': normal < 0 ? 'start' : 'end' }, pin.label));
        group.append(terminal);
      });
      return group;
    });
    $('symbols').replaceChildren(...modules);
    this.router = wireRouter.create(bounds);

    const groups = new Map();
    for (const wire of this.model.wires) {
      const source = visible.get(wire.source), target = visible.get(wire.target);
      const key = source + '/' + target;
      if (!groups.has(key)) groups.set(key, { source, target, members: [] });
      groups.get(key).members.push(wire);
    }
    this.wires = new Map();
    const paths = [], highlightedPaths = [], handles = [], blocked = [];
    for (const wire of groups.values()) {
      wire.id = wire.members.map(member => member.id).join('/');
      wire.names = [...new Set(wire.members.map(member => member.name))];
      const label = wire.names.length === 1 ? wire.members[0].label : wire.names.length + ' nets';
      const bus = wire.members.some(member => member.width > 1);
      const role = wire.members.every(member => member.role === wire.members[0].role) ? wire.members[0].role : 'data';
      this.wires.set(wire.id, wire);
      const a = this.pins.get(wire.source), b = this.pins.get(wire.target);
      const bends = this.view.routes[wire.id]?.map(snap);
      const offset = (Number(wire.members[0].id.slice(1)) % 9 - 4) * 7;
      const points = this.router.route(a, b, offset, bends);
      if (!points || points.length < 2) {
        blocked.push(label);
        continue;
      }
      const route = points.map(p => p.x + ',' + p.y).join(' ');
      const focused = this.isSelected('wire', wire.id) || this.isSelected('pin', wire.source) || this.isSelected('pin', wire.target);
      const active = focused || wire.names.some(name => this.highlightNets.has(name));
      const recording = this.sampleState(wire.names);
      const group = svg('g', { 'data-wire': wire.id, 'data-samples': recording,
        class: 'wire ' + role + (bus ? ' bus' : '') + (active ? ' active' : this.highlightNets.size ? ' dimmed' : '') });
      group.append(svg('title', {}, [...wire.names, waveformView.stateLabels[recording]].join('\n')),
        ...(active ? [svg('polyline', { class: 'wire-halo', points: route })] : []),
        svg('polyline', { class: 'wire-path', points: route }),
        svg('polyline', { class: 'wire-hit', points: route }));
      if (recording !== 'missing') {
        const i = Math.floor((points.length - 1) / 2);
        const p = points[i], q = points[i + 1];
        group.append(svg('circle', { class: 'wire-sample', cx: (p.x + q.x) / 2, cy: (p.y + q.y) / 2, r: 3.3 }));
      }
      const pos = (this.view.labels || wire.names.length > 1 || focused) && this.router.textPosition(points, label);
      if (pos) group.append(svg('text', { ...pos, 'text-anchor': 'middle', class: 'net-label' }, label));
      if (active && this.isSelected('wire', wire.id) && bends) {
        bends.forEach((p, i) => {
          if (this.router.exposed(p)) handles.push(svg('circle', { class: 'bend', cx: p.x, cy: p.y, r: 5, 'data-bend': i }));
        });
      }
      (active ? highlightedPaths : paths).push(group);
    }
    $('wires').replaceChildren(...paths, ...highlightedPaths);
    $('bends').replaceChildren(...handles);
    const status = $('route-status');
    status.textContent = blocked.length ? `${blocked.length} routes blocked by module placement. Move or fold the obstructing module.` : '';
    status.title = blocked.join(', ');
  }

  hit(event) {
    for (const kind of ['bend', 'pin', 'wire', 'module']) {
      const target = event.target.closest('[data-' + kind + ']');
      if (target) return { kind, id: target.dataset[kind] };
    }
    return null;
  }

  isSelected(kind, id) { return this.selection?.kind === kind && this.selection.id === id; }

  pixel(event) {
    const box = this.graph.getBoundingClientRect();
    return point(event.clientX - box.left - this.graph.clientLeft, event.clientY - box.top - this.graph.clientTop);
  }

  world(p) { return point((p.x - this.camera.x) / this.camera.scale, (p.y - this.camera.y) / this.camera.scale); }

  start(event) {
    if (event.button !== 0 && event.button !== 1) return;
    if (event.button === 1) event.preventDefault();
    const p = this.pixel(event);
    if (this.adding && event.button === 0) {
      const bend = snap(this.world(p));
      if (!this.router.exposed(bend)) {
        $('selection-caption').textContent = 'Place the bend clear of modules and pins';
        return;
      }
      this.view.routes[this.selection.id].push(bend);
      this.cancelAdd();
      this.update();
      this.showSelection();
      return;
    }
    const hit = event.button === 1 ? null : this.hit(event);
    if (hit?.kind !== 'module') this.lastClick = null;
    if (this.expandFoldedPin(hit)) return;
    if (hit && hit.kind !== 'bend') this.select(hit);
    if (hit) this.draw();
    if (hit && hit.kind !== 'module' && hit.kind !== 'bend') return;
    this.drag = { hit, p, button: event.button, moved: false, original: hit?.kind === 'module'
      ? snap(this.moduleSettings(hit.id).position || this.modules.get(hit.id).position)
      : hit?.kind === 'bend' ? snap(this.view.routes[this.selection.id][Number(hit.id)]) : this.camera };
    this.graph.setPointerCapture(event.pointerId);
  }

  move(event) {
    if (!this.drag) return;
    const { hit, p, original } = this.drag;
    const cursor = this.pixel(event);
    const dx = cursor.x - p.x, dy = cursor.y - p.y;
    if (!this.drag.moved && Math.hypot(dx, dy) < 3) return;
    this.drag.moved = true;
    if (!hit) {
      this.camera = { ...this.camera, x: original.x + dx, y: original.y + dy };
      this.transform();
      return;
    }
    const next = snap(point(original.x + dx / this.camera.scale, original.y + dy / this.camera.scale));
    if (hit.kind === 'module') {
      const state = this.view.modules[hit.id] ??= {};
      if (state.position?.x === next.x && state.position.y === next.y) return;
      state.position = next;
    } else {
      if (!this.router.exposed(next)) return;
      this.view.routes[this.selection.id][Number(hit.id)] = next;
    }
    this.draw();
  }

  finish(event) {
    const drag = this.drag;
    if (this.drag?.hit && this.drag.moved) this.persist();
    this.drag = null;
    if (event.type !== 'pointerup' || !drag || drag.moved) return;
    if (!drag.hit && drag.button === 0) {
      this.select(null);
      this.draw();
      return;
    }
    if (drag.hit?.kind !== 'module') return;
    const now = performance.now(), id = drag.hit.id;
    if (this.lastClick?.id === id && now - this.lastClick.time < 350) {
      this.lastClick = null;
      this.open(this.modules.get(id));
    } else this.lastClick = { id, time: now };
  }

  select(hit) {
    this.cancelAdd();
    this.selection = hit;
    const names = hit?.kind === 'pin' ? this.pins.get(hit.id)?.nets : hit?.kind === 'wire' ? this.wires.get(hit.id)?.names : [];
    this.highlightNets = new Set(names);
    this.showSelection();
    this.onSelection(this.signalNames());
  }

  showSelection() {
    const hit = this.selection;
    const module = hit?.kind === 'module' ? this.modules.get(hit.id) : null;
    const wire = hit?.kind === 'wire' ? this.wires.get(hit.id) : null;
    const pin = hit?.kind === 'pin' ? this.pins.get(hit.id) : null;
    $('module-settings').hidden = !module;
    $('wire-settings').hidden = !wire;
    $('selection-caption').textContent = this.adding ? 'Click the canvas to place a bend' : module?.label
      || (pin ? [pin.label, pin.direction, pin.expr].filter(Boolean).join(' · ') : '')
      || wire?.names.map(name => name.split('.').at(-1)).join(', ') || 'Select a module, pin or wire';
    if (module) {
      const state = this.moduleSettings(module.id);
      $('node-label').value = state.label || module.label;
      $('node-fill').value = state.fill || defaultFill[module.kind];
      $('open-instance').hidden = !module.href;
      $('choose-pins').hidden = !module.pins.length;
      $('fold-pins').hidden = this.visiblePins(module, false).size === module.pins.length;
      $('fold-pins').textContent = state.expanded ? 'Fold pins' : 'Expand all pins';
    }
    if (wire) {
      const polyline = !!this.view.routes[wire.id];
      $('wire-route').value = polyline ? 'polyline' : 'orthogonal';
      $('add-bend').hidden = $('reset-bends').hidden = !polyline;
    }
  }

  signalNames() {
    if (this.selection?.kind === 'pin') {
      const pin = this.pins.get(this.selection.id);
      return pin?.name ? [pin.name] : [];
    }
    if (this.selection?.kind === 'wire') return this.wires.get(this.selection.id)?.names || [];
    return [];
  }

  defaultBends(wire) {
    const a = this.pins.get(wire.source), b = this.pins.get(wire.target);
    const x = (a.x + b.x) / 2, y = (a.y + b.y) / 2;
    const bend = [point(x, y - 18), point(x, y + 18)].map(snap).find(this.router.exposed);
    return bend ? [bend] : [];
  }

  cancelAdd() {
    this.adding = false;
    $('add-bend').textContent = 'Add bend';
    this.graph.classList.remove('adding-bend');
  }

  open(module) {
    if (module?.href) location.hash = module.href;
  }

  transform() {
    const { x, y, scale } = this.camera;
    $('viewport').setAttribute('transform', `translate(${x} ${y}) scale(${scale})`);
    let pitch = GRID * scale;
    while (pitch < 4) pitch *= 5;
    this.graph.style.backgroundSize = `${pitch}px ${pitch}px`;
    this.graph.style.backgroundPosition = `${x - pitch / 2}px ${y - pitch / 2}px`;
  }

  fit() {
    const box = $('viewport').getBBox();
    const w = this.graph.clientWidth, h = this.graph.clientHeight;
    const scale = Math.max(.02, Math.min(1.35, (w - 48) / Math.max(1, box.width), (h - 42) / Math.max(1, box.height)));
    this.camera = { scale, x: (w - box.width * scale) / 2 - box.x * scale,
      y: (h - box.height * scale) / 2 - box.y * scale };
    this.transform();
  }

  zoom(factor, anchor = point(this.graph.clientWidth / 2, this.graph.clientHeight / 2)) {
    const world = this.world(anchor);
    const scale = Math.max(.02, Math.min(5, this.camera.scale * factor));
    this.camera = { scale, x: anchor.x - world.x * scale, y: anchor.y - world.y * scale };
    this.transform();
  }

  update() {
    this.draw();
    this.persist();
  }

  persist() {
    try {
      localStorage.setItem(this.storageKey, JSON.stringify(this.layout));
      $('save-status').textContent = 'Saved in this browser';
    } catch {
      $('save-status').textContent = 'Save HTML to keep edits';
    }
  }

  saveHtml() {
    const copy = document.documentElement.cloneNode(true);
    for (const id of ['symbols', 'wires', 'bends', 'chart', 'signals', 'samples', 'series', 'logic-drivers', 'source-code', 'pin-choices']) {
      copy.querySelector('#' + id).replaceChildren();
    }
    copy.querySelector('#source-dialog').removeAttribute('open');
    copy.querySelector('#pin-dialog').removeAttribute('open');
    copy.querySelector('#chart').removeAttribute('class');
    copy.querySelector('#chart').removeAttribute('style');
    copy.querySelector('#save-status').textContent = '';
    const parts = [['layout-data', this.layout]];
    if ($('wave-root')) parts.push(['wave-root-data', $('wave-root').value.trim()]);
    for (const [id, data] of parts) {
      copy.querySelector('#' + id).textContent = JSON.stringify(data).replaceAll('<', '\\u003c');
    }
    const url = URL.createObjectURL(new Blob(['<!doctype html>\n', copy.outerHTML], { type: 'text/html;charset=utf-8' }));
    const link = document.createElement('a');
    const name = decodeURIComponent(location.pathname.split('/').at(-1) || 'architecture').replace(/\.html$/i, '');
    link.href = url;
    link.download = name + '-layout.html';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
