// Labels, stamps, archive pages and the plain surfaces they lie on. Lettering and paper are painted once and reused.
// Boxes are [left, top, width, height] in fractions of the page, as in photo() of direction.js.
import { clamp, ease, fade, fontOf, hash, hs, lerp, paper, place, rad, rectPts, seg } from './engine.js';
import { light } from './direction.js';
import { CHANNEL } from './config.js';

export const MONO = '"Liberation Mono", "Noto Sans Mono", monospace';
export const SERIF = '"Noto Serif", "DejaVu Serif", serif';
const INK = '#211c17', MARGIN = 26;

/** Text inside a prepared picture is invisible to tools/qa_layout.mjs, so name it with its box. */
const report = (text, x, y, w, h) => globalThis.__label?.(text, x, y, x + w, y + h);

const prepared = new Map();
function once(key, make) {
  if (!prepared.has(key)) prepared.set(key, make());
  return prepared.get(key);
}
function sheet(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.ceil(w); c.height = Math.ceil(h);
  return [c, c.getContext('2d')];
}
const seedOf = (text) => [...text].reduce((a, c) => (a * 31 + c.charCodeAt(0)) | 0, 7);

/** A scrap of old paper with uneven edges. The canvas has a margin for its shadow. */
function scrap(w, h, seed) {
  const [c, x] = sheet(w + 2 * MARGIN, h + 2 * MARGIN);
  x.translate(MARGIN, MARGIN);
  const corners = [[0, 0], [w, 0], [w, h], [0, h], [0, 0]];
  x.beginPath();
  for (let side = 0, n = 0; side < 4; side++) {
    const [ax, ay] = corners[side], [bx, by] = corners[side + 1], steps = side % 2 ? 7 : 26;
    for (let i = 0; i < steps; i++, n++) x.lineTo(lerp(ax, bx, i / steps) + hs(seed + n, 1) * 1.7, lerp(ay, by, i / steps) + hs(seed + n, 2) * 1.7);
  }
  x.closePath();
  x.shadowColor = 'rgba(0,0,0,.6)'; x.shadowBlur = 12; x.shadowOffsetY = 5;
  x.fillStyle = '#d9ceb4'; x.fill();
  x.shadowColor = 'transparent';
  x.clip();
  for (let i = 0; i < 560; i++) {
    x.fillStyle = `rgba(92,66,34,${0.13 * hash(i, seed)})`;
    x.fillRect(hash(i, seed + 2) * w, hash(i, seed + 3) * h, 1 + 7 * hash(i, seed + 4), 1.6);
  }
  const worn = x.createLinearGradient(0, 0, 0, h);
  [[0, 'rgba(60,40,18,.2)'], [0.25, 'rgba(60,40,18,0)'], [0.8, 'rgba(60,40,18,0)'], [1, 'rgba(40,26,12,.28)']].forEach((s) => worn.addColorStop(...s));
  x.fillStyle = worn; x.fillRect(0, 0, w, h);
  return c;
}

function typedLabel(lines, size) {
  const sizes = lines.map((_, i) => (i ? size * 0.66 : size)), pad = size * 0.52, advance = 0.602;   // the width of one letter in MONO
  const w = Math.max(...lines.map((s, i) => s.length * sizes[i] * advance)) + 2 * pad;
  const h = sizes.reduce((sum, s) => sum + s * 1.3, 0) + pad * 0.9, seed = seedOf(lines.join('|'));
  const [ink, x] = sheet(w + 2 * MARGIN, h + 2 * MARGIN), letters = [];
  x.fillStyle = INK;
  let y = MARGIN + pad * 0.45;
  lines.forEach((s, i) => {
    const z = sizes[i], cell = z * advance;
    y += z * 1.3;
    x.font = `${i ? 400 : 700} ${z}px ${MONO}`;
    [...s].forEach((letter, j) => {
      const px = MARGIN + pad + j * cell, n = j + i * 97;
      x.globalAlpha = 0.78 + 0.22 * hash(n, seed + 5);          // a typewriter strikes unevenly
      x.fillText(letter, px, y - z * 0.3 + hs(n, seed + 6) * z * 0.022);
      letters.push([px, y - z * 1.25, cell, z * 1.35]);
    });
  });
  return { paper: scrap(w, h, seed), ink, letters, w, h };
}

/**
 * An archive label typed letter by letter from t0, gone at t1. lines = a text or [large, smaller, …].
 * x,y is the top of the label, at its left, centre or right as align says. rate = letters per second.
 */
export function tag(ctx, t, lines, { x, y, t0, t1 = Infinity, size = 50, rot = -0.6, align = 'left', rate = 26, alpha = 1 }) {
  if (t < t0 || t >= t1) return;
  const rows = [lines].flat(), { paper, ink, letters, w, h } = once(`tag/${size}/${rows.join('|')}`, () => typedLabel(rows, size));
  const left = { left: 0, center: -w / 2, right: -w }[align], typed = Math.floor((t - t0 - 0.1) * rate);
  ctx.save();
  ctx.globalAlpha *= alpha * fade(t, t0, t0 + 0.16) * (Number.isFinite(t1) ? 1 - fade(t, t1 - 0.22, t1) : 1);
  ctx.translate(x, y);
  ctx.rotate(rad(rot));
  ctx.translate(left - MARGIN, 10 * (1 - fade(t, t0, t0 + 0.2)) - MARGIN);
  ctx.drawImage(paper, 0, 0);
  if (typed >= letters.length) ctx.drawImage(ink, 0, 0);
  else for (const [a, b, c, d] of letters.slice(0, Math.max(0, typed))) ctx.drawImage(ink, a, b, c, d, a, b, c, d);
  ctx.restore();
  report(rows.join(' '), x + left, y, w, h);
}

function stampedCard(text, size, color) {
  const font = fontOf(size), spacing = `${size * 0.05}px`, seed = seedOf(text);
  const [, probe] = sheet(1, 1);
  probe.font = font; probe.letterSpacing = spacing;
  const wide = probe.measureText(text).width, w = wide + size * 1.5, h = size * 1.95;
  const [ink, x] = sheet(w + 2 * MARGIN, h + 2 * MARGIN), cx = ink.width / 2, cy = ink.height / 2;
  const bw = wide + size * 0.72, bh = size * 1.32;
  x.strokeStyle = x.fillStyle = color;
  x.lineWidth = size * 0.085;
  x.beginPath(); x.roundRect(cx - bw / 2, cy - bh / 2, bw, bh, size * 0.14); x.stroke();
  x.font = font; x.letterSpacing = spacing; x.textAlign = 'center'; x.textBaseline = 'middle';
  x.fillText(text, cx + size * 0.025, cy + size * 0.055);
  x.globalCompositeOperation = 'destination-out';               // the ink did not reach the paper everywhere
  for (let i = 0; i < 900; i++) {
    x.fillStyle = `rgba(0,0,0,${0.75 * hash(i, seed + 9)})`;
    x.beginPath(); x.arc(hash(i, seed + 11) * ink.width, hash(i, seed + 12) * ink.height, 0.5 + 5 * hash(i, seed + 10) ** 3, 0, 7); x.fill();
  }
  return { paper: scrap(w, h, seed), ink, w, h };
}

/** A verdict stamped on a card: the card lands just before t0, the ink at t0. x,y is the centre. */
export function rubberStamp(ctx, t, text, { x, y, t0, t1 = Infinity, size = 108, rot = -6, color = '#a8341f' }) {
  if (t < t0 - 0.24 || t >= t1) return;
  const { paper, ink, w, h } = once(`stamp/${size}/${color}/${text}`, () => stampedCard(text, size, color));
  const landed = ease.out(seg(t, t0 - 0.24, t0 - 0.04)), hit = t < t0 ? 0 : Math.exp(-14 * (t - t0));
  ctx.save();
  ctx.globalAlpha *= landed * (Number.isFinite(t1) ? 1 - fade(t, t1 - 0.2, t1) : 1);
  ctx.translate(x, y + 46 * (1 - landed) + 7 * hit);
  ctx.rotate(rad(rot + 5 * (1 - landed) - 0.9 * hit));
  ctx.drawImage(paper, -paper.width / 2, -paper.height / 2);
  if (t >= t0) {
    ctx.scale(1 + 0.1 * hit, 1 + 0.1 * hit);
    ctx.rotate(rad(-1.6));
    ctx.drawImage(ink, -ink.width / 2, -ink.height / 2);
  }
  ctx.restore();
  report(text, x - w / 2, y - h / 2, w, h);
}

/** Who tells this and how long after the events, typed in the upper left corner: sourceLabel(ctx, t, ['A traveller', '150 years later'], { t0 }). */
export function sourceLabel(ctx, t, lines, { t0, t1 = t0 + 5.5, size = 45, x, y }) {
  const tall = ctx.canvas.height > ctx.canvas.width;
  tag(ctx, t, lines, { x: x ?? (tall ? 64 : 54), y: y ?? (tall ? 170 : 46), t0, t1, size, rate: 70, rot: -0.8 });
}

/** The channel's sign for the end of the film. It drops in on two cords at t0, sways and settles. The film stages what is behind it. */
export function endBoard(ctx, t, { t0, name = CHANNEL, x = ctx.canvas.width / 2, y = 178, size = 104, face = SERIF, fill = '#f1e4c6', color = '#2b1a10' }) {
  if (!name) throw new Error('Set CHANNEL in film/config.js or pass a name to endBoard');
  if (t <= t0) return;
  const age = t - t0, h = size * 1.77;
  ctx.save();
  ctx.font = `700 ${size}px ${face}`;
  const w = ctx.measureText(name).width + size * 1.6;
  ctx.translate(x, lerp(-h, y, ease.back(seg(t, t0, t0 + 0.95))));
  ctx.rotate(rad(1.6 * Math.exp(-0.55 * age) * Math.sin(age * 3.4) + 0.25 * Math.sin(t * 0.9)));
  ctx.strokeStyle = '#d9cba6'; ctx.lineWidth = 4; ctx.lineCap = 'round';
  for (const side of [-0.38 * w, 0.38 * w]) { ctx.beginPath(); ctx.moveTo(side, -y - 2 * h); ctx.lineTo(side, -h * 0.38); ctx.stroke(); }
  paper(ctx, place(rectPts(w, h, 7, 6), { x: 0, y: 0 }), { fill, rim: 0, lift: 1.7 });
  ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = color; ctx.fillText(name, 0, size * 0.35);
  ctx.restore();
}

/** The author or archive of the picture on screen, small, in the lower right corner. */
export function credit(ctx, text, { x = ctx.canvas.width - 44, y = ctx.canvas.height - 40, size = 25, alpha = 0.72 } = {}) {
  ctx.save();
  ctx.globalAlpha *= clamp(alpha);
  ctx.font = `400 ${size}px ${MONO}`; ctx.textAlign = 'right'; ctx.textBaseline = 'alphabetic';
  ctx.shadowColor = 'rgba(0,0,0,.9)'; ctx.shadowBlur = 6;
  ctx.fillStyle = '#e6dfcf'; ctx.fillText(text, x, y);
  ctx.restore();
}

/**
 * A scanned page under the camera. Each key is [time, u, v, width]: the point of the page in the middle of the frame and
 * the width of the page in pixels. marks = [{ box, t0, d, color }] draws a highlighter along a line of text in d seconds.
 * Returns pt(u, v), where a point of the page is on the frame.
 */
export function scan(ctx, t, img, keys, { marks = [], rot = -0.6, table = '#1a1512', paper = '#e9dfc6' } = {}) {
  let i = 0;
  while (i + 2 < keys.length && t >= keys[i + 1][0]) i++;
  const a = keys[i], b = keys[i + 1] ?? a, q = a === b ? 0 : fade(t, a[0], b[0]);
  const [u, v, w] = [1, 2, 3].map((n) => lerp(a[n], b[n], q)), h = (w * img.height) / img.width, m = Math.min(w * 0.035, 34);
  const { width, height } = ctx.canvas;
  ctx.fillStyle = table; ctx.fillRect(0, 0, width, height);
  ctx.save();
  ctx.translate(width / 2, height / 2);
  ctx.rotate(rad(rot));
  ctx.translate(-u * w, -v * h);
  ctx.shadowColor = 'rgba(0,0,0,.75)'; ctx.shadowBlur = 46; ctx.shadowOffsetX = -16; ctx.shadowOffsetY = 26;
  ctx.fillStyle = paper; ctx.fillRect(-m, -m, w + 2 * m, h + 2 * m);
  ctx.shadowColor = 'transparent';
  ctx.imageSmoothingQuality = 'high'; ctx.drawImage(img, 0, 0, w, h);
  ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha *= 0.62;
  for (const { box: [left, top, wide, high], t0, d = 0.6, color = '#ffcd3c' } of marks) {
    const drawn = wide * ease.inOut(seg(t, t0, t0 + d));
    if (drawn <= 0) continue;
    ctx.fillStyle = color;
    ctx.beginPath();                                            // a hand does not keep the strip square
    [[left * w - 3, (top + 0.06 * high) * h], [(left + drawn) * w, top * h], [(left + drawn) * w + 3, (top + high) * h], [left * w - 1, (top + 0.95 * high) * h]]
      .forEach((p) => ctx.lineTo(...p));
    ctx.closePath(); ctx.fill();
  }
  ctx.restore();
  const shade = ctx.createRadialGradient(width * 0.48, height * 0.42, height * 0.25, width / 2, height / 2, height * 1.05);
  shade.addColorStop(0, 'rgba(255,226,170,.05)'); shade.addColorStop(1, 'rgba(6,4,3,.55)');
  ctx.fillStyle = shade; ctx.fillRect(0, 0, width, height);
  const c = Math.cos(rad(rot)), s = Math.sin(rad(rot));
  return { pt: (pu, pv) => { const x = (pu - u) * w, y = (pv - v) * h; return [width / 2 + x * c - y * s, height / 2 + x * s + y * c]; } };
}

/** A dark wooden table under a lamp, for papers and objects. x,y is the middle of the pool of light. */
export function tableTop(ctx, { x = ctx.canvas.width * 0.42, y = ctx.canvas.height * 0.3, radius = 1150, alpha = 0.4, colors = ['#4b3524', '#1a110b'] } = {}) {
  const { width, height } = ctx.canvas;
  ctx.drawImage(once(`table/${width}/${height}/${colors}`, () => {
    const [c, p] = sheet(width, height), wood = p.createLinearGradient(0, 0, 0, height);
    wood.addColorStop(0, colors[0]); wood.addColorStop(1, colors[1]);
    p.fillStyle = wood; p.fillRect(0, 0, width, height);
    p.globalAlpha = 0.32;
    for (let i = 0; i < height / 32; i++) {
      const line = hash(i, 3) * height;
      p.strokeStyle = `rgba(${hash(i, 4) > 0.5 ? '14,8,4' : '120,84,52'},${0.2 + 0.4 * hash(i, 5)})`;
      p.lineWidth = 1 + 5 * hash(i, 6);
      p.beginPath();
      for (let q = -10; q <= width + 120; q += 120) p.lineTo(q, line + 9 * Math.sin(q * 0.004 + i) + 4 * hs(i, q));
      p.stroke();
    }
    p.fillStyle = 'rgba(6,3,2,.75)';
    for (let board = 0.27; board < 1; board += 0.36) p.fillRect(0, board * height, width, 4);
    return c;
  }), 0, 0);
  light(ctx, { x, y, radius, aspect: 0.8, color: '#ffbe70', alpha });
}

/** A plastered wall for hanging things and close-ups indoors. dado = the colour of the painted lower part, from line down. */
export function wall(ctx, { color = '#8a7c64', dado = null, line = 0.74, seed = 1 } = {}) {
  const { width, height } = ctx.canvas;
  ctx.drawImage(once(`wall/${width}/${height}/${color}/${dado}/${line}/${seed}`, () => {
    const [c, p] = sheet(width, height);
    p.fillStyle = color; p.fillRect(0, 0, width, height);
    for (let i = 0; i < 260; i++) {
      const x = hash(i, seed) * width, y = hash(i, seed + 1) * height, r = 40 + 190 * hash(i, seed + 2);
      const tone = hash(i, seed + 3) > 0.5 ? '255,240,210' : '20,14,8', stain = p.createRadialGradient(x, y, 0, x, y, r);
      stain.addColorStop(0, `rgba(${tone},${0.075 * hash(i, seed + 4)})`); stain.addColorStop(1, `rgba(${tone},0)`);
      p.fillStyle = stain; p.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    for (let i = 0; i < 13000; i++) {
      p.fillStyle = `rgba(${hash(i, seed + 5) > 0.5 ? '255,244,220' : '24,16,8'},${0.1 * hash(i, seed + 6)})`;
      p.fillRect(hash(i, seed + 7) * width, hash(i, seed + 8) * height, 1 + 5 * hash(i, seed + 9), 1 + 2 * hash(i, seed + 10));
    }
    if (dado) {
      const y = height * line;
      p.globalAlpha = 0.86; p.fillStyle = dado; p.fillRect(0, y, width, height - y); p.globalAlpha = 1;
      p.fillStyle = 'rgba(18,12,8,.7)'; p.fillRect(0, y - 5, width, 6);
      p.fillStyle = 'rgba(255,236,200,.12)'; p.fillRect(0, y + 1, width, 3);
    }
    return c;
  }), 0, 0);
}

/** Title letters cut from thick board and lit from the side. lines = [{ text, size, y }], y is each baseline. */
export function boardTitle(ctx, lines, { x = ctx.canvas.width / 2, dy = 0, scale = 1, alpha = 1, face = SERIF } = {}) {
  const { width, height } = ctx.canvas;
  const board = once(`title/${width}/${height}/${face}/${JSON.stringify(lines)}`, () => {
    const [c, p] = sheet(width, height);
    p.textAlign = 'center'; p.textBaseline = 'alphabetic'; p.lineJoin = 'round';
    for (const { text, size, y } of lines) {
      p.font = `900 ${size}px ${face}`;
      for (let d = 9; d > 0; d--) { p.fillStyle = d > 7 ? '#120d08' : '#4d3820'; p.fillText(text, width / 2 - d * 0.9, y + d); }
      p.strokeStyle = '#a57f50'; p.lineWidth = Math.max(3, size * 0.035); p.strokeText(text, width / 2, y);
      const paint = p.createLinearGradient(0, y - size * 0.8, 0, y + size * 0.1);
      paint.addColorStop(0, '#f2e6ca'); paint.addColorStop(1, '#cdb98f');
      p.fillStyle = paint; p.fillText(text, width / 2, y);
    }
    p.globalCompositeOperation = 'source-atop';
    for (let i = 0; i < 1500; i++) {
      p.fillStyle = `rgba(70,48,22,${0.16 * hash(i, 5)})`;
      p.fillRect(hash(i, 6) * width, hash(i, 7) * height, 2 + 14 * hash(i, 8), 1 + 1.5 * hash(i, 9));
    }
    return c;
  });
  const middle = lines.reduce((sum, { y, size }) => sum + y - size * 0.35, 0) / lines.length;
  ctx.save();
  ctx.globalAlpha *= clamp(alpha);
  ctx.translate(x, middle + dy);
  ctx.scale(scale, scale);
  ctx.shadowColor = 'rgba(0,0,0,.72)'; ctx.shadowBlur = 24; ctx.shadowOffsetY = 14;
  ctx.drawImage(board, -width / 2, -middle);
  ctx.restore();
  if (alpha > 0.5) for (const { text, size, y } of lines) report(text, x - text.length * size * 0.33, y + dy - size * 0.8, text.length * size * 0.66, size);
}
