#!/usr/bin/env bash
set -euo pipefail

# One-time Azure bootstrap for Boston (run from an authenticated az CLI or Azure Cloud Shell).
# Usage:
#   GITHUB_REPO="your-username/Boston" ./infra/bootstrap.sh
#
# Optional env vars:
#   RESOURCE_GROUP   (default: rg-boston-dev)
#   LOCATION         (default: centralindia)
#   ENV_NAME         (default: dev)
#   APP_PREFIX       (default: boston)
#   IMAGE_REPO       (default: boston-validator)
#   KV_SECRET_NAME   (default: validation-api-key)

: "${GITHUB_REPO:?Set GITHUB_REPO=owner/Boston before running}"

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-boston-dev}"
LOCATION="${LOCATION:-centralindia}"
ENV_NAME="${ENV_NAME:-dev}"
APP_PREFIX="${APP_PREFIX:-boston}"
IMAGE_REPO="${IMAGE_REPO:-boston-validator}"
KV_SECRET_NAME="${KV_SECRET_NAME:-validation-api-key}"
DEPLOY_IDENTITY_NAME="${APP_PREFIX}-uami-deploy-${ENV_NAME}"

SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
TENANT_ID="$(az account show --query tenantId -o tsv)"
CALLER_OBJECT_ID="$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)"

echo "==> Creating resource group ${RESOURCE_GROUP} in ${LOCATION}..."
az group create --name "${RESOURCE_GROUP}" --location "${LOCATION}" -o none

echo "==> Pass 1: Provisioning foundation (ACR, Key Vault, UAMI, Log Analytics, ACA Env)..."
OUTPUTS_JSON="$(az deployment group create \
  --resource-group "${RESOURCE_GROUP}" \
  --template-file infra/main.bicep \
  --parameters environmentName="${ENV_NAME}" appPrefix="${APP_PREFIX}" keyVaultSecretName="${KV_SECRET_NAME}" deployContainerApp=false \
  --query properties.outputs -o json)"

ACR_NAME="$(echo "${OUTPUTS_JSON}" | jq -r '.acrName.value')"
ACR_LOGIN_SERVER="$(echo "${OUTPUTS_JSON}" | jq -r '.acrLoginServer.value')"
KV_NAME="$(echo "${OUTPUTS_JSON}" | jq -r '.keyVaultName.value')"
ACA_NAME="$(echo "${OUTPUTS_JSON}" | jq -r '.containerAppName.value')"
KV_ID="$(az keyvault show --name "${KV_NAME}" --resource-group "${RESOURCE_GROUP}" --query id -o tsv)"
ACR_ID="$(az acr show --name "${ACR_NAME}" --resource-group "${RESOURCE_GROUP}" --query id -o tsv)"
RG_ID="$(az group show --name "${RESOURCE_GROUP}" --query id -o tsv)"

if [[ -n "${CALLER_OBJECT_ID}" ]]; then
  echo "==> Granting signed-in user Key Vault Secrets Officer on ${KV_NAME}..."
  az role assignment create \
    --assignee-object-id "${CALLER_OBJECT_ID}" \
    --assignee-principal-type User \
    --role "Key Vault Secrets Officer" \
    --scope "${KV_ID}" -o none || true
  echo "    Waiting 15s for RBAC propagation..."
  sleep 15
fi

echo "==> Setting initial Key Vault secret '${KV_SECRET_NAME}'..."
API_KEY_VALUE="$(openssl rand -hex 24)"
az keyvault secret set \
  --vault-name "${KV_NAME}" \
  --name "${KV_SECRET_NAME}" \
  --value "${API_KEY_VALUE}" -o none

INITIAL_TAG="$(git rev-parse --short HEAD 2>/dev/null || echo 'initial')"
INITIAL_IMAGE="${ACR_LOGIN_SERVER}/${IMAGE_REPO}:${INITIAL_TAG}"

echo "==> Building & pushing initial image via ACR Tasks: ${INITIAL_IMAGE}"
az acr build --registry "${ACR_NAME}" --image "${IMAGE_REPO}:${INITIAL_TAG}" .

echo "==> Pass 2: Deploying Azure Container App ${ACA_NAME}..."
APP_FQDN="$(az deployment group create \
  --resource-group "${RESOURCE_GROUP}" \
  --template-file infra/main.bicep \
  --parameters \
    environmentName="${ENV_NAME}" \
    appPrefix="${APP_PREFIX}" \
    keyVaultSecretName="${KV_SECRET_NAME}" \
    deployContainerApp=true \
    containerImage="${INITIAL_IMAGE}" \
    appVersion="${INITIAL_TAG}" \
  --query 'properties.outputs.containerAppFqdn.value' -o tsv)"

echo "==> Creating GitHub Actions deploy identity (${DEPLOY_IDENTITY_NAME}) with OIDC..."
az identity create --name "${DEPLOY_IDENTITY_NAME}" --resource-group "${RESOURCE_GROUP}" -o none
DEPLOY_CLIENT_ID="$(az identity show --name "${DEPLOY_IDENTITY_NAME}" --resource-group "${RESOURCE_GROUP}" --query clientId -o tsv)"
DEPLOY_PRINCIPAL_ID="$(az identity show --name "${DEPLOY_IDENTITY_NAME}" --resource-group "${RESOURCE_GROUP}" --query principalId -o tsv)"

az role assignment create \
  --assignee-object-id "${DEPLOY_PRINCIPAL_ID}" \
  --assignee-principal-type ServicePrincipal \
  --role "AcrPush" \
  --scope "${ACR_ID}" -o none

az role assignment create \
  --assignee-object-id "${DEPLOY_PRINCIPAL_ID}" \
  --assignee-principal-type ServicePrincipal \
  --role "Contributor" \
  --scope "${RG_ID}" -o none

az identity federated-credential create \
  --name "github-main" \
  --identity-name "${DEPLOY_IDENTITY_NAME}" \
  --resource-group "${RESOURCE_GROUP}" \
  --issuer "https://token.actions.githubusercontent.com" \
  --subject "repo:${GITHUB_REPO}:ref:refs/heads/main" \
  --audience "api://AzureADTokenExchange" -o none

cat <<EOF

Bootstrap complete!

Live URL: https://${APP_FQDN}
Health:   https://${APP_FQDN}/health/ready
Docs:     https://${APP_FQDN}/docs

Add these GitHub repository VARIABLES (Settings -> Secrets and variables -> Actions -> Variables):
  AZURE_CLIENT_ID       = ${DEPLOY_CLIENT_ID}
  AZURE_TENANT_ID       = ${TENANT_ID}
  AZURE_SUBSCRIPTION_ID = ${SUBSCRIPTION_ID}
  RESOURCE_GROUP        = ${RESOURCE_GROUP}
  ACR_NAME              = ${ACR_NAME}
  ACR_LOGIN_SERVER      = ${ACR_LOGIN_SERVER}
  ACA_NAME              = ${ACA_NAME}

To retrieve your generated API key later:
  az keyvault secret show --vault-name ${KV_NAME} --name ${KV_SECRET_NAME} --query value -o tsv

To tear down everything and stop all charges:
  az group delete --name ${RESOURCE_GROUP} --yes --no-wait
EOF
