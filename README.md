# Browser Use Deployment (Azure Container Apps)

A minimal Flask HTTP service that runs a `browser-use` agent to extract financial data and returns JSON. Containerized and deployable to Azure Container Apps (ACA). The container listens on port 8080 and exposes `/ping` and `/api/agent`.

## Features

- **AI-powered browser automation**: `browser-use` using Azure OpenAI (`ChatAzureOpenAI`)
- **Headless Chromium via Playwright** with sensible flags for ACA
- **Runtime browser profile handling**: copies a base profile from `BROWSER_USE_USER_DATA_DIR` into a per-run `/tmp/browseruse/run-<id>` directory, then syncs changes back on exit
- **HTTP endpoints**: health (`/ping`), agent run (`/api/agent`)

## Prerequisites

- Docker (for local builds) or Azure CLI (for ACR/ACA workflows)
- Azure subscription with:
  - Azure Container Registry (ACR)
  - Azure Container Apps environment
- GitHub repo access (private) for ACR remote builds

## Environment variables

Required:
- `AZURE_OPENAI_API_KEY`
- `AZURE_OPENAI_ENDPOINT`

Optional:
- `BROWSER_USE_USER_DATA_DIR` (base profile directory, e.g., `/config/browseruse/profiles/cap-iq` when using Azure Files)
- `BROWSER_USE_LOGGING_LEVEL` (e.g., `result` or `debug`)
- `BROWSER_USE_CALCULATE_COST` (e.g., `false`)
- `ANONYMIZED_TELEMETRY` (e.g., `false`)

Notes:
- The app does not currently read Capital IQ credentials from environment variables; use a persisted profile (Azure Files) if login is required. The ACA guide may reference `CAPIQ_USERNAME`/`CAPIQ_PASSWORD` placeholders for completeness, but they are not consumed by the app code.
- For local runs, a `.env` file can be used (loaded via `python-dotenv`).

## Local quick test

Run the Flask app locally:
```bash
pip install -r requirements.txt
python main.py
# App listens on http://127.0.0.1:8080
```

Test endpoints (GET or POST):
```bash
curl http://127.0.0.1:8080/ping

# GET
curl "http://127.0.0.1:8080/api/agent?company_name=MasterGrid%20(also%20known%20as%20MG%20Holding%20SAS)"

# POST
curl -H "Content-Type: application/json" \
     -d '{"company_name":"MasterGrid (also known as MG Holding SAS)"}' \
     http://127.0.0.1:8080/api/agent
```

## Deploy to Azure Container Apps

See the step-by-step guide: `AZURE_CONTAINER_APPS_DEPLOY.md`.

High-level steps:
1. Build the image in ACR from this GitHub repo
2. Create the Container App (external ingress, target port 8080; start with 2 vCPU / 4GiB)
3. Set env vars (`AZURE_OPENAI_*`, optionally `BROWSER_USE_USER_DATA_DIR`)
4. Test endpoints via the app FQDN

Example test after deployment:
```bash
# After you fetch your FQDN
curl https://<fqdn>/ping
curl -H "Content-Type: application/json" -d '{"company_name":"MasterGrid (also known as MG Holding SAS)"}' https://<fqdn>/api/agent
```

### Persistent profile with Azure Files (optional)

If you mount an Azure Files share at `/config`, set `BROWSER_USE_USER_DATA_DIR=/config/browseruse/profiles/cap-iq`.

At runtime the app will:
- Copy the base profile from `BROWSER_USE_USER_DATA_DIR` into `/tmp/browseruse/run-<id>`
- Use the runtime profile as Chromium `user_data_dir`
- Sync changes (cookies, etc.) back to `BROWSER_USE_USER_DATA_DIR` on exit

Refer to Appendix A in `AZURE_CONTAINER_APPS_DEPLOY.md` for mounting steps.

## Security Notes

- Do not commit secrets (`.env`, keys, passwords). Use ACA secrets or environment variables.
- Avoid returning detailed exception messages in production.
- If using a persisted profile, ensure the storage is access-restricted and monitored.

## Dependencies

- `Flask`: HTTP server
- `browser-use`: Core browser automation library
- `playwright`: Chromium automation
- `pydantic`: Data modeling
- `python-dotenv`: Local env management

## Troubleshooting

- Ensure `AZURE_OPENAI_*` credentials are set and valid
- Verify ingress targets port 8080; the app listens on 8080
- Chromium dependencies are included by the `Dockerfile`; if Playwright fails to launch, check resources (2 vCPU / 4GiB recommended)
- For Capital IQ access, you may need static egress IP (VNet + NAT Gateway) and allowlisting
- If Okta/MFA blocks headless login, use a persisted profile (Azure Files) so cookies/sessions can persist across runs
- Live logs:
```bash
az containerapp logs show --name <app> --resource-group <rg> --follow
```

## Contributing

This is a private repository. Contact the repository owner for access and contribution guidelines.
