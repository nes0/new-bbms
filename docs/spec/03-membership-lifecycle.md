# 3. Membership lifecycle

## 3.1 Joining

**Registration form** (`/register`, public):

| Field | Rule |
|---|---|
| Given name, family name | required |
| Email | required, valid, unique |
| Password | required, min 8 |
| Phone | required, min 10 chars |
| Address line 1, postcode | required; postcode must be a valid UK postcode |
| Address lines 2–4 | optional |
| Monthly subscription | required, integer pounds, at least the **minimum monthly subscription** setting (02 §2.8; £25, was £20 in legacy) |
| Emergency contact | required |
| Profile photo | optional upload; goes into the **pending approval** queue. **Built** as a next step after joining instead (06 §6.1) |
| Photo private | optional |
| Agree to rules | must be ticked (stores `rules_agreed` timestamp) |
| "I have visited the space" | must be ticked |

Admins can register someone on their behalf; phone and emergency contact become optional and the address is auto-approved.

On submit: user created with `status = setting-up`, `active = false`; an empty profile is created; the member is logged in
(unless an admin created the account) and sent to their account page.

**Next steps shown to a setting-up member:**
0. **Join the Discord server** (added 2026-11-08, 06 §6.14): link their Discord account; BBMS adds them to the
   server. Payment can't be set up until this is done, so nobody becomes active without it.
1. **Set up payment** — either
   - **Direct Debit** (GoCardless redirect flow → mandate). On return: store `mandate_id`, `payment_method = gocardless-variable`, `payment_day = today's day`, then *activate* (§3.4); or
   - **PayPal subscription** (`payment_method = paypal`): for members without a UK bank account; the page says Direct Debit is preferred (PayPal costs the space more). BBMS shows PayPal's subscribe button for their monthly amount; PayPal's first IPN sets the payment day and *activates* them (04 §4.4); or
   - **Pay from credit** (`payment_method = balance`) — only offered if the member has no payment method and is `setting-up`/`leaving`/`left`. Sets `payment_day = today`, then *activate*. A **joining** member (`setting-up`) needs the first month's subscription in their credit already: it's taken at once, so they're never active before the money is there (decided 2026-12-23; before, they were active at once and the charge was taken that night). The page says how much is missing and links to topping up by card or PayPal (instant); a bank transfer or cash arrives when finance records it.
2. **Proof of identity** (`/account/id-documents/`): upload photo ID and proof of address (below).
3. **General induction** (`/account/{id}/induction`): read the member agreement (markdown policy), tick "rules agreed" and "induction completed". Then a `comms` role holder confirms it from `/member_inductions` (sets `inducted_by`).
4. On their first visit, get a free fob (to tap in and use machines). Optional: book equipment inductions, pay for a box, rent a locker.

**Welcome email** is sent the moment status first changes away from `setting-up`.

### Confirming the email address (added 2026-11-09; built)

The spec had overlooked this: legacy stored an `email_verified` flag and emailed a confirmation link, but nothing ever
checked it, and the new site had no step for it. The address is the login and where every email goes, and "Log in with
BBMS" tells Moodle who someone is by it (06 §6.12), so BBMS must know it's really theirs.

- **On joining** the member is emailed a confirmation link (`/account/confirm-email/<token>/`). Following it records
  `email_verified_at`. It works without logging in: the link is the proof. It is the first of a setting-up member's
  next steps, and the account page shows "✓ confirmed" or "not confirmed" with "email me a link" (not more than once a
  minute).
- **The link is a signed token** (nothing stored): the member, the address, what it's for, and when it was made.
  It lasts **7 days**; a link for an address the member has since changed does nothing.
- **Changing the address** (`/account/email/`, new): the member gives the new address **and their password**. A link is
  sent to the **new** address, and the old one is warned that a change was asked for. The login changes only when the
  new address's link is followed, so a typo or someone else's address can't take over an account. The old address is
  then told it was changed. A new address another account uses (compared without regard to case) is refused, at the
  form and again when the link is followed.
- **What needs a confirmed address** (decided 2026-11-09):
  - **Paying:** every page a member uses to start a payment (card, Direct Debit, PayPal, from credit, top-ups,
    setting up or changing how they pay, paying a charge, rejoining) asks them to confirm first. They can still see what
    they owe and their credit. Nightly billing, webhooks and what admins record aren't affected: money already moving
    carries on.
  - **Being signed off** on a machine: the admin won't record someone as trained until their address is confirmed.
  - **Entry:** a key holder's fob doesn't open the front door (reason `email_not_confirmed`); their tap is recorded as
    a visit, like any member who isn't a key holder (05 §5.2).
  - **Moodle:** signing in to "Log in with BBMS" (06 §6.12).
  - ❓ **Not gated, so the trustees can decide:** using a machine they're already trained on, and logging in to BBMS.
- **Admins can withdraw or reinstate it.** On a member's page there's an "Email address confirmed" box (untick to
  withdraw, tick to reinstate), and the member list has actions for the same on many members at once, plus a filter for
  who hasn't confirmed. Every change is written to the audit log with who made it (§3.9). A member whose confirmation
  is withdrawn is told in their notifications, and can confirm again with a link. Changing the address on a member's
  page clears it (unless the admin ticks the box in the same save) and emails the member's new address a link.
- **Existing members are taken as confirmed:** the import marks every member confirmed (08 §8.2), on the assumption
  that their addresses were checked by hand in the past, so **nobody is emailed at cutover** and nobody loses access.
  Legacy's own `email_verified` flag is ignored, as it was never used. An admin withdraws it for any address that turns
  out to be wrong.
- If the mail server is down when someone joins, joining still works; they use "email me a link" once it's back.

### Proof of identity (added 2026-11-07; built)

New members prove who they are with **two documents**: **photo ID** (passport, driving licence) and **proof of
address** (a utility bill or bank statement from the last three months). Until now they emailed these to the
trustees, which leaves copies in mailboxes indefinitely. **BBMS replaces that**: members upload them, a trustee checks
them, and BBMS deletes them. Members are told not to email them.

- **Uploading** (member, `/account/id-documents/`): a scan or photo of each, sent together or one at a time. A new
  upload replaces the waiting one of the same kind, and a member can delete an upload before it's checked.
  - Accepted: PDF, JPEG, PNG, WebP and HEIC (iPhone photos), **recognised from the file's contents**, not its name or
    the browser's claim. Anything else (including HTML, SVG and Office files) is refused.
  - At most **10 MB** each. Uploads are held in memory while the request is handled, never written to a temporary
    file, and an over-size request is refused before it is read.
- **Checking** (`/id-checks/`, anyone with the permission **"Can view and check new members' proofs of identity"**:
  admins have it; give it to the trustees' role): a list of members waiting, oldest first. The trustee opens each
  document in a new tab (HEIC downloads instead, since most browsers can't show it), compares it with the name and
  address given, and records **approved** or **not accepted** with a note (required when not accepted, e.g. "the
  bill is from 2019"). The member's account page then shows the result; when not accepted, they upload again.
- **Shredding:** recording the decision **deletes the documents, whatever the decision**, in the same database
  transaction. What is kept permanently is an **ID check** record: who checked, when, the result, the note and which
  kinds of document were seen. Uploads nobody checks are deleted after **30 days** (a setting; daily job
  `shred_stale_id_documents`). Deleting a member deletes their uploads.
- **Where they're stored:** in the database (one table, `IdDocument`), not in file storage. There is then exactly one
  copy, deleting the row deletes the file, and nothing depends on App Platform's temporary disk or a Spaces bucket.
  The table is **never** shown in the Django admin, **never** migrated and **never** copied to the staging or shadow
  sites (08). Every view of a document and every check is logged (member id and reviewer id, not the content).
  Documents are sent with `Cache-Control: no-store`, so browsers don't keep a copy.
- **Encrypted at rest** (built 2026-11-07). Each document is encrypted before it reaches the database (Fernet from
  the `cryptography` package: AES with an HMAC, so a tampered document won't open), with a key held only in the
  app's environment, `ID_DOCUMENT_KEYS`. Database backups and dumps hold only ciphertext, and the staging and shadow
  sites never get the key. The file name, type and size aren't encrypted. Without a key, production **refuses
  uploads** rather than store a plain copy (`manage.py check --deploy` warns), and a startup check rejects a key
  that isn't valid. When developing, a key is worked out from `SECRET_KEY`.
  - **Changing the key:** put the new key first in `ID_DOCUMENT_KEYS` with the old one after it, deploy, run
    `manage.py rotate_id_document_key`, then remove the old key. A document no key opens shows the trustee a
    message asking them to record it as not accepted and ask the member to send it again.
  - Uploads from before encryption are encrypted by a migration (it stops if there are any and no key is set).
  - "Deleted" still means gone from the live database at once, and gone from backups within their retention period
    (DigitalOcean's backups: 7 days), but a backup copy can't be read without the key. Say so in the privacy
    notice.
- **Decided 2026-11-10:** a member's proof of identity must have been checked and accepted **before they're given
  a key** (05 §5.2): the admin won't tick key holder without it, and the key deposit isn't offered until then. Their
  latest check counts. Nothing else is blocked, and existing key holders keep their keys. **Built.**
- ❓ **For the trustees:** who checks (suggested: trustees); how long
  unchecked uploads are kept (suggested 30 days); whether existing members who emailed documents need re-checking
  (suggested no, but delete the emails).

## 3.2 Statuses

| Status | Access to space | Billed | Meaning |
|---|---|---|---|
| `setting-up` | No | No | Registered, no payment set up yet. |
| `active` | Yes | Yes | Paid up (or within grace period). |
| `payment-warning` | Yes | Yes | **Legacy** — handled by the nightly job but nothing in the current code sets it. ⚠️ Verify; probably drop. |
| `suspended` | **No** (`active = false`) | Charges still outstanding | Payment missed beyond the grace period. |
| `leaving` | Yes, until `subscription_expires` | No new DD | Member (or GoCardless) cancelled; access continues to end of paid period. |
| `on-hold` | — | — | Display only; no logic. ⚠️ Verify; probably drop. |
| `left` | No | No | Former member. Can rejoin (→ `setting-up`). |
| `honorary` | Yes | **Never** | Excluded from billing and all nightly checks. |

Separately, a member can be **banned** (`banned = true`): they can log in but every protected page refuses them.

```
setting-up ──(payment set up)──▶ active ──(cancel DD / mandate cancelled)──▶ leaving ──(expiry passes)──▶ left
                                   │  ▲                                                                  │
                    (expiry < grace cutoff, no newer paid charge)                                       (rejoin)
                                   ▼  │(paid charge found)                                               ▼
                               suspended ──(next run, still unpaid)──▶ left                         setting-up
```

**Emails on transition:** → `payment-warning` (warning email), → `suspended` (suspended email), → `left` (left email, mentions any lockers held, and their box if they paid for one).

## 3.3 Subscription charges

A **subscription charge** is "this member owes this month's subscription, due on this date". It is the link between
billing and the membership expiry date.

Lifecycle: `pending` (created in advance) → `due` (on/after the charge date) → `processing` (payment submitted) → `paid`;
or `cancelled` (member left). In legacy a failed payment sent it back to `due` (so it was billed again every night); in the new system it stays
`processing` while GoCardless retries and becomes `failed` if the retries fail (3.6).

Paying a charge extends `subscription_expires` to **payment date + 1 month** and sets the member `active`.
A charge going to `processing` already extends the expiry to **charge date + 1 month** (Direct Debit takes days to clear),
but **not past an earlier subscription charge that's still unpaid** (since the last paid one): a later month's
Direct Debit on its way doesn't cover an earlier month (added 2026-12-12: legacy kept members who stopped paying
active for months this way).

## 3.4 Activation ("ensure membership active")

Called after payment set-up. Sets `active = true`, `status = active`. Then, if the member has **no outstanding charges**
(pending/due/processing) **and** their expiry is empty or in the past, it creates an immediate charge dated today
(or the 1st of next month if today is after the 28th and payment day is 1):
- for `gocardless-variable`: creates the charge as `due` and immediately bills the mandate;
- otherwise: creates the charge as `due` (billed from credit at the next nightly run).

## 3.5 Grace periods

A member is only suspended when `subscription_expires` is earlier than *today minus the grace period* for their payment method:

| Method | Grace |
|---|---|
| `gocardless-variable` | 10 days |
| `standing-order` | **45 days** (legacy: 6 months) |
| `paypal` | 7 days |
| anything else (`balance`, `cash`, …) | 7 days |

(Legacy also had 14 days for old-style `gocardless`, which is dropped.)

These are **settings** in the new system (02 §2.8), starting with the legacy values (decided 2026-11-07), except the
standing order one: **45 days** (decided 2026-12-23), as members can now switch to a standing order themselves (§3.7)
and six months would let someone stop paying for half a year. 45 days allows for a monthly statement import plus two
weeks. The default applies to a new database (cutover); a site that already has settings keeps its value (the shadow
keeps 183, to match legacy).

## 3.6 Nightly jobs (scheduler)

All times Europe/London. Each must be **idempotent** and must **alert on failure** (legacy used Envoyer heartbeats).

| Time | Job | What it does |
|---|---|---|
| 01:00 | `create-todays-sub-charges` | Also creates a pending **locker rent** charge for each rented locker on the same dates (06 §6.2), for `active`, `honorary` and `suspended` members (a suspended member keeps their locker and pays for it, decided 2026-12-17). For each date from **today+7 back to today**, for every billable member (`active`, not `honorary`) whose `payment_day` equals that date's day, create a `pending` charge if none exists for that date. |
| 01:30 | `bill-members` | Bills subscription and **locker rent** charges together: Direct Debit payers get **one** GoCardless payment per payment day covering both; credit payers have both taken from credit. (1) Every `pending` charge dated today or earlier → `due`. (2) For each `due` charge: **balance** payers — if credit ≥ subscription, record a `subscription` payment from `balance` (marks the charge paid); otherwise, if their backup method is Direct Debit, bill that and email "trying DD", else email "payment failed". **gocardless-variable** payers — create a GoCardless payment for `monthly_subscription`, record it as `pending` against the charge (charge → `processing`). **paypal** payers (new, 04 §4.4) — taken from credit if there's enough (an early PayPal payment goes there); otherwise the charge waits for PayPal's payment, with no email. |
| 02:00 | `calculate-equipment-fees` | Backstop: bill any finished, unbilled equipment sessions (sessions are normally charged when they end; 05 §5.4, §5.6). |
| 06:00 | `check-memberships` | Four passes, in this order (below). |
| 07:00 (new) | `retry_direct_debits` | In "BBMS retries" mode, asks GoCardless to retry failed Direct Debits whose retry day has come. **Built** |
| every 15 min (new) | `process_gocardless_events` | Backstop for webhook events that were stored but not handled. **Built** |
| daily (new) | `shred_stale_id_documents` | Delete proofs of identity nobody has checked within the time limit (§3.1, "Proof of identity"). |
| nightly (new) | `import_payouts` | Import GoCardless and Stripe payouts with their real fees, and match them to bank statement lines (04 §4.9). **Built** |
| nightly (new) | `sync_discord` | Put each linked member's Discord member / former-member role right, and post welcome messages that failed (06 §6.14). |
| hourly | `fix-equipment-log` | Close stale sessions; merge sessions with gaps ≤ 60 s; mark sessions ≤ 60 s as removed. |
| hourly | `calculate-proposal-votes` | Tally proposals whose end date has passed. New: `update_proposals` also opens proposals whose voting has started (emails voters, posts on Discord) and posts results (06 §6.3). |
| every 15 min (new) | `check_moodle_completions` | Asks Moodle whether members waiting for sign-off have finished their online course (06 §6.12). **Built** |
| every 15 min (legacy: 10) | `device:check-online` | Notify `acs` role holders when a monitored device's last heartbeat is > 1 hour old (deduplicated per heartbeat). **Built** as `check_devices` (05 §5.5). |

The legacy 03:00 `update-balances` job is not needed: credit is calculated from the ledger on demand (04 §4.7).

**`check-memberships` passes:**
1. **payment-warning** members past expiry: if they have no paid charge, or their paid-until date is more than 2 days before the grace cut-off → **left**.
2. **suspended** members: if a paid charge now covers a later date → **re-activate** to that date; otherwise, once they've
   been suspended for **30 days** (a setting, at least 2 days; decided 2026-11-07, confirmed 2026-12-15) → **left**.
   Legacy marked them left the next morning.
3. **leaving** members (not honorary) past expiry → **left**: they keep access **through** their paid-until day and are
   marked left the morning after (decided 2026-12-23). Legacy marked them left on the morning of that day.
4. **active** members (not honorary) whose expiry is missing or before the grace cut-off: if a paid charge covers a later date → extend; otherwise → **suspended**.

"Paid-until" = the member's most recent **paid** charge's `charge_date` + 1 month.

In the legacy system pass 2 ran the morning after pass 4, so an unpaid member was **suspended for one day and then
marked left**. The new system keeps them suspended (no access, Direct Debit kept) for 30 days first, so a late
payment simply re-activates them **as they were, lockers included**: a locker is only released when the member
leaves (confirmed 2026-12-15).

**Failed Direct Debits** (decided 2026-11-07, provisionally): **never re-billed nightly** (legacy put the charge back
to `due`, so it was billed again at every 01:30 run). How retries happen is an **admin setting**:
- **"Let GoCardless retry"**: for accounts with GoCardless's automatic retries (Success+). BBMS waits: while GoCardless
  says it will retry, the charge stays `processing`.
- **"BBMS retries"** (the **default**, since the space probably doesn't have Success+): BBMS asks GoCardless to retry
  the **same** payment (GoCardless's "retry a payment" action) after a set number of days, up to a set number of
  times (settings; suggested **once, after 5 days**). It only retries failures worth retrying (for example not enough
  money in the account), never a cancelled mandate.
- In both modes the member is emailed after the first failure. When a payment has **finally** failed, the charge
  becomes `failed`, the member is emailed, and the grace period and suspension rules apply. The member can pay it from
  their account page (credit, card or a one-off Direct Debit), or an admin can retry it.
- ⚠️ Verify the GoCardless account allows the "retry a payment" action, and any limits on how often a payment may be
  retried.

**"Becomes left" side effects:** locker rentals end (the storage team is told to clear and release their lockers, and to look for their labelled box if they paid for one), `active = false`, `status = left`, `payment_day` cleared, all pending/due charges cancelled, left email sent.

### Subscriptions and billing: build status (2026-11-07)

Built in `apps/billing` (charges, GoCardless, the jobs) with the member's pages at `/account/payment/`. Choices made
while building (change them in the code if the trustees decide otherwise):

- **One charge table for subscriptions and locker rent** (`Charge`, with a `kind`), so a Direct Debit payer's
  subscription and rent go in **one GoCardless payment**, with one ledger row per charge sharing its payment id.
- **The amount is taken when a charge is billed**, not when it's created a week ahead, so a new monthly amount
  applies to the next charge not yet billed.
- **Activation** (§3.4) as specified: a joining credit payer's first charge is taken from their credit at once (they
  can't choose credit without enough, §3.1); a Direct Debit payer's is billed at once.
- **Credit payers** without enough credit are emailed once per charge, and it's tried again each night. With a
  mandate, Direct Debit is their backup (a credit payer with a mandate *is* the "secondary method").
- **Failed Direct Debits:** in "BBMS retries" mode, only `insufficient_funds` and `refer_to_payer` are retried
  (once, after 5 days, by default; other causes are final). While a retry is due, the charge stays `processing` and
  the paid-until date stays where it was; when it finally fails, the paid-until date goes back to the last paid
  charge + 1 month, or the failure date. The member is emailed each time it fails. A charge-back marks the charge
  failed too.
- **Mandate cancelled, failed or expired** (webhook): a Direct Debit payer starts leaving; a credit payer just loses
  the backup. `mandates.replaced` (the member's bank changed) moves them to the new mandate. The same when GoCardless
  **refuses a payment because the mandate is no longer usable** (error `mandate_is_inactive`), rather than trying
  again every night with no one told (added 2026-12-26: legacy logs the error, records nothing, and leaves the charge
  due, found on the shadow site). The member's email says their Direct Debit has ended, not that they're leaving.
- **Suspended members with no recorded suspension date** (imported ones) get today's date, so the 30 days start
  from the first check after cutover rather than marking them left at once.
- **Leaving** (the member's "Leave", or a cancelled mandate) cancels the mandate at GoCardless and charges not yet
  billed. Locker rent isn't charged while leaving (it is while suspended, 2026-12-17); lockers are released when they become `left`.
- **Becoming left** ends locker rentals, cancels charges not yet billed, clears the payment day, and emails the member
  and (if they had lockers or a paid box) the `storage` role.
- **Honorary** members are never charged a subscription or suspended, but pay locker rent.
- Direct Debit set-up uses GoCardless's **billing request flow** (its current hosted pages; the older "redirect
  flow" is the same idea). If the member doesn't come back to BBMS, the `billing_requests.fulfilled` webhook
  finishes the set-up. A new mandate replaces (and cancels) an old one.
- **Emails** (plain text, `templates/billing/emails/`): welcome, credit too low, trying Direct Debit, Direct Debit
  failed, suspended, leaving, left, and to the storage team. Dry runs send none.
- Admins: charges (read-only, with "retry the failed Direct Debit" and "cancel"), GoCardless events (with "try failed
  events again"), Direct Debit set-ups, and billing fields on the member's page. A subscription paid in cash is
  recorded with "Record a payment" and pays the oldest unpaid charge (or one dated today).

Card payments (Stripe) are built (04 §4.3): a due or failed charge can be paid by card from `/account/payment/`.
PayPal subscriptions are built (04 §4.4), with PayPal payers billed as above.

Standing orders are matched by the bank statement import (04 §4.6, built 2026-11-08).

Heartbeat alerts are built for the four billing jobs (`create_charges`, `bill_members`, `check_memberships`,
`retry_direct_debits`; built 2026-11-08). Each scheduled run pings its own URL at a monitoring service (start, then
success or fail), so a night where the job didn't run, failed or never finished alerts a named person. Choices made:
a run by hand with `--date` or `--dry-run` doesn't ping; a ping that can't be sent never stops billing; pings carry
only the job's counts and the kind of error, never a member's details. Setup is in `docs/deployment.md` §6.6.

Self-service locker renting, with its first pro-rata payment, is built (06 §6.2, 2026-11-08).

Still to build: shadow-site comparisons (08), and heartbeat alerts for the other jobs.

## 3.7 Changing a subscription

- **Amount** (member): only if method is `gocardless-variable`, `balance` or `paypal` (a PayPal payer gets a new subscribe button and cancels the old subscription at PayPal; 04 §4.4). Minimum is a setting (02 §2.8: **£25**, decided 2026-11-07; legacy £20; admins may go down to £5). Applies from the next charge. Raising the minimum doesn't change what existing members pay: a member below it keeps their amount until they change it, and must then choose at least the new minimum.
- **Method** (member): **any method to any method** (decided 2026-12-22): Direct Debit, credit, PayPal, standing order and cash. Switching to Direct Debit needs a mandate (set one up, or use one kept from before); to PayPal, a subscription started at PayPal (it takes effect with PayPal's sign-up notification). A mandate is **kept** when a member switches away from Direct Debit: a credit payer's **backup**, otherwise unused until they switch back; if a PayPal subscription is cancelled at PayPal and they start leaving, a kept mandate is cancelled too. BBMS can't cancel a PayPal subscription or a standing order, so a member switching away from one is asked to. The page shows the space's bank details (Settings) and a reference for a standing order. Joining members still choose Direct Debit, PayPal or credit.
- **One rule for paying** (decided 2026-12-22): Direct Debit payers' charges (subscription and locker rent) are collected by GoCardless. **Everyone else's money goes into their credit**, whichever way it comes (PayPal subscription payments, standing orders from the bank statement, cash or card top-ups), and their charges are paid from credit: as the money arrives, oldest first and the subscription before rent on the same day, stopping at the first one it can't cover; and on their payment day by the nightly billing. A charge paid as money arrives counts as paid on the day the money arrived (a standing order: the bank date). If the money doesn't cover what's waiting, the member is emailed once. A refund or reversal of money that paid charges this way undoes them (latest first, as far as the member's credit is now below £0; 04 §4.4).
- **Method/day** (admin): any method and payment day 1–28.
- **Migrate old DD**: not rebuilt. Any member still on an old-style `gocardless` subscription is moved to a variable mandate before cutover (08).

## 3.8 Leaving and rejoining

- **Member cancels Direct Debit**: mandate cancelled at GoCardless; `mandate_id` and method cleared; status → `leaving`;
  pending/due charges cancelled. Access continues until `subscription_expires`, that day included; the next 06:00 job marks them `left`.
  For a Direct Debit payer, `subscription_expires` is brought back to at most the end of the month they paid for,
  counted from the **charge date** (the payment day), **plus 7 days** for a Direct Debit to arrive
  (`DIRECT_DEBIT_ARRIVAL_DAYS`; GoCardless confirms 3-4 working days later, about a week over weekends and bank
  holidays). It's only ever moved earlier, so a payment that arrived within the week keeps a month from the day it
  arrived (§3.3), as legacy does; one that arrived weeks late (a retry) gives at most the week. A Direct Debit still on
  its way keeps its month. The legacy import gives leaving members the same date (08 §8.2). Not for other payers,
  whose standing orders or cash aren't always recorded against charges (decided 2026-12-21; the 7 days 2026-12-25,
  after the shadow showed legacy giving a member a month from the day their payment arrived).
- **Mandate cancelled at GoCardless** (bank, or member via their bank) → webhook → same as above.
- **"Leave" button**: a `setting-up` account is **deleted outright**; anyone else → `leaving`. A PayPal payer is told to cancel the subscription at PayPal (BBMS can't).
- **PayPal subscription cancelled or ended** (IPN `subscr_cancel` / `subscr_eot`) while the member still pays by PayPal → `leaving` (04 §4.4).
- **Rejoin** (a `left` member): status → `setting-up`, then the normal payment set-up flow.

### The member's account page: build status (2026-11-07)

Built (`/account/`): membership status, monthly amount, credit (linked to the credit page, 04 §4.7), fobs, machines
trained on, what the front door does for them (from the door rules, 05 §5.2), proof-of-identity status and, for a
`setting-up` member, the next steps. A member can:
- **edit their details**: name, phone (at least 10 characters) and emergency contact, all required. The **email
  address** is the login: they change it themselves from `/account/email/`, once the new address is confirmed (§3.1);
- **change their address**: the new one waits for a trustee and the old one stays current until then (02 §2.3). A
  second change replaces a waiting one. Trustees approve or decline in the admin ("Addresses", filtered to "not
  approved"); approving deletes the out-of-date addresses;
- **change the monthly amount** (§3.7, at least the minimum setting, £25). Until billing exists this only stores
  the amount;
- **change their password** (Django's page, in the site's style);
- **leave, if still `setting-up`**: the account is deleted with its address, uploads and ID checks. If anything that
  must be kept refers to it (a payment, a fob), it isn't deleted and the member is asked to contact the trustees.

Since the subscriptions work: payment method and day, "paid until", the charges list (on `/account/payment/`), the
"method" change, leaving for current members (cancel the Direct Debit → `leaving`) and rejoining. Members paying by
standing order or cash ask a trustee to change their amount. The profile and photo are built (06 §6.1). Waiting
for other apps: the general induction step (05 §5.9). Members are told in their notifications when an address change is approved or declined (06 §6.5).

## 3.9 Admin member controls

From the member's account page, admins can:
- toggle **trusted** (sends "you are now trusted" email + in-app notification), **key holder**, **induction completed**, **photo on wall**;
- **approve/decline** a pending photo (declining emails the member) and a pending address change;
- change payment method & day; record cash payments and cash withdrawals from credit; record manual payments;
- edit any field (bypassing phone/emergency-contact requirements);
- see a "trusted members missing photos" report (`/account/trusted_missing_photos`).

All changes to `trusted`, `key_holder`, `induction_completed` (and, built later, whether the email address is confirmed) are written to the **audit log**.

### Admin member controls: build status (2026-11-08)

Built, in the Django admin's member page:
- the **audit log** (`MemberChange`): changes to trusted, key holder, induction completed, who confirmed the
  induction, the two photo flags and banned, with who and when, wherever they're made (admin, the induction pages).
  Shown at the bottom of the member's page and as its own read-only list; the legacy `audit_log` is imported;
- making someone **trusted** emails them; **key holder** can only be ticked for a trusted member whose general
  induction is confirmed (05 §5.2, §5.9);
- the **photo approved** and **photo on wall** flags; a **"Photo: trusted, with no photo"** filter on the members
  list is the "trusted members missing photos" report;
- ticking **approved** on a waiting address makes it the member's address (the old one is deleted); deleting it
  declines it;
- shortcuts to **record a payment** for the member (the member is filled in), their payments and their audit log.

Approving and declining an uploaded photo (and its email) are built with the profiles app (06 §6.1).
The in-app "trusted" notification, and telling a member their address change was approved or declined, are built (06 §6.5).
