## Deploy browser-use agent to Azure Container Apps

This deploys the Flask container (Playwright/Chromium) to Azure Container Apps (ACA) and exposes `/ping` and `/api/agent`. Container listens on port 8080.

- Uses predefined prompt in `main.py`
- Env vars provided at deploy-time
- Start with ephemeral profile; Azure Files mount optional (Appendix A)
- Replace placeholders in angle brackets

---

## 1) Prerequisites

- Azure subscription and Azure CLI
- Azure Container Registry (globally unique name)
- GitHub repo access with a read-only PAT for ACR remote build
- Env vars ready:
  - `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`
  - `CAPIQ_USERNAME`, `CAPIQ_PASSWORD`

---

## 2) Set variables (PowerShell)

```powershell
$RG="<resource-group>"
$LOC="<region>"
$ACR="<acr-name>"
$ACA_ENV="<aca-env-name>"
$APP_NAME="<container-app-name>"
$IMG="browser-use-agent:latest"
$GITHUB_PAT="<github_pat_with_repo_read>"
```

---

## 3) CLI setup and authentication

```powershell
az upgrade
az extension add --name containerapp --upgrade --allow-preview true
az login --scope https://graph.microsoft.com//.default
az acr config authentication-as-arm update -r $ACR --status enabled
```

---

## 4) Build container image in ACR (server-side)

```powershell
az acr build --registry $ACR --image $IMG https://$GITHUB_PAT@github.com/p-haas/browser-use-deployment.git
$GITHUB_PAT = ""
# Pin branch/commit: ...git#main or ...git#<commit>
```

---

## 5) Create the Azure Container App (first time)

```powershell
$ACR_LOGIN_SERVER = az acr show --name $ACR --resource-group $RG --query loginServer -o tsv

az containerapp create `
  --name $APP_NAME `
  --resource-group $RG `
  --environment $ACA_ENV `
  --image "$ACR_LOGIN_SERVER/$IMG" `
  --target-port 8080 `
  --ingress external `
  --min-replicas 1 --max-replicas 1 `
  --cpu 2.0 --memory 4Gi `
  --registry-server $ACR_LOGIN_SERVER `
  --registry-identity system `
  --system-assigned `
  --env-vars `
    AZURE_OPENAI_API_KEY=<your-azure-openai-api-key> `
    AZURE_OPENAI_ENDPOINT=<your-azure-openai-endpoint> `
    BROWSER_USE_USER_DATA_DIR=/config/browseruse/profiles/cap-iq
```

If ACR auth error occurs:

```powershell
$APP_PRINCIPAL_ID = az containerapp show --name $APP_NAME --resource-group $RG --query identity.principalId -o tsv
$ACR_ID = az acr show --name $ACR --resource-group $RG --query id -o tsv
az role assignment create --assignee $APP_PRINCIPAL_ID --role "AcrPull" --scope $ACR_ID
```

---

## 6) Get the public URL and test

```powershell
$FQDN = az containerapp show --name $APP_NAME --resource-group $RG --query properties.configuration.ingress.fqdn -o tsv
curl -v ("https://{0}/ping" -f $FQDN)
curl -v ("https://{0}/api/agent?company_name=MasterGrid%20(also%20known%20as%20MG%20Holding%20SAS)" -f $FQDN)

# Logs (follow)
az containerapp logs show --name $APP_NAME --resource-group $RG --follow
```

---

## 7) Update image and roll out changes

```powershell
# Rebuild from GitHub
az acr build --registry $ACR --image $IMG https://$GITHUB_PAT@github.com/p-haas/browser-use-deployment.git

# Point the app to the new image
$ACR_LOGIN_SERVER = az acr show --name $ACR --resource-group $RG --query loginServer -o tsv
az containerapp update --name $APP_NAME --resource-group $RG --image "$ACR_LOGIN_SERVER/$IMG"

# Ensure ingress targets port 8080
az containerapp ingress update --name $APP_NAME --resource-group $RG --target-port 8080

# Force a clean restart (new revision suffix)
az containerapp update --name $APP_NAME --resource-group $RG --revision-suffix force-$(Get-Date -Format yyyyMMddHHmmss)
```

Verify env:

```powershell
az containerapp show --name $APP_NAME --resource-group $RG --query properties.template.containers[0].env -o table
```

---

## 8) Diagnostics

```powershell
az containerapp revision list --name $APP_NAME --resource-group $RG -o table
az containerapp logs show --name $APP_NAME --resource-group $RG --follow
az containerapp show --name $APP_NAME --resource-group $RG --query properties.configuration.ingress.fqdn -o tsv
```

---

## 9) Notes and security

- Container serves on port 8080; ingress must target 8080.
- Start with 2 vCPU / 4 GiB for Playwright/Chromium.
- Use ACA secrets or `--env-vars` for sensitive values; do not commit secrets.
- Persistent profile is optional; see Appendix A to enable Azure Files.

---

## Appendix A — Persistent profile storage (Azure Files)

Run once to mount a share and persist Chromium `user_data_dir`.

```powershell
# A1) (If needed) Create Storage Account
$STG="<storage-account-name>"
az storage account create `
  --resource-group $RG `
  --name $STG `
  --location $LOC `
  --kind StorageV2 `
  --sku Standard_LRS `
  --query provisioningState

# A2) Create Azure Files share (idempotent)
$SHARE="browseruse-profile"
$MOUNT="mystoragemount"
az storage share-rm create `
  --resource-group $RG `
  --storage-account $STG `
  --name $SHARE `
  --quota 1024 `
  --enabled-protocols SMB `
  --output table

# A3) Get a storage key
$STG_KEY = az storage account keys list -g $RG -n $STG --query [0].value -o tsv

# A4) Link the share to the ACA environment
az containerapp env storage set `
  --name $ACA_ENV `
  --resource-group $RG `
  --storage-name $MOUNT `
  --access-mode ReadWrite `
  --azure-file-account-name $STG `
  --azure-file-account-key $STG_KEY `
  --azure-file-share-name $SHARE `
  --output table
```

Export, edit, and apply YAML:

```powershell
az containerapp show --name $APP_NAME --resource-group $RG --output yaml
```

Edit `app.yaml`:

```yaml
volumes:
- name: browseruse-azure-file
  storageName: mystoragemount
  storageType: AzureFile
```

Under `template.containers[0]`:

```yaml
volumeMounts:
- volumeName: browseruse-azure-file
  mountPath: /config
```

Remove any exported `revisionSuffix` to avoid conflicts, then apply:

```powershell
$lines = Get-Content app.yaml | Where-Object {$_ -notmatch '^\s*revisionSuffix:'}
$lines | Set-Content app.yaml

az containerapp update --name $APP_NAME --resource-group $RG --yaml app.yaml
# If needed:
az containerapp update --name $APP_NAME --resource-group $RG --yaml app.yaml --revision-suffix apply-$(Get-Date -Format yyyyMMddHHmmss)
```

Verify:

```powershell
az containerapp show --name $APP_NAME --resource-group $RG --query properties.template.volumes -o yaml
az containerapp show --name $APP_NAME --resource-group $RG --query properties.template.containers[0].volumeMounts -o yaml
az containerapp show --name $APP_NAME --resource-group $RG --query properties.template.containers[0].env -o table
```

Call `https://<fqdn>/api/agent?company_name=MasterGrid%20(also%20known%20as%20MG%20Holding%20SAS)` once to populate cookies in `/config/browseruse/profiles/cap-iq`, then roll a new revision and call again to confirm persistence.