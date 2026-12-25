---
name: paper-theatre
description: Create, direct, edit and render animated paper-theatre documentaries and explainers in any language, including illustrated sets, narration, archive material, maps, music, sound design and independent vertical edits. Use for a new paper theatre film, teatrzyk z kartonu, animowane wycinanki, or work on an existing paper-theatre production.
---

# Paper theatre

Build an illustrated film around what changes for the viewer. Use the brief and project instructions for its audience, language, tone, scope and delivery. A film commission includes the ordinary decisions needed to finish it. Respect requests for a particular review point. You can use a pilot to solve a problem without requiring an extra round of approval.

## Start

Work outside the skill directory. Use the project's starter if supplied, otherwise run the following from the skill folder.

```sh
scripts/new_film.sh /path/to/film "Working title" slug en "Material, light and palette" "Opening"
```

Work from that project root. The starter copies the engine and a tool for every stage, from ordering illustrations and recording to covers and the final checks. Each tool opens with its use. It uses the common narration modules from the adjacent `tts` skill or `TTS_SKILL`. Point `film.json` at an approved voice library and the chosen music sources. Use the film's Python environment as `FILM_PYTHON`. Dependencies and voice commands are in [audio](references/audio.md). Rendering uses Node.js 22+, Chromium, FFmpeg and ffprobe.

## Direct the film

1. **Find the story.** Check the subject and rights to the material. Decide why the audience would open the film and what makes the ending worth reaching. Conceive title, cover, opening, ending and any short stories together. [Direction](references/directing.md) covers research, staging and review.
2. **Write for a first viewing.** Read the entire script as someone seeing the film for the first time. Set aside everything you learned while writing. Repair missing links, lost interest and unsupported implications. Revisit the opening in light of the ending. [Script](references/script.md) explains the plain text format and the difference between production scenes and public chapters.
3. **Choose a sound world.** Use the [narration and mix workflow](references/audio.md). The `tts` skill performs synthesis. Keep Parakeet recognition, existing take checks and actual provenance. Compose music for the film with `ace-music` from a corrected plan or use a piece from the bank that fits. Search online first for licensed sound effects, `tools/effects.py` keeps their credits. If no suitable recording is available, Codex can generate one with its Sound plugin. Review cue levels and repetition in context. New voice references need the owner's listening approval. The project's rules decide what goes into the shared music bank.
4. **Stage and animate.** Read [visuals](references/visuals.md) for sets, cut-outs, photographs and documents. Use [animation](references/animation.md) for the camera, light, movement, layers and timing. For geographic scenes see [maps](references/maps.md). Design for this subject. A still, a gesture or a page of evidence can carry a shot. The drawing code must reproduce any frame from its time alone.
5. **Cut and finish.** Build `film/timeline.json` from the selected narration. Anchor actions and sound to the same words. Keep pilots, prototypes and throwaway work in `work/`, review copies in `out/review/`. Build the complete edition with `make exports` from retained inputs. Repeat after interruption to reuse verified stages. Follow [render and delivery](references/render.md) for previews, resuming, local repairs, captions and final checks. For portrait work see [shorts](references/shorts.md). Design each short as its own film.
6. **Review what will ship.** Verify evidence, decoded media, timing, layout, movement and the meaning of the cut. Use direct listening and playback where available. Distinguish those from transcripts, sampling and measurements. Fix problems and verify the resulting version. State unresolved issues precisely.

Deliver the requested exports, captions, covers, copy and credits. Record decisions and source identities with the project. Publication and account actions follow the user's authorization and the relevant publishing tools.

## After publication

Build every deliverable with idempotent scripts. Keep the sources, selected recordings and production code needed to regenerate it. Once the entire edition is confirmed public at every intended destination, inspect `make clean-plan` and run `make clean-after-publication PUBLISHED=1` in the project. Scheduling alone leaves all deliverables in place. Resolve any failed source check before deletion. See [release and cleanup](references/render.md#release-and-cleanup).
