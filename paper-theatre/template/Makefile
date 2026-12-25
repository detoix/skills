# Run in the episode project. No synthesis, library writes or publishing.
.DEFAULT_GOAL := exports
FILM_PYTHON ?= $(or $(wildcard $(HOME)/.codex/skills/paper-theatre/.venv/bin/python),python3)
.PHONY: exports check-sources clean-plan clean-after-publication
exports check-sources clean-plan clean-after-publication:
	@"$(FILM_PYTHON)" -B tools/release.py $@
