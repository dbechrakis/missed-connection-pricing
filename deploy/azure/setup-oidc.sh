#!/usr/bin/env bash
# One-time setup that lets the release workflow deploy to Azure with no secret. Run it once, after `az login`
# and after deploy/azure/setup.sh:
#
#   bash deploy/azure/setup-oidc.sh
#
# It creates:
#   - an Entra app registration, github-mcp-deploy, with a service principal
#   - federated credentials that trust GitHub's OIDC tokens for this repository's "production" environment only.
#     The release job runs in that environment, and the environment accepts deployments from v* tags only, so the
#     subject is fixed and needs no wildcard. GitHub's subject names the owner and repository by name, and newer
#     tokens also by numeric ID (repo:owner@123/name@456:...). Both forms are registered, so either one signs in.
#   - a Contributor role assignment scoped to the container app missed-connection-api alone. Not the resource group:
#     the hotel API lives in the same group, and this identity has no business changing it.
#
# Cost: app registrations, federated credentials and role assignments are free.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # stop Git Bash on Windows rewriting /subscriptions/... as a file path

REPO="dbechrakis/missed-connection-pricing"
ENVIRONMENT_NAME="production"
RESOURCE_GROUP="hotel-api-rg"
APP="missed-connection-api"
APP_REGISTRATION="github-mcp-deploy"

echo "Subscription: $(az account show --query name -o tsv)"
read -r OWNER_ID REPO_ID < <(curl -fsS "https://api.github.com/repos/$REPO" | python -c "import json, sys; d = json.load(sys.stdin); print(d['owner']['id'], d['id'])" | tr -d '\r')  # no CR from Python on Windows
SUBJECT_IDS="repo:${REPO%%/*}@$OWNER_ID/${REPO#*/}@$REPO_ID:environment:$ENVIRONMENT_NAME"
SUBJECT_NAMES="repo:$REPO:environment:$ENVIRONMENT_NAME"

CLIENT_ID=$(az ad app list --display-name "$APP_REGISTRATION" --query "[0].appId" -o tsv)
if [ -z "$CLIENT_ID" ]; then
  CLIENT_ID=$(az ad app create --display-name "$APP_REGISTRATION" --query appId -o tsv)
fi
PRINCIPAL_ID=$(az ad sp show --id "$CLIENT_ID" --query id -o tsv 2>/dev/null || az ad sp create --id "$CLIENT_ID" --query id -o tsv)

add_credential() {  # name subject
  if [ -z "$(az ad app federated-credential list --id "$CLIENT_ID" --query "[?name=='$1'].name" -o tsv)" ]; then
    az ad app federated-credential create --id "$CLIENT_ID" --parameters "{
      \"name\": \"$1\",
      \"issuer\": \"https://token.actions.githubusercontent.com\",
      \"subject\": \"$2\",
      \"audiences\": [\"api://AzureADTokenExchange\"]
    }" -o none
  fi
}
add_credential github-production-ids "$SUBJECT_IDS"
add_credential github-production-names "$SUBJECT_NAMES"

APP_ID=$(az containerapp show --name "$APP" --resource-group "$RESOURCE_GROUP" --query id -o tsv)
az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
  --role Contributor --scope "$APP_ID" -o none

cat <<DONE

Done. Federated subjects:
  $SUBJECT_IDS
  $SUBJECT_NAMES
Add these as GitHub repository variables (identifiers, not secrets):
  AZURE_CLIENT_ID        $CLIENT_ID
  AZURE_TENANT_ID        $(az account show --query tenantId -o tsv)
  AZURE_SUBSCRIPTION_ID  $(az account show --query id -o tsv)
DONE
