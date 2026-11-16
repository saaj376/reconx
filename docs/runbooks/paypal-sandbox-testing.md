# PayPal Sandbox: testing steps and observed results

Updated **2026-11-17 (Asia/Kolkata)**. This is Sandbox-only testing. No production
integration or successful end-to-end financial processing is claimed.

## Observed results

| Check | Actual result | What it establishes |
| --- | --- | --- |
| Backend health | Local and public `/health` returned 200 | Backend and corrected tunnel reachable |
| Tunnel forwarding | Corrected from `localhost:80` to `localhost:8000` | Earlier 502 routing issue resolved |
| Native provider connection | Created and persisted in a separate Sandbox tenant | Server can route the listener to a tenant/provider |
| Webhook configuration | Webhook ID and connection UUID set in local `.env`; backend reloaded | Receiver configuration present |
| PayPal registration | Registered URL/ID matched local configuration | Webhook belongs to the credentials' app |
| Actual OAuth request | Passed | Client credentials accepted |
| Actual Transaction Search | HTTP 403 / `provider_permission_denied` | Reporting access is not yet effective |
| Actual balances request | HTTP 403 / `provider_permission_denied` | Balance access is not yet effective |
| Live pytest run | **1 passed, 2 failed, 6 skipped** | Failures are retained, not relabelled as skips |
| Simulator capture events | POST reaches receiver; HTTP 400 / `Invalid PayPal webhook signature` | Connectivity works; remote verification rejects mock events |
| Webhook audit inspection | **7 INVALID; no VERIFIED entries** for the configured connection | Rejections recorded; no genuine acceptance proven |
| Genuine Sandbox event | Not yet accepted/verified | No 202 acceptance or actual downstream pipeline claim |

The audit counts are a snapshot taken during documentation work; new requests can
change them. HTTP connectivity was checked earlier in the same session. No new live
payment, refund or payout was initiated to write this document.

Evidence: [live JUnit](../../reports/tests/stage-12-paypal-live.xml),
[live results](../../reports/readiness/paypal-live-results.json),
[compatibility summary](../../reports/readiness/paypal-live.json).
The original live-run timestamp is preserved; follow-up observations have a separate
`documentation_updated_at`. The same 1/2/6 outcome was subsequently reported by the user.

## Why the simulator returns 400

ReconX verifies signatures using PayPal's
`POST /v1/notifications/verify-webhook-signature`. PayPal explicitly states that this
remote/postback mechanism cannot verify simulator events. Simulator messages do not
belong to your app and are not genuine transaction evidence.

Expected response from the current receiver:

```json
{"error":{"code":"http_400","message":"Invalid PayPal webhook signature"}}
```

This is an expected negative connectivity/authenticity check, not a successful financial
ingestion test. Do not change the registered webhook ID to the simulator's special ID,
bypass verification, or force 202 for unverified events. The payload's `COMPLETED`
status describes the mock capture, not acceptance by ReconX.

Sources: [PayPal simulator limitations](https://developer.paypal.com/api/rest/webhooks/simulator/),
[official webhook verification](https://developer.paypal.com/api/rest/webhooks/rest/).

## Run the receiver

From the repository root:

```bash
docker compose up -d
ngrok http 8000
```

Keep ngrok running in its own terminal. Ensure the Sandbox app's listener is the
current HTTPS tunnel URL plus `/api/v1/webhooks/paypal`. If the tunnel hostname changes,
update the registered PayPal URL. Do not expose secrets in screenshots or logs.

Local `.env` must contain the existing credentials and:

```dotenv
PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com
PAYPAL_WEBHOOK_ID=<PayPal registered webhook ID>
PAYPAL_WEBHOOK_CONNECTION_ID=<ReconX provider connection UUID>
```

The connection UUID comes from ReconX, not PayPal. Both values have already been
configured locally. Do not copy identifiers or secrets from another environment.
After changing `.env`, reload the backend configuration:

```bash
docker compose up -d --no-deps --force-recreate backend
```

Check `http://localhost:8000/health` and the tunnel's `/health`; expect 200.
Inspect incoming requests at **http://localhost:4040**.

## Generate a genuine event to test 202

ReconX is read-only and has no payment-creation/checkout page or CLI. Its live pytest
command retrieves data; it does not generate payment events. Use a separate Sandbox
checkout integration to create test activity with the **same app credentials** as ReconX.

One official option, outside this repository:

```bash
cd ~/Downloads
git clone https://github.com/paypal-examples/v6-web-sdk-sample-integration.git
cd v6-web-sdk-sample-integration
cp .env.sample .env
```

In that sample's `.env`, configure `PAYPAL_SANDBOX_CLIENT_ID` and
`PAYPAL_SANDBOX_CLIENT_SECRET` from the same Sandbox app. Keep the secret server-side.
Then follow its Node server instructions:

```bash
cd server/node
npm install
npm start
```

Open **http://localhost:8080**, choose a one-time PayPal payment example, and complete
checkout using a **Personal Sandbox buyer** account from Developer Dashboard →
Sandbox → Accounts. Complete the capture step; buyer approval alone is not proof of
a captured payment. Use a separate buyer from the app's Business seller account.
Alternatively, resend an existing genuine event belonging to this app, if available.

Sources: [official sample README](https://github.com/paypal-examples/v6-web-sdk-sample-integration),
[Sandbox buyer/seller accounts](https://developer.paypal.com/sandbox-testing/accounts).

Watch the POST at **http://localhost:4040** and run:

```bash
docker compose logs -f backend worker normalizer
```

| Response | Meaning / next step |
| --- | --- |
| 202 | Signature verified and ingestion durably accepted; downstream processing still needs checking |
| 200 with duplicate outcome | Previously accepted event redelivered without a new ingestion effect |
| 400 invalid signature | Expected for simulator; for a genuine event check app/webhook ID, transmission headers and unchanged payload |
| 400 malformed event | Required event structure is missing |
| 503 | Check receiver configuration, connection status or verification service availability |
| 502 from ngrok | Check forwarding target and backend availability |

After a genuine 202, inspect ingestion/normalization results and canonical events in
the existing tenant-scoped APIs/Providers explorer. Reconciliation, integrity, trust
and anomaly outcomes require their own inputs/policies and verification. A 202 does
not mean settlement is verified or Stages 3–7 all completed. A replay returning 200
must also be checked for unchanged financial effects; this live replay is not yet verified.

## Run read-only live API tests

```bash
RUN_DB_TESTS=1 RUN_PAYPAL_LIVE=1 \
  backend/.venv/bin/python backend/tests/run_stage8.py \
  tests/test_paypal_live.py -q --tb=short
```

Current observed outcome: **1 passed, 2 failed, 6 skipped**. Existing lifecycle object
IDs, explicit live pipeline smoke configuration and a private real signed-delivery
fixture are needed for the skipped tests. See `backend/tests/test_paypal_live.py` for
`PAYPAL_TEST_*` variables. Do not replace them with simulator IDs or invented records.

Transaction Search was enabled by the user, but a subsequent OAuth scope inspection
still lacked `https://uri.paypal.com/services/reporting/search/read`. PayPal documents
that existing tokens can retain old permissions for up to nine hours, even when a
new token request returns a cached token. This is a possible propagation cause, not
proof that waiting will solve every permission issue. If access stays denied, verify
the exact app/environment and ask PayPal to check the account's reporting entitlement.
Restarting ngrok or changing the webhook connection UUID cannot grant reporting access.
[PayPal feature/token guidance](https://developer.paypal.com/community/blog/PayPal_AG_Grid_Part_1/).

## Remaining acceptance

- Obtain effective reporting permissions and retrieve nonempty real Sandbox records.
- Exercise real pagination with multiple records.
- Accept and officially verify a genuine signed event; safely replay it.
- Verify actual provider records through normalization and the existing financial engines.
- Keep live and synthetic regression evidence clearly separated.

Existing regression evidence remains **613 backend passes, 9 opt-in live skips** and
**19 frontend passes**. These are recorded prior runs, not tests rerun for this docs-only
update. No production or pilot approval is implied.
