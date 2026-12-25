# Directing the picture

Choose what the viewer should notice, then choose a shot. An establishing view can orient us, a gesture can change our reading of a face, a close-up can reveal the detail behind a claim. A still photograph, a long hold or a cut to the next place may do that work on its own.

## Build the world

- Set the material, palette, scale, light and typography around the subject. Paper can carry sober portraits, miniature sets, archival prints and diagrams. Give each a distinct purpose. Replace the sample landscape in `film/scenes/s1.js`.
- Plan a repeated setting once. Keep the horizon, doorways, ground plane, eye lines and direction of light consistent across angles. Separate a foreground obstruction when a person should pass behind it. Ask for the poses the action actually needs.
- For a real subject, keep the dated source in `research/ref/` and list it in `prompts/refs.json`, e.g. `{"boat":["research/ref/side.jpg"]}`. Check silhouette, proportions, attachments, face, dress, lettering and symbols against the evidence. Distinguish a reconstruction from an original document. Keep the source, rights and required credits with every photograph or map.
- Describe the look of the whole film once, for cut-outs in `prompts/_cutout.txt` and for scenery in `prompts/_backdrop.txt`. List every image in `prompts/assets.txt`, in sets that share a brief, references and an angle. `tools/illustrate.py` shows what is missing and with `--order` has it painted. Cut-outs arrive in `raw/` as transparent PNGs, scenery in `raw/plan/` as full rectangular images. Leave room for the planned crop and camera travel.
- Compare the contact sheets from `tools/raw_sheet.py` with the references. `tools/prep_images.py` trims the cut-outs for `film/fig/`, enlarges the scenery for `film/plan/` and crops the photographs listed in `film.json` for `film/photo/`. Locate pivots with `tools/grid.py`. Recheck the assembled picture after a replacement, especially hands, feet, labels and moving joints.

## Stage and review

Use [shots and animation](animation.md) for the scene interface and [maps](maps.md) for sourced geography. In `film/film.js`, register scene modules in order in `MODULES`. For a chapter break, set its transition and title in `CHAPTERS`. Design the reveal and its sound together in `film/transitions.js`. Ordinary shot changes inside a chapter can be clean cuts. Use `ERAS` and `RAIL_YEARS` in `film/config.js` only if a dated timeline helps.

Inspect full frames at the busiest moments and through each change of scale. `tools/sheet.py 1,2.4,5` puts those moments on one sheet, `node tools/render.mjs --stills 1,2.4,5` saves them at full size. Watch moving passages at playback speed as well. Follow one subject through the cut. Where does it look, where does it go, what does the viewer understand at this moment? Check the actual title and vertical compositions at phone size.
