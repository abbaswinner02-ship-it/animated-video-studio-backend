# Animated Video Studio

Version: `0.2.2`

Private ChatGPT plugin package for researched animated-video production. This release adds deployable provider backend and Streamable-HTTP MCP server source for Magic Hour, ElevenLabs and JSON2Video while preserving the plugin name and identity.

## Included

- Production-director skill: research, script, visual bible, storyboard, source tracking and QA rules.
- Magic Hour adapter: actual LTX-2.5 portrait scene jobs, status polling and MP4 download.
- ElevenLabs adapter: MP3 TTS and Scribe word-timestamp transcription with SRT/VTT output.
- JSON2Video adapter: presigned media uploads, asynchronous movie rendering, polling and MP4 retrieval.
- Streamable-HTTP MCP tools for each provider stage and full orchestration.
- Persistent SQLite job records, environment-only secrets, a bearer-protected MCP endpoint, host allowlisting, protected REST gateway and Docker/Render deployment files.
- Existing FFmpeg renderer, SRT/VTT converter and QA utilities remain preserved.

## Deployment boundary

Plugin Creator updates the private plugin package; it does not host a custom backend or automatically register a remote MCP endpoint. Deploy `backend/` using `Dockerfile`, `docker-compose.yml` or the included Render `render.yaml`, configure fresh server-side credentials, expose the MCP service over HTTPS, and connect that MCP endpoint to ChatGPT with bearer authentication. The only unauthenticated endpoint is the liveness-only `/health` route. Until then, the integrations are implemented in the package but not live-connected in ChatGPT.

## Security

The credentials previously pasted into chat must be revoked and regenerated before testing. Set fresh `MAGIC_HOUR_API_KEY`, `ELEVENLABS_API_KEY`, `JSON2VIDEO_API_KEY`, and `STUDIO_API_TOKEN` as private server environment secrets. No credential values are included in this package.

## Tests

Run `python -m py_compile backend/app.py` and `python -m unittest discover -s tests -v`. These are local code/unit checks, not live provider tests. A real end-to-end test requires rotated keys, provider connection checks and actual quota-consuming generation/render calls.

See `docs/DEPLOYMENT.md` for setup, routes, limits and remaining requirements.
