# SafeX Public Device Verification (CR-02)

A public page where anyone can check that a SafeX device is genuine. The SafeX website's
"Verify your device" button links to it:

```
https://<odoo-domain>/safex/verify
```

The visitor enters the Serial Number and IMEI 1 or IMEI 2. Odoo answers on the same page:

- **Genuine**: product and authorised distributor (nothing else is ever shown).
- **Not verified**: no SafeX device matches, with the help / contact text.
- **Please wait / Unavailable**: too many attempts, captcha failed, or the page is switched off.
  A technical error never shows "not genuine".

The page has its own template, style and script (bundle `safex_verify_api.assets_public_verify`):
the dealer portal is not affected. Restyle in `static/src/scss/public_verify.scss` (colour variables
at the top). One centred card on every device.

## Setup

Inventory > Settings > SafeX Public Device Verification (also Repair > Configuration > Device
Verification > Public Page Settings):

- **Enable Public Verification Page** (off by default).
- **Checks per Minute**: per visitor IP, default 10, counted in the database (all workers).
- **Require Captcha**: Google reCAPTCHA v3, only once the `google_recaptcha` module and its keys are set.
- **Help / Contact Text**: shown on "Not verified" (empty: company email and phone).

## Call history

Repair > Configuration > Device Verification > Call History: date, serial number, result and visitor
IP of every check. The IMEI is never stored. History older than 90 days is deleted automatically.

## Device rules

The lookup (`stock.lot._safex_public_verify`) matches the serial with IMEI 1 or IMEI 2 of the same
serial record, over all SafeX companies, ignoring case and spaces. Only devices sold outside SafeX
are "Genuine"; devices still with SafeX or only moved between SafeX entities are "Not verified".

Creating an RMA still requires the dealer portal login: the page links dealers to `/my/rma/new`.

## Changes

- 18.0.2.0.0: the API key endpoint (`POST /api/safex/v1/verify`), the API keys and their menu were
  removed. The page needs no key. Older history lines from the API keep their results.
- 18.0.2.1.0: the page says "Safex" (small x); the authorised distributor is shown with its
  country, e.g. "Entech Industrial Supplies Trading WLL, Qatar".
