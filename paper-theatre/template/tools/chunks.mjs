// Project-local checkpoints. A render may only reuse a chunk from the same visual inputs and encoder.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

export function boundaries(first, last, size, keys = []) {
  if (![first,last,size].every(Number.isSafeInteger) || first < 0 || last <= first || size < 1 ||
      !Array.isArray(keys) || keys.some(k => !Number.isSafeInteger(k) || k < 0)) throw Error('Invalid frames, chunk size or keyframes');
  const stops = new Set([first,last]);
  for (let k=first+size; k<last; k+=size) stops.add(k);
  for (const k of keys) if (k>first && k<last) stops.add(k);
  const pts = [...stops].sort((a,b) => a-b);
  return pts.slice(1).map((b,i) => [pts[i],b,null]);
}

const digest = data => createHash('sha256').update(data).digest();
export function checkpoints(root, settings, picture = ['film']) {
  const hash = createHash('sha256').update(JSON.stringify(settings));
  function add(relative) {
    const file = path.join(root, relative);
    const st = fs.statSync(file);
    if (st.isDirectory()) {
      if (fs.lstatSync(file).isSymbolicLink()) throw Error('Cannot checkpoint a linked directory: '+relative);
      for (const name of fs.readdirSync(file).sort()) add(path.join(relative,name));
    } else if (st.isFile()) {
      hash.update(JSON.stringify([relative,st.size]));
      const fd = fs.openSync(file,'r');
      const buf = Buffer.allocUnsafe(Math.min(1024*1024,st.size));
      try {
        for (let n; (n=fs.readSync(fd,buf,0,buf.length,null))>0;) hash.update(buf.subarray(0,n));
      } finally { fs.closeSync(fd); }
    }
  }
  for (const f of [...picture,'tools/render.mjs','tools/preview.mjs','tools/chunks.mjs']) add(f);
  // A clean release renders inside <project>/work/release-*. Keep resumable chunks across attempts.
  const owner = path.resolve(root, '../..');
  const staged = process.env.PAPER_RELEASE_PROJECT === owner &&
    path.basename(path.dirname(root)) === 'work' && path.basename(root).startsWith('release-');
  const dir = path.join(staged ? owner : root,'out','.chunks',hash.digest('hex'));
  fs.mkdirSync(dir,{recursive:true});
  const file = (a,b) => path.join(dir,a+'-'+b+'.part');
  return {
    dir,
    read(a,b) {
      const f=file(a,b);
      if (!fs.existsSync(f)) return null;
      const data=fs.readFileSync(f), body=data.subarray(32);
      return body.length && digest(body).equals(data.subarray(0,32)) ? body : null;
    },
    save(a,b,body) {
      const f=file(a,b), tmp=f+'.'+process.pid;
      fs.writeFileSync(tmp,Buffer.concat([digest(body),body]));
      fs.renameSync(tmp,f);
    }
  };
}
