import assert from 'node:assert/strict';
import test from 'node:test';
import { FPS, stepped, loadImages, polyline } from '../template/film/engine.js';
import { camera, dark, drift, foreground, grounded, headline, photo, plate, shots, vehicle, walk } from '../template/film/direction.js';
import { flicker, haze, rain, smoke, splashes } from '../template/film/atmosphere.js';
import { boardTitle, credit, endBoard, rubberStamp, scan, sourceLabel, tableTop, tag, wall } from '../template/film/documents.js';
import { anchorsOf, poseAt } from '../template/film/kit.js';
import { transition } from '../template/film/transitions.js';
import { createFilm, soundCues } from '../template/film/film.js';
import { geoLayer, mapView, lineOn } from '../template/film/geo.js';

// Capture drawing commands to check geometry and seek order without a browser.
const events = [];
const ctx = new Proxy({ globalAlpha: 1, canvas: { width: 1920, height: 1080 },
  measureText: (s) => ({ width: s.length * 22 }),
  createRadialGradient: () => ({ addColorStop() {} }),
  createLinearGradient: () => ({ addColorStop() {} }),
  createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
}, { get: (target, key) => target[key] ?? ((...args) => events.push([key, ...args])) });
globalThis.Path2D = class {
  moveTo() {} lineTo() {} closePath() {}
  addPath(p, matrix) { events.push(['projection', matrix]); }
};
globalThis.document = { createElement: () => ({ getContext: () => ctx }) };

const tl = { duration: 5, lines: [{ id: 's1_01', scene: 1, start: 0.1, end: 4.5,
  words: [{ w: '„Żagle', s: 0.1, e: 0.9 }, { w: 'żagiel', s: 2, e: 2.4 }] }] };
const img = { width: 1200, height: 600 };

test('line and word timing uses the spoken occurrence or identifies the missing cue', () => {
  const { wt, we } = anchorsOf(tl);
  assert.equal(wt('s1_01', 'żag'), 0.1);
  assert.equal(we('s1_01', 'ŻAG', 2), 2.4);
  assert.throws(() => wt('s1_01', 'żag', 3), /s1_01.*żag.*#3/);
  assert.throws(() => wt('s1_01', 'missing'), /missing/);
  assert.throws(() => wt('s2_01', 'żag'), /s2_01/);
});

test('the opening moves at 30 unique positions per second and can render out of order', () => {
  assert.equal(FPS, 30);
  const frames = Array.from({ length: FPS }, (_, i) => i / FPS);
  assert.equal(new Set(frames.map(t => stepped(t))).size, 30);
  assert.equal(new Set(frames.map(t => stepped(t, 15))).size, 15);
  const film = createFilm(tl, {}, { grain: [1, 2, 3], brush: img });
  const position = (t) => {
    events.length = 0;
    film.draw(ctx, t);
    return events.find(([key]) => key === 'translate').slice(1);
  };
  assert.equal(new Set(frames.map(t => position(0.25 + t)[1])).size, 30);
  const original = position(0.25);
  position(2);
  assert.deepEqual(original, position(0.25));
  assert.equal(soundCues(tl)[0].t, 0.1);
  assert.throws(() => createFilm({ lines: [{ scene: 3 }] }, {}, {}), /Missing scene 3/);
});

test('image paths distinguish cutouts and photographs and decoding failures stop the shot', async () => {
  globalThis.Image = class { async decode() { if (this.src.includes('lost')) throw new Error(); } };
  const assets = await loadImages(['boat', 'photo/a.jpg', 'plan/c.webp']);
  assert.deepEqual(Object.values(assets).map((im) => im.src), ['fig/boat.png', 'photo/a.jpg', 'plan/c.webp']);
  await assert.rejects(loadImages(['lost']), /fig\/lost.png/);
});

test('camera covers both formats, follows a feature and allows foreground parallax', () => {
  const keys = [[1, 0.5, 0.5, 1], [3, 0.6, 0.5, 2]];
  const view = camera(img, 2, keys);
  assert.deepEqual(view.pt(0.55, 0.5), [960, 540]);
  assert.ok(view.pt(0.55, 0.5, 2)[0] < 960);
  const vertical = camera(img, 2, [[1, 1, 0, 1]], { w: 1080, h: 1920 });
  assert.deepEqual(vertical.pt(1, 0), [1080, 0]);
  assert.throws(() => camera(img, 2, keys.toReversed()), /camera/);
  events.length = 0;
  plate(ctx, img, view);
  assert.deepEqual(events[1], ['drawImage', img, view.x, view.y, view.dw, view.dh]);
});

test('cuts follow the timeline, including a dissolve and random access after a seek', () => {
  const seen = [];
  const draw = shots([
    { from: 0, draw: (_, { q }) => seen.push(['a', q]) },
    { from: 2, mix: 1, draw: (_, { q }) => seen.push(['b', q]) },
  ], 4);
  draw(ctx, 3);
  draw(ctx, 2.5);
  draw(ctx, 0.5);
  assert.deepEqual(seen, [['b', 0.5], ['a', 1], ['b', 0.25], ['a', 0.25]]);
  assert.throws(() => shots([{ from: 1 }, { from: 1 }], 3), /order/);
  assert.throws(() => shots([{ from: 1 }, { from: 2, mix: 2 }], 3), /dissolve/);
  assert.equal(poseAt(2, [[0, 'stand'], [2, 'point']]), 'point');
});

test('a print preserves crop aspect, cast shadow and subject use the same pivot, dust seeks cleanly', () => {
  events.length = 0;
  photo(ctx, img, { x: 100, y: 120, w: 200, crop: [0.25, 0, 0.5, 1] });
  assert.deepEqual(events.find(([key]) => key === 'drawImage').slice(2), [300, 0, 600, 600, -100, -100, 200, 200]);
  assert.throws(() => photo(ctx, img, { crop: [0, 0, 2, 1] }), /crop/);
  events.length = 0;
  grounded(ctx, img, { x: 30, y: 40, h: 200, flip: true });
  assert.equal(events.filter(([key, x, y]) => key === 'translate' && x === 30 && y === 40).length, 2);
  function dust(t) {
    events.length = 0;
    drift(ctx, t, { x: 100, y: 100, seed: 9 });
    return events.slice();
  }
  assert.notDeepEqual(dust(1.5), dust(2.5));
  const first = dust(2.5);
  dust(3);
  assert.deepEqual(first, dust(2.5));
});

test('a step lifts the figure, not its shadow, and part of the set can cover its feet', () => {
  events.length = 0;
  const step = walk(0.75, 0, 3);
  assert.ok(step.dy < 0);
  assert.deepEqual(walk(3, 0, 3), { dy: 0, rot: 0 });
  grounded(ctx, img, { x: 30, y: 40, h: 200, ...step });
  assert.deepEqual(events.filter(([k]) => k === 'translate').map(([, , y]) => y).filter((y) => Math.abs(y - 40) < 9), [40, 40 + step.dy]);
  const view = camera(img, 0, [[0, 0.5, 0.5, 1]]);
  events.length = 0;
  foreground(ctx, img, view, [[0, 0.8], [1, 0.8], [1, 1], [0, 1]]);
  const order = events.map(([k]) => k);
  assert.ok(order.indexOf('clip') >= 0 && order.indexOf('clip') < order.indexOf('drawImage'));
});

test('wheels cover the distance the vehicle travels and spoked gaps stay in place', () => {
  const turn = (distance, wheel, flip = false) => {
    events.length = 0;
    vehicle(ctx, img, { x: 0, y: 0, w: 1000, flip }, { wheels: [{ u: 0.5, v: 0.8, r: 0.1, ...wheel }], distance });
    return events.filter(([k]) => k === 'rotate').at(-1)[1];
  };
  assert.ok(Math.abs(turn(Math.PI * 200, {}) - 2 * Math.PI) < 1e-9);
  assert.ok(Math.abs(turn(Math.PI * 200, { roll: 0.2 }) - Math.PI) < 1e-9);
  assert.equal(turn(50, {}), -turn(50, {}, true));
  for (const d of [30, 77, 400]) assert.ok(Math.abs(turn(d, { spokes: 12 })) <= Math.PI / 12 + 1e-9);
});

test('weather and smoke repeat exactly at the same time and move between frames', () => {
  const effects = [(t) => rain(ctx, t), (t) => splashes(ctx, t, { top: 800 }), (t) => smoke(ctx, t, { x: 10, y: 20 }), (t) => haze(ctx, t)];
  for (const effect of effects) {
    const at = (t) => { events.length = 0; effect(t); return JSON.stringify(events.filter(([k]) => k !== 'putImageData')); };
    const first = at(2);
    assert.notEqual(first, at(2.1));
    assert.equal(first, at(2));
  }
  assert.ok([0, 0.3, 7.7].every((t) => flicker(t) >= 0 && flicker(t) <= 1));
  assert.equal(events.filter(([k]) => k === 'putImageData').length, 0);
});

test('documents name their text for the layout check and appear on cue', () => {
  const seen = [];
  globalThis.__label = (text, ...box) => seen.push([text, box.every(Number.isFinite)]);
  tag(ctx, 0.9, 'Rome', { x: 10, y: 10, t0: 1 });
  rubberStamp(ctx, 0.5, 'GOSSIP', { x: 500, y: 500, t0: 1 });
  assert.deepEqual(seen, []);
  tag(ctx, 2, ['Rome', 'in the year 100'], { x: 10, y: 10, t0: 1, t1: 3, align: 'right' });
  tag(ctx, 3, 'Rome', { x: 10, y: 10, t0: 1, t1: 3 });
  rubberStamp(ctx, 0.9, 'GOSSIP', { x: 500, y: 500, t0: 1 });
  boardTitle(ctx, [{ text: 'Letters', size: 200, y: 500 }]);
  assert.deepEqual(seen, [['Rome in the year 100', true], ['GOSSIP', true], ['Letters', true]]);
  delete globalThis.__label;
  credit(ctx, 'Photo: museum');
  tableTop(ctx); wall(ctx, { dado: '#402020' });
  const page = scan(ctx, 5, img, [[0, 0.2, 0.2, 900], [4, 0.6, 0.5, 2000]], { rot: 0, marks: [{ box: [0.1, 0.1, 0.4, 0.05], t0: 1 }] });
  assert.deepEqual(page.pt(0.6, 0.5), [960, 540]);
  assert.deepEqual(page.pt(0.7, 0.5), [1160, 540]);
});

test('title wrapping balances rows and respects manual breaks', () => {
  events.length = 0;
  headline(ctx, 'Moon over calm seas', { x: 200, y: 200, w: 320 });
  assert.deepEqual(events.filter(([k]) => k === 'fillText').map(([, row]) => row), ['Moon over', 'calm seas']);
  events.length = 0;
  headline(ctx, 'Look\ncloser', { x: 200, y: 200, w: 320 });
  assert.equal(events.filter(([k]) => k === 'fillText').length, 2);
  assert.throws(() => headline(ctx, 'long', { w: 1 }), /Recompose/);
});

test('a local map and its markers agree through rotation, zoom and polygon holes', () => {
  const lake = geoLayer({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Polygon',
    coordinates: [[[10, 52], [11, 52], [11, 53], [10, 52]], [[10.5, 52.1], [10.6, 52.1], [10.6, 52.2], [10.5, 52.1]]] } }] },
    { fill: '#335577', minZoom: 1000 });
  const view = { base: 'local', layers: [lake], lon: 10.5, lat: 52.5, rot: -7, zoom: 1500 };
  const map = mapView(null, view);
  events.length = 0;
  map.draw(ctx);
  const [, m] = events.find(([key]) => key === 'projection');
  const [u, v] = [10.6, 52.1], [x, y] = map.pt([u, v]);
  assert.ok(Math.hypot(m.a * u + m.c * v + m.e - x, m.b * u + m.d * v + m.f - y) < 1e-8);
  assert.ok(events.some(([k, p, rule]) => k === 'fill' && rule === 'evenodd'));
  assert.throws(() => mapView(null, { ...view, zoom: 10 }), /No local/);
  assert.throws(() => mapView(null, { ...view, lon: 120 }), /No local/);
  assert.throws(() => mapView(null, { ...view, base: 'overview' }), /overview data/);
});

test('route reveal measures distance even for two points or repeated waypoints', () => {
  const v = { pt: p => p, clip: (_, fn) => fn() };
  const path = [[0, 0], [1, 0], [1, 0], [100, 0]];
  assert.deepEqual(polyline(path).at(1), [1, 0]);
  for (const line of [path, [[0, 0], [100, 0]]]) {
    assert.deepEqual(lineOn(ctx, 1, v, line, 0, 2), [50, 0]);
    assert.deepEqual(lineOn(ctx, 2, v, line, 0, 2), [100, 0]);
  }
});

test('chapter transitions draw their title without scene-specific artwork', () => {
  for (const kind of ['fala', 'zagiel', 'pergamin', 'cegly', 'plomienie', 'pieczec', 'kurtyna', 'deska', 'paski']) {
    events.length = 0;
    transition(ctx, 2, { T: 2.2, hold: 1.1, title: 'The lagoon', kind }, { brush: img });
    assert.ok(events.some(([key, text]) => key === 'fillText' && text === 'The lagoon'), kind);
  }
});

test('darkness covers either format and opens a pool for every light', () => {
  for (const [width, height] of [[1920, 1080], [1080, 1920]]) {
    const target = Object.create(ctx, { canvas: { value: { width, height } } });
    events.length = 0;
    dark(target, 0.5, [{ x: 300, y: 200, r: 90 }, { x: 700, y: 400, r: 60, k: 0.5 }]);
    assert.deepEqual(events.filter(([k]) => k === 'drawImage').at(-1).slice(2), [0, 0, width, height]);
    assert.equal(events.filter(([k, , , w]) => k === 'fillRect' && (w === 180 || w === 120)).length, 2);
  }
  events.length = 0;
  dark(ctx, 0);
  assert.equal(events.length, 0);
});

test('the source label leaves on time and the end board needs a channel name', () => {
  const at = (t, draw) => { events.length = 0; draw(t); return events.length; };
  const label = (t) => sourceLabel(ctx, t, ['A traveller', '150 years later'], { t0: 1 });
  assert.deepEqual([at(0.5, label), at(7, label)], [0, 0]);
  assert.ok(at(3, label) > 0);
  assert.throws(() => endBoard(ctx, 2, { t0: 1 }), /CHANNEL/);
  assert.equal(at(0.9, (t) => endBoard(ctx, t, { t0: 1, name: 'Channel' })), 0);
  endBoard(ctx, 3, { t0: 1, name: 'Channel' });
  assert.ok(events.some(([k, text]) => k === 'fillText' && text === 'Channel'));
});
