# Boston — Cloud Data Validation Service

A FastAPI data validation microservice built for **local ↔ Azure parity**: the exact same Docker image runs on your laptop and in **Azure Container Apps**, using **Entra ID managed identities**, **Azure Key Vault** secret references, and **passwordless GitHub Actions CI/CD (OIDC)**.

## Architecture

- **Local:** `docker compose` + `.env` (zero cloud dependencies, free)
- **Cloud:**
  - **Azure Container Registry (ACR)** — Basic SKU, RBAC-only (`adminUserEnabled: false`)
  - **Azure Key Vault** — RBAC enabled; injects `VALIDATION_API_KEY` into the app at runtime
  - **Runtime UAMI** — `AcrPull` (ACR) + `Key Vault Secrets User` (Key Vault)
  - **Deploy UAMI** — GitHub Actions OIDC federated credential (`AcrPush` + RG `Contributor`)
  - **Azure Container Apps** — `/health/live` & `/health/ready` probes, revisions, Log Analytics

```text
Push to main ──► GitHub Actions (OIDC) ──► Build & push SHA image to ACR
                                                   │
                                                   ▼
                                     Azure Container Apps Revision
                                     ├── Pulls image via Runtime UAMI
                                     ├── Injects secret from Key Vault
                                     ├── Verifies /health/ready
                                     └── Shifts traffic (zero downtime)
```

## API Endpoints

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | No | Service metadata & docs link |
| `GET` | `/health/live` | No | Liveness probe |
| `GET` | `/health/ready` | No | Readiness probe (verifies API key loaded) |
| `POST` | `/v1/validate` | `X-API-Key` | Validates a single order/payment event |
| `POST` | `/v1/validate/batch` | `X-API-Key` | Validates a batch and returns per-row errors |

## 1. Run Locally

### Option A: Docker Compose (matches cloud runtime)
```bash
cp .env.example .env
docker compose up --build
```
Open `http://localhost:8000/docs`.

Test health & validation:
```bash
curl http://localhost:8000/health/ready

curl -X POST http://localhost:8000/v1/validate \
  -H "Content-Type: application/json" \
  -H "X-API-Key: local-dev-change-me" \
  -d '{
    "record": {
      "record_id": "REC-1001",
      "customer_id": "CUST-4821",
      "event_type": "order_created",
      "amount": "149.99",
      "currency": "USD",
      "event_timestamp": "2026-01-15T10:30:00Z",
      "discount_amount": "10.00",
      "email": "Alice@Example.com"
    }
  }'
```

### Option B: Python + tests
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
pytest
```

## 2. Deploy to Azure (Hands-On)

Prerequisites: authenticated Azure CLI (`az login`) and this repo pushed to GitHub.

```bash
chmod +x infra/bootstrap.sh
GITHUB_REPO="<your-github-username>/Boston" ./infra/bootstrap.sh
```

The script:
1. Creates resource group `rg-boston-dev` (override with `RESOURCE_GROUP` / `LOCATION`).
2. Provisions ACR, Key Vault, Runtime UAMI, Log Analytics, and the Container Apps Environment (`deployContainerApp=false`).
3. Generates and stores `validation-api-key` in Key Vault.
4. Builds & pushes the initial Docker image to ACR via `az acr build`.
5. Deploys the Container App wired to ACR & Key Vault via the Runtime UAMI (`deployContainerApp=true`).
6. Creates the Deploy UAMI with a GitHub OIDC federated credential for `main` and prints the exact **repository variables** to add in GitHub.

Add those 7 printed variables under **Settings → Secrets and variables → Actions → Variables** (no GitHub Secrets required!). Every future push to `main` automatically tests, builds, pushes a SHA-tagged image, deploys a new revision, and smoke-tests `/health/ready`.

## 3. Practice Real Cloud Operations

- **Rotate the API key without rebuilding the image:**
  ```bash
  az keyvault secret set --vault-name <KV_NAME> --name validation-api-key --value "$(openssl rand -hex 24)"
  az containerapp revision restart --name <ACA_NAME> --resource-group rg-boston-dev
  ```
- **Try canary traffic splitting (zero-downtime blue/green):**
  ```bash
  az containerapp revision set-mode --name <ACA_NAME> --resource-group rg-boston-dev --mode multiple
  az containerapp ingress traffic set --name <ACA_NAME> --resource-group rg-boston-dev \
    --revision-weight <OLD_REV>=80 <NEW_REV>=20
  ```
- **Instant rollback:**
  ```bash
  az containerapp ingress traffic set --name <ACA_NAME> --resource-group rg-boston-dev \
    --revision-weight <OLD_REV>=100
  ```
- **Tear down everything (stop all charges):**
  ```bash
  az group delete --name rg-boston-dev --yes --no-wait
  ```
