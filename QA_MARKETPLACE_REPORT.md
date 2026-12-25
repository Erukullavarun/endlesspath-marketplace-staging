# Endless Path: marketplace functional QA, 25 Dec 2026
This is a separate review copy of Ramanjali-g/endlesspath. The original GitHub
repository and any live deployment remain untouched. All test customer/provider
accounts, service addresses, coordinates, prices and transactions were fictional.

## Final verified results
| Test layer | Cases passed | Final failed |
| --- | ---: | ---: |
| Existing backend plus tracking/payment regression | 41 | 0 |
| Frontend UI and checkout helper tests | 12 | 0 |
| Actual Chromium browser: customer/provider/admin no-payment journey | 12 | 0 |
| Actual Chromium browser: mocked payment checkout journeys | 3 | 0 |
| Total functional checks | **68** | **0** |
| Separate built SPA/API route smoke checks | 7 | 0 |
| Separate frontend production build | Successful | — |

Browser journeys use a real local browser and real application API with an
in-memory mock database; payment browser runs stub the gateway and checkout SDK.
No Cashfree or Razorpay merchant account was contacted. Initial browser setup was
blocked because the system chromium binary was missing; an alternate local
Chromium test binary resolved the blocker. Final runs passed. Python emits
library deprecation/version-reading warnings, not test failures.

## What changed
- Fixed-price provider listing and customer unpaid booking enquiry; tracking code,
  payment label, address and timeline. Verified fictional ₹599 car wash request
  appears in customer, assigned provider and admin panels.
- Provider accepts, sets on-the-way, starts and completes service. Customer status
  updates, review and sign-out/re-login with cleared session passed.
- Provider panel auto-refreshes with incoming request count and in-app updates.
  Approximate shared location requires explicit browser permission; manual
  foreground sharing, no background tracking. Location is not shown after stop,
  expiry or completion. Test uses synthetic coordinates only.
- Admin booking/payment records and previously missing category-management route.
- Cashfree sandbox direct booking payments and monthly/yearly subscription purchases.
  Server confirms payment before booking/subscription creation. Repeated confirm
  is idempotent, pending order creates no paid booking; actual mock buyer/provider/
  admin screens verified. Legacy Razorpay test endpoints remain; real keys disabled.
- Removed unsolicited external visual-debug/analytics scripts from local copy;
  checkout loads provider SDK only when requested. Staging build has noindex headers.
- Source, frontend production build, Dockerfile and reproducible local QA scripts
  included. Docker container build and cloud deployment not performed.

## Launch blockers
1. Need authorized payment provider test account and domain setup; actual sandbox
   UPI/card checkout, signed webhook/reconciliation, failed/cancelled payments,
   refunds and payout/commission rules before real money. No automatic subscription
   renewal or provider settlement has been enabled.
2. Isolated persistent MongoDB, private hosting, real device/staging load and
   production security/privacy review. No real customer database was read.
3. OTP and external push/SMS/email/WhatsApp require appropriate provider and
   authorization; these are not currently connected. Account deletion followed by
   re-registration requires a privacy/retention policy; clearing browser data and
   re-login was verified, actual account deletion was not.
4. Public deployment and Google Search Console only after approved production
   host/domain, verification and indexing configuration. Staging noindex must not
   be removed accidentally.

No paid service or real money used. Official payment integration documentation:
https://www.cashfree.com/docs/payments/online/web/redirect
