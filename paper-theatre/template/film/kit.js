// Narration anchors, pose selection and graphic cues.
import {
  seg, polyline, ease, pop, drop, paper, place, circlePts, stripPts, arrowPts, chip,
} from './engine.js';
import { COL, chipStyle, stamp } from './stage.js';

/** A word cue refers to an actual spoken word. Repeated matches are numbered from 1. */
export function anchorsOf(tl) {
  const L = Object.fromEntries(tl.lines.map((l) => [l.id, l]));
  const norm = (word) => word.normalize('NFC').toLowerCase().replace(/^[\p{P}\s]+/u, '');
  function find(id, prefix, occurrence, key) {
    if (!L[id]) throw new Error('Missing line ' + id);
    const stem = norm(prefix);
    if (!stem || !Number.isInteger(occurrence) || occurrence < 1) throw new Error('Invalid word cue in ' + id);
    const word = L[id].words?.filter(({ w }) => norm(w).startsWith(stem))[occurrence - 1];
    if (!Number.isFinite(word?.[key])) {
      throw new Error('Missing word timing in ' + id + ' for "' + prefix + '" #' + occurrence);
    }
    return word[key];
  }
  const wt = (id, prefix, occurrence = 1) => find(id, prefix, occurrence, 's');
  const we = (id, prefix, occurrence = 1) => find(id, prefix, occurrence, 'e');
  return { L, wt, we };
}

/** Poses are ordered [time, image] pairs. Hold each pose until the next cue. */
export function poseAt(t, poses) {
  return poses.findLast(([at]) => at <= t)?.[1];
}

/** A word card on the stage (not a caption): pops at t0, leaves at t1. */
export function label(ctx, text, S, o) {
  const { t0 = -1e9, t1 = Infinity, size = 44, seed = 1, rot = 0 } = o;
  let s = pop(S, t0, 0.25);
  if (Number.isFinite(t1)) s *= drop(S, t1, 0.18);
  if (o.stamp) s = stamp(S, t0) * (Number.isFinite(t1) ? drop(S, t1, 0.18) : 1);
  if (s <= 0.005) return;
  const style = o.style || chipStyle(text);
  chip(ctx, text, { x: o.x, y: o.y, size, seed, rot, s, lift: o.lift ?? 0.9, ...style, ...(o.fill ? { fill: o.fill } : {}), ...(o.color ? { color: o.color } : {}) });
}

/** A paper pin stamped onto a map. */
export function pin(ctx, S, [x, y], t0, fill = COL.red, r = 16, seed = 1) {
  const s = stamp(S, t0);
  if (s <= 0) return;
  paper(ctx, place(circlePts(r, seed, 0.06, 24), { x, y, s }), { fill, rim: 3, rimColor: COL.cream, lift: 0.8 });
}

/** An arrow of paper growing along a polyline between t0 and t0 + d. */
export function trail(ctx, S, pts, t0, d = 0.8, fill = COL.red, th = 12, seed = 1, t1 = Infinity) {
  if (S < t0) return;
  if (Number.isFinite(t1) && S > t1) return;
  const { total, at } = polyline(pts);
  const head = total * ease.inOut(seg(S, t0, t0 + d));
  if (head < 2) return;
  // dashed paper strip: the cut-out look of a route on a map
  for (let s = 0; s < head - 18; s += 34) {
    const [x0, y0] = at(s), [x1, y1] = at(Math.min(head - 18, s + 20));
    paper(ctx, stripPts(x0, y0, x1, y1, th, th, seed + s, 1), { fill, rim: 2, rimColor: COL.cream, lift: 0.5 });
  }
  const [hx, hy] = at(head), [px, py] = at(head - 6);
  paper(ctx, place(arrowPts(th * 1.9, seed), { x: hx, y: hy, rot: (Math.atan2(hy - py, hx - px) * 180) / Math.PI }), { fill, rim: 2, rimColor: COL.cream, lift: 0.6 });
}

/** The point a fraction f (0..1) of the way along a polyline: a cargo riding a trail. */
export function along(pts, f) {
  const path = polyline(pts);
  return path.at(path.total * f);
}
