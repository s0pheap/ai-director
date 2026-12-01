# Lemo-Opuscar — external film-style library (creative skill)

> Runtime id: `opuscar` · Tool: `lemo_opuscar_render` · Library: external install at `$LEMO_OPUSCAR_HOME` (default `~/lemo-opuscar`)
> Upstream: https://github.com/lemomo-ai/lemo-opuscar — "Lemo-Opuscar by Lemomo (LemoLab)"

**What it is:** a library of ~99 film styles (chalkboard, neon tubes, watercolor, LiDAR survey, ...), each a `STYLE.md` plus a demo film made entirely in code, on a shared toolkit: a deterministic page renderer, Kokoro narration, procedural foley, sampled instruments, and a -14 LUFS master. It is a **style system plus an engine, not a pipeline**. Films run on the `animation` pipeline with `render_runtime: "opuscar"`.

## Licence boundary (why nothing is vendored)

The library's code is MIT, but its docs (every `STYLE.md`, `DIRECTOR.md`, `TECHNIQUE.md`, `AGENTS.md` and the image prompts) are **CC BY-NC 4.0**. They also carry an extra permission: you and the people working on a film (staff, contractors, the client) may read, follow and adapt them to make your own films, commercial and client films included.

- **Never copy library `.md` files or prompts into this repo**, its artifacts, or any shared output. Read them in place from `$LEMO_OPUSCAR_HOME`.
- Films made with the library belong to the user and need no credit. Third-party material inside them (samples, footage, fonts, models) keeps its own terms, listed in each demo's `CREDITS`.
- **Do not use:** Clawd (Anthropic's character), third-party logos or interfaces, or the six excluded demo narrations.
- Selling or hosting the tool, or the docs, for other people needs a commercial licence from LemoLab. Flag this if a brief points that way.

## When to route here

- The user names an Opuscar style (in English, in Chinese, or by folder slug), or asks for "a film in X style" where X is in the catalog.
- The brief wants a hand-made, code-drawn film look that no OpenMontage playbook covers. Search the catalog with `lemo_opuscar_render` `operation: "list_styles"` and a `query` (a use like "lessons" or "launch", or a look).
- The user has their own saved styles: `list_styles` reports `user_styles_readme` (`~/lemo-my-styles/README.md`). Their styles count like library styles; check there first when they name one.

If the tool reports UNAVAILABLE, show its `install_instructions` and stop. Never imitate a style from memory.

## Reading order (binding)

1. `lemo_opuscar_render` → `operation: "doctor"`. Fix what's missing first.
2. `operation: "style_info"`, `style: <slug>`. It returns the paths to read:
   - `read_first`: the library's `AGENTS.md`, then `DIRECTOR.md`, then the style's `STYLE.md`
   - `read_when_building`: `TECHNIQUE.md`, `core/README.md`
3. **Treatment before the demo.** Do not open the style's `DEMO.md` or `demo/` until the treatment is written. Afterwards, use the demo to learn techniques only (a brush engine, a rig, a shader, a mix), never its story, shots or timeline.
4. `STYLE.md` is fixed: look, colour, type, motion, camera grammar, sound palette, pitfalls. Everything else comes from the user's topic.

## Mapping onto the `animation` pipeline

| OpenMontage stage | Opuscar work | Artifact notes |
|---|---|---|
| research | The library's brief questions (DIRECTOR.md §1–2): facts, the user's own material, language, a benchmark | `research_brief` as usual |
| proposal | Pick 1–3 candidate styles from `list_styles`. Lock `render_runtime: "opuscar"`. For a style whose `needs` includes `image-generation`, confirm the image path (an OpenMontage `image_selector` provider or the user's own images). Never draw stand-in characters in code | `proposal_packet.production_plan.render_runtime = "opuscar"`; log `render_runtime_selection` |
| script | The library's `TREATMENT.md` (three candidate structures plus your choice) and narration lines | Write `TREATMENT.md` into the project folder; `script` artifact mirrors it |
| scene_plan | Shots, the music grid and the camera reason for each shot (DIRECTOR.md §6–8) | `scene_plan` |
| assets | **Voice:** the team's own `voxcpm_tts` (VoxCPM2) first whenever it is available: speak each line with it into `voices/<id>.wav` and write `dur.json` (seconds per id) yourself. Otherwise `operation: "tts"` (Kokoro, free and offline; writes `<id>.wav` and `dur.json`), or any OpenMontage `tts_selector` provider whose output follows the same `<id>.wav` / `dur.json` layout. **Look:** build `index.html` and run `operation: "stills"` to prove the look against `STYLE.md` (DIRECTOR.md §5). **Sound:** write `mix.py` and run `operation: "mix"` → `out/mix.wav` | `asset_manifest` lists the voice WAVs, images, `mix.wav` |
| edit | Final page timing, `window.EV`, `window.TEXTS`. Run `operation: "events"` and `operation: "readcheck"` | `edit_decisions` with `render_runtime: "opuscar"` and the `opuscar` block (`project_dir`, `style`, `audio_path`, `fps`, `size`) |
| compose | `video_compose` `operation: "render"` routes to `lemo_opuscar_render`, or call `operation: "render"` directly with `audio_path` → mastered MP4 | `render_report` records `provenance.engine` |
| publish | The library's pre-delivery self-check (DIRECTOR.md §11), then the usual publish | |

## Project folder

- The film lives at `projects/<slug>/opuscar/`: `index.html`, `TREATMENT.md`, `lines.json`, `voices/`, `mix.py`, `out/`. Never build inside the library's `styles/` folder; copy the techniques you need into the project folder.
- The library's server mounts outside folders, so the page reaches library files with **absolute URLs** (`/core/lib.js`, `/node_modules/three/build/three.module.js`), never `../..`. Scripts read `$LIB`; the `mix` operation sets it.
- The page contract is `window.READY`, `window.render(t)` (deterministic: seeded random only, no frame-to-frame state) and `window.DUR`. `window.EV` and `window.TEXTS` are optional.
- For a vertical cut, pass `size: "1080x1920"` to every operation and lay the page out from `innerWidth` × `innerHeight`.

## Non-negotiables

- Announce the tool, the style and the runtime before rendering (Decision Communication Contract).
- Review the stills (and `readcheck` when `TEXTS` exists) before the full render.
- Deliver the mastered MP4 from `render` with `audio_path` and report the loudness it prints.
- Films outside the library carry no LemoLab watermark or credit unless the user asks for one.
