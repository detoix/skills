// Author one 9:16 stage for each story. Use tl.lines[].words for cuts, moves and sound.
import { circlePts, ease, lerp, paper, place, rectPts, seg } from '../engine.js';
import { camera, drift, headline, light, plate } from '../direction.js';
import { bandPts } from '../stage.js';

export const W = 1080, H = 1920;
export const FONTS = []; // [family, URL relative to film/]
export const FIGURES = {}; // story: ['cutout', 'plan/plate.jpg', ...] in both editions

export function soundCues(tl) {
  return []; // Same cue format as the full film. Use tl.variant only for ending cues.
}

// Adapt these cards to the film's typography and each platform's actual interface.
function card(ctx, text, y, colour) {
  ctx.save();
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const face = FONTS.length ? '"' + FONTS[0][0] + '"' : 'sans-serif';
  // Fit a single line first. Otherwise balance the two lines by their measured widths.
  const words = text.trim().split(/\s+/);
  const candidates = [[words.join(' ')]];
  for (let i = 1; i < words.length; i++) {
    candidates.push([words.slice(0, i).join(' '), words.slice(i).join(' ')]);
  }
  let rows;
  for (let size = 76; size >= 48 && !rows; size -= 2) {
    ctx.font = 'bold ' + size + 'px ' + face;
    let best = Infinity;
    for (const candidate of candidates) {
      const widths = candidate.map(row => ctx.measureText(row).width);
      const cost = widths.length === 1 ? 0 : 1 + Math.abs(widths[0] - widths[1]);
      if (Math.max(...widths) <= 816 && cost < best) {
        rows = candidate;
        best = cost;
      }
    }
  }
  if (!rows) throw new Error('Recompose this card or split the caption: ' + text);
  const w = Math.max(...rows.map(s => ctx.measureText(s).width)) + 54;
  const h = 88 * rows.length + 26;
  paper(ctx, place(rectPts(w, h, 5), { x: 500, y }), { fill: colour, rim: 3 });
  ctx.fillStyle = '#211b19';
  rows.forEach((s, i) => ctx.fillText(s, 500, y + 88 * (i - (rows.length - 1) / 2)));
  ctx.restore();
}

// A starter landscape to replace with the story's own staging. q moves the hills, y is the sun.
const LAYERS = ['#b16e4b', '#744340', '#413744', '#1b2935'];
function landscape(ctx, t, q, y) {
  ctx.fillStyle = '#203e4a';
  ctx.fillRect(0, 0, W, H);
  light(ctx, { x: 690, y, radius: 790, color: '#f4a16d', alpha: 0.74 });
  paper(ctx, place(circlePts(145, 9), { x: 690, y }), { fill: '#ffdc9b', rim: 2 });
  LAYERS.forEach((fill, i) => {
    const hills = bandPts(930 + i * 120, 80, 1200 + i * 300, 9 + i, -100, W + 450, H + 100);
    paper(ctx, place(hills, { x: -q * 96 * (i + 1) }), { fill, rim: 2 });
  });
  drift(ctx, t, { x: 530, y: 1040, spread: 440, count: 40, radius: 6 });
}

export function createShort(story, tl, img, tex) {
  // The first asset can be a painted plate. Time the shared moves to words. Total duration varies by ending.
  const room = img[FIGURES[story]?.[0]];
  const keys = [[0, .5, .5, 1], [tl.close_start, .55, .45, 1.12]];
  return {
    draw(ctx, t) {
      if (room) plate(ctx, room, camera(room, t, keys, { w: W, h: H }));
      else landscape(ctx, t, seg(t, 0, tl.close_start), lerp(960, 715, ease.out(seg(t, 0, tl.lines[0].end))));
    },
  };
}

/** The story's still. Profile grids show only the middle 1440 px of its height. */
export function cover(ctx, { story, title, img }) {
  const room = img[FIGURES[story]?.[0]];
  if (room) plate(ctx, room, camera(room, 0, [[0, .5, .5, 1]], { w: W, h: H }));
  else landscape(ctx, 0, 0, 960);
  headline(ctx, title, { x: W / 2, y: 520, w: 920, size: 150 });
}

export function type(ctx, tl, t) {
  if (t < tl.title_end) card(ctx, tl.title, 330, '#f4e3bf');
  if (tl.banner && t >= tl.banner_start) card(ctx, tl.banner, 330, '#efbc64');
  const cue = tl.captions.find(c => t >= c.start && t < c.end);
  if (cue) card(ctx, cue.text, 1300, '#fff3d9');
}
