'use strict';

const wireRouter = (() => {
  const point = (x, y) => ({ x, y });
  const length = (a, b) => Math.abs(a.x - b.x) + Math.abs(a.y - b.y);

  function inside(p, box) {
    return box.left < p.x && p.x < box.right && box.top < p.y && p.y < box.bottom;
  }

  function crosses(a, b, box) {
    let enter = 0, leave = 1;
    for (const [start, stop, low, high] of [
      [a.x, b.x, box.left, box.right], [a.y, b.y, box.top, box.bottom],
    ]) {
      const delta = stop - start;
      if (!delta) {
        if (start <= low || start >= high) return false;
        continue;
      }
      const first = (low - start) / delta, last = (high - start) / delta;
      enter = Math.max(enter, Math.min(first, last));
      leave = Math.min(leave, Math.max(first, last));
    }
    return enter < leave;
  }

  function create(bounds) {
    const boxes = bounds.map(b => ({
      id: b.id,
      left: b.left - (b.pinLeft || 0) - 6, right: b.right + (b.pinRight || 0) + 6,
      top: b.top - 6, bottom: b.bottom + 6,
    }));
    const owners = new Map(boxes.filter(box => box.id !== undefined).map(box => [box.id, box]));
    const clear = (a, b) => !boxes.some(box => crosses(a, b, box));
    const exposed = p => !boxes.some(box => inside(p, box));
    const xTracks = boxes.flatMap(b => [b.left, b.right]);
    const yTracks = boxes.flatMap(b => [b.top, b.bottom]);

    function detour(a, b) {
      // Search only endpoint tracks and padded rectangle edges.
      const ordered = tracks => [...new Set(tracks)].sort((x, y) => x - y);
      const xs = ordered([...xTracks, a.x, b.x]), ys = ordered([...yTracks, a.y, b.y]);
      const endX = xs.indexOf(b.x), endY = ys.indexOf(b.y);
      const start = { i: xs.indexOf(a.x), j: ys.indexOf(a.y), axis: 0, cost: 0, score: length(a, b) };
      const open = [start], best = new Map();
      const keyFor = (i, j, axis) => (j * xs.length + i) * 3 + axis;
      while (open.length) {
        const next = open.reduce((index, p, i) => p.score < open[index].score ? i : index, 0);
        const node = open.splice(next, 1)[0];
        if (node.cost > (best.get(keyFor(node.i, node.j, node.axis)) ?? Infinity)) continue;
        if (node.i === endX && node.j === endY) {
          const route = [];
          for (let step = node; step; step = step.previous) route.push(point(xs[step.i], ys[step.j]));
          return route.reverse();
        }
        const p = point(xs[node.i], ys[node.j]);
        for (const [di, dj, axis] of [[1, 0, 1], [-1, 0, 1], [0, 1, 2], [0, -1, 2]]) {
          const i = node.i + di, j = node.j + dj;
          if (i < 0 || j < 0 || i >= xs.length || j >= ys.length) continue;
          const q = point(xs[i], ys[j]);
          const cost = node.cost + length(p, q) + (node.axis && node.axis !== axis ? 16 : 0);
          const key = keyFor(i, j, axis);
          if (cost >= (best.get(key) ?? Infinity) || !clear(p, q)) continue;
          best.set(key, cost);
          open.push({ i, j, axis, cost, score: cost + length(q, b), previous: node });
        }
      }
      return null;
    }

    function orthogonal(a, b, offset) {
      const low = Math.min(a.x, b.x), high = Math.max(a.x, b.x);
      const lane = Math.max(low, Math.min(high, (low + high) / 2 + offset));
      for (const legs of [[point(lane, a.y), point(lane, b.y)], [point(a.x, b.y)], [point(b.x, a.y)]]) {
        const route = [a, ...legs, b];
        if (route.every((p, i) => !i || clear(route[i - 1], p))) return route;
      }
      return detour(a, b);
    }

    function pinExit(pin) {
      const owner = owners.get(pin.owner);
      const candidates = [point(pin.x + pin.normal * 15, pin.y)];
      if (owner) candidates.push(point(pin.normal < 0 ? owner.left : owner.right, pin.y));
      candidates.push(pin);
      // Only the terminal's own horizontal lead may pass through its keepout.
      return candidates.find(end => exposed(end) && !boxes.some(box => box !== owner && crosses(pin, end, box)));
    }

    function route(a, b, offset, bends) {
      const start = pinExit(a), end = pinExit(b);
      if (!start || !end) return null;
      const stops = [start, ...(bends || []).filter(exposed), end];
      const anchors = new Set(stops);
      const route = [a, stops[0]];
      for (let i = 1; i < stops.length; i++) {
        const from = stops[i - 1], to = stops[i];
        const leg = bends && clear(from, to) ? [from, to] : orthogonal(from, to, offset);
        if (!leg) return null;
        route.push(...leg.slice(1, -1), to);
      }
      route.push(b);
      const distinct = route.filter((p, i) => !i || length(p, route[i - 1]));
      return distinct.filter((p, i) => {
        if (!i || i === distinct.length - 1 || anchors.has(p)) return true;
        const a = distinct[i - 1], b = distinct[i + 1];
        const straight = (a.x === p.x && p.x === b.x) || (a.y === p.y && p.y === b.y);
        return !straight || length(a, p) + length(p, b) > length(a, b);
      });
    }

    function textPosition(route, text) {
      const halfWidth = text.length * 3.6 + 4;
      const legs = route.slice(1).map((p, i) => [route[i], p]).sort(([a, b], [c, d]) => length(c, d) - length(a, b));
      for (const [a, b] of legs) {
        for (const t of [.5, .33, .67]) {
          const x = a.x + (b.x - a.x) * t, y = a.y + (b.y - a.y) * t - 6;
          if (!boxes.some(box => box.left < x + halfWidth && box.right > x - halfWidth &&
                                 box.top < y + 4 && box.bottom > y - 12)) return point(x, y);
        }
      }
      return null;
    }

    return { route, exposed, textPosition };
  }

  return { create, crosses };
})();

if (typeof module !== 'undefined') module.exports = wireRouter;
