#!/usr/bin/env bash
# Renueva la sesión de Azure CLI con un token OIDC nuevo de GitHub.
# Motivo: el assertion federado dura 5 min y az no puede refrescar su access token después; en
# corridas de horas, cualquier `az` posterior fallaba con AADSTS700024 (client assertion expirado).
# Requiere `permissions: id-token: write` y AZURE_CLIENT_ID / AZURE_TENANT_ID / AZURE_SUBSCRIPTION_ID en el entorno.
set -euo pipefail

: "${ACTIONS_ID_TOKEN_REQUEST_URL:?falta permissions: id-token: write}"
: "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:?falta permissions: id-token: write}"

token=$(curl -sSf -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}" \
  "${ACTIONS_ID_TOKEN_REQUEST_URL}&audience=api://AzureADTokenExchange" | jq -r .value)
echo "::add-mask::${token}"
az login --service-principal -u "$AZURE_CLIENT_ID" -t "$AZURE_TENANT_ID" \
  --federated-token "$token" --allow-no-subscriptions -o none
az account set --subscription "$AZURE_SUBSCRIPTION_ID"
