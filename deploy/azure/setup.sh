#!/usr/bin/env bash
# One-time Azure setup for the live pricing API. Run it once, by hand, after `az login`:
#
#   bash deploy/azure/setup.sh
#
# It creates one container app, missed-connection-api, pulling the public image
# ghcr.io/dbechrakis/missed-connection-pricing:latest, with external ingress on port 8000,
# 0.25 vCPU and 0.5 GiB, and scale 0 to 1. One replica at most, one uvicorn worker.
#
# It reuses the resource group and Container Apps environment of the hotel API (hotel-api-rg,
# hotel-api-env, logs destination none) and creates them only if they are missing. One
# environment is enough for two small apps, and an environment with no log destination costs nothing.
# Log Analytics is not used: it bills per GB ingested. The app writes JSON lines to stdout,
# which `az containerapp logs show` streams while a replica runs.
#
# Cost: the consumption plan grants 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million
# requests per subscription per month for free. The hotel API and this app share that grant.
# At 0.25 vCPU and 0.5 GiB it is about 200 hours of running time a month for both together,
# and an app with min replicas 0 runs only while it serves requests (it scales to zero after
# a few idle minutes). ghcr.io public images cost nothing. The existing budget alert
# hotel-api-budget warns at 1 unit of currency on the subscription.
#
# Prerequisites: the Azure CLI, the Azure for Students subscription selected with
# `az account set`, and the image already pushed by the Image workflow and set to public.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # stop Git Bash on Windows rewriting /subscriptions/... as a file path

IMAGE="ghcr.io/dbechrakis/missed-connection-pricing:latest"
# Azure for Students allows only some regions (germanywestcentral, spaincentral, italynorth,
# belgiumcentral, francecentral at the time of writing). westeurope is refused.
LOCATION="${LOCATION:-germanywestcentral}"
RESOURCE_GROUP="hotel-api-rg"
ENVIRONMENT="hotel-api-env"
APP="missed-connection-api"

echo "Subscription: $(az account show --query name -o tsv)"
az extension add --name containerapp --upgrade --only-show-errors
az provider register --namespace Microsoft.App --wait

if ! az group show --name "$RESOURCE_GROUP" -o none 2>/dev/null; then
  az group create --name "$RESOURCE_GROUP" --location "$LOCATION" -o none
fi
if ! az containerapp env show --name "$ENVIRONMENT" --resource-group "$RESOURCE_GROUP" -o none 2>/dev/null; then
  az containerapp env create --name "$ENVIRONMENT" --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" --logs-destination none -o none
fi

echo "Creating the container app $APP"
az containerapp create --name "$APP" --resource-group "$RESOURCE_GROUP" \
  --environment "$ENVIRONMENT" --image "$IMAGE" \
  --ingress external --target-port 8000 \
  --min-replicas 0 --max-replicas 1 --cpu 0.25 --memory 0.5Gi -o none

FQDN=$(az containerapp show --name "$APP" --resource-group "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)

cat <<DONE

Done. Live URL: https://$FQDN
  curl "https://$FQDN/health"
  curl "https://$FQDN/v2/quote-live?hub=ORD&airline=UA&connection_minutes=75"
The first request after an idle spell starts a replica and takes several seconds.
DONE
