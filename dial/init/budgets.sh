#!/bin/sh
# Seeds the spending-limit budgets of the local stack. Policies and policy assignments are
# API-managed in DIAL Core (not loadable from config.json), so they are PUT here on every start.
# PUTs are idempotent. Requires spendingLimits.mode shadow/enforce in core/config.json.
set -eu

DIAL_URL="${DIAL_URL:-http://core:8080}"
API_KEY="${DIAL_ADMIN_API_KEY:-dial_api_key}"
TEST_USER_EMAIL="${TEST_USER_EMAIL:-no-reply-user@example.com}"

put() {
  echo "PUT $1"
  curl -sS --fail-with-body -X PUT "$DIAL_URL$1" \
    -H "Api-Key: $API_KEY" -H "Content-Type: application/json" -d "$2"
  echo
}

SUBJECT="[{\"source\":\"email\",\"function\":\"EQUAL\",\"targets\":[\"$TEST_USER_EMAIL\"]}]"

put /v1/policies/platform/scheduler-primary \
  '{"displayName":"Scheduler Primary","priority":10,"kind":"budget","quantity":"cost","object":"*","per":["subject"],"cost":{"day":10,"month":200}}'
put /v1/policies/platform/scheduler-secondary \
  '{"displayName":"Scheduler Secondary","priority":20,"kind":"budget","quantity":"cost","object":"*","per":["subject"],"cost":{"day":5,"month":50}}'

put /v1/policy_assignments/platform/ORG/user-primary \
  "{\"policy\":\"scheduler-primary\",\"costObject\":\"ORG\",\"subject\":$SUBJECT}"
put /v1/policy_assignments/platform/ORG/user-secondary \
  "{\"policy\":\"scheduler-secondary\",\"costObject\":\"ORG\",\"subject\":$SUBJECT}"

echo "Budgets seeded"
