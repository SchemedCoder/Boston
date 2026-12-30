<div align="center">

<a id="top"></a>

# Boston — Cloud Data Validation Service

**A containerized FastAPI data validation microservice engineered for seamless local ↔ Azure parity using Entra ID managed identities, Azure Key Vault, and passwordless GitHub Actions CI/CD.**

[![Deploy to Azure Container Apps](https://github.com/SchemedCoder/Boston/actions/workflows/deploy.yml/badge.svg)](https://github.com/SchemedCoder/Boston/actions/workflows/deploy.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![Pydantic v2](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Multi--Stage-2496ED?logo=docker&logoColor=white)
![Azure Container Apps](https://img.shields.io/badge/Azure-Container%20Apps-0078D4?logo=microsoftazure&logoColor=white)
![Azure Key Vault](https://img.shields.io/badge/Azure-Key%20Vault-0078D4?logo=microsoftazure&logoColor=white)
![Auth: Entra ID OIDC](https://img.shields.io/badge/Auth-Entra%20ID%20OIDC-00A4EF?logo=microsoft&logoColor=white)

<br/>

[Architecture](#architecture) ·
[Parity Matrix](#local-vs-cloud-parity) ·
[API Playground](#api-playground) ·
[Validation Rules](#validation-rules) ·
[Quick Start](#quick-start) ·
[Deploy to Azure](#deploy-to-azure) ·
[Cloud Ops](#cloud-ops-playbook) ·
[Repo Map](#repository-map) ·
[FAQ](#design-decisions-and-faq) ·
[Troubleshooting](#troubleshooting)

</div>

---

> **Core Idea:** The **exact same multi-stage Docker image** runs offline on your laptop and in production on **Azure Container Apps**. Only the surrounding plumbing (secret source, identity, ingress, and CI/CD) swaps between environments — zero `if is_local:` hacks in application code.

---

## Architecture

### End-to-End CI/CD & Runtime Flow

```mermaid
flowchart LR
    Dev["Developer push to main"] --> GHA["GitHub Actions (test + deploy)"]
    GHA -->|"1. OIDC JWT (no secrets)"| DeployID["Entra ID Deploy UAMI (AcrPush + Contributor)"]
    GHA -->|"2. Push image (commit SHA)"| ACR["Azure Container Registry (Basic, RBAC-only)"]
    GHA -->|"3. Trigger new revision"| ACA["Azure Container Apps (FastAPI :8000)"]

    RuntimeID["Entra ID Runtime UAMI"] -->|"AcrPull"| ACR
    RuntimeID -->|"Key Vault Secrets User"| KV["Azure Key Vault (RBAC enabled)"]

    ACA --- RuntimeID
    KV -.->|"secretRef: VALIDATION_API_KEY"| ACA
    ACA -->|"JSON stdout logs"| LAW["Log Analytics Workspace"]
```

### Zero-Downtime Revision Cutover

```mermaid
sequenceDiagram
    participant User as Client Traffic
    participant Ingress as ACA Ingress
    participant V1 as Revision v1 (old)
    participant V2 as Revision v2 (new)
    participant KV as Azure Key Vault

    User->>Ingress: POST /v1/validate
    Ingress->>V1: 100% traffic
    Note over V2: New commit SHA deployed
    V2->>KV: Fetch VALIDATION_API_KEY via Runtime UAMI
    Ingress->>V2: GET /health/ready
    alt Probe returns 200 OK
        V2-->>Ingress: ready
        Ingress->>V2: Shift traffic (v1 -> v2)
        Note over V1: In-flight requests drain and retire
    else Probe returns 503 or crashes
        V2-->>Ingress: not_ready
        Note over V1: Keeps serving 100% traffic (zero outage)
    end
```

---

## Local vs Cloud Parity

| Layer | Local (Laptop) | Cloud (Azure) | What Stays Identical |
| :--- | :--- | :--- | :--- |
| **API & Validation** | FastAPI + Pydantic v2 | FastAPI + Pydantic v2 | Code, schemas, OpenAPI spec |
| **Container** | Docker / `docker compose` | Azure Container Apps (Consumption) | Multi-stage non-root `Dockerfile` |
| **Image Registry** | Local Docker daemon | Azure Container Registry (Basic) | Immutable image tags (Git SHA) |
| **Secrets** | `.env` file (gitignored) | Azure Key Vault `secretRef` | App reads `VALIDATION_API_KEY` env var |
| **Identity** | Not required locally | 2 separate Entra ID UAMIs | RBAC-only, zero hardcoded credentials |
| **Health Probes** | Compose healthcheck | ACA Liveness & Readiness probes | `/health/live` & `/health/ready` |
| **Observability** | JSON logs to `stdout` | Log Analytics Workspace | Single-line structured JSON format |
| **CI/CD** | `ruff` + `pytest` | GitHub Actions + OIDC | Same lint & test gates |

---

## API Playground

| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | None | Service metadata, environment, version, and `/docs` link |
| `GET` | `/health/live` | None | Liveness probe — confirms the HTTP server is responsive |
| `GET` | `/health/ready` | None | Readiness probe — confirms `VALIDATION_API_KEY` is loaded |
| `POST` | `/v1/validate` | `X-API-Key` | Validates a single order/payment event record |
| `POST` | `/v1/validate/batch` | `X-API-Key` | Validates a batch (up to `MAX_BATCH_SIZE`, default `500`) |

Click any scenario below to inspect the exact request and response:

<details>
<summary><b>1. Valid single record — <code>POST /v1/validate</code> (200 OK)</b></summary>

```bash
curl -sS -X POST http://localhost:8000/v1/validate \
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
      "email": "Alice.Smith@Example.COM "
    }
  }'
```

```json
{
  "valid": true,
  "normalized_record": {
    "record_id": "REC-1001",
    "customer_id": "CUST-4821",
    "event_type": "order_created",
    "amount": "149.99",
    "currency": "USD",
    "event_timestamp": "2026-01-15T10:30:00Z",
    "discount_amount": "10.00",
    "email": "alice.smith@example.com"
  },
  "errors": []
}
```
</details>

<details>
<summary><b>2. Business rule violation — refund with discount (200 OK, <code>valid: false</code>)</b></summary>

Validation failures intentionally return structured per-field errors instead of aborting with HTTP `422`.

```bash
curl -sS -X POST http://localhost:8000/v1/validate \
  -H "Content-Type: application/json" \
  -H "X-API-Key: local-dev-change-me" \
  -d '{
    "record": {
      "record_id": "REC-1002",
      "customer_id": "CUST-4821",
      "event_type": "refund_issued",
      "amount": "50.00",
      "currency": "INR",
      "event_timestamp": "2026-01-15T10:30:00Z",
      "discount_amount": "5.00",
      "email": "buyer@example.com"
    }
  }'
```

```json
{
  "valid": false,
  "normalized_record": null,
  "errors": [
    {
      "field": "__root__",
      "code": "value_error",
      "message": "Value error, discount_amount must be 0.00 for refund_issued events"
    }
  ]
}
```
</details>

<details>
<summary><b>3. Mixed batch validation — <code>POST /v1/validate/batch</code></b></summary>

```bash
curl -sS -X POST http://localhost:8000/v1/validate/batch \
  -H "Content-Type: application/json" \
  -H "X-API-Key: local-dev-change-me" \
  -d '{
    "records": [
      {
        "record_id": "REC-1",
        "customer_id": "CUST-1001",
        "event_type": "payment_captured",
        "amount": "200.00",
        "currency": "INR",
        "event_timestamp": "2026-01-15T10:30:00Z",
        "email": "user@example.com"
      },
      {
        "record_id": "REC-2",
        "customer_id": "BAD-ID",
        "event_type": "order_created",
        "amount": "40.00",
        "currency": "USD",
        "event_timestamp": "2026-01-15T10:30:00Z",
        "email": "not-an-email"
      }
    ]
  }'
```

```json
{
  "total": 2,
  "valid_count": 1,
  "invalid_count": 1,
  "results": [
    { "index": 0, "valid": true, "record_id": "REC-1", "errors": [] },
    {
      "index": 1,
      "valid": false,
      "record_id": "REC-2",
      "errors": [
        { "field": "customer_id", "code": "value_error", "message": "Value error, must match pattern CUST- followed by 4 to 10 digits" },
        { "field": "email", "code": "value_error", "message": "Value error, must be a valid email address" }
      ]
    }
  ]
}
```
</details>

<details>
<summary><b>4. Missing or invalid API key — <code>401 Unauthorized</code></b></summary>

```bash
curl -i -X POST http://localhost:8000/v1/validate \
  -H "Content-Type: application/json" \
  -d '{"record": {}}'
```

Returns `401 Unauthorized` using constant-time comparison (`hmac.compare_digest`) in [`app/auth.py`](app/auth.py). If the server itself is missing `VALIDATION_API_KEY` while `REQUIRE_API_KEY=true`, `/health/ready` returns `503` and validation routes return `503`.
</details>

<details>
<summary><b>5. Health probes & structured JSON access logs</b></summary>

```bash
curl -sS http://localhost:8000/health/live
# {"status":"alive","version":"0.1.0"}

curl -sS http://localhost:8000/health/ready
# {"status":"ready","environment":"local","version":"0.1.0"}
```

Every request propagates or generates `X-Request-ID` and emits single-line JSON to `stdout` for Azure Log Analytics:

```json
{
  "timestamp": "2026-12-20T10:40:52.373768+00:00",
  "level": "INFO",
  "logger": "boston.api",
  "message": "http_request",
  "request_id": "8ae1eac0-9ea6-41a6-8abd-c0988a00095e",
  "method": "POST",
  "path": "/v1/validate",
  "status_code": 200,
  "duration_ms": 2.51
}
```
</details>

---

## Validation Rules

Defined in [`app/schemas.py`](app/schemas.py) (`extra="forbid"`, `str_strip_whitespace=True`):

| Field | Type / Constraint | Notes |
| :--- | :--- | :--- |
| `record_id` | `str` (`1–64` chars) | Required identifier |
| `customer_id` | `str` matching `^CUST-\d{4,10}$` | Strict customer format |
| `event_type` | `order_created` · `payment_captured` · `refund_issued` | Enum literal |
| `amount` | `Decimal` (`> 0`, `max_digits=12`, `decimal_places=2`) | No floats, no zero/negatives |
| `currency` | `USD` · `EUR` · `GBP` · `INR` | Enum literal |
| `event_timestamp` | Timezone-aware ISO 8601 `datetime` | Normalized to UTC; max 5 min future skew |
| `discount_amount` | `Decimal` (`>= 0`, default `0.00`) | Must be `<= amount`, and `0.00` for `refund_issued` |
| `email` | `str` (`5–254` chars) | Regex checked & normalized to lowercase |
| *Extra fields* | Forbidden | Any unexpected key fails validation |

---

## Quick Start

<details open>
<summary><b>Option A — Docker Compose (mirrors cloud runtime)</b></summary>

```bash
git clone https://github.com/SchemedCoder/Boston.git
cd Boston
cp .env.example .env
docker compose up --build
```

- Interactive Swagger UI: `http://localhost:8000/docs`
- Readiness probe: `http://localhost:8000/health/ready`
- Container runs as non-root `uid=10001` (`appuser`)
</details>

<details>
<summary><b>Option B — Python virtualenv + lint + tests</b></summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

ruff check .
pytest -v
```
</details>

<details>
<summary><b>Environment variables reference (<code>.env.example</code>)</b></summary>

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `APP_NAME` | `boston-data-validator` | Service name shown on `GET /` |
| `APP_ENV` | `local` | Environment label (`local`, `dev`, `prod`) |
| `APP_VERSION` | `0.1.0` | Set to short Git SHA automatically during CD |
| `LOG_LEVEL` | `INFO` | Python root log level |
| `REQUIRE_API_KEY` | `true` | Enforce `X-API-Key` header & readiness check |
| `VALIDATION_API_KEY` | `""` | Local `.env` locally; Azure Key Vault `secretRef` in cloud |
| `MAX_BATCH_SIZE` | `500` | Maximum records allowed per `/v1/validate/batch` call |
</details>

---

## Deploy to Azure

Use this checklist to take **Boston** live on Azure with zero stored passwords:

- [ ] **Step 1:** Open **Azure Cloud Shell** (`https://shell.azure.com`) or a local terminal signed in with `az login`.
- [ ] **Step 2:** Run the idempotent one-time bootstrap script ([`infra/bootstrap.sh`](infra/bootstrap.sh)):
  ```bash
  git clone https://github.com/SchemedCoder/Boston.git && cd Boston
  GITHUB_REPO="SchemedCoder/Boston" ./infra/bootstrap.sh
  ```
  > Defaults to `RESOURCE_GROUP=rg-boston-dev` and `LOCATION=centralindia`. Override with env vars before running (e.g., `LOCATION=eastus2`).
- [ ] **Step 3:** Add the **7 printed values** under **Settings → Secrets and variables → Actions → Variables** *(no GitHub Secrets required!)*:
  | GitHub Variable | Source |
  | :--- | :--- |
  | `AZURE_CLIENT_ID` | Deploy UAMI client ID |
  | `AZURE_TENANT_ID` | Entra ID tenant ID |
  | `AZURE_SUBSCRIPTION_ID` | Target Azure subscription ID |
  | `RESOURCE_GROUP` | e.g., `rg-boston-dev` |
  | `ACR_NAME` | Globally unique ACR name |
  | `ACR_LOGIN_SERVER` | e.g., `bostonacrxxxxxx.azurecr.io` |
  | `ACA_NAME` | e.g., `boston-validator-dev` |
- [ ] **Step 4:** Re-run the **Deploy to Azure Container Apps** workflow (or push to `main`).
- [ ] **Step 5:** Verify `https://<APP_FQDN>/health/ready` and `https://<APP_FQDN>/docs`.

<details>
<summary><b>What <code>infra/bootstrap.sh</code> actually creates (two-pass Bicep)</b></summary>

1. Creates the dedicated Resource Group (`rg-boston-dev`).
2. **Pass 1 (`deployContainerApp=false`):** Provisions Log Analytics, RBAC-only ACR (Basic), RBAC Key Vault, Runtime UAMI (`AcrPull` + `Key Vault Secrets User`), and Container Apps Environment.
3. Generates a random `validation-api-key` and writes it into Key Vault.
4. Builds and pushes the initial Docker image to ACR using `az acr build`.
5. **Pass 2 (`deployContainerApp=true`):** Deploys the Container App pointing to the real image and Key Vault secret via the Runtime UAMI — zero chicken-and-egg errors.
6. Creates a separate **Deploy UAMI** with a GitHub OIDC federated credential scoped to `repo:SchemedCoder/Boston:ref:refs/heads/main`, grants `AcrPush` + RG `Contributor`, and prints the 7 GitHub Variables.
</details>

---

## Cloud Ops Playbook

Hands-on exercises once your Azure environment is running:

<details>
<summary><b>Rotate the API key without rebuilding the Docker image</b></summary>

```bash
az keyvault secret set \
  --vault-name <KV_NAME> \
  --name validation-api-key \
  --value "$(openssl rand -hex 24)"

az containerapp revision restart \
  --name <ACA_NAME> \
  --resource-group rg-boston-dev
```
Old key stops working immediately; new key takes effect with no rebuild or code push.
</details>

<details>
<summary><b>Blue/Green canary traffic splitting (80/20)</b></summary>

```bash
# Enable multiple active revisions
az containerapp revision set-mode \
  --name <ACA_NAME> --resource-group rg-boston-dev --mode multiple

# Inspect revision names
az containerapp revision list \
  --name <ACA_NAME> --resource-group rg-boston-dev \
  --query "[].{Name:name,Active:properties.active,Traffic:properties.trafficWeight}" -o table

# Route 80% to old revision and 20% to new revision
az containerapp ingress traffic set \
  --name <ACA_NAME> --resource-group rg-boston-dev \
  --revision-weight <OLD_REV>=80 <NEW_REV>=20
```
</details>

<details>
<summary><b>Instant rollback to a healthy revision</b></summary>

```bash
az containerapp ingress traffic set \
  --name <ACA_NAME> --resource-group rg-boston-dev \
  --revision-weight <OLD_REV>=100
```
Because every revision uses an immutable Git SHA image tag, rollback takes seconds.
</details>

<details>
<summary><b>Retrieve the generated API key from Key Vault</b></summary>

```bash
az keyvault secret show \
  --vault-name <KV_NAME> \
  --name validation-api-key \
  --query value -o tsv
```
</details>

<details>
<summary><b>Tear down everything (stop all Azure charges)</b></summary>

```bash
az group delete --name rg-boston-dev --yes --no-wait
```
Everything lives inside one Resource Group, so teardown is a single command.
</details>

---

## Repository Map

<details open>
<summary><b>Explore all files in <code>SchemedCoder/Boston</code></b></summary>

```text
Boston/
├── app/
│   ├── main.py                # FastAPI app, routes, X-Request-ID & JSON logging middleware
│   ├── schemas.py             # Pydantic v2 models, field validators & cross-field business rules
│   ├── auth.py                # Constant-time X-API-Key verification dependency
│   ├── health.py              # /health/live & /health/ready probes for ACA
│   ├── config.py              # 12-factor pydantic-settings loader
│   └── logging_utils.py       # Structured single-line JSON stdout formatter
├── tests/
│   ├── conftest.py            # Isolated settings cache & TestClient fixtures
│   ├── test_auth_health.py    # Probe, auth failure & request-ID propagation tests
│   └── test_validate.py       # Single, batch & cross-field business rule tests
├── infra/
│   ├── main.bicep             # Two-pass IaC: Log Analytics, ACR, Key Vault, UAMI, ACA
│   ├── main.bicepparam        # Default dev parameters (scale-to-zero, single mode)
│   └── bootstrap.sh           # One-time Azure + GitHub OIDC setup script
├── .github/workflows/
│   ├── ci.yml                 # PR & branch CI: ruff, pytest, Docker build
│   └── deploy.yml             # main CD: OIDC login -> ACR SHA push -> ACA update -> smoke test
├── Dockerfile                 # Multi-stage python:3.12-slim, non-root appuser, HEALTHCHECK
├── docker-compose.yml         # Local runtime with readiness healthcheck
├── pyproject.toml             # Ruff + pytest configuration
├── requirements.txt           # Runtime dependencies
├── requirements-dev.txt       # Lint & test dependencies
└── .env.example               # Safe template for local environment variables
```

Quick links: [`app/main.py`](app/main.py) · [`app/schemas.py`](app/schemas.py) · [`Dockerfile`](Dockerfile) · [`infra/main.bicep`](infra/main.bicep) · [`infra/bootstrap.sh`](infra/bootstrap.sh) · [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)
</details>

---

## Design Decisions and FAQ

<details>
<summary><b>Why Key Vault <code>secretRef</code> instead of calling Azure SDK inside FastAPI?</b></summary>

Injecting secrets at the **Azure Container Apps platform level** keeps the FastAPI app 100% cloud-agnostic (zero Azure SDK coupling), matches local `.env` identically, and rotates cleanly on revision restart without rebuilding images.
</details>

<details>
<summary><b>Why two separate Entra ID Managed Identities (Deploy vs. Runtime)?</b></summary>

Strict **least privilege**. The running container (`Runtime UAMI`) can only pull images (`AcrPull`) and read secrets (`Key Vault Secrets User`) — it cannot push rogue images or alter deployments. The CI/CD runner (`Deploy UAMI`) can push images and update the Container App via OIDC — it never needs access to read application secrets.
</details>

<details>
<summary><b>Why immutable Git SHA tags instead of <code>:latest</code>?</b></summary>

Every Container App revision maps deterministically to an exact Git commit (`boston-validator:<sha>`), making audits, incident triage, and rollbacks exact and repeatable.
</details>

<details>
<summary><b>Why does <code>infra/main.bicep</code> use a <code>deployContainerApp</code> boolean?</b></summary>

On the very first deploy, neither the ACR image nor the Key Vault secret exists yet. Running pass 1 with `deployContainerApp=false` creates the foundation cleanly; pass 2 (`true`) launches the Container App only after the secret and image are in place.
</details>

---

## Troubleshooting

<details>
<summary><b><code>Error: Using auth-type: SERVICE_PRINCIPAL. Not all values are present</code> in GitHub Actions</b></summary>

This is **expected before running `infra/bootstrap.sh`**. Your `test` job (`ruff` + `pytest`) still passes, while the `deploy` job fails at `azure/login@v2` because `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID` aren't set yet.

**Fix:** Run [`infra/bootstrap.sh`](infra/bootstrap.sh), add the 7 printed values under **Settings → Secrets and variables → Actions → Variables**, and re-run the failed job.
</details>

<details>
<summary><b><code>/health/ready</code> returns <code>503 Service Unavailable</code></b></summary>

Check that `VALIDATION_API_KEY` is non-empty. Locally, copy `.env.example` to `.env`. In Azure, confirm the secret `validation-api-key` exists in Key Vault and that the Runtime UAMI has the `Key Vault Secrets User` role (RBAC propagation can take 1–2 minutes after initial setup).
</details>

<details>
<summary><b>First Azure deploy fails with RBAC / Key Vault permission error</b></summary>

`infra/bootstrap.sh` grants your signed-in Azure user `Key Vault Secrets Officer` and waits 15 seconds for RBAC propagation. If propagation is slow in your tenant, wait ~60 seconds and re-run `./infra/bootstrap.sh` (it is safe to re-run for foundation resources).
</details>

---

## Roadmap

- [x] **Phase 1:** FastAPI validation API, Pydantic v2 business rules, `/health` probes, structured JSON logs
- [x] **Phase 1:** Multi-stage non-root `Dockerfile`, `docker-compose.yml`, `ruff` + `pytest` suite
- [x] **Phase 1:** Two-pass Azure Bicep IaC, Entra ID UAMIs, Key Vault `secretRef`, GitHub Actions OIDC CI/CD
- [ ] **Phase 2:** Add optional **Azurite** (local) ↔ **Azure Blob Storage** (cloud) dead-letter export using `DefaultAzureCredential`
- [ ] **Phase 2:** Add **Trivy** container vulnerability scanning to `ci.yml`
- [ ] **Phase 2:** Add KEDA HTTP autoscaling load test (`k6` / `locust`)
- [ ] **Phase 2:** Guard `deploy.yml` to skip deployment cleanly when `vars.AZURE_CLIENT_ID` is unset

---

<div align="center">

**[⬆ Back to Top](#top)**

</div>
