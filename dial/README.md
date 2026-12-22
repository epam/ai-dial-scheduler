# DIAL Docker Compose

1. Setup model endpoints and keys

Create  `./core/config.json` by populating ./core/config-template.json with correct values for REMOTE_DIAL_URL and REMOTE_DIAL_API_KEY

2. Run the Docker Compose file

```
docker compose -f <filename> up
```

3. Start using DIAL

|URL|Description|
|---|---|
|http://localhost:3100|DIAL Chat|
|http://localhost:8900|Keycloak|

There are two default DIAL users pre-defined in Keycloak:

|Username|Password|Description|
|---|---|---|
|user|dial|Has only basic access to DIAL Chat|
|dial|dial|Has admin access to DIAL Chat|

## Budgets (spending limits)

`core/config-template.json` sets `spendingLimits` to `shadow` mode with `autoBudgetSelection: true`. Policies and
policy assignments can't be defined in `config.json` (Core manages them only through its API), so the one-shot
`core-init` service runs `init/budgets.sh` after core is healthy. It gives the `user` test user two budgets:

|`X-DIAL-BUDGET`|Policy|Priority|Limit (day / month)|
|---|---|---|---|
|`ORG/user-primary`|`scheduler-primary`|10|10 / 200|
|`ORG/user-secondary`|`scheduler-secondary`|20|5 / 50|

The PUTs are idempotent: reseed with `docker compose up core-init`. Check with `GET /v1/user/budgets` using the
user's token. Mode is `shadow`, not `enforce`, because `enforce` stops Core from starting while the file API keys
have no budget.

## Offline credentials (DIAL-native external services)

The scheduler runs schedules as their owner while nobody is present, which needs a per-user
refresh token held by DIAL core. Two pieces of local configuration back that:

- `keycloak/import/realm-config.json` declares the confidential client
  `dial-credentials-manager`. It carries a copy of `dial-chat`'s client-role mapper, so a
  redeemed token still has the `roles` claim core's admin rules read.
- The `core` service in `docker-compose.yml` sets
  `aidial.identityProviders.keycloak.offlineClient.*`, pointing at that client.

Verify with `GET http://localhost:8081/v1/user/offline-credentials` using a user token — it must
answer `"available": true` and publish a `connect` block. `"available": false` means the core
settings are missing or wrong.

**The realm is only imported into an empty database.** After changing `realm-config.json`, run
`docker compose down && rm -rf keycloak/data/h2` before starting again, or the old realm persists.

`../scripts/dial_sign_in.py` grants admin consent and connects offline credentials in one go.
