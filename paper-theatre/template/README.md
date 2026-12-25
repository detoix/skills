# {{TITLE}}

The working script is in `script.md`. Set production choices in `film.json`. Keep evidence, permissions and credits in `research/`, visual briefs in `prompts/` and source assets in `raw/`.

`film/scenes/` contains the direction. Register modules in `film/film.js`. `audio/` holds narration, provenance, source recordings and reports. The shared timeline is `film/timeline.json`. Deliverables go in `out/`. Reserve `work/` for throwaway pilots, drafts and prototypes, and `out/review/` for temporary review copies.

Use the `paper-theatre` references for the commands. Record the version, significant decisions and remaining uncertainties here.

## Release

Run `make exports` from retained sources. Use `make check-sources` to verify them. Only after confirming the complete edition is public, inspect `make clean-plan` and run `make clean-after-publication PUBLISHED=1`. Rebuild with `make exports`.

## Versions
