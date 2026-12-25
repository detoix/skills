// A self-contained opening for a fresh project. Replace the landscape and title with the film's first action.
import { W, H, circlePts, ease, lerp, paper, place, seg } from '../engine.js';
import { backdrop, bandPts } from '../stage.js';
import { anchorsOf } from '../kit.js';
import { drift, headline, light, shots } from '../direction.js';

export const FIGURES = []; // e.g. ['traveller', 'plan/hill.jpg', 'photo/letter.jpg']

export function anchors(tl) {
  const { L } = anchorsOf(tl);
  return { sunrise: L.s1_01.start }; // Use wt(id, prefix) or we(id, prefix) for specific words.
}

export function soundCues(tl) {
  return [{ t: anchors(tl).sunrise, name: 'swish', gain: 0.3 }];
}

export function createScene(tl, img, tex, { from, to }) {
  const { sunrise } = anchors(tl);
  function opening(ctx, { t, q }) {
    backdrop(ctx, '#203e4a', tex);
    const y = lerp(870, 755, ease.out(seg(t, sunrise, sunrise + 1.8)));
    light(ctx, { x: 1380, y, radius: 880, color: '#f4a16d', alpha: 0.56 });
    paper(ctx, place(circlePts(110, 9, 0.01, 82), { x: 1380, y }), { fill: '#ffdc9b', rim: 2 });
    const layers = ['#895848', '#514343', '#24333b', '#151f28'];
    layers.forEach((fill, i) => {
      const hills = bandPts(775 + i * 75, 58, 1350 + i * 300, 8 + i, -100, W + 450);
      paper(ctx, place(hills, { x: -q * 54 * (i + 1) }), { fill, rim: 2, lift: 1 });
    });
    drift(ctx, t, { x: 1260, y: 845, spread: 320, count: 35, radius: 5 });
    headline(ctx, '{{TITLE}}', { x: W / 2, y: H * 0.35, w: 1580 });
  }
  return { draw: shots([{ from, draw: opening }], to) };
}
