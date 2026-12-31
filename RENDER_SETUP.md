# Render quick setup

The repository's root `render.yaml` defines one Docker web service for the MCP endpoint, generated `STUDIO_API_TOKEN`, provider secret prompts, and a persistent media/job disk. The service endpoint is `/mcp`; liveness is `/health`.

Before deploying, revoke all previously shared API keys. Enter only the replacement keys in Render's secret form. Do not commit a `.env` file. The Blueprint's `starter` service plus 1 GB disk is paid; review current pricing and obtain the account owner's approval before provisioning. Free Render web services cannot use persistent disks and lose local files on spin-down/redeploy, so they cannot reliably retain job state or completed videos.

Render sets `RENDER_EXTERNAL_HOSTNAME`; the server uses it to configure its exact MCP host allowlist. For another host, define `MCP_ALLOWED_HOSTS` with exact public hostnames, comma-separated.

After deployment:

- Verify `https://YOUR_HOST/health` returns status `ok`.
- Connect ChatGPT to `https://YOUR_HOST/mcp` with bearer authentication and the generated `STUDIO_API_TOKEN`.
- Run `test_provider_connections` before any generation or render tools.
- Ask the account owner before starting a quota-consuming test.
