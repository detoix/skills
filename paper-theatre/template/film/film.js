// The whole film as one pure function of time: every frame starts from the bare stage, then scenes in order,
// the timeline rail on the apron, paper grain on top.
// Every movement uses frame time. Individual actions can opt into held poses or paper jitter.
// Scene k starts at a transition just before its first line; everything inside hangs off the narration.
import { W, H } from './engine.js';
import { COL, grain, makeRail } from './stage.js';
import { transition, transitionSound } from './transitions.js';
import * as s1 from './scenes/s1.js';
// import * as s2 from './scenes/s2.js';  // one module per scene, in order

const MODULES = [s1];

/** Seconds between a scene's transition and its first line (keep in step with tools/build_audio.py WIPE_LEAD). */
export const WIPE_LEAD = 0.55;

// Zmiana rozdziału: przejście zasłania kadr, karta z tytułem wisi w czasie gestu muzycznego, plan odsłania się tuż przed pierwszą kwestią.
const CHAPTERS = {
  // 2: ['fala', 'Chapter title'],   optional title card between scenes
};
function chapterCut(scene, T) {
  if (!CHAPTERS[scene]) return null;
  const [kind, title] = CHAPTERS[scene];
  if (!kind || !title?.trim()) throw new Error(`Scene ${scene}: add a transition kind and chapter title to CHAPTERS in film/film.js`);
  return { T, kind, title, seed: scene * 3 + 1, close: 0.75, hold: 1.55, open: 0.5 };
}

/** Wipe times between scenes: WIPE_LEAD before the first line of every scene after the first. */
export function sceneCuts(tl) {
  const cuts = [];
  const last = Math.max(...tl.lines.map((l) => l.scene));
  for (let k = 2; k <= last; k++) {
    const first = tl.lines.find((l) => l.scene === k);
    if (first) cuts.push({ scene: k, T: first.start - WIPE_LEAD });
  }
  return cuts;
}

/** Scene modules on this timeline, in order: [{ m, n }]. */
export function present(tl) {
  const have = new Set(tl.lines.map((l) => l.scene));
  if (!have.size) throw new Error('Empty timeline');
  for (const n of have) {
    if (!MODULES[n - 1]) throw new Error('Missing scene ' + n + ' in film/film.js MODULES');
  }
  return MODULES.map((m, i) => ({ m, n: i + 1 })).filter(({ n }) => have.has(n));
}

/** Images of the scenes on this timeline. A pilot loads only its own. */
export function figuresFor(tl) {
  return [...new Set(present(tl).flatMap(({ m }) => m.FIGURES))];
}

// For a date or date range, add [lineId, startYear, endYear, label].
const ERAS = [];
export function railCues(tl) {
  const L = Object.fromEntries(tl.lines.map((l) => [l.id, l]));
  return ERAS.filter(([id]) => L[id]).map(([id, a, b, label]) => ({ t: L[id].start + 0.2, a, b, label }));
}

/** Sound cues of every scene, for tools/build_audio.py. */
export function soundCues(tl) {
  const c = present(tl).flatMap(({ m }) => m.soundCues(tl));
  for (const { T, scene } of sceneCuts(tl)) {
    const card = chapterCut(scene,T);
    if (card) transitionSound((t, name, gain) => c.push({ t: +Math.max(0, t).toFixed(3), name, gain }), card);
  }
  railCues(tl).forEach(({ t }) => { c.push({ t: +t.toFixed(3), name: 'swish', gain: 0.35 }); c.push({ t: +(t + 0.9).toFixed(3), name: 'pop', gain: 0.35 }); });
  return c.sort((a, b) => a.t - b.t);
}

export function createFilm(tl, img, tex) {
  const cuts = sceneCuts(tl);
  const cards = cuts.map(({T,scene})=>chapterCut(scene,T)).filter(Boolean);
  const scenes = present(tl).map(({ m, n }) => {
    const c = cuts.find((x) => x.scene === n);
    const next = cuts.find((x) => x.scene > n);
    const span = { from: c?.T ?? 0, to: next?.T ?? tl.duration };
    return { ...m.createScene(tl, img, tex, span), ...span };
  });
  const rail = makeRail(railCues(tl));

  function draw(ctx, t) {
    // a set that does not cover the picture (a map sheet) must not show what earlier frames left there
    ctx.reset();
    ctx.fillStyle = COL.apron; ctx.fillRect(0, 0, W, H);
    const sc = scenes.find((s) => t >= s.from && t < s.to) || scenes[scenes.length - 1];
    sc.draw(ctx, t);
    rail(ctx, t);
    if (sc.overlay) sc.overlay(ctx, t);
    cards.forEach(card => transition(ctx, t, card, tex));
    grain(ctx, t, tex);
  }

  return { duration: tl.duration, draw, cuts };
}
