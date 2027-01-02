#!/usr/bin/env bash
# Cloudhop access for __REPO__. Run in Google Cloud Shell, after reading it.
# Grants: CI jobs for that repo (and only those) can act as ch-__NAME__. No long-lived keys are created.
set -euo pipefail
PROJECT=__PROJECT__
REGION=__REGION__
POOL=ch-__NAME__
SA="ch-__NAME__@$PROJECT.iam.gserviceaccount.com"
NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"

gcloud services enable compute.googleapis.com iap.googleapis.com iamcredentials.googleapis.com sts.googleapis.com cloudresourcemanager.googleapis.com --project "$PROJECT"

# Safe to run again: what already exists is kept. Google can take a minute to show a new account to its other services,
# so the steps right after creating one are tried a few times.
again() {
  local try
  for try in 1 2 3 4 5 6; do
    if "$@"; then return 0; fi
    [ "$try" = 6 ] || { echo "Google is not ready yet. Trying again in 10 seconds." >&2; sleep 10; }
  done
  return 1
}
account() {
  gcloud iam service-accounts describe "$1@$PROJECT.iam.gserviceaccount.com" --project "$PROJECT" >/dev/null 2>&1 \
    || gcloud iam service-accounts create "$1" --project "$PROJECT" --display-name "$2"
}
account "ch-__NAME__" "Cloudhop __REPO__"
# Project-wide: create and manage VMs, firewalls and addresses, and open IAP tunnels. Compute Admin still
# reaches every VM in the project, so use a project that holds only Cloudhop apps.
for role in roles/compute.admin roles/iap.tunnelResourceAccessor; do
  again gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" --role "$role" --condition=None --quiet >/dev/null
done

# One pool per project. The condition admits only tokens for this repo's CI identity.
# A deleted pool or provider keeps its name for 30 days, so one deleted earlier is brought back.
STATE="$(gcloud iam workload-identity-pools describe "$POOL" --project "$PROJECT" --location global --format='value(state)' 2>/dev/null || true)"
case "$STATE" in
  '') gcloud iam workload-identity-pools create "$POOL" --project "$PROJECT" --location global --display-name "Cloudhop __NAME__" ;;
  DELETED) gcloud iam workload-identity-pools undelete "$POOL" --project "$PROJECT" --location global ;;
esac
AUDIENCE="__GCP_AUDIENCE__"
STATE="$(gcloud iam workload-identity-pools providers describe ci --project "$PROJECT" --location global --workload-identity-pool "$POOL" --format='value(state)' 2>/dev/null || true)"
[ "$STATE" != DELETED ] || gcloud iam workload-identity-pools providers undelete ci --project "$PROJECT" --location global --workload-identity-pool "$POOL"
# An existing provider is updated, so it trusts what this file says and nothing older. The audience is always given, as
# leaving it out keeps an earlier one. This is the one Google uses when none is set.
AUDIENCE="${AUDIENCE:-https://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/providers/ci}"
VERB=update-oidc
[ -n "$STATE" ] || VERB=create-oidc
again gcloud iam workload-identity-pools providers "$VERB" ci --project "$PROJECT" --location global \
  --workload-identity-pool "$POOL" --issuer-uri "__GCP_ISSUER__" \
  --allowed-audiences "$AUDIENCE" \
  --attribute-mapping 'google.subject=assertion.sub' \
  --attribute-condition "__GCP_CONDITION__"
again gcloud iam service-accounts add-iam-policy-binding "$SA" --project "$PROJECT" --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/*"

bucket() {
  if ! gcloud storage buckets describe "gs://$1" --project "$PROJECT" >/dev/null 2>&1; then
    gcloud storage buckets create "gs://$1" --project "$PROJECT" --location "$REGION" --uniform-bucket-level-access --public-access-prevention
  fi
}
# State bucket (shared by this project's Cloudhop apps) and this app's data bucket. Access is per bucket.
bucket "$PROJECT-cloudhop-state"
DATA="cloudhop-__NAME__-$(printf %s "$PROJECT" | md5sum | cut -c1-8)"
bucket "$DATA"
again gcloud storage buckets add-iam-policy-binding "gs://$PROJECT-cloudhop-state" --member "serviceAccount:$SA" --role roles/storage.objectAdmin --quiet >/dev/null
again gcloud storage buckets add-iam-policy-binding "gs://$DATA" --member "serviceAccount:$SA" --role roles/storage.admin --quiet >/dev/null

# The server's own account: Cloudhop may run VMs as this account only, and it can use only the data bucket.
VM_SA="ch-__NAME__-vm@$PROJECT.iam.gserviceaccount.com"
account "ch-__NAME__-vm" "Cloudhop __REPO__ server"
again gcloud iam service-accounts add-iam-policy-binding "$VM_SA" --project "$PROJECT" --member "serviceAccount:$SA" --role roles/iam.serviceAccountUser --quiet >/dev/null
again gcloud storage buckets add-iam-policy-binding "gs://$DATA" --member "serviceAccount:$VM_SA" --role roles/storage.objectAdmin --quiet >/dev/null

echo "Done. Enter project number $NUMBER in Cloudhop."
