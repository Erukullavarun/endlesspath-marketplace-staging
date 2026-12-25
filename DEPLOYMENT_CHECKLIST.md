# Endless Path staging and production checklist

The original repository is unchanged. The private staging copy runs a Docker
web service on Render using a persistent MongoDB Atlas Free cluster.

## Staging settings

- Keep `STAGING_MODE=1`, a unique strong `STAGING_ACCESS_PASSWORD`, a strong
  independent `JWT_SECRET_KEY`, dedicated `DB_NAME=endlesspath_qa`, and a
  scoped database user in `MONGO_URL`. Store secrets in the hosting environment.
- Restrict Atlas network access to the approved hosting ranges and limit the
  application database user to the dedicated database. Never use the Atlas Admin
  database account in the application.
- `/healthz` checks the actual database. The review access page, application
  role login, and exact signature-verified sandbox callback are separate.
- Keep real customer registration, payment settlement and indexing disabled for
  this private review. The fictional records in the test database must not be
  copied into a production database.

## OTP verification

The optional password-first OTP login supports `OTP_MODE=email` (Resend REST
API) or `OTP_MODE=sms` (2Factor REST API). It is off until the provider has been
configured and tested. Existing password-only login tokens are not accepted
after enabling OTP. Codes are generated server-side, hashed with a separate
`OTP_SIGNING_SECRET`, one-time, valid for five minutes, with bounded attempts,
60-second resend cooldown and a daily destination limit. No code is returned
in an API response.

- Email: obtain a sending-only Resend API key and approved sender
  (`RESEND_API_KEY`, `OTP_EMAIL_FROM`). Free-tier/sandbox delivery can be
  restricted to the account owner. A verified sender domain is required for
  unrestricted customer delivery. See https://resend.com/docs/dashboard/api-keys/permissions.
- SMS: obtain 2Factor test credits, API key and approved OTP template
  (`TWOFACTOR_API_KEY`, `TWOFACTOR_OTP_TEMPLATE`).
  https://2factor.in/v3/signup/ . Confirm eligible trial credits and the
  test route before sending. Production SMS can require DLT entity/header/template
  approval and per-message fees. No paid package or registration has been purchased.
- When `STAGING_MODE=1`, configure only the owner's explicitly authorized
  test recipient as `OTP_STAGING_ALLOWED_EMAIL` or
  `OTP_STAGING_ALLOWED_PHONE`. Do not send to random or fictional phone numbers.
  A staged admin using SMS may require `OTP_ADMIN_CHANNEL=email`.
- Confirm successful and denied delivery against the provider, then verify login
  and retry on an actual authorized test recipient. Do not turn on OTP globally
  without ensuring the real owner admin can receive verification.

## Payment sandbox

- Current payment checkout is deliberately sandbox-only. Create a dedicated
  Cashfree merchant test account from https://merchant.cashfree.com/merchants/signup.
  Configure only test `CASHFREE_SANDBOX_APP_ID` and `CASHFREE_SANDBOX_SECRET`.
- To receive a signed sandbox callback configure the exact HTTPS
  `CASHFREE_SANDBOX_WEBHOOK_URL` ending in `/api/cashfree/webhook`, and register it
  in the provider if required. It authenticates the raw callback, checks the
  current order using the provider's sandbox API and fulfils once.
- Verify card, UPI, success, failed/pending/cancelled and webhook retries using
  only official provider test data. No card details are collected by Endless
  Path. The existing monthly/yearly subscription is a fixed-term purchase,
  not an automatic recurring mandate; production renewal and refund decisions
  must be approved separately.
- Legitimate real payments need merchant KYC, bank/settlement and marketplace
  payout/refund policies, production provider credentials and webhook
  configuration. No sandbox payment is actual revenue.

## Still needed for public release

1. Real OTP provider onboarding and authorized delivery testing.
2. Merchant sandbox card payment, cancellation/retry and signed notification
   delivery tests; production KYC and payout/refund/renewal policy.
3. Account closure/re-registration and data-retention policy; privacy review.
4. Restorable database backup and recovery test; Atlas Free has limited backup
   facilities, so plan a logical encrypted export using owner-authorized access.
5. Agree capacity, real-device location and mobile payment verification (the
   location feature is consented foreground sharing, not continuous GPS).
6. Only after approval: separate production database, release deployment, SEO
   sitemap/robots/canonical review, Google Search Console ownership/submission.

No live payments, paid subscriptions or real customer messages have been activated.

## Message Central SMS pilot
For the approved no-cost VerifyNow test, store `MC_AUTH_TOKEN` solely as a
hosting secret, and configure `OTP_SMS_PROVIDER=messagecentral`, `OTP_MODE=sms`,
a strong separate `OTP_SIGNING_SECRET`, and the authorized Indian mobile number
in `OTP_STAGING_ALLOWED_PHONE`. In protected staging only, set
`OTP_STAGING_PILOT_EMAIL` to the dedicated test account email to avoid locking
out existing fictional QA or administrator accounts. When the pilot email is
set, only that account is challenged; this is not production authentication.
Production ignores that pilot setting and requires OTP as configured for all users.
The provider generates the six-digit OTP; the application stores its
verification ID, expiry, and bounded attempts. Only the provider's completed
verification allows a session. No OTP, auth token or actual recipient is logged.
Provider credits are finite; do not enable public delivery or top up during this
pilot. Remove the OTP pilot account or anonymize its phone once testing finishes.
