---
name: baze-gateway
description: BAZE API Gateway (Mindlogic) guide for OpenMontage covering auth, image generation and edits across many models, Google Gemini TTS narration and dialogue, and second-opinion script review and polish.
metadata:
  author: OpenMontage
  version: "1.0.0"
  tags: baze, mindlogic, gateway, image-generation, script-review, llm
---

# BAZE API Gateway

Use this skill with `baze_image`, `baze_tts` and `baze_script_review`. BAZE is a **provider for OpenMontage's generation steps**. It does not replace the coding agent's own model; never set `ANTHROPIC_BASE_URL` or similar for this.

## Auth and limits

- `BAZE_API_KEY` sent as `Authorization: Bearer <key>`, at base `https://factchat-cloud.mindlogic.ai/v1/gateway` (override with `BAZE_BASE_URL`). Paths end with `/`.
- Rate limit: 120 requests per 60 s per member. A 429 comes with `Retry-After`; the client retries.
- Errors come as `{"detail": {"code", "message"}}`. 402 means out of credits, 403 means the model is not enabled for your organisation, 400 `content_policy_violation` is not charged.
- Models available depend on the organisation. Run `operation: "list_models"` before promising a model to the user.

## Images (`baze_image`)

- Endpoint `POST images/generate/`. The fields are **not** OpenAI's: use `aspect_ratio` (`1:1`, `16:9`, `9:16`, `4:3`), `quality`, `image_size`, `number_of_images` (max 4) and `input_images`. There is no `size`, `n` or `response_format`.
- References and edits go in `input_images`, built from `reference_image_paths` (sent as data URLs) or `reference_image_urls`. The maximum differs by model: Gemini flash-lite allows 14, `gpt-image-2` 10, `fal-ai/flux-2-pro` 8, SDXL and Ideogram 1. Some models are generate-only and reject references.
- Results arrive in `data[].url`, usually as a `data:image/png;base64,...` URL. Fal models may return an `operation_id`; the tool polls it.
- Picking a model:
  - **Drafts:** `z-image-turbo`, `fal-ai/fast-sdxl` (about 5 credits)
  - **Text in images, layouts:** `gpt-image-2`, `fal-ai/ideogram/v3`
  - **Character consistency from references:** `gemini-nano-banana-2.1`, `gemini-3-pro-image-preview`, `bytedance/seedream-5-5`
  - **Vector or illustration looks:** `fal-ai/recraft/v4/text-to-image`
- Write prompts the same way as for the underlying provider. The provider-specific skills (e.g. `flux-best-practices`, `grok-media`) still apply.

## Voice (`baze_tts`): Google Gemini TTS

- Endpoint `POST audio/speech/` returns **raw PCM** (24 kHz, mono, 16-bit). The tool wraps it as WAV, or MP3 through ffmpeg. Word timestamps are not included; run `transcriber` on the WAV if captions need them.
- Models: `gemini-3.8-flash-tts` (default; the only one that accepts `instructions`) and `gemini-3.1-flash-tts-preview`.
- Voices (`operation: "list_voices"`): female voices include Aoede (default, fresh), Kore (firm), Sulafat (warm), Leda (young) and Gacrux (mature); male voices include Charon (informative), Puck (upbeat), Schedar (calm), Fenrir (energetic) and Sadaltager (knowledgeable). There are 30 in all.
- **Put delivery direction in `instructions`, never in `text`.** Bracketed stage directions are read aloud. Write it as plain language, e.g. "calm documentary narrator, slight smile, unhurried". It may be in Korean. It applies to the whole request.
- Sound tags go inside `text`: `<laugh>`, `<giggle>`, `<chuckle>`, `<sigh>`, `<breath>`, `<gasp>`, `<cough>`, `<yawn>`, `<whispers>`, `<short pause>`, `<long pause>`. Use them sparingly.
- Dialogue: pass `turns` and `speakers`, with **at most 2 speakers** per request.
- Each request takes 4000 characters. Longer text is split at sentence boundaries and joined. For long narration, prefer one call per script section so each one can be retimed or regenerated separately.
- There is no `language` field. Write the text in the target language; the voices handle Korean and English, among others.

## Script review and polish (`baze_script_review`)

- `review` returns `{overall, score, issues[{quote, problem, suggestion, severity}]}`. `polish` returns `{polished, changes[{before, after, why}]}` and keeps every fact and number.
- **Advisory only.** The script director stays the author. Read the changes, keep the ones that improve how the narration sounds, reject any that change meaning or add claims, then update the `script` artifact yourself. Record the review in the decision log.
- Best moment: after the script draft, before TTS. Pass `notes` with the tone, audience, voice and target duration. For a second opinion, a model from a different family than the agent's own works well (e.g. `gpt-6.1-terra`, `gemini-3.7-flash`).
- Use it on its own only for prose that needs no fact-checking; it cannot verify facts.
- Privacy: the draft leaves the machine. Ask before sending a client's confidential material.
