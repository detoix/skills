import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { anchorErrors, broken, jumps } from '../template/tools/check_film.mjs';

const TEMPLATE = path.resolve(import.meta.dirname, '../template');

function project(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'check-film-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  for (const folder of ['film', 'tools']) fs.cpSync(path.join(TEMPLATE, folder), path.join(root, folder), { recursive: true });
  fs.writeFileSync(path.join(root, 'film/timeline.json'), JSON.stringify({ duration: 5, fps: 30,
    lines: [{ id: 's1_01', scene: 1, start: 0.1, end: 4.5, words: [{ w: 'Letter', s: 0.1, e: 0.9 }] }] }));
  const check = () => spawnSync('node', ['tools/check_film.mjs'], { cwd: root, encoding: 'utf8' });
  return { root, check, scene: path.join(root, 'film/scenes/s1.js') };
}

test('the untouched starter passes and a forgotten import stops the build', (t) => {
  const { check, scene } = project(t);
  const clean = check();
  assert.equal(clean.status, 0, clean.stderr);
  const source = fs.readFileSync(scene, 'utf8');
  fs.writeFileSync(scene, source + `
export const fine = ({ a: { b = 1 } = {}, ...rest }) => { outer: for (const i of [1]) { if (i) continue outer; } return [b, rest.missing, { missing: 1 }, typeof window]; };
export const wrong = () => forgotten(1);
`);
  const broke = check();
  assert.equal(broke.status, 1);
  assert.equal(broke.stderr.trim(), 'film/scenes/s1.js: forgotten is not declared');
});

test('a word missing from the narration names its scene', (t) => {
  const { check, scene } = project(t);
  fs.writeFileSync(scene, fs.readFileSync(scene, 'utf8').replace('L.s1_01.start', "anchorsOf(tl).wt('s1_01', 'sunrise')"));
  const result = check();
  assert.equal(result.status, 1);
  assert.match(result.stderr, /^scene 1: .*sunrise/);
});

test('every scene is reported and times must be numbers', () => {
  assert.deepEqual(broken({ a: 1, b: [2, NaN], c: { d: Infinity }, e: null, f: 'x' }), ['b.1', 'c.d']);
  const scenes = [{ n: 1, m: { anchors: () => ({ door: undefined + 1 }) } }, { n: 2, m: { soundCues: () => { throw new Error('no word'); } } }];
  assert.deepEqual(anchorErrors(scenes, {}), ['scene 1: anchors door has no time', 'scene 2: soundCues no word']);
});

test('a jump stands out from its neighbours, a cut and steady movement do not', () => {
  const still = [0, 2], jump = [0.05, 90], cut = [0.9, 120];
  assert.deepEqual(jumps([still, still, jump, still, cut, still]).map((j) => j.time), [0.1]);
  assert.deepEqual(jumps([jump, jump, jump, jump]), []);
});

test('an object popping up in a video is listed', (t) => {
  const { root } = project(t);
  execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'color=c=gray:s=640x360:r=30:d=2',
    '-vf', "drawbox=x=100:y=100:w=80:h=80:color=white:t=fill:enable='gte(t,1)'", '-c:v', 'libx264', '-preset', 'ultrafast', path.join(root, 'a.mp4')]);
  const out = execFileSync('node', ['tools/check_film.mjs', '--jumps', 'a.mp4'], { cwd: root, encoding: 'utf8' });
  assert.match(out, /a\.mp4: look at 1 s/);
  assert.equal(JSON.parse(fs.readFileSync(path.join(root, 'out/review/jumps.json')))['a.mp4'].length, 1);
});
