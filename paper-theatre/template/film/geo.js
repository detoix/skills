// lon/lat geography, including local GeoJSON. Pins, routes, artwork and camera use the same projection.
import { W, KRAFT, polyline, hash, lerp, ease, seg, paper, place, rectPts, circlePts, ribbonPts } from './engine.js';
import { COL } from './stage.js';
import { MAP } from './config.js';
import { BOX, LAND, LAKES, COUNTRY, RIVERS } from './geodata.js';

const KX = Math.cos((((BOX[1] + BOX[3]) / 2) * Math.PI) / 180);
// Limit the offscreen canvas even for a continent or globe.
const BASE = Math.min(120, 6000 / ((BOX[2] - BOX[0]) * KX), 4096 / (BOX[3] - BOX[1]));
const toBase = ([lon, lat]) => [(lon - BOX[0]) * KX * BASE, (BOX[3] - lat) * BASE];
const BW = Math.ceil((BOX[2] - BOX[0]) * KX * BASE), BH = Math.ceil((BOX[3] - BOX[1]) * BASE);

function basePath(ctx, pts) {
  ctx.beginPath();
  pts.forEach((p, i) => { const [x, y] = toBase(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.closePath();
}

function river(ctx, line, th) {
  const pts = line.map(toBase);
  const { total, at } = polyline(pts);
  paper(ctx, ribbonPts(at, 0, total, th, 6, 0.6), { fill: MAP.water, rim: 0, lift: 0.1 });
}

const painted = {};
/** The static map: sea, land with a cut-paper coast, patches on the land, lakes, rivers, the reference border. */
function paintMap(tex, border) {
  const c = document.createElement('canvas');
  c.width = BW; c.height = BH;
  const ctx = c.getContext('2d');
  ctx.fillStyle = MAP.sea;
  ctx.fillRect(0, 0, BW, BH);
  if (tex) { ctx.save(); ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 0.3; ctx.drawImage(tex.brush, 0, 0, BW, BH); ctx.restore(); }
  ctx.save();
  ctx.lineJoin = 'round';
  for (const r of LAND) { basePath(ctx, r); ctx.strokeStyle = KRAFT; ctx.lineWidth = 7; ctx.stroke(); }
  for (const r of LAND) { basePath(ctx, r); ctx.fillStyle = MAP.land; ctx.fill(); }
  ctx.restore();
  ctx.save();
  ctx.beginPath();
  for (const r of LAND) r.forEach((p, i) => { const [x, y] = toBase(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.clip();
  for (let i = 0; i < 700; i++) {
    const x = hash(i, 71) * BW, y = hash(i, 72) * BH, r = 7 + hash(i, 73) * 14;
    paper(ctx, place(circlePts(r, i, 0.22, 12), { x, y, sx: 1.4 }), { fill: hash(i, 74) > 0.5 ? MAP.land2 : MAP.land3, rim: 0, lift: 0, alpha: 0.7 });
  }
  if (tex) { ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 0.35; ctx.drawImage(tex.brush, 0, 0, BW, BH); }
  ctx.restore();
  for (const r of LAKES) { ctx.save(); basePath(ctx, r); ctx.strokeStyle = KRAFT; ctx.lineWidth = 3; ctx.stroke(); ctx.fillStyle = MAP.sea; ctx.fill(); ctx.restore(); }
  for (const ls of Object.values(RIVERS)) ls.forEach((l) => river(ctx, l, 4));
  if (border && COUNTRY.length) {
    ctx.save(); basePath(ctx, COUNTRY); ctx.setLineDash([10, 7]); ctx.strokeStyle = MAP.border; ctx.lineWidth = 3; ctx.stroke(); ctx.restore();
  }
  return c;
}

/** Draw a local vector layer or combine it with the Natural Earth overview. */
export { geoLayer } from './layers.js';

/** zoom is pixels per degree of latitude. Use pt([lon,lat]) for every overlay. */
export function mapView(tex, o) {
  const { lon, lat, zoom, x = W / 2, y = 480, w = 1560, h = 880, rot = 0, border = true,
    base = 'overview', layers = [] } = o;
  if (![lon, lat, zoom, x, y, w, h, rot, o.lat0 ?? lat].every(Number.isFinite) ||
      Math.abs(lon) > 180 || Math.abs(lat) >= 90 || Math.abs(o.lat0 ?? lat) >= 90 ||
      zoom <= 0 || w <= 0 || h <= 0) throw new Error('Invalid map view');
  const local = base === 'local';
  if (!local && base !== 'overview') throw new Error('Unknown map base ' + base);
  const key = border ? 'b' : 'n';
  const k = zoom / BASE;
  const [cx, cy] = toBase([lon, lat]);
  const r = (rot * Math.PI) / 180;
  const scaleX = zoom * (local ? Math.cos((o.lat0 ?? lat) * Math.PI / 180) : KX);
  const dx = w / (2 * scaleX), dy = h / (2 * zoom);
  const visible = layers.filter((layer) => layer.visible(zoom, lon - dx, lat - dy, lon + dx, lat + dy));
  if (local && !visible.length) throw new Error('No local layer covers this map view and zoom');
  if (!local) {
    if (!LAND.length) throw new Error('No overview data. Run tools/geodata.py or supply local layers');
    if (lon - dx < BOX[0] || lon + dx > BOX[2] || lat - dy < BOX[1] || lat + dy > BOX[3]) {
      throw new Error('Map card exceeds BOX. Expand map.box and rerun tools/geodata.py');
    }
    if (!painted[key]) painted[key] = paintMap(tex, border);
  }
  const a = scaleX * Math.cos(r), b = scaleX * Math.sin(r);
  const c = zoom * Math.sin(r), d = -zoom * Math.cos(r);
  const pt = ([lo, la]) => [x + a * (lo - lon) + c * (la - lat), y + b * (lo - lon) + d * (la - lat)];
  const matrix = { a, b, c, d, e: x - a * lon - c * lat, f: y - b * lon - d * lat };
  const frameOf = (inset = 0) => place(rectPts(w - inset, h - inset, 7, 6), { x, y, rot });
  const pathFrame = (ctx, f) => { ctx.beginPath(); f.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py))); ctx.closePath(); };
  function draw(ctx) {
    const frame = frameOf();
    paper(ctx, frame, { fill: local ? o.paper ?? MAP.land : MAP.sea, rim: 8, rimColor: KRAFT, lift: 1.4 });
    ctx.save();
    pathFrame(ctx, frame); ctx.clip();
    if (!local) {
      ctx.save();
      ctx.translate(x, y); ctx.rotate(r); ctx.scale(k, k); ctx.translate(-cx, -cy);
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(painted[key], 0, 0);
      ctx.restore();
    }
    for (const layer of visible) layer.draw(ctx, matrix);
    ctx.restore();
  }
  /** Run fn with drawing clipped to the map card (areas and lines that run past its edge). */
  function clip(ctx, fn) {
    ctx.save(); pathFrame(ctx, frameOf(16)); ctx.clip(); fn(); ctx.restore();
  }
  return { draw, pt, clip, k };
}

/** An area over the map (ice, sea, territory): a filled lon/lat polygon with optional holes, faded in by k. */
export function areaOn(ctx, v, poly, k = 1, o = {}) {
  if (k <= 0.01) return;
  const { fill = COL.cream, edge = null, alpha = 0.8, holes = [] } = o;
  v.clip(ctx, () => {
    ctx.save(); ctx.globalAlpha = alpha * k;
    ctx.beginPath();
    for (const ring of [poly, ...holes]) {
      ring.forEach((p, i) => { const [x, y] = v.pt(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.closePath();
    }
    if (edge) { ctx.lineJoin = 'round'; ctx.strokeStyle = edge; ctx.lineWidth = 8; ctx.stroke(); }
    ctx.fillStyle = fill; ctx.fill('evenodd');
    ctx.restore();
  });
}

/** A line along a lon/lat polyline (a limit, a front, a border), drawn from 0 to 1 over [t0, t0 + d]. */
export function lineOn(ctx, S, v, line, t0, d = 1.4, o = {}) {
  if (S < t0) return;
  const { fill = COL.red, th = 9, dash = 0, alpha = 1 } = o;
  const path = polyline(line.map(v.pt));
  const progress = d > 0 ? ease.inOut(seg(S, t0, t0 + d)) : 1;
  const pts = path.trace(progress * path.total);
  if (!progress) return pts.at(-1);
  v.clip(ctx, () => {
    ctx.save(); ctx.globalAlpha = alpha; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    if (dash) ctx.setLineDash([dash, dash * 0.6]);
    for (const [c, wd] of [[COL.cream, th + 6], [fill, th]]) {
      ctx.strokeStyle = c; ctx.lineWidth = wd;
      ctx.beginPath(); pts.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py))); ctx.stroke();
    }
    ctx.restore();
  });
  return pts.at(-1);
}

/** Great-circle distance in km: distance labels are computed from the coordinates, not typed. */
export function km([lo1, la1], [lo2, la2]) {
  const r = Math.PI / 180;
  const a = Math.sin(((la2 - la1) * r) / 2) ** 2 + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.sin(((lo2 - lo1) * r) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(Math.min(1, a)));
}

/** A camera over the map: keys [[t, view]]; at time t it starts moving to view (lon, lat, zoom) over view.dur s. */
export function camera(S, keys) {
  let i = 0;
  for (let j = 0; j < keys.length; j++) if (S >= keys[j][0]) i = j;
  if (i === 0) return keys[0][1];
  const [t, v1] = keys[i], v0 = keys[i - 1][1];
  const q = v1.dur === 0 ? 1 : ease.inOut(Math.min(1, (S - t) / (v1.dur ?? 1.4)));
  return { lon: lerp(v0.lon, v1.lon, q), lat: lerp(v0.lat, v1.lat, q), zoom: Math.exp(lerp(Math.log(v0.zoom), Math.log(v1.zoom), q)) };
}
