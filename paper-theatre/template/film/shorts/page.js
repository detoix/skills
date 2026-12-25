// Same API as the long film. Ending frames, SRT and audio share the generated timeline.
import { FPS, loadImages, makeTextures } from '../engine.js';
import { cover as drawCover, createShort, type, FIGURES, FONTS, W, H } from './shorts.js';

async function stage() {
  const canvas = document.getElementById('c');
  canvas.width = W; canvas.height = H;
  for (const [family, url] of FONTS) document.fonts.add(await new FontFace(family, 'url(' + url + ')').load());
  await document.fonts.ready;
  return { canvas, ctx: canvas.getContext('2d') };
}

/** One still for tools/covers.py. It needs no recordings or timeline. */
export async function bootCover(story, title) {
  const { ctx } = await stage();
  const img = await loadImages(FIGURES[story] ?? []);
  window.__draw = () => { ctx.reset(); drawCover(ctx, { story, title, img }); };
  window.__draw();
  window.__ready = true;
}

export async function boot(name) {
  if (!name || !/^[a-zA-Z0-9_-]+$/.test(name)) throw new Error('short.html needs ?name=<export>');
  const { canvas, ctx } = await stage();
  const tl = await (await fetch('short_' + name + '/timeline.json', { cache: 'no-store' })).json();
  if (FPS !== 30 || tl.fps !== FPS || !Number.isInteger(tl.frames)) throw new Error('Rebuild the vertical timeline at 30 fps');
  const files = [...(FIGURES[tl.story] ?? [])];
  if (tl.cover) files.push(tl.cover.path);
  const img = await loadImages(files);
  const reel = createShort(tl.story, tl, img, makeTextures());
  const cover = tl.cover && img[tl.cover.path];
  if (cover && (cover.width !== W || cover.height !== H)) throw new Error('Cover must be 1080×1920');

  function draw(t) {
    ctx.reset();
    const i = Math.round(t * FPS);
    if (cover && i >= tl.cover.transition) {
      // Seven frames easing into a clean, motionless thumbnail. No captions on the hold.
      const k = 1 + 0.095 * Math.max(0, (tl.cover.hold - i) / (tl.cover.hold - tl.cover.transition)) ** 2;
      ctx.drawImage(cover, W * (1 - k) / 2, H * (1 - k) / 2, W * k, H * k);
      return;
    }
    ctx.save();
    reel.draw(ctx, t);
    ctx.restore();
    type(ctx, tl, t);
  }
  window.__info = { fps: FPS, frames: tl.frames, duration: tl.duration, width: W, height: H,
                    keyframes: cover ? [tl.cover.keyframe] : [] };
  window.__draw = draw;
  window.__frame = (i, format = 'image/png', quality = 0.95) => {
    draw(i / FPS);
    return canvas.toDataURL(format, quality);
  };
  draw(0);
  window.__ready = true;
}
