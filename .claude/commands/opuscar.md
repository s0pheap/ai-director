---
description: Make a film in one of the ~99 Lemo-Opuscar code-made styles (external library): style pick, treatment, voice, mix, deterministic render, mastered MP4.
argument-hint: [style] [what the film is about]
---

Read `skills/creative/lemo-opuscar.md` first, then make the film described below with the external Lemo-Opuscar style library through the `lemo_opuscar_render` tool.

- Start with `operation: "doctor"`. If the library is missing, show the install instructions and stop. Never imitate a style from memory.
- No style named? Use `list_styles` with a `query` and offer 2–3 that fit. Check `~/lemo-my-styles/` first when the user names one.
- `style_info` gives the docs to read in place: the library's `AGENTS.md`, `DIRECTOR.md`, then the style's `STYLE.md`. Write `TREATMENT.md` before opening the demo. Never copy library docs into this repo (CC BY-NC).
- Runs on the `animation` pipeline with `render_runtime: "opuscar"`. Project folder: `projects/<slug>/opuscar/`. Prove the look with `stills`, check text with `readcheck`, deliver the mastered MP4 from `render` with `audio_path`.

Request: $ARGUMENTS
