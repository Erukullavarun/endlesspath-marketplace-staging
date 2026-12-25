# Endless Path — local QA and fixes

Based on the public repository `Ramanjali-g/endlesspath`, revision
`b8afc7ae9e214d1fb97db9443d4e91ac9e5d8da9`. This is a separate, unpushed
review copy. Do not connect a live database or payments during QA.

## Local setup

- Python 3.12, Node.js, and a local MongoDB are required for full application startup.
- Backend: from `backend`, create a Python virtual environment, install
  `pip install -r requirements.txt`; copy `.env.example` to `.env`, configure
  your local database and generate a fresh JWT secret. If you want a local
  administrator, set an email and a strong unique password. Start with
  `uvicorn server:app --host 127.0.0.1 --port 8000`.
- Frontend: from `frontend`, copy `.env.example` to `.env`, install dependencies
  with `npm ci --legacy-peer-deps`, then run `npm start`. The local app should
  be served at its configured development URL.
- The payment provider is disabled unless explicitly configured. No merchant
  credentials or live payment accounts are included.
- For tests without a real database, install `backend/requirements-dev.txt`
  and from this folder run `python -m pytest -q qa/test_functional.py -p no:cacheprovider`.
  For frontend unit/UI checks, run `npm test -- --watchAll=false --runInBand`
  in the frontend folder; tests use mocked API responses. Use only fictional data.

## Scope and release checks

Review this copy before merging into the original repository. Full real MongoDB,
payment provider, hosting, load, cross-device and production security testing still
need authorized staging infrastructure. Rotate any deployment credentials previously
used, review existing accounts and database uniqueness constraints before migrating,
and configure explicit production CORS origins. Do not treat local test results as
production certification.

## Marketplace tracking and sandbox payment preview
- Existing design and service/provider/customer/admin flows preserved.
- Registered and approved providers publish service listings with a fixed price.
- Customer selects a future service time and optionally enters a service address.
  **Send booking enquiry** uses the existing booking-credit/plan flow; it does
  not collect the listed price, and the booking is labelled unpaid. This is for
  fictional QA or an owner-approved enquiry policy, not a claim of payment.
- **Pay (sandbox)** is a separate Cashfree test checkout; order price comes
  from the server's service listing, and only server-confirmed sandbox payment
  creates a paid booking. Customer, provider and admin see the sandbox label.
  Monthly and yearly subscription purchases use the same sandbox checkout.
  They are fixed duration, not recurring mandates. Original Razorpay test
  endpoints remain for regression compatibility; live keys are disabled in this
  preview. Merchant choice and production payout/refund policies need approval.
- Provider booking panel shows pending requests and status steps Requested →
  Accepted → On the way → In progress → Completed. Customer panel displays
  tracking reference and timeline; admin has individual booking/payment records.
  The previously dangling Manage Categories link now opens the category manager.
- In-app updates refresh every 15 seconds while booking panels are open. No
  external SMS, WhatsApp, email or push messages are sent. OTP verification and
  account deletion/re-registration policy are still pending.
- For an active assigned booking, the provider can actively share one approximate
  browser position at a time (requires permission). It is visible only to the
  assigned customer/provider, is hidden after 15 minutes, and is removed when
  sharing stops or booking completes/cancels. No background tracking, map upload,
  or unrelated location collection. Production GPS retention policy needs review.

## Local browser QA (no external accounts)
Run the tests in qa/test_functional.py and qa/test_marketplace.py as instructed
above; install requirements-dev and frontend dependencies first. Frontend unit
tests run from the frontend folder. Build the frontend with npm run build.
For optional browser integration checks, install Playwright and Chromium
separately; use QA_CHROMIUM to point to a Chromium executable. Run
qa/browser_journey.py and qa/browser_payment.py from the project root.
The local fixture creates fictional accounts, uses an in-memory database,
binds only loopback and disables real payment credentials. Its payment browser
tests stub both gateway and SDK. Do not use the fixture for real customer traffic.

## Staging deployment
The Dockerfile builds React and serves it on the same origin as the FastAPI
backend. Configure a separate MongoDB URI, database name, random JWT secret,
and optional admin credentials in a private staging hosting environment.
The Cashfree sandbox adapter has a fixed test endpoint; set test credentials
only in server-side environment variables. It needs your own merchant test
account and domain whitelisting per the official documentation.
No container has been built or hosted in this environment. The optional
FRONTEND_BUILD_DIR serves bundled assets with noindex headers for staging only.
Production requires durable storage, verified gateway checkout and authenticated
webhooks/reconciliation, refund and settlement policies, OTP/notification setup,
privacy and access review, and explicit release approval. Search Console is
submitted only after a public domain is approved, with indexing enabled.
Do not publish the staging fixture or connect an existing live database.
