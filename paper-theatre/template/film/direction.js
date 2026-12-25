// Optional shot tools. Times are seconds on the narration timeline, including after a seek.
import { W, H, clamp, seg, lerp, rad, ease, fade, cut, hash, hs, fontOf, pathOf } from './engine.js';

/** Return a scene draw function. Each shot starts at from, with an optional incoming dissolve in seconds. */
export function shots(list, end) {
  if (!list.length || !Number.isFinite(end)) throw new Error('Expected shots and a finite end time');
  const sequence = list.map(({ from, draw, mix = 0 }, i) => {
    const to = list[i + 1]?.from ?? end;
    if (!Number.isFinite(from) || !(from < to)) throw new Error('Check shot order at ' + from + ' → ' + to);
    if (!Number.isFinite(mix) || mix < 0 || mix > to - from || (mix && !i)) throw new Error('Invalid dissolve at ' + from);
    return { from, to, mix, draw };
  });
  let buffer;
  function paint(ctx, shot, t) {
    const { from, to } = shot;
    ctx.save();
    shot.draw(ctx, { t, from, to, age: t - from, q: seg(t, from, to) });
    ctx.restore();
  }
  return (ctx, t) => {
    let i = 0;
    while (i + 1 < sequence.length && t >= sequence[i + 1].from) i++;
    const current = sequence[i];
    if (!current.mix || t >= current.from + current.mix) return paint(ctx, current, t);
    // Fade the completed incoming frame as one image so overlapping layers keep their opacity.
    paint(ctx, sequence[i - 1], t);
    if (!buffer) {
      const canvas = document.createElement('canvas');
      canvas.width = ctx.canvas.width;
      canvas.height = ctx.canvas.height;
      buffer = canvas.getContext('2d');
    }
    buffer.reset();
    paint(buffer, current, t);
    ctx.save();
    ctx.globalAlpha *= fade(t, current.from, current.from + current.mix);
    ctx.drawImage(buffer.canvas, 0, 0);
    ctx.restore();
  };
}

/** A covering crop. Each key is [time, focusX, focusY, zoom] in fractions of the uncropped plate. */
export function camera(img, t, keys, { w = W, h = H } = {}) {
  if (!keys.length || keys.some(([at, u, v, z], i) =>
    ![at, u, v, z].every(Number.isFinite) || (i && at <= keys[i - 1][0]) ||
    u < 0 || u > 1 || v < 0 || v > 1 || z < 1)) throw new Error('Check camera key times, focus and zoom');
  let i = 0;
  while (i + 1 < keys.length && t >= keys[i + 1][0]) i++;
  const a = keys[i], b = keys[i + 1] ?? a;
  const phase = a === b ? 0 : seg(t, a[0], b[0]);
  const q = keys.length > 2 ? ease.smooth(phase) : phase;
  const zoom = lerp(a[3], b[3], q);
  const k = zoom * Math.max(w / img.width, h / img.height);
  const dw = img.width * k, dh = img.height * k;
  const x = clamp(w / 2 - dw * lerp(a[1], b[1], q), w - dw, 0);
  const y = clamp(h / 2 - dh * lerp(a[2], b[2], q), h - dh, 0);
  // A cut-out on the plate uses depth 1. Nearer foregrounds pick up more of the pan.
  const pt = (u, v, depth = 1) => [
    x + u * dw + (depth - 1) * (x + (dw - w) / 2),
    y + v * dh + (depth - 1) * (y + (dh - h) / 2),
  ];
  return { x, y, dw, dh, zoom, pt };
}

export function plate(ctx, img, view) {
  ctx.save();
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(img, view.x, view.y, view.dw, view.dh);
  ctx.restore();
}

/** A photographic print with a centred pivot and optional crop [left, top, width, height] in source fractions. */
export function photo(ctx, img, { x, y, w, rot = 0, crop = [0, 0, 1, 1], margin = 0.035, paper = '#f6f1e5' }) {
  const [u, v, du, dv] = crop;
  if (!(du > 0 && dv > 0 && u >= 0 && v >= 0 && u + du <= 1 && v + dv <= 1)) throw new Error('Invalid photo crop');
  const sw = img.width * du, sh = img.height * dv, h = w * sh / sw, m = w * margin;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(rad(rot));
  ctx.fillStyle = paper;
  ctx.shadowColor = '#100a0666';
  ctx.shadowBlur = w * 0.025;
  ctx.shadowOffsetY = w * 0.018;
  ctx.fillRect(-w / 2 - m, -h / 2 - m, w + 2 * m, h + 2 * m);
  ctx.shadowColor = 'transparent';
  ctx.drawImage(img, u * img.width, v * img.height, sw, sh, -w / 2, -h / 2, w, h);
  ctx.restore();
}

/** Put part of the set back in front of a figure. pts outline it in fractions of the plate. */
export function foreground(ctx, img, view, pts) {
  ctx.save();
  ctx.clip(pathOf(pts.map(([u, v]) => view.pt(u, v))));
  plate(ctx, img, view);
  ctx.restore();
}

/** A soft dark patch where something rests on the ground. */
export function contact(ctx, { x, y, w, alpha = 0.5, aspect = 0.09 }) {
  light(ctx, { x, y, radius: w / 2, aspect, color: '#030306', alpha, blend: 'source-over' });
}

const shadows = new WeakMap();
/** A small blurred silhouette. pad is the room for the blur, k the scale of the copy. */
function shadowOf(img) {
  if (!shadows.has(img)) {
    const blur = 7, pad = 3 * blur, k = Math.min(1, 420 / Math.max(img.width, img.height));
    const c = document.createElement('canvas');
    c.width = Math.round(img.width * k) + 2 * pad;
    c.height = Math.round(img.height * k) + 2 * pad;
    const x = c.getContext('2d');
    x.filter = `brightness(0) blur(${blur}px)`;
    x.drawImage(img, pad, pad, img.width * k, img.height * k);
    shadows.set(img, { c, k, pad });
  }
  return shadows.get(img);
}

/**
 * A figure standing on the set: a cast shadow, a darker patch where it touches the ground, the cut-out.
 * dx,dy locate the head of the shadow in figure heights. alpha and patch are the strength of the two shadows.
 * pose.dy lifts the figure while the shadows stay on the ground.
 */
export function grounded(ctx, img, pose, { dx = -0.5, dy = 0.12, alpha = 0.45, patch = 0.5 } = {}) {
  const { x, y, ax = 0.5, ay = 1, flip = false } = pose, seen = pose.alpha ?? 1;
  const s = pose.h ? pose.h / img.height : pose.w / img.width, w = img.width * s, way = flip ? -1 : 1;
  ctx.save();
  ctx.translate(x, y);
  contact(ctx, { x: way * (0.5 - ax) * w, y: 2, w: w * 0.84, alpha: patch * seen, aspect: 0.08 });
  if (alpha > 0) {
    const { c, k, pad } = shadowOf(img), q = s / k;
    ctx.globalAlpha *= alpha * seen;
    ctx.transform(way, 0, -dx, -dy, 0, 0);
    ctx.drawImage(c, -w * ax - pad * q, -img.height * s * ay - pad * q, c.width * q, c.height * q);
  }
  ctx.restore();
  cut(ctx, img, { lift: 0, ...pose, y: y + (pose.dy ?? 0) });
}

/** The lift and sway of a cut-out walking from t0 to t1. Spread it into the pose of grounded. */
export function walk(t, t0, t1, { step = 0.52, lift = 7, sway = 1.3 } = {}) {
  if (t <= t0 || t >= t1) return { dy: 0, rot: 0 };
  const k = Math.min(1, (t - t0) / 0.2, (t1 - t) / 0.2), phase = Math.PI * (t - t0) / step;
  return { dy: -lift * k * Math.abs(Math.sin(phase)), rot: sway * k * Math.sin(phase) };
}

/**
 * A vehicle seen from the side, with its own wheels turning over the ground it covers.
 * wheels = [{ u, v, r, roll, spokes }]: the hub in fractions of the image, the radius of the disc that turns and the
 * rolling radius in image widths. Give the number of spokes when the set shows between them, so the gaps stay in place.
 * distance = pixels travelled, positive to the right.
 */
export function vehicle(ctx, img, { x, y, w, flip = false, rot = 0, alpha = 1, dy = 0, lift = 0.25 }, { wheels, distance = 0, patch = 0.6 }) {
  const h = (w * img.height) / img.width, way = flip ? -1 : 1;
  contact(ctx, { x, y, w, alpha: 0.75 * patch * alpha, aspect: 0.055 });
  for (const { u } of wheels) contact(ctx, { x: x + way * (u - 0.5) * w, y, w: w * 0.2, alpha: patch * alpha, aspect: 0.12 });
  ctx.save();
  ctx.translate(x, y + dy);
  ctx.rotate(rad(rot));
  ctx.scale(way, 1);
  cut(ctx, img, { x: 0, y: 0, w, lift, alpha });
  ctx.globalAlpha *= alpha;
  for (const { u, v, r, roll = r, spokes } of wheels) {
    let turn = (way * distance) / (roll * w);
    if (spokes) { const gap = (2 * Math.PI) / spokes; turn -= gap * Math.round(turn / gap); }
    const disc = r * img.width;
    ctx.save();
    ctx.translate((u - 0.5) * w, (v - 1) * h);
    ctx.beginPath();
    ctx.arc(0, 0, r * w, 0, 2 * Math.PI);
    ctx.clip();
    ctx.rotate(turn);
    ctx.drawImage(img, u * img.width - disc, v * img.height - disc, 2 * disc, 2 * disc, -r * w, -r * w, 2 * r * w, 2 * r * w);
    ctx.restore();
  }
  ctx.restore();
}

/** Paint a pool of light, or a soft shadow using blend 'multiply' and a dark colour. */
export function light(ctx, { x, y, radius, aspect = 1, color = '#ffcb88', alpha = 0.45, blend = 'screen' }) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(1, aspect);
  ctx.globalCompositeOperation = blend;
  ctx.globalAlpha *= clamp(alpha);
  const wash = ctx.createRadialGradient(0, 0, 0, 0, 0, radius);
  wash.addColorStop(0, color);
  wash.addColorStop(1, 'transparent');
  ctx.fillStyle = wash;
  ctx.fillRect(-radius, -radius, radius * 2, radius * 2);
  ctx.restore();
}

/** Darken or tint the whole frame, e.g. behind a caption or between two shots. */
export function veil(ctx, alpha, color = '#000') {
  ctx.save();
  ctx.globalAlpha *= clamp(alpha);
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.restore();
}

const nights = new Map();
/** Darkness with soft pools of light. lights = [{ x, y, r, k }], k = how much of the dark the light takes away, up to 1. */
export function dark(ctx, alpha, lights = [], color = '#07060c') {
  if (alpha <= 0) return;
  const { width, height } = ctx.canvas, key = `${width}/${height}`;
  if (!nights.has(key)) {
    const c = document.createElement('canvas');
    c.width = Math.ceil(width / 2); c.height = Math.ceil(height / 2);   // soft edges need no more
    nights.set(key, c);
  }
  const night = nights.get(key), c = night.getContext('2d');
  c.setTransform(0.5, 0, 0, 0.5, 0, 0);
  c.globalCompositeOperation = 'source-over';
  c.clearRect(0, 0, width, height);
  c.fillStyle = color; c.fillRect(0, 0, width, height);
  c.globalCompositeOperation = 'destination-out';
  for (const { x, y, r, k = 1 } of lights) {
    const g = c.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, `rgba(0,0,0,${k})`); g.addColorStop(0.55, `rgba(0,0,0,${0.86 * k})`); g.addColorStop(1, 'rgba(0,0,0,0)');
    c.fillStyle = g; c.fillRect(x - r, y - r, 2 * r, 2 * r);
  }
  ctx.save();
  ctx.globalAlpha *= clamp(alpha);
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(night, 0, 0, width, height);
  ctx.restore();
}

/** Airborne dust or mist. Every particle grows, drifts and fades, independent of render order. */
export function drift(ctx, t, { x, y, spread = 120, rise = 240, wind = 60, radius = 4,
  count = 24, life = 5, seed = 1, color = '#fff6db', alpha = 0.55 }) {
  for (let i = 0; i < count; i++) {
    const phase = t / life + hash(i, seed);
    const q = phase - Math.floor(phase);
    const key = seed + Math.floor(phase) * 47;
    light(ctx, { x: x + hs(i, key + 1) * spread + q * wind, y: y - q * rise,
      radius: radius * (0.5 + q) * (0.6 + hash(i, key + 2)), color,
      alpha: alpha * Math.sin(Math.PI * q) });
  }
}

/** Fit a short title into a centred block. Use a manual line break when a phrase must stay together. */
export function headline(ctx, text, { x, y, w, size = 124, color = '#fff2d6', rows = 3 }) {
  ctx.save();
  ctx.fillStyle = color;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const paragraphs = text.split('\n').map((p) => p.trim().split(/\s+/));
  const wrap = (width) => {
    const lines = [];
    for (const words of paragraphs) {
      let row = '';
      for (const word of words) {
        const candidate = row ? row + ' ' + word : word;
        if (row && ctx.measureText(candidate).width > width) {
          lines.push(row);
          row = word;
        } else row = candidate;
      }
      lines.push(row);
    }
    return lines;
  };
  for (; size >= 24; size -= 2) {
    ctx.font = fontOf(size);
    let lines = wrap(w);
    if (lines.length > rows || lines.some((s) => ctx.measureText(s).width > w)) continue;
    // Balance the rows within the same line count so a short last word does not hang alone.
    if (lines.length > paragraphs.length) {
      let left = 0, right = w;
      while (right - left > 2) {
        const mid = (left + right) / 2, candidate = wrap(mid);
        if (candidate.length > lines.length) left = mid;
        else { right = mid; lines = candidate; }
      }
    }
    lines.forEach((s, i) => ctx.fillText(s, x, y + (i - (lines.length - 1) / 2) * size * 1.15));
    ctx.restore();
    return;
  }
  ctx.restore();
  throw new Error('Recompose title to fit ' + w + 'px: ' + text);
}
