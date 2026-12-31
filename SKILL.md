---
name: provider-integrations
description: Use when Animated Video Studio must generate actual video scenes with Magic Hour, narration and word-timed transcripts with ElevenLabs, and final edited MP4 renders with JSON2Video through its connected MCP backend.
---

# Animated Video Studio — live provider orchestration

## Deployment truth

This package includes the source for a deployable REST gateway and Streamable-HTTP MCP server. Plugin Creator updates the plugin package but does not deploy a backend or register a remote MCP URL. The backend must be deployed, configured with private server-side secrets, exposed over HTTPS, and connected to ChatGPT before these MCP tools are available. Until they are visible as connected tools, report the integration as implemented-but-not-connected; do not pretend to call it.

## MCP tools

- `test_provider_connections`
- `magic_hour_generate_scene`
- `magic_hour_get_scene`
- `elevenlabs_generate_narration`
- `elevenlabs_transcribe_audio`
- `json2video_upload_media`
- `json2video_start_render`
- `json2video_get_render_status`
- `start_full_production`
- `get_production_status`

## One-hint workflow

1. Classify the topic as story, educational, historical/documentary or mixed. Research factual claims first and keep a source ledger. Write the narration, visual bible and storyboard before media generation.
2. Make one concise, original scene prompt per storyboard beat. Keep recurring characters visually consistent. Scene prompts must depict real motion, not a static still. The backend accepts 1–10 seconds per scene and at most 60 seconds total requested scene duration.
3. Call `test_provider_connections`. If a provider is missing or returns an error, stop at that stage and explain the exact blocker. Never ask the user to paste provider credentials into chat.
4. Call `start_full_production` with the final narration and ordered scene objects (`scene_id`, `prompt`, `duration_seconds`). The backend submits real Magic Hour jobs, polls their real IDs, downloads each MP4, generates ElevenLabs narration, transcribes that actual audio using Scribe word-level timestamps, writes SRT/VTT, uploads media to JSON2Video, submits the render, polls status, downloads the final MP4 and runs ffprobe/full-decode checks.
5. Poll `get_production_status` using the returned job ID. Show the real stage/detail; do not invent progress percentages. If a provider reports a quota/credit error, stop and report the provider and returned reason. Do not retry a paid generation blindly.
6. Deliver only files that exist. Provide MP4, SRT and VTT paths/links returned by the connected service. Report automated QA separately from visual review; visual review remains pending until actual frames are inspected.

## Provider settings and limits

- Magic Hour: LTX-2.5, 480p, portrait 9:16, individual 1–10 second scene requests. The provider account determines remaining free credits and eligible durations.
- ElevenLabs: MP3 TTS uses the configured account voice ID and `eleven_multilingual_v2` by default. Scribe v2 must return word-level audio timestamps. Hindi/Hinglish voice availability and pronunciation quality depend on the selected account voice/model; verify the result.
- JSON2Video: adapter target is 1080×1920 at 30 fps and at most 60 seconds per movie. The account may reject resolution, storage or render quota. The user-reported 600-second total free render allowance is account-plan dependent; do not assume it is still available. Use actual `remaining_quota`/provider errors where returned.
- The backend scales storyboard scene-duration weights to the last Scribe word timestamp and adjusts playback speed only within JSON2Video's supported 0.5–4.0 range. If timing cannot be reconciled, it fails before render.

## Security

Provider secrets belong only in the backend secret store/environment: `MAGIC_HOUR_API_KEY`, `ELEVENLABS_API_KEY`, `JSON2VIDEO_API_KEY`. `STUDIO_API_TOKEN` separately protects REST routes. Never print, log, commit, package, prompt or return credentials. The previously pasted keys are exposed and must be revoked and regenerated before any test.

## Failure policy

No placeholder clips, static-image substitutions, simulated progress, fake job IDs, estimated caption timestamps or claimed renders. A `done` status alone is insufficient: require a downloaded MP4 and successful ffprobe/full-decode. Automated checks do not prove character continuity, black-frame absence, subtitle safe-area quality or factual correctness; those need visual/editorial review.
