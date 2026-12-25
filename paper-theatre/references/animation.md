# Shots and movement

A scene in `film/scenes/sN.js` exports its assets, timing, sound cues and `createScene(tl,img,tex,{from,to})`. Return `{draw(ctx,t)}` with an optional `overlay(ctx,t)` above the timeline rail. The stage is 1920 × 1080. All times are absolute seconds on the narration timeline. Each frame can be rendered independently.

## Example scene

The camera follows the traveller's attention to an object. The word “letter” brings up the actual photograph. Replace the example files, cue and staging with the film's.

```js
import { anchorsOf } from '../kit.js';
import { backdrop } from '../stage.js';
import { camera, grounded, light, photo, plate, shots } from '../direction.js';

export const FIGURES = ['traveller', 'plan/study.jpg', 'photo/letter.jpg'];

export function anchors(tl) {
  const { wt } = anchorsOf(tl);
  return { reveal: wt('s1_01', 'letter') };
}

export function soundCues(tl) {
  return [{ t: anchors(tl).reveal, name: 'swish', gain: 0.3 }];
}

export function createScene(tl, img, tex, { from, to }) {
  const room = img['plan/study.jpg'];
  const { reveal } = anchors(tl);
  const keys = [[from, .5, .5, 1], [reveal, .56, .47, 1.18]];
  function wide(ctx, { t }) {
    const view = camera(room, t, keys);
    plate(ctx, room, view);
    const [x, y] = view.pt(.36, .86);
    grounded(ctx, img.traveller, { x, y, h: .52 * view.dh }, { dx: -.45, dy: .13 });
    light(ctx, { x: 1380, y: 460, radius: 480, alpha: .24 });
  }
  function detail(ctx, { q }) {
    backdrop(ctx, '#43382d', tex);
    const print = img['photo/letter.jpg'];
    const w = Math.min(1400, 820 * print.width / print.height);
    photo(ctx, print, { x: 960, y: 520, w: w * (1 + .04 * q), rot: -2 });
  }
  return { draw: shots([{ from, draw: wide }, { from: reveal, draw: detail, mix: .25 }], to) };
}
```

- Bare names load from `film/fig/<name>.png`. Explicit image paths are relative to `film/` and keep their extensions. Missing files fail with the path.
- `anchorsOf(tl)` exposes `L[id].start`, `L[id].end`, `wt(id,prefix,n)` and `we(id,prefix,n)`. These last two select the start and end of match number `n` in the timed words, counting from 1. Check the actual matched word and revisit the edit if the narration changes. `make exports` checks anchors and names in all scenes before the render and lists sudden jumps of the picture in the feature after it in `out/review/jumps.json`. Look at each on a still. `node tools/check_film.mjs` runs the first check alone.
- `shots(list,to)` expects rising start times. Each callback gets `{t,from,to,age,q}` with elapsed seconds and progress from 0 to 1. Optional `mix` dissolves into that shot over the given seconds. Paint the entire incoming frame. The outgoing shot continues during the dissolve with its progress held at 1.
- Camera keys use `[time,u,v,zoom]` in fractions of the source image. Zoom 1 covers the frame. The crop stops at image edges. A pair of keys moves continuously. Additional keys ease through successive positions. Use `camera(img,t,keys,{w:1080,h:1920})` for a portrait crop. Stage the vertical framing independently.
- `view.pt(u,v)` places an actor on the moving set. Scale it by `view.dh` or `view.dw`. A third argument above 1 increases foreground parallax. Draw distant scenery first, then the subject, then any foreground cut-out that hides part of it.
- `grounded` casts the silhouette from the anchor and darkens the ground beneath it. Put the anchor at the feet using `ax,ay` within the image. Shadow direction `dx,dy` is measured in figure heights. Spread `walk(t,t0,t1)` into the pose for steps that lift the figure off its shadow. `vehicle` turns the wheels of a side view by the distance it travels. Use `cut` from `engine.js` for a plain layer.
- `foreground(ctx,img,view,[[u,v],…])` repaints part of the set over the actors, such as the doorpost they pass behind. `veil` darkens the whole frame, `dark` leaves pools of light in the darkness.
- `atmosphere.js` has `smoke`, `haze`, `rain`, `splashes` and `flicker` for the strength of a flame or lamp. `drift` in `direction.js` suggests airborne particles.
- `documents.js` shows evidence. `scan` moves over a page and highlights the line being read, `tag` types an archive label, `rubberStamp` gives a verdict, `credit` names the source and `sourceLabel` says who tells this and how long after the events. `endBoard` hangs the channel's sign, with `CHANNEL` from `film/config.js`, over the closing set. `tableTop` and `wall` are plain surfaces for papers and prints. `photo` accepts a fractional `crop: [left,top,width,height]`.
- `headline` fits a short title into a centred block, `boardTitle` cuts it from thick board. Set type in `engine.js` and load the face in the actual page. `fade` and `shown` from `engine.js` time an entrance and an exit.

Use the 30 fps clock for ordinary motion. Align facing, wheel rotation, ground contact and the relative speed of the background. Animate only the parts that move. Use `poseAt(t,[[time,image],…])` from `kit.js` to switch poses on a specific beat. For a deliberate stop-motion passage, apply `stepped(t,15)` from `engine.js` to that action.
