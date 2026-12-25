import test from 'node:test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

test('four visible Chromium workers decode images and finish a render', {
  skip: process.env.TEST_CHROMIUM !== '1' && 'Set TEST_CHROMIUM=1 with Chromium and FFmpeg installed',
}, t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'paper-workers-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  for (const dir of ['tools', 'film']) fs.mkdirSync(path.join(root, dir));
  for (const file of ['tools/render.mjs', 'tools/chunks.mjs', 'tools/preview.mjs', 'film/engine.js']) {
    fs.copyFileSync(path.resolve(import.meta.dirname, '../template', file), path.join(root, file));
  }
  fs.writeFileSync(path.join(root, 'film/pixel.png'), Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64'));
  fs.writeFileSync(path.join(root, 'film/index.html'), `
    <canvas id="c" width="160" height="90"></canvas>
    <script type="module">
      import { loadImages } from './engine.js';
      const canvas = document.querySelector('#c');
      const images = await loadImages(['pixel.png']);
      window.__info = { fps: 30, frames: 12, duration: 0.4 };
      window.__frame = (i, type, quality) => {
        if (document.hidden) throw Error('Background worker at frame ' + i);
        canvas.getContext('2d').drawImage(images['pixel.png'], i, 0, 40, 40);
        return canvas.toDataURL(type, quality);
      };
      window.__ready = true;
    </script>`);
  // Four chunks ensure every worker has to draw. The renderer checks the muxed frame count.
  execFileSync(process.execPath, ['tools/render.mjs', '--workers', '4', '--chunk', '0.1',
    '--no-audio', '--gpu', 'off', '--encoder', 'x264'], { cwd: root, timeout: 30000 });
});
