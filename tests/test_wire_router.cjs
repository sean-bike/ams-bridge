const { test } = require('node:test');
const assert = require('node:assert/strict');
const { create, crosses } = require('../src/ams_bridge/canvas/wire_router.js');

const source = { x: 12, y: 10, normal: 1 };
const sink = { x: 108, y: 30, normal: -1 };
const blocker = { left: 40, right: 80, top: -30, bottom: 60 };
const box = { left: 120, right: 156, top: 0, bottom: 70 };
const boxes = [blocker, box, { left: -30, right: 0, top: 0, bottom: 50 }];

function assertClear(route, obstacles) {
  assert.deepEqual(route[0], source);
  assert.deepEqual(route.at(-1), sink);
  route.slice(1).forEach((p, i) => obstacles.forEach(rect => assert.ok(!crosses(route[i], p, rect))));
}

test('rectilinear wire avoids a rectangle that blocks both L routes', () => {
  const route = create(boxes).route(source, sink, 0);
  assertClear(route, boxes);
  assert.ok(route.slice(1).every((p, i) => route[i].x === p.x || route[i].y === p.y));
});

test('a manual waypoint survives while a colliding segment gets a detour', () => {
  const bend = { x: 64, y: -65 };
  const route = create(boxes).route(source, sink, 0, [bend]);
  assertClear(route, boxes);
  assert.ok(route.some(p => p.x === bend.x && p.y === bend.y));
});

test('a pin covered by a moved symbol reports a blocked route', () => {
  const cover = { left: 8, right: 30, top: 5, bottom: 15 };
  assert.equal(create([...boxes, cover]).route(source, sink, 0), null);
});

test('wires avoid a foreign pin bank even where the symbol body is clear', () => {
  const module = { id: 'third', left: 36, right: 66, top: -5, bottom: 30, pinLeft: 19 };
  const bank = { ...module, left: module.left - module.pinLeft };
  const a = { x: 29, y: -40, normal: 1 };
  const b = { x: 29, y: 68, normal: -1 };
  const router = create([module]);
  for (const bends of [undefined, [{ x: 12, y: -26 }]]) {
    const route = router.route(a, b, 0, bends);
    assert.ok(route);
    assert.ok(route.slice(1).every((p, i) => !crosses(route[i], p, bank)));
  }
});

test('terminal leads may escape their own pin banks horizontally', () => {
  const first = { id: 'first', left: -30, right: 0, top: 0, bottom: 50, pinRight: 19 };
  const last = { id: 'last', left: 120, right: 156, top: 0, bottom: 70, pinLeft: 19 };
  const a = { ...source, owner: first.id };
  const b = { ...sink, owner: last.id };
  const route = create([first, last, blocker]).route(a, b, 0);
  assert.deepEqual(route[0], a);
  assert.deepEqual(route.at(-1), b);
  assert.equal(route[1].y, a.y);
  assert.ok(route[1].x >= first.right + first.pinRight);
  assert.equal(route.at(-2).y, b.y);
  assert.ok(route.at(-2).x <= last.left - last.pinLeft);
  route.slice(1).forEach((p, i) => {
    assert.ok(!crosses(route[i], p, blocker));
    assert.ok(!crosses(route[i], p, first));
    assert.ok(!crosses(route[i], p, last));
  });
});
