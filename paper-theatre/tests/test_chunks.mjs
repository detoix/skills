import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { boundaries, checkpoints } from '../template/tools/chunks.mjs';

test('cover keys split existing chunks and preserve every frame', () => {
  assert.deepEqual(boundaries(0,127,60,[0,113,113]),[[0,60,null],[60,113,null],[113,120,null],[120,127,null]]);
  assert.deepEqual(boundaries(60,111,60,[0,113]),[[60,111,null]]);
  assert.throws(()=>boundaries(6,5,1));
  assert.throws(()=>boundaries(0,22,0));
  assert.throws(()=>boundaries(0,22,1,[1.5]));
});

test('incomplete chunks and other render settings cannot contaminate the export', t => {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'checkpoint-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for (const dir of ['film','tools']) fs.mkdirSync(path.join(root,dir));
  for (const f of ['film/a.png','film.json','tools/render.mjs','tools/preview.mjs','tools/chunks.mjs'])
    fs.writeFileSync(path.join(root,f),f);
  const c=checkpoints(root,{fps:30});
  c.save(0,60,Buffer.from('chunk'));
  assert.equal(checkpoints(root,{fps:30}).read(0,60).toString(),'chunk');
  assert.equal(checkpoints(root,{fps:24}).read(0,60),null);
  assert.equal(c.read(0,55),null);
  fs.truncateSync(path.join(c.dir,'0-60.part'),35);
  assert.equal(c.read(0,60),null);
  c.save(0,60,Buffer.from('recovered'));
  fs.writeFileSync(path.join(root,'film/a.png'),'changed');
  assert.equal(checkpoints(root,{fps:30}).read(0,60),null);
});

test('pictures depend on the files used by the page, not another ending or the mix', t => {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'picture-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for (const dir of ['film','tools']) fs.mkdirSync(path.join(root,dir));
  for (const f of ['film/timeline.json','tools/render.mjs','tools/preview.mjs','tools/chunks.mjs'])
    fs.writeFileSync(path.join(root,f),f);
  const scope=()=>checkpoints(root,{fps:30},['film/timeline.json']);
  const c=scope();
  c.save(0,60,Buffer.from('frames'));
  for (const f of ['film/other.json','film/mix.wav','film.json'])
    fs.writeFileSync(path.join(root,f),'changed');
  assert.equal(scope().read(0,60).toString(),'frames');
  fs.writeFileSync(path.join(root,'film/timeline.json'),'new timing');
  assert.equal(scope().read(0,60),null);
});
