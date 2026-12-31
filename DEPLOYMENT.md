# Animated Video Studio provider gateway

This package includes a deployable provider gateway and an authenticated Streamable-HTTP MCP server. Plugin Creator stores the plugin package; it does not host the backend. The recommended hosted target in this release is Render using the included `render.yaml` Blueprint.

## 1. Rotate the exposed credentials first

The Magic Hour, ElevenLabs and JSON2Video keys previously pasted into chat must be treated as compromised. Revoke each old key in its provider account and create replacements. This service cannot access those provider accounts, so the rotation must be completed by the account owner. Never paste replacement keys into ChatGPT, GitHub, a prompt, the plugin ZIP or frontend code.

## 2. Deploy the MCP server on Render

1. Put this source package in a private GitHub repository. Do not upload `.env`, API keys, generated media, or the `studio_data` folder.
2. Connect the repository in Render and create a Blueprint from the root `render.yaml` file.
3. During setup, enter the three newly rotated provider keys and the authorized ElevenLabs voice ID in Render's secret/environment prompts. Render generates `STUDIO_API_TOKEN` automatically.
4. The Blueprint creates a paid `starter` web service and a 1 GB persistent disk. Review the current price before creating resources; do not approve paid resources without the account owner's permission. The starter service is a small starting point; upgrade the compute plan if video QA or concurrent jobs exceed its memory.
5. After the first deploy, copy the service's exact public hostname if you use a non-Render host. Render automatically supplies `RENDER_EXTERNAL_HOSTNAME`; otherwise set `MCP_ALLOWED_HOSTS` to a comma-separated list of exact hostnames (no scheme and no path).
6. Check `https://YOUR_HOST/health`. It should return `{"status":"ok","service":"animated-video-studio-mcp"}` and expose no secrets.

The MCP endpoint is `https://YOUR_HOST/mcp`. All MCP requests require `Authorization: Bearer <STUDIO_API_TOKEN>`. The `/health` GET route is the only unauthenticated route. The server also enforces an explicit MCP Host allowlist to reduce DNS-rebinding risk.

## 3. Connect it to ChatGPT

In ChatGPT on the web, open Plugins, choose `+`, then **Add custom MCP server**. Give it the name **Animated Video Studio Provider Gateway**, set the connection URL to `https://YOUR_HOST/mcp`, and select bearer/API-key authentication. Enter the generated `STUDIO_API_TOKEN` in the secure authentication field; never place it in a prompt. Review the tool list and security warning before creating the connection. The exact labels in the UI can vary by account rollout.

This custom MCP connection is a separate connection from the existing private Animated Video Studio skill package. The skill package remains the production-director instructions; the remote MCP connection supplies the provider actions.

## 4. Verify provider connections before spending credits

Call `test_provider_connections` first. It performs read-only account/API checks. It should report all three providers as connected. Only after that should you run a short test production. A full test consumes Magic Hour generation credits, ElevenLabs characters/transcription quota, and JSON2Video render time. Do not start the billable run unless the account owner approves the use of provider credits.

The full workflow is: research/script/storyboard/visual bible → Magic Hour scene generation → ElevenLabs narration → Scribe word-level transcription → JSON2Video render → actual MP4 download and automated QA. The generated video still needs human visual review for style, continuity, caption placement and content accuracy.

## 5. Storage and free-tier limits

The pipeline writes SQLite job state and generated media to `STUDIO_DATA_DIR`. The included Render Blueprint attaches a persistent disk. Render Free web services cannot attach persistent disks, spin down after 15 minutes without inbound traffic, and lose local filesystem changes on restart/spin-down. Therefore, the free Render web tier is not a reliable host for this complete workflow. Render's disk-backed Blueprint uses paid compute and disk; check current pricing before provisioning.

The 600-second JSON2Video gateway budget is a local safety limit for jobs submitted through this server. It is not a promise of free provider credits, and the provider's own quota remains authoritative.

## 6. Local deployment

```bash
cp .env.example .env
# Edit .env locally with rotated credentials and a long random STUDIO_API_TOKEN.
# For local MCP use, MCP_ALLOWED_HOSTS is already set to localhost/127.0.0.1 in compose.
docker compose up --build -d
```

The REST gateway listens on `127.0.0.1:8000`; the authenticated MCP endpoint listens on `127.0.0.1:8001/mcp`. Never publish the REST gateway directly to the public internet without HTTPS and authentication.

## 7. Operations and limitations

- `GET /health` — liveness only; deliberately unauthenticated and contains no provider status.
- MCP `test_provider_connections` — read-only provider checks.
- MCP generation and render tools — real provider jobs; provider credits may be consumed.
- The MCP bearer token is a private fixed credential for a single-owner custom connection. For public or multi-user access, replace it with a real OAuth 2.1 authorization server and per-user scopes; do not share one static token with strangers.
- The server uses SQLite and in-process background tasks. Run one replica only. For production scale, move jobs to a durable queue and managed database/object storage.
- The gateway caps JSON2Video movies at 60 seconds and tracks a configurable local budget. Provider limits can be lower and remain authoritative.
- Automated media decode checks do not replace visual QA.
