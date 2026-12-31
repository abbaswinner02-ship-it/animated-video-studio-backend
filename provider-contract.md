# Provider integration contract

The package includes a deployable backend in `backend/app.py` and a Streamable-HTTP MCP server in `backend/mcp_server.py`. Plugin Creator does not host this backend or automatically register its remote MCP URL. A server operator must deploy it, configure provider keys as private secrets, publish the MCP endpoint over HTTPS, and connect it to ChatGPT. Until that connection is made, provider operations are implemented in source but not callable from this chat.

## Magic Hour

- Create: `POST https://api.magichour.ai/v1/text-to-video` with Bearer auth.
- Model/settings: `ltx-2.5`, `480p`, portrait `9:16`, 1–10 seconds per scene.
- Poll: `GET /v1/video-projects/{id}`. `queued`/`rendering` continue; `complete` permits download; `error`/`canceled` stop.

## ElevenLabs

- TTS: `POST /v1/text-to-speech/{voice_id}` with `xi-api-key`, MP3 output.
- Scribe: `POST /v1/speech-to-text` with the actual generated audio, `model_id=scribe_v2`, `timestamps_granularity=word`.
- SRT/VTT are generated from returned word `start`/`end` values, never estimated script timing.

## JSON2Video

- Upload: `POST /v2/media/file`, then PUT to the returned presigned URL.
- Submit: `POST /v2/movies`; poll `GET /v2/movies?project={id}&format=simple`.
- Movie JSON uses ordered scene video elements, global narration/music audio elements and one subtitle element containing the aligned SRT.
- Adapter limit: 60 seconds per movie, 1080×1920, 30 fps. Account quota/resolution errors are surfaced, not bypassed.

## MCP tools

`test_provider_connections`, `magic_hour_generate_scene`, `magic_hour_get_scene`, `elevenlabs_generate_narration`, `elevenlabs_transcribe_audio`, `json2video_upload_media`, `json2video_start_render`, `json2video_get_render_status`, `start_full_production`, `get_production_status`.

## Security and QA

Secrets are environment-only: `MAGIC_HOUR_API_KEY`, `ELEVENLABS_API_KEY`, `JSON2VIDEO_API_KEY`, plus `STUDIO_API_TOKEN` for REST routes. Never expose keys to the browser, plugin package or logs. Run read-only connection checks first. A full production run consumes provider quota. Final MP4 must be downloaded and pass ffprobe plus full FFmpeg decode; visual inspection remains separate.
