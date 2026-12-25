// Weather, smoke and unsteady light. Every drop and puff follows from t alone, so frames can be drawn in any order.
// The functions fill the canvas they are given, wide or tall.
import { clamp, ease, hash, lerp } from './engine.js';

/** Smooth noise in time, 0..1: a flame, a lamp, a screen in a dark room. Multiply a light's alpha by it. */
export function flicker(t, seed = 1, rate = 9) {
  const x = t * rate, i = Math.floor(x);
  return lerp(hash(i, seed), hash(i + 1, seed), ease.smooth(x - i));
}

// ---------- textures, painted on first use ----------
function noise(x, y, period, seed) {
  const i = Math.floor(x), j = Math.floor(y), u = ease.smooth(x - i), v = ease.smooth(y - j);
  const at = (a, b) => hash(((a % period) + period) % period + 911 * (((b % period) + period) % period), seed);
  return lerp(lerp(at(i, j), at(i + 1, j), u), lerp(at(i, j + 1), at(i + 1, j + 1), u), v);
}
function clouds(x, y, period, seed, octaves = 5) {
  let sum = 0, total = 0;
  for (let o = 0, a = 0.5, f = 1; o < octaves; o++, a *= 0.52, f *= 2) {
    sum += a * noise(x * f, y * f, period * f, seed + o * 31);
    total += a;
  }
  return sum / total;
}
const painted = new Map();
function texture(key, w, h, pixel) {
  if (!painted.has(key)) {
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    const x = c.getContext('2d'), image = x.createImageData(w, h);
    for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) image.data.set(pixel(i / w, j / h), (j * w + i) * 4);
    x.putImageData(image, 0, 0);
    painted.set(key, c);
  }
  return painted.get(key);
}
// darkest and lightest grey, warmth
const PUFFS = { dark: [18, 62, 0.35], mist: [178, 226, 0.3], dust: [120, 176, 1.1] };
const puff = (kind, n) => texture(kind + n, 192, 192, (u, v) => {
  const [lo, hi, warm] = PUFFS[kind], seed = 17 * n + kind.length * 100;
  const r = 2 * Math.hypot(u - 0.5, v - 0.5);
  const alpha = clamp((clouds(u * 4, v * 4, 4, seed) * 1.75 - 0.28) * (1 - Math.min(1, r) ** 1.6) * 1.7 - 0.06);
  const grey = lerp(lo, hi, clamp(clouds(u * 3 + 7, v * 3 + 3, 3, seed + 90, 4) * 1.5 - 0.25 + (0.5 - v) * 0.35));
  return [grey + warm * 26, grey + warm * 9, grey - warm * 8, 255 * alpha];
});
// fades to nothing at the top and bottom, so a band of haze shows no edge
const bank = () => texture('haze', 512, 256, (u, v) =>
  [205, 212, 225, 255 * clamp((clouds(u * 6, v * 3, 6, 77) - 0.36) * 2.1) * Math.sin(Math.PI * v) ** 1.4]);

/** Rising puffs of 'dark' smoke, 'dust' or 'mist', born evenly between t0 and t1. */
export function smoke(ctx, t, { x, y, kind = 'dark', t0 = -60, t1 = Infinity, scale = 1, rate = 6, life = 5,
  size = 60, grow = 58, wind = 55, rise = 95, spread = 18, alpha = 0.6, seed = 1 }) {
  const first = Math.max(0, Math.ceil((t - life - t0) * rate)), last = Math.floor((Math.min(t, t1) - t0) * rate);
  ctx.save();
  const base = ctx.globalAlpha;
  for (let i = first; i <= last; i++) {
    const age = t - (t0 + i / rate);
    if (age < 0 || age > life) continue;
    const a = hash(i, seed), b = hash(i, seed + 7), c = hash(i, seed + 13);
    const d = scale * (size + grow * age) * (0.75 + 0.5 * a);
    ctx.save();
    ctx.globalAlpha = base * alpha * Math.min(1, age / 0.45) * (1 - age / life) ** 0.9;
    ctx.translate(x + scale * ((b - 0.5) * spread * 2 + wind * age * (0.75 + 0.5 * c) + 9 * Math.sin(age * 1.6 + a * 6)),
      y - scale * rise * age ** 0.86 * (0.8 + 0.4 * b));
    ctx.rotate(c * 6.28 + (a - 0.5) * age * 0.5);
    ctx.drawImage(puff(kind, 1 + Math.floor(b * 4)), -d / 2, -d / 2, d, d);
    ctx.restore();
  }
  ctx.restore();
}

/** Haze sliding over the ground between top and bottom. */
export function haze(ctx, t, { top = 0, bottom = ctx.canvas.height, alpha = 0.18, speed = 14, scale = 4.5, seed = 0 } = {}) {
  const w = 512 * scale;
  ctx.save();
  ctx.globalCompositeOperation = 'screen';
  ctx.globalAlpha *= clamp(alpha);
  for (let x = -((t * speed + seed * 377) % w); x < ctx.canvas.width; x += w) ctx.drawImage(bank(), x, top, w + 1, bottom - top);
  ctx.restore();
}

/** Rain at three depths. slant is the sideways drift for each pixel of fall. */
export function rain(ctx, t, { alpha = 0.3, slant = 0.16, count = 210, speed = 1500, rgb = '190,205,225', seed = 1 } = {}) {
  const { width, height } = ctx.canvas;
  ctx.save();
  ctx.lineCap = 'round';
  for (let i = 0; i < count; i++) {
    const near = 0.45 + 0.75 * hash(i, seed), length = 26 + 54 * near;
    const y = -130 + ((t * speed * near) / (height + 260) + hash(i, seed + 1)) % 1 * (height + 260);
    const x = hash(i, seed + 2) * (width + 420) - 210 - y * slant;
    ctx.strokeStyle = `rgba(${rgb},${alpha * near * (0.5 + 0.5 * hash(i, seed + 3))})`;
    ctx.lineWidth = 0.8 + 1.5 * near;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - slant * length, y + length); ctx.stroke();
  }
  ctx.restore();
}

/** Rings where the drops land, growing towards the viewer. */
export function splashes(ctx, t, { left = 0, right = ctx.canvas.width, top, bottom = ctx.canvas.height, count = 46,
  alpha = 0.35, rgb = '205,215,230', seed = 3 }) {
  ctx.save();
  ctx.lineWidth = 1.2;
  for (let i = 0; i < count; i++) {
    const phase = t / (0.42 + 0.4 * hash(i, seed)) + hash(i, seed + 1), n = Math.floor(phase), q = phase - n;
    const x = lerp(left, right, hash(i + n * 31, seed + 2)), k = hash(i + n * 17, seed + 4), y = lerp(top, bottom, k);
    ctx.strokeStyle = `rgba(${rgb},${alpha * (1 - q)})`;
    ctx.beginPath(); ctx.ellipse(x, y, (5 + 15 * q) * (0.6 + k), (1.6 + 4 * q) * (0.6 + k), 0, 0, 7); ctx.stroke();
  }
  ctx.restore();
}
