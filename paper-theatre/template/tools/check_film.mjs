#!/usr/bin/env node
// Two checks of a cut. make exports runs both.
//
//   node tools/check_film.mjs                      before a render: names used without a declaration in film/, and the anchors and
//                                                  sound cues of every scene on film/timeline.json. Any finding fails the command
//   node tools/check_film.mjs --jumps out/a.mp4 …  after a render: single frames where part of the picture suddenly changes, listed in
//                                                  out/review/jumps.json. A cut inside a set looks the same, so judge each on a still
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = path.resolve(import.meta.dirname, '..');
const FPS = 30;

// ---------- names ----------
// What a browser module may use beyond the language itself. Node supplies the names both of them have.
const BROWSER = new Set(['window', 'document', 'location', 'Image', 'FontFace', 'Path2D', 'OffscreenCanvas', 'ImageData', 'DOMMatrix',
  'createImageBitmap', 'CanvasRenderingContext2D', 'HTMLCanvasElement', 'VideoEncoder', 'VideoFrame', 'Audio', 'AudioContext',
  'requestAnimationFrame', 'cancelAnimationFrame', 'addEventListener', 'innerWidth', 'innerHeight', 'devicePixelRatio', 'arguments']);

/** Names a module uses but never declares, whatever the scope. */
export function undeclared(source, parse) {
  const declared = new Set(), used = new Set();
  const bind = (n) => {
    if (!n) return;
    if (n.type === 'Identifier') declared.add(n.name);
    else if (n.type === 'ObjectPattern') n.properties.forEach((p) => bind(p.value ?? p.argument));
    else if (n.type === 'ArrayPattern') n.elements.forEach(bind);
    else if (n.type === 'AssignmentPattern') bind(n.left);
    else if (n.type === 'RestElement') bind(n.argument);
  };
  const walk = (n) => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (!n || typeof n.type !== 'string') return;
    if (n.type === 'Identifier') return void used.add(n.name);
    if (n.type === 'ImportDeclaration') return n.specifiers.forEach((s) => bind(s.local));
    if (n.type === 'MetaProperty' || (/^Export(Named|All)Declaration$/.test(n.type) && n.source)) return;
    if (n.type === 'ExportSpecifier') return walk(n.local);
    if (n.type === 'VariableDeclarator') bind(n.id);
    if (/Function|^Class/.test(n.type)) { bind(n.id); n.params?.forEach(bind); }
    if (n.type === 'CatchClause') bind(n.param);
    const label = /^(Labeled|Break|Continue)Statement$/.test(n.type);
    const key = ['Property', 'MethodDefinition', 'PropertyDefinition'].includes(n.type) && !n.computed;
    for (const [k, child] of Object.entries(n)) {
      if ((label && k === 'label') || (key && k === 'key') || (n.type === 'MemberExpression' && !n.computed && k === 'property')) continue;
      walk(child);
    }
  };
  walk(parse(source, { ecmaVersion: 'latest', sourceType: 'module' }).body);
  return [...used].filter((name) => !declared.has(name) && !(name in globalThis) && !BROWSER.has(name));
}

function names(root) {
  const { parse } = createRequire(import.meta.url)('internal/deps/acorn/acorn/dist/acorn');   // the parser inside Node
  return ['film', 'film/scenes', 'film/shorts'].filter((d) => fs.existsSync(path.join(root, d)))
    .flatMap((d) => fs.readdirSync(path.join(root, d)).filter((f) => f.endsWith('.js')).sort().map((f) => `${d}/${f}`))
    .flatMap((file) => undeclared(fs.readFileSync(path.join(root, file), 'utf8'), parse).map((name) => `${file}: ${name} is not declared`));
}

// ---------- anchors ----------
/** Paths of numbers that are NaN or infinite. */
export function broken(value, at = '') {
  if (typeof value === 'number') return Number.isFinite(value) ? [] : [at];
  return value && typeof value === 'object' ? Object.entries(value).flatMap(([k, v]) => broken(v, at ? `${at}.${k}` : k)) : [];
}

export function anchorErrors(scenes, tl) {
  return scenes.flatMap(({ m, n }) => ['anchors', 'soundCues'].flatMap((part) => {
    try { return m[part] ? broken(m[part](tl)).map((at) => `scene ${n}: ${part} ${at} has no time`) : []; }
    catch (error) { return [`scene ${n}: ${part} ${error.message}`]; }
  }));
}

async function beforeRender() {
  const found = names(ROOT);
  if (!found.length) {
    const { present } = await import(pathToFileURL(path.join(ROOT, 'film/film.js')).href);
    const tl = JSON.parse(fs.readFileSync(path.join(ROOT, 'film/timeline.json'), 'utf8'));
    found.push(...new Set(anchorErrors(present(tl), tl)));
  }
  found.forEach((line) => console.error(line));
  if (found.length) process.exitCode = 1;
  else console.log('Names and anchors are in place.');
}

// ---------- jumps ----------
/** Share of the picture that changed between two small grey frames, and the strongest change of a block. */
function change(a, b, w, h, size = 4) {
  let moved = 0, peak = 0;
  for (let y = 0; y < h; y += size) for (let x = 0; x < w; x += size) {
    let sum = 0;
    for (let j = 0; j < size; j++) for (let i = 0; i < size; i++) { const p = (y + j) * w + x + i; sum += Math.abs(a[p] - b[p]); }
    const mean = sum / (size * size);
    if (mean > 14) moved++;
    if (mean > peak) peak = mean;
  }
  return [moved / (w * h / (size * size)), peak];
}

/** Changes [share, peak] between consecutive frames that stand out from both neighbours. A whole new picture is a cut. */
export function jumps(changes) {
  const found = [];
  for (let k = 1; k + 1 < changes.length; k++) {
    const [share, peak] = changes[k];
    if (share >= 0.004 && share < 0.45 && peak > 30 && Math.max(changes[k - 1][0], changes[k + 1][0]) < share * 0.35)
      found.push({ time: +((k + 1) / FPS).toFixed(2), share: +share.toFixed(3), peak: Math.round(peak) });
  }
  return found;
}

async function scan(file) {
  const [fw, fh] = execFileSync('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', file],
    { encoding: 'utf8' }).trim().split(',').map(Number);
  const [w, h] = fw > fh ? [192, 108] : [108, 192], size = w * h;
  const proc = spawn('ffmpeg', ['-v', 'error', '-i', file, '-an', '-vf', `scale=${w}:${h}:flags=area,format=gray`, '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'],
    { stdio: ['ignore', 'pipe', 'inherit'] });
  const done = new Promise((ok, fail) => { proc.once('error', fail); proc.once('close', (code) => (code ? fail(new Error(`ffmpeg failed on ${file}`)) : ok())); });
  const changes = [];
  let rest = Buffer.alloc(0), last = null;
  for await (const chunk of proc.stdout) {
    let data = rest.length ? Buffer.concat([rest, chunk]) : chunk;
    for (; data.length >= size; data = data.subarray(size)) {
      const frame = Buffer.from(data.subarray(0, size));
      if (last) changes.push(change(last, frame, w, h));
      last = frame;
    }
    rest = data;
  }
  await done;
  return jumps(changes);
}

async function afterRender(files) {
  const report = Object.fromEntries(await Promise.all(files.map(async (f) => [path.relative(ROOT, path.resolve(f)), await scan(f)])));
  const target = path.join(ROOT, 'out/review/jumps.json');
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, JSON.stringify(report, null, 1) + '\n');
  for (const [file, list] of Object.entries(report))
    console.log(`${file}: ${list.length ? `look at ${list.map((j) => j.time).join(', ')} s` : 'no sudden change'}`);
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, ...files] = process.argv.slice(2);
  if (mode === '--jumps' && files.length) await afterRender(files);
  else if (mode) throw new Error('Expected no arguments or --jumps with MP4 files');
  else if (!process.execArgv.includes('--expose-internals'))
    process.exitCode = await new Promise((ok) => spawn(process.execPath, ['--expose-internals', '--no-warnings', process.argv[1]], { stdio: 'inherit' }).once('close', (code) => ok(code ?? 1)));
  else await beforeRender();
}
