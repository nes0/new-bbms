# 5. Access control, equipment and inductions

## 5.1 Key fobs

- Admin issues a fob to a member by entering its RFID tag id: **unique, 8–12 characters**.
- **Who gets a fob** (decided 2026-11-07): **every new member, free, on their first visit** after joining. Before
  they're a keyholder, the fob lets them **tap in at the door** to record their visit (5.2) and use the machines
  they're trained on (5.3), for example during supervised sessions. Supervision is a matter of space policy;
  BBMS doesn't enforce it. **Who may issue fobs** (decided 2026-11-07): today only trustees, at the same time as
  keys; kept as a permission so it can be given to a role later. A member must be **active** to get a fob.
  A **replacement for a lost fob is free too** (decided 2026-11-07).
- **24-hour access needs a physical key**, with a **£15 key deposit** (a setting; the legacy `door-key` deposit).
  See 5.2.
- A member may hold up to **2** active fobs (legacy limit; a setting).
- **New:** the space has a fob reader with a screen that can show a fob's id in **raw (hex)** or **decimal** form.
  When issuing a fob, the admin reads it in hex mode, so BBMS records the vendor prefix as well as the card number
  and nothing has to be guessed. If that reader works as a USB keyboard, the admin can simply tap the fob into the
  issue form.
- **Tag format (confirmed 2026-11-05 with a real fob):** for example (a made-up fob; real members' fob numbers are
  never used as examples) `700012d68733` = vendor prefix `70` + card number `0012D687` (decimal **0001234567**, as
  printed on a fob) + checksum `33` (XOR of the five bytes `70 00 12 D6 87`). So BBMS can
  derive the decimal card number and the checksum from the hex, and the migration can fill in every fob's card number.
- A member may have several active fobs. "Mark lost" deactivates a fob (it is never deleted, so history is kept).
- **Tag lookup tolerance** (devices send ids in different formats). A tag `T` is found by trying, in order:
  1. exact match on an active fob;
  2. `"BB" + T`, truncated to 12 characters (old-style fob ids);
  3. drop the first character of `T` and match fobs whose id *contains* the rest (partial match — new ACS API only).

  ⚠️ Rule 3 can match the wrong fob. **New:** BBMS stores each fob's full tag (when known) and its **card number**
  (unique). A lookup matches the full tag exactly, or, for a 12-hex tag with a valid checksum, its card number. No
  partial matching (see "Enrolling a new fob" below).

### Enrolling a new fob by tapping it on a reader (added 2026-11-07)
- On a member's admin page, next to "add fob", a **"Tap new fob on the door reader"** button opens an **enrolment
  window** (60 seconds, a setting) on a chosen reader (the front door by default; any reader can be used). Anyone who
  may issue fobs can use it (5.1).
- The **first tap of a fob that BBMS doesn't know**, on that reader, during the window, is captured. The admin page
  (which refreshes itself) shows the captured **card number** and, if the reader sent it, the full hex id. The admin
  checks it against the number printed on the fob and confirms; only then is the fob added to the member.
  Cancelling, or letting the window run out, captures nothing.
- **With today's door firmware (v1):** an unknown fob makes the door send up to 13 lookups with different guessed
  vendor prefixes. BBMS takes the card number from the first (it's the same in every guess), ignores the rest, and
  answers with a refusal, so the door stays shut and nothing is cached. The vendor prefix isn't known for fobs
  enrolled this way, so **v1 lookups also match on card number** (the 8 hex digits after the prefix, with a valid
  checksum), not only on the full tag. The door's first guess then matches, and the 13-prefix loop no longer
  happens for these fobs. Card numbers must be unique (5.1).
- **v2:** during an enrolment window the reader's `POST access` reply is `allowed: false, reason: "enrolled"`, with the
  member's name, so its screen can show "Fob registered".
- Only one enrolment window per reader at a time. Known fobs tapped during the window are handled normally. Each
  enrolment is audit-logged (who opened it, which reader, what was captured, who confirmed).
- Typing the id (or reading it on the reader with a screen) stays available.

**Build status (2026-11-07):** built in `apps/access/fobs.py` (the rules), the admin (`Issue a fob` and `Tap new fob
on a reader` on a member's page; the enrolment log at Access › Fob enrolments) and the v1/v2 tap handlers. Choices made:
- **Who may issue:** anyone with the permission "access | key fob | Can add key fob": trustees (admins) today. To let
  a role issue fobs later, give its group that permission (its members also need "staff" to use the admin). Marking
  lost and reactivating need "Can change key fob".
- **Only active members** get a fob (status active or honorary, not banned). Members setting up, leaving, suspended
  or left are refused; a new member gets theirs once their membership is active.
- Typed ids: the full 12-hex tag (the checksum is checked, and a typo names the expected checksum) or the decimal
  number printed on the fob. No other formats; legacy `BB…` ids are only kept for imported fobs.
- A tag or card number belongs to one fob for ever, lost ones included. A lost fob that turns up is **reactivated**
  (admin action "Found again"), subject to the 2-fob limit, not issued again.
- A lost fob tapped during an enrolment window isn't captured.
- Every reader can be used for enrolment, including v1 machine readers (the tap is refused as usual: 404).
- The v1 door's reply during a window is unchanged (404), so the door stays shut and caches nothing.
- Replacement fobs are free: BBMS records no charge.

## 5.2 Who may open the door

A fob opens the main door only if its member is **all** of:
1. `active` (has access to the space);
2. `trusted`;
3. `key_holder`;
4. has had their **general induction confirmed** (5.9; decided 2026-11-08, new: legacy didn't check it);
5. has an **approved online photo** *or* a **photo on the wall**.

**Becoming a keyholder** (24-hour, unsupervised access): an admin grants key holder to a member who is trusted, has
had their general induction confirmed, has had their **proof of identity checked** (03 §3.1, decided 2026-11-10),
has an approved photo (or photo on the wall), has a fob, and has paid the **£15 key deposit**, and records the
physical
key issued to them (date, and key number if keys are numbered; returned date when it comes back).
❓ Is the key deposit refunded (to credit) when the key is returned? Suggested: yes; it's kept if the key is lost.

**Email (2026-11-09):** a key holder whose email address isn't confirmed (03 §3.1) is refused with reason
`email_not_confirmed`, and their tap is recorded as a visit. It's checked before the general induction.

**Built (2026-11-08):** the admin won't tick key holder for a member who isn't trusted or whose general induction
isn't confirmed (existing key holders can still be edited); the key deposit is offered on the Pay page only once both
are done; and the door doesn't open for a key holder without a confirmed induction (reason `no_induction`: their tap
is recorded as a check-in, and the account page tells them why). ⚠️ **Before cutover:** key holders whose induction
legacy never confirmed lose 24-hour access; the legacy import lists how many. Trustees to decide: confirm them in
bulk, or ask each to do the induction.

**Built (2026-11-10):** the admin also won't tick key holder until a trustee has accepted the member's proof of
identity (their latest ID check), and the key deposit is offered on the Pay page only then. The door doesn't check
it, so existing key holders (including those imported from legacy) keep their access. The "you're now trusted"
email says what a key still needs.

**Non-keyholders tap in at the door** (decided 2026-11-07). The door doesn't open for them, but BBMS records the tap
as a **visit**, so the space can track footfall and members build up attendance towards trusted status (5.10).
- **v1 (today's door firmware):** BBMS still answers with a **4xx refusal**, so the door stays shut and the fob isn't
  cached, but when the tag matches an active fob of a current member BBMS logs it as a **check-in**, not a refusal.
  The door's wrong-prefix attempts (404, no matching fob) aren't logged. No firmware change is needed. The member
  sees the door's normal "refused" behaviour and no Discord post is made.
- **v2:** `POST access` from an entry device returns `allowed: false`, `reason: "checked_in"` (or `"not_keyholder"`
  for a member who isn't current), so new firmware can show "checked in" instead of "refused". The door's
  `allowed-fobs` list holds keyholders only.
- The legacy system already logs these taps as 402 "Not a keyholder" refusals, so migrated access logs give
  **historical** attendance (08).

Refusals are written to the access log with response 402 and a reason message ("Not a member", "Not a keyholder",
"Member not trusted"; new: no confirmed general induction, no photo). Successful entries are logged as `main-door` activity.

❓ Trustees: legacy checks the `active` flag, not `status`. A `leaving` member keeps `active = true` until expiry
(correct). Proposal: express the rule as an explicit list of statuses: `active`, `leaving`, `payment-warning`, `honorary`.

(The legacy emergency key-safe PIN feature is defunct and is not rebuilt.)

### Exit reader (added 2026-11-07)
- A second reader by the door logs members **leaving**. Tapping out is a **courtesy**, never required; it makes the
  live occupancy count (06 §6.7) more reliable.
- Devices have a **role**: `entry` (the front door), `exit`, or `equipment`. An exit reader never opens anything.
- **v2:** `POST access` from an exit reader replies `allowed: true, reason: "checked_out"`, and BBMS logs an **exit**
  for the member. It's accepted for any current member with an active fob, keyholder or not.
- **v1:** today's door firmware opens its relay on any 2xx reply. An exit reader running that firmware gets a 2xx
  (so a member sees the success signal), which is harmless only if its relay isn't wired to a lock. Prefer v2
  firmware for the exit reader.
- An exit tap counts as fob activity for attendance (5.10), like any other tap.
- Entry and exit readers' `access` replies include **`in_space`**: how many are in the space after the tap, so the
  reader can show "Bye Kim K. · 3 still in". Built 2026-11-09.

### Occupancy screen (added 2026-11-09; built)

A reader by the door (the exit reader, or a dedicated display node with the `exit` role) can show who's in the space
now, with photos. It's the same best estimate as the "Who's in" page (06 §6.7).

- **`GET occupancy`** (entry and exit readers; machine readers get `409 wrong_device_role`):
  `{"in_space": 3, "as_of": <unix>, "version": "<8 hex>", "people": [{"id": 12, "name": "Kim K.", "since": <unix>,
  "using": ["Red laser"], "photo": "<8 hex>"}]}`, most recent arrival first. `since` is the entry tap, or `null` for
  someone only known from a machine they're using; `using` names the machines they're using now; `photo` is the
  photo's version, or `null` when there's no photo to show. An `ETag` (the version) and `If-None-Match` give `304`
  while nothing on the screen would change, so a display can poll every 30–60 seconds cheaply.
- **`GET photos/{id}`**: that member's photo as a square, `?size=` 16–200 px (64 by default) and `?format=`
  `rgb565` (default), `png` or `jpeg`. `rgb565` is 4 header bytes (width, height: 16-bit little-endian) then each
  pixel as a 16-bit little-endian RGB565 value, row by row from the top left (8,196 bytes at 64 px). JPEG is
  baseline. The `ETag` changes only when the member's photo changes (`"<photo version>-<size>-<format>"`), so a
  display can keep photos and fetch each once. `404 no_photo` unless the member is **in the space now** and their
  photo may be shown, so a device key can't be used to collect every member's photo.
- **Privacy:** the screen is in the space, where visitors can see it, so it shows what a visitor may see. A member
  with a **private profile** is counted but listed with `id`, `name` and `photo` all `null` (show "a member"). A
  member who chose **"only members see my photo"** is listed by name without a photo. Only approved photos are used.
  Names are `display_name`, like everything else a device shows; the open question on what devices may show (above)
  applies here too.
- **Trying it:** `/dev/fake-exit/` is a pretend exit node with a portrait screen that uses these endpoints, with
  demo data from `manage.py create_demo_exit` (09 §9.8).

## 5.3 Who may use a machine

A fob starts a session on a machine (identified by device id = equipment `slug`) only if:
1. the member is `active`;
2. the device id matches a piece of equipment;
3. if the equipment `requires_induction`: the member has a **paid** induction for it **with a trained date**;
   **and**, if the equipment has a Moodle course, BBMS has recorded the member as having **completed** it (06 §6.12);
4. the member's credit + £5 is **greater than zero** (i.e. credit > −£5).

Starting a session on a machine **closes any other open session on that machine** first.

## 5.4 Device API

New access-control firmware is planned, so the device API is being **redesigned now** (v2, below). Until every device
runs the new firmware, BBMS must also serve the **v1** endpoints that today's devices use, unchanged.

### v1: compatibility API (keep until the current devices are replaced)

Each device (`acs_nodes`) has an **API key** sent in the `ApiKey` header. All endpoints below require a valid key.

| Method & path | Purpose | Request | Response |
|---|---|---|---|
| `GET /acs/test` | Connectivity check | — | `["OK"]` |
| `POST /acs/node/boot` | Device booted | — | 200; updates `last_boot` |
| `POST /acs/node/heartbeat` | Still alive | — | 200; updates `last_heartbeat` |
| `GET /acs/status/{tagId}` | Who is this fob? | — | `{user: {id, name, status, active, key_holder, cash_balance, profile_private}}` |
| `POST /acs/activity` | Fob presented | `tagId`, `device`, `occurredAt` (unix time, optional) | **201** `{activityId, user:{…}}`; on refusal a 4xx. If the node is an **entry device** → door rules (5.2) + door activity logged. Otherwise → machine rules (5.3) + new usage session, `activityId` = session id. |
| `PUT /acs/activity/{id}` | Session still running | `tagId` | 200; updates `last_update` |
| `DELETE /acs/activity/{id}` | Session ended | `tagId` | 204; sets `finished`. 400 if already finished. |

- Keep these URLs and response shapes **exactly**. Confirmed for the front door (see "Front door controller" below,
  and the compatibility suite in `tests/door_compat/`). The only equipment with a working fob reader today is the **red (Trotec) laser** (confirmed by the trustees, 2026-11-06). ⚠️ Verify which of these endpoints it uses (its firmware, or the server logs).
- **Retired** (decided 2026-11-05, not rebuilt): `POST /access-control/main-door`, `/access-control/status`,
  `/access-control/device`, `POST /acs` (multiplexed endpoint and its queued commands), `POST /acs/spark`.
  Confirmed 2026-11-06: no printer-charging or CCTV device is still sending to BBMS.

### v2: API for the new firmware (proposal for the firmware team)

Goals: no vendor-prefix guessing, fast revocation, proper records of offline entries, remote cache control, and a
clear rule for "BBMS answered" versus "BBMS couldn't answer".

**Conventions**
- Base path `/api/devices/v2/`, HTTPS only, JSON. Auth: `Authorization: Bearer <device key>` (one key per device, rotatable by `acs` role holders).
- **The HTTP status describes the transport, the body describes the decision.** A decision (allowed *or* refused) is
  always `200` with `"allowed": true|false` and a machine-readable `reason`. Anything that isn't a `200` with a valid
  body means "BBMS couldn't decide": the device falls back to its cache. That keeps a refusal and a failure apart.
- Fobs are identified by the **card number exactly as the reader gives it** (`"card": "0012345601"`). BBMS resolves
  it, so devices need no vendor-prefix list. BBMS stores each fob's card number separately, and refuses to issue a
  second fob with the same card number.

| Method & path | Purpose |
|---|---|
| `POST check-in` | Boot and heartbeat in one. Body: `{event, firmware_version, cache_version}`, where `event` is `boot` or `heartbeat`. Response: `{server_time, heartbeat_seconds, cache_version, commands: [...]}`. Commands include `refresh_cache`, `purge_cache`, `reboot`, `disable`, `enable`. |
| `GET allowed-fobs` | The full list this device may let in offline: `[{card, display_name}]`, with an `ETag`. Devices send `If-None-Match` and get `304` when nothing changed. Door: current keyholders. Equipment: members trained on it. |
| `POST access` | A fob was presented: `{card}`. Response: `{allowed, reason, display_name, session_id?}`. `reason` is one of `ok`, `checked_in` (door: visit recorded, door stays shut), `unknown_fob`, `fob_lost`, `not_member`, `not_keyholder`, `no_induction`, `no_photo`, `not_trained`, `course_incomplete` (Moodle course not completed, 06 §6.12), `in_use` (another member is tapped in), `out_of_order`, `enrolled` (fob captured during an enrolment window), `checked_out` (exit reader), `insufficient_credit`, `device_disabled`. For equipment, `allowed` starts a usage session. |
| `POST sessions/{id}/heartbeat`, `POST sessions/{id}/end` | Equipment usage sessions (as v1 `PUT`/`DELETE /acs/activity/{id}`). Built choices (09 §9.5): both are idempotent. Heartbeat on a finished session answers `200 {open: false, ...}` rather than v1's 400; ending twice returns the same summary with `already_ended: true` and never recomputes the fee. A tap at `access` by the member who already has the open session returns it again with `resumed: true`. |
| `GET firmware/manifest`, `GET firmware/files/{sha256}` | Firmware updates over the network (built 2026-11-14). An admin uploads a release and chooses the readers to run it (*Access > Firmware releases*). Check-in then carries `firmware: {version}`; a reader running something else fetches the manifest (`[{path, size, sha256}]`), downloads the files that differ, and restarts into them when nobody is using it. It keeps its old firmware until the new one has checked in, goes back by itself otherwise, and reports why in check-in's `firmware_update`. The device list shows each reader's running version and whether it is up to date, waiting or failed. Details: `docs/device-api-v2.md`. |
| `POST offline-events` | Upload a batch of decisions the device made while BBMS was unreachable: `[{card, occurred_at, allowed, type}]`. BBMS records them in the access log as offline entries, at the time they happened. |
| `POST meter` | Equipment readers: motor-on seconds since the last report, with an increasing `seq` (see below). |
| `POST machine-status` | Equipment readers: a tapped-in member reports the machine out of order or fixed (see below). |
| `GET qr` | Any device: a QR code linking to the device's page on BBMS, in a raw format for a microcontroller (see below). Built 2026-11-07. |
| `GET occupancy`, `GET photos/{id}` | Entry and exit readers: who's in the space now, and their photos, for a screen by the door (see "Occupancy screen" below). Built 2026-11-09. |

**QR code for the device's screen** (added 2026-11-07; built): `GET /api/devices/v2/qr` returns a QR code for a
short link (`https://bbms.buildbrighton.com/d/<device-id>`). A machine's reader's link redirects to the machine's
page (`/equipment/<slug>/`, changed 2026-12-07); any other device's to `/devices/<device-id>/`. Members are asked to
log in first. The code is the same either way, so readers needn't fetch a new one. Kept short so the code stays small: a typical one is
29 × 29 modules.
- **Raw format** (default, `application/octet-stream`): byte 0 is N, the modules per side; then N rows, top to
  bottom, each `ceil(N / 8)` bytes, most significant bit = leftmost module, 1 = dark, spare bits 0. Total
  `1 + N × ceil(N / 8)` bytes (117 for 29 × 29). No quiet zone is included: the device leaves at least 4 light
  modules around it. Error correction level M.
- `?format=json` gives `{url, size, row_bytes, rows: [hex strings]}` for debugging.
- An `ETag` header changes only when the link changes; devices send `If-None-Match` and get `304 Not Modified`, so
  they can fetch it once and keep it. The link is also sent in an `X-QR-URL` header.
- Authenticated like the rest of v2 (`Authorization: Bearer <key>`); the v1 `ApiKey` header also works.

**Revocation:** when a fob is marked lost, or a member stops being allowed on a device (left, suspended, keyholder
removed, training revoked), that device's `cache_version` changes. The version is a **hash** (the first 8 hex
characters of SHA-256 over the sorted cards and names), computed on demand rather than a stored counter, so it
changes by itself whenever the list does. The device sees it at its next check-in (which adds `refresh_cache` to
`commands` when the version it reports differs) and re-fetches `allowed-fobs`. The heartbeat interval is set by the server (proposed: 5 minutes), so revocations reach
devices within minutes, and caches no longer hold fobs forever.

❓ For the firmware team and trustees:
- **Equipment offline policy**: credit can't be checked offline. Should trained members be allowed to use machines
  offline, with fees billed later from the uploaded events?
- **Display name**: what the device may show or announce (see Discord, below).
- **Card numbers**: readers that give the raw hex id (like the reader with a screen in the space) give the vendor
  prefix too, so `access` should accept **either** the decimal card number or the full hex tag. Firmware should
  prefer hex where the reader offers it. ⚠️ Confirm which formats the new door and equipment readers give.

### v2 for equipment readers (decided 2026-11-07)

The one machine reader in use today (on the red Trotec laser) has a screen showing the member's name and balance.
With new firmware it should show a **live** balance, show the **hourly rate before anyone taps in**, use
**tap to start, tap again to finish** (plus an **end button** for forgotten tap-outs), keep an **hour meter** of
the machine's motor-on time, and have a **second button** to report the machine **out of order** or **fixed**.

**Machine status feed.** The `check-in` response for an equipment device also carries the machine's details:
`{name, hourly_rate (pence), minimum_minutes, status: working | out_of_order, status_note, status_since,
in_use_by (display name, or null), session_id, meter: {mode: "current" | "session", current_threshold_amps}}`, plus a `config_version` so the device knows when to refresh
(it's also refreshed in every tap response). When idle, the screen shows the machine name, its hourly rate, and,
if it's out of order, that status and note.

**Sessions:**
- **First tap** (`POST access`): if allowed, a session starts. The response includes the member's display name,
  **balance** (pence), the hourly rate and the session id.
- **Same member taps again**: the session ends (`POST sessions/{id}/end` with the card). The response gives the
  duration, the **fee charged** and the **new balance**.
- **End button** (no fob needed): `POST sessions/{id}/end` with `ended_by: "button"`.
- **A different member taps while it's in use**: refused, `reason: "in_use"`, with the current user's display name.
  The current session carries on (decided 2026-11-07).
- **Live balance:** the device sends `POST sessions/{id}/heartbeat` every minute; the response gives the elapsed
  time, the **fee so far** (at least the minimum charge) and the **live balance** (balance − fee so far). Between
  heartbeats the device can count down locally from the hourly rate.
- **Charging happens when the session ends**, using **session time** (tap in to tap out, rounded up to the 15-minute
  minimum; decided 2026-11-07: not motor-on time). The member's credit changes straight away, so the next tap shows
  the right balance. The nightly 02:00 job (5.6) becomes a backstop for sessions closed by the hourly tidy-up.
  Reclassifying a session as training or testing still refunds the fee.
- **Running out of credit** (decided 2026-11-07): a session is **never stopped** for lack of credit, and the balance
  may go **negative** during it, with no lower limit. The credit check (above −£5, 5.3) applies only when a session
  starts. The screen shows the live balance, including when it's negative.
- **Forgotten tap-outs** (decided 2026-11-07): an **admin option per machine**, off unless an admin turns it on,
  and only available for machines metered by **current draw** (it needs to know the motor has stopped).
  When on, if the hour meter shows the motor has been off for the set number of minutes (suggested 30), BBMS ends
  the session at the last moment the motor was running.

**Hour meter:**
- **How each machine is metered is an admin option** (decided 2026-11-07), because some machines' running state can't
  be detected reliably from their current draw:
    - **Current draw** (`mode: "current"`): the reader measures the current in the machine's mains feed and counts time
      when it's **above a threshold**. The threshold (in amps) is set per machine in the admin panel and sent to the
      reader in the check-in reply (`meter.current_threshold_amps`); changing it bumps `config_version`, so readers
      pick it up within one check-in.
    - **Live current, for choosing the threshold** (built 2026-11-14): on a machine's *Live current* admin page an
      admin switches reporting on for 15 minutes (it stops by itself; *Keep going* restarts the 15 minutes). The
      machine object then says `meter.report_current: true`, and the reader sends its once-a-second readings every
      2 seconds (`POST current`) and shows the reading on its screen. The page draws the last 5 minutes against the
      threshold, shows the lowest and highest of the last minute, and saves a new threshold. It works in either mode,
      so a threshold can be chosen before a machine is switched to current draw. Readings are kept for a day.
    - **Sounder tuning** (built 2026-12-31, a commissioning step beside the threshold): the reader's piezo
      sounder has an inductor in series whose resonance varies with the parts (about 2.9 to 3.9 kHz), so each
      reader's loudest note is found by ear. On a machine's *Sounder tuning* admin page an admin starts tuning;
      the machine object says `sounder.tuning: true` and the reader calls `POST sounder` every 2 seconds, playing
      whatever it's sent each time `play_id` changes. The page has the note (number and slider, 10 Hz steps), the
      volume (slider, shown in dB), the pattern (fob read, switching on, off, or all three), **Play**, a **Sweep**
      run by the page (the next note once the reader reports the last played; *Stop at this note* goes back to the
      note last played), **Save** and **Cancel**, and shows what the reader last played and when it last asked.
      Changing the note or volume plays it. Tuning ends on Save or Cancel, or after 15 minutes with no change.
      The saved note and volume (`machine.sounder`, defaults 2880 Hz and 100%) are kept on the machine, can also be
      typed on its page, and bump `config_version`. Firmware: `docs/device-api-v2.md`.
    - **Tapped-in time** (`mode: "session"`): running time is the time a member is tapped in. The reader doesn't
      need a current sensor and doesn't send meter readings; BBMS works it out from session start and end times.
- In current mode the reader reports `POST meter` with `{active_seconds (since its last report), seq (a counter
  that only goes up), session_id?}`. BBMS ignores repeated `seq` values, so a device can safely resend after an
  outage or reboot and lose nothing. Readings sent for a machine in session mode are ignored.
- BBMS keeps each machine's **total running hours**, running hours per month, and **hours since its last service**:
  the machine's team records a service (date and note), which resets that count. Each session also records its
  motor-on time, for statistics.
- **Service reminders** (decided 2026-11-07, nice to have): an admin can set a **service interval** per machine, in
  running hours. When hours since the last service reach it, the machine's team is notified.

**Out-of-order button:**
- A tapped-in member presses it to report the machine **out of order**, or, if it already is, **fixed**:
  `POST machine-status` with `{status, session_id}`. BBMS records who and when, notifies the machine's team (its
  managing role), and shows it on the equipment page, where the member can add a note. The team can also change the
  status on the equipment page.
- While a machine is out of order, ordinary members' taps are refused (`reason: "out_of_order"`). Members of the
  machine's team and admins can still tap in to test or fix it; their sessions are recorded as **maintenance** and
  not charged, and they press the button again to mark it fixed (decided 2026-11-07).

**Offline:** the device keeps the last machine status and hourly rate. Sessions it starts and ends while BBMS is
unreachable are uploaded through `offline-events` and charged when they arrive.

The current laser reader uses the v1 API (5.4), so all of this needs the new firmware; until then it carries on as
today. ⚠️ Verify which v1 endpoints it calls.

### Front door controller (confirmed from firmware)

Source: the `BBMSDoorEntry` repository (latest commit 2024-06-22). It's an OpenWrt router running a bash script
(`rfid-lock.bash.sh`), with a USB 125 kHz reader that types the card number as decimal digits. The door relay is driven
from a GPIO and held open for 5 seconds.

**How it talks to BBMS**
- `https://bbms.buildbrighton.com/acs/…` is **hard-coded**, and TLS is verified. The new system must answer on the
  same hostname with a valid certificate (or the script must be changed).
- Headers: `Content-Type: application/json`, `Accept: application/json`, `ApiKey: <key>`.
  The API key, device name and a Discord webhook URL are kept in `/root/keys` on the device (not in the repo).
- `POST /acs/node/boot` at start-up. `POST /acs/node/heartbeat` after **15 minutes** without a fob read (BBMS
  warns after 60). The device ignores the response body, so it **can't receive queued commands**.
- `POST /acs/activity` with a body of `{"tagId": "<12 hex>", "device": "<name>", "occurredAt": "<unix time now>"}`.
  It always sends `occurredAt`, so legacy BBMS marks **every** door entry as `delayed`.
- From the response it uses **only the HTTP status code and `user.name`**.

**How the status code is interpreted, which is safety-critical**

| BBMS response | Device reads it as | Legacy BBMS sends it when |
|---|---|---|
| `2xx` | allowed | entry allowed (`201`) |
| `4xx` | online, **refused**; the fob is removed from the cache | access rules fail (`422`), fob unknown or lost/inactive (`404`), unknown device (`404`), bad API key (`403`) |
| `5xx`, timeout or no connection | **server offline** | any unexpected error |

> **Requirement:** every refusal must return **4xx**. An unexpected error (500) makes the door treat BBMS as offline. The new system needs tests for this.

**Tag ids and vendor prefixes.** The reader gives only the card number in decimal, but BBMS stores the full 12-hex tag:
a 10-hex value (vendor prefix + card number) followed by a 2-hex XOR checksum. For a fob it hasn't seen before, the
script **tries up to 13 hard-coded vendor prefixes in turn** (`5500000000`, `BB00000000`, `1900000000`, …), one
`POST /acs/activity` each, until one gets a 2xx. The list is produced by `scrape.sh`, which logs in as an admin and
scrapes every member's account page.
- The new system must tolerate up to 13 rapid refusals from the door per tap: no lockout, and the wrong-prefix
  attempts shouldn't appear in the access log as real refusals.
- v2 removes the need for this: devices send the card number as read and BBMS resolves it.

**Offline cache behaviour**
- The cache is a file mapping decimal card number → full tag id (`/root/bbms-key-cache`). Fobs are added **only after
  a 2xx**, so this is learn-on-success. Names aren't stored.
- A fob is removed **only when it's presented while BBMS is online and BBMS refuses it (4xx)**.
- "Offline" means "the **previous** request failed".
- A new fob (never seen) can't get in during an outage.

**Requirements for the new system (until this door is replaced by v2 firmware)**
- Serve the v1 endpoints it uses byte-compatibly (URL, headers, status codes, `user.name`), and pass
  `tests/door_compat/` with no expected failures.
- Record v1 entries using BBMS's receive time, and only treat `occurredAt` as "delayed" when it's more than a minute or
  so in the past (legacy marks every door entry delayed).

**Discord announcements.** On every entry the door posts **"`<user.name>` is in the space!"** to a Discord channel
(a "public group", per the commit history). It uses the member's **full name**.
Offline entries are posted with a partially masked fob number instead.
❓ Trustees: should BBMS return a display name that respects privacy (e.g. first name only, or nothing for private
profiles), given that this field ends up in a public channel? This applies to `user.name` in v1 and `display_name`
in v2.

## 5.5 Device monitoring

- Devices with `monitor_heartbeat` set and no heartbeat for **over 1 hour** (checked every 15 minutes) trigger an in-app notification to every
  `acs` role holder (once per missed heartbeat).
- `acs` role holders manage devices (`/devices`): name, device id, entry vs equipment, monitor flag, API key.

**Built (2026-11-08):** `manage.py check_devices` (every 15 minutes) tells the `acs` role and the admins in their
notifications (06 §6.5). The notification's key includes the device's last heartbeat, so one outage is reported once
however often the job runs, and again if the device comes back and goes quiet again. A device that has never sent a
heartbeat, or one switched off in the admin ("enabled" unticked), isn't reported. Devices are managed in the Django
admin, not a `/devices` page.

## 5.6 Usage sessions and billing

Lifecycle of an `equipment_log` row: started → (heartbeats update `last_update`) → finished.

**Hourly clean-up (`fix-equipment-log`):**
1. Any session still active whose last heartbeat is over an hour old is closed at its last heartbeat time
   (or at start + 1 minute if it never sent one).
2. Back-to-back sessions by the same member on the same machine with the same reason, where the next starts
   **within 60 s** of the previous finishing, are merged into one.
3. Unbilled sessions lasting **≤ 60 s** are marked `removed` (not billed, hidden).

**Charging** (changed 2026-11-07): sessions are charged **when they end** (see "v2 for equipment readers" in 5.4).

**Nightly billing (`calculate-equipment-fees`, 02:00)**, now a backstop for sessions closed by the tidy-up: for each finished, unbilled, not-removed session on equipment
with a usage cost:
- duration is rounded **up to a minimum of 15 minutes**;
- fee = `usage_cost` (pence/hour) × duration, rounded to the penny;
- if the session has no reason (`training`/`testing`), an `equipment-fee` payment is taken from credit with
  reference `<sessionId>:<slug>`;
- the session is marked billed.

**Reclassifying a session:** a holder of the role named after the equipment (e.g. `laser`) or an admin can mark a session
as `training` or `testing` once. If it was already billed, the matching fee payment is deleted (refund).

**Adjusting a session's times** (added 2026-11-07), for example when a member forgot to tap out:
- An **admin** or a member of **the machine's team** (decided 2026-11-07) can change a session's start and end times,
  or end a session that's still open at a chosen time, giving a **reason**. Team members can only adjust sessions on
  their own team's machines.
- The new times must make sense: the end after the start, not in the future, and not overlapping another session on
  the same machine.
- BBMS works out the fee again from the new times (with the 15-minute minimum). If the session was already charged,
  the difference is a **new ledger entry**, a refund to credit or an extra charge, linked to the session. The original
  payment is never edited.
- The member gets a notification showing the old and new times and any change to the charge.
- The change is **audit-logged** (who, when, old and new times, reason), and the session keeps its original times
  for reference.
- For machines metered by tapped-in time, running hours follow the adjusted times. For machines metered by current
  draw, running hours come from the meter readings and don't change.

## 5.7 Equipment

- **Anyone logged in** can list and view equipment. ⚠️ Verify whether the list is also public.
- Holders of the `equipment` role can create, edit and archive equipment and upload or delete photos.
- The equipment page shows: details, photos, PPE, help text (markdown), whether it works, induction fee,
  usage cost, **trainers**, **trained members**, **members waiting for training**, usage history (finished,
  non-removed sessions), and total usage time split into billed, training and testing.
- The `managing_role_id` links equipment to a role (the "team" who looks after it).
- **Permaloan**: equipment on long-term loan from a member (`permaloan_user_id`), with a permaloan policy.

**Photos: built (2026-11-10)** (`apps/equipment/photos.py`, model `EquipmentPhoto`): uploaded on the equipment's
admin page (one or more; an order field puts the main one first; to replace one, delete it and add another). As in
legacy, each is cropped to a square from the middle: 1000 px plus a 300 px thumbnail, as JPEGs with the camera's
metadata dropped. They're in private storage and served through BBMS (`/equipment/<slug>/photos/<id>/full|thumb/`)
to members who can see the machine's page; the page shows the thumbnails, each linking to the full photo. Legacy's
photos are copied by the import (08 §8.2).

**Built (2026-11-09):** `/equipment/` and `/equipment/<slug>/` (in `apps/equipment`, `pages.py` and `views.py`).
Creating and editing equipment stays in the admin. Choices made while building:
- **Members only**, as legacy (its equipment pages needed the member role), the same people who see the member
  directory (06 §6.1); visitors are asked to log in. This answers the ⚠️ above: the list isn't public.
- The **list** splits machines into "needs training" and "no training needed", with where each is, its hourly cost,
  whether it's out of order, and where the member is: access fee to pay, waiting for a trainer, or trained.
- A **machine's page** shows the details, PPE, help text (markdown, with raw HTML removed), the team (linked to its
  group page), and "you and this machine": how to get trained (a link to `/pay/` for the access fee), waiting for a
  trainer, or trained, then why they can't use it right now if so (out of order, not enough credit, course not done).
  It shows the **online course** and the "check now" button (06 §6.12), which comes back to the machine's page.
- **Trainers, trained members and members waiting**: current members only (not those who have left), by full name,
  linked to their member pages, as legacy.
- **Use**: finished sessions (removed ones hidden), 25 a page, with who and what for (not the fee), and the total
  minutes split into charged use, training, testing and maintenance.
- **Reporting a fault from the page** (the web version of the out-of-order button): anyone who may use the machine
  (ignoring credit) or its team can mark it out of order, and must say what's wrong. Only the **team** (or an admin)
  marks it working again, so a fault isn't cleared by the next person who wants to use it. Whoever reported it, and
  the team, can change the note. Each change is in the status history (source "equipment page") and the team is
  notified; team notifications now link to the machine's page rather than the admin.
- **A reason after the button** (asked for 2026-11-09): the reader's out-of-order button has no way to type a reason.
  When it's pressed without one, the team is told "no reason given yet", and whoever pressed it gets a notification
  asking what's wrong, linking to the machine's page, which asks them for it. Saving it tells the team.
- **Running hours and servicing** (05 §5.4): total hours, hours since the last service against the interval,
  "service due", and the **service history**, for every member. The **team records a service** (date, not in the
  future, and a note) on the page; that starts the hours again and re-arms the reminder.
- **Reclassifying a session** (05 §5.6): the team can mark a finished, normal session as training or testing, once,
  from the page. Any fee goes back to credit as a new ledger row, and the member is told.

**The access fee** (wording settled 2026-11-09): what a member pays before training is a one-off **equipment access
fee**, not a training fee. It's nominally towards the machine's upkeep and eventual replacement, and many machines
have a large access fee and no hourly charge. Members, the pay page, payment lists and the finance pages all call it
that. In the code and database it is still `induction_fee_pence` and the payment reason `induction`.

**Retired equipment** (asked for 2026-11-09). Disposed-of equipment is **retired**, not deleted, so its history can be
reviewed:
- In the admin, the action "Retire" sets "retired" and the "retired on" date (today, unless one is set). Equipment
  with any history (sessions, training, service records or expenses) **can't be deleted**, and the admin's bulk delete
  is switched off; only something added by mistake can be.
- New optional field **"bought for"**: what the space paid for it, where known.
- `/equipment/retired/` lists each retired machine with: when it was in service and for how long, running hours,
  sessions and how many members used it, members trained, what it was bought for, **access fees**, **usage fees**,
  **expenses** claimed for it, and **net** (fees less expenses and the price, where known), with totals. Access fees
  are counted per induction, so machines sharing one induction show the same figure (and the page says so). Money is
  counted as on the finance pages (04 §4.8).
- Seen by admins, anyone who can edit equipment, and the finance pages' readers; they can also open a retired
  machine's page, which shows the same figures and its full history, with nothing left to report or record.
  Members don't see retired equipment.

## 5.8 Equipment inductions (training)

1. Member pays the equipment's **access fee** (GoCardless, credit or Stripe). That creates an `inductions` row:
   `key` = induction category, `paid = true`.
2. They appear in that equipment's "waiting for training" list.
3. A **trainer** for that category, or an **admin**, marks them trained, recording which trainer did it (`trained` = now, `trainer_user_id`).
   For equipment with a Moodle course, sign-off is **only possible once BBMS has recorded the course as completed**
   (decided 2026-11-07, 06 §6.12); the waiting list shows each member's course status. **Built (2026-11-09):** the
   admin won't save a sign-off until the course is recorded, and Inductions → "Waiting for training" checks Moodle for
   the members listed and shows "Online course: Finished / Not finished".
   Nor until their email address is confirmed (03 §3.1).
   **Decided 2026-11-09: trainers can sign members off too** (legacy let only admins). **Built (2026-11-09):** on the
   machine's page, its trainers (members marked trainer for its induction category who are current members) and
   admins see "Sign off as trained" beside each member waiting, and are recorded as the trainer. The same checks as
   the admin apply (a confirmed email address, the online course), and nobody can sign themselves off. The member
   is told in BBMS. Making someone a trainer (step 4) stays with admins.
4. An admin can promote a trained member to **trainer** for that category.
5. An unpaid-for or untrained induction can be **cancelled**, which refunds the fee to credit.

Several machines can share one `induction_category` (e.g. two drills), so one induction covers all of them.

## 5.9 General induction

Separate from equipment training: every new member reads the member agreement online, agrees to the rules and marks
the induction complete; a `comms` role holder then confirms it (`inducted_by`). See 03 §3.1.

A confirmed general induction is **required for 24-hour access**: to be made a key holder, to pay the key deposit
and for a fob to open the door (5.2; decided 2026-11-08).

**Built (2026-11-08):** the member's page `/account/induction/` shows the guidance for members (the legacy member
agreement) and the rules, with both boxes to tick; it's a step on a new member's account page. `/general-inductions/`
lists who's waiting (not members who have left), for anyone with the permission "Can confirm members' general
inductions": admins, and the `comms` role (given it by the legacy import and by the migration). Confirming records
who and when (`inducted_by`, `inducted_at`, new). Both steps are in the members' audit log. The policies are markdown
files in `apps/core/policies/` (06 §6.8), copied from legacy with links to pages not built yet removed.

### Legacy key holders and the online general induction course (decided 2026-12-03)

Legacy never checked general inductions at the door, and many current key holders have none confirmed (107 in the
shadow copy of 3 December). The trustees' decision:

- **At cutover, every legacy key holder keeps 24-hour access.** The import (`--mark-inducted`, 08 §8.2) gives each
  member who is a key holder in legacy an **assumed** general induction: confirmed "by the legacy import" at the time
  of the import, marked as assumed, and logged in their audit log. Members who aren't key holders aren't marked: they
  do the general induction like new members.
- **Once the general induction course is on Moodle, members with an assumed induction must complete it, after a grace
  period of N entries.**
  - The course is an admin setting, **"general induction course"** (its Moodle course id; empty until the course
    exists). Nothing changes while it's empty. Setting it starts the grace period for every member with an assumed
    induction, from that day.
  - An **entry** is a visit (5.10): a day on which the door let them in. Several taps on one day count once.
  - N is an admin setting, **"entries allowed before the general induction course is required"** (10 to start with).
    An admin can give a member more entries (logged).
  - During the grace period, the member's account page shows how many entries they have left, with a link to the
    course and **"I've finished the course, check now"**, as for equipment courses (06 §6.12).
  - **Telling them, without emailing people who aren't around:** members who are **currently active** (a current
    member whose fob was used within the "active" window, the vouching setting, 30 days to start with, 5.10) get a
    notification and an email when the course is set. Everyone else hears **at their next visit**: their first entry
    after the course is set sends the notification and email, saying how many entries they have left. Nobody else is
    emailed. A notification also comes when 3 entries are left.
  - When BBMS records the course as completed (the button, or the 15-minute job, which also checks members in a grace
    period, 06 §6.12), the assumed induction becomes a real one: confirmed **"by the online course"**, at the time it
    was completed.
  - After N entries without the course, the door refuses them with a new reason, **`induction_course_needed`** (a 4xx
    like the other refusals, 5.2), until it's completed; recording the completion lets them in again straight away.
- Members whose general induction was confirmed in the usual way (by `comms`) are never affected.
- **New members, once the course exists (proposed 2026-12-03, unless the other trustees decide otherwise, 01 §1.7):
  both** the online course **and** the in-person induction confirmed by `comms`. Their general induction counts as
  confirmed only when both are done.

**Built (2026-12-03):** `apps/members/induction_course.py`. The door counts entries from `AccessEvent` entries since the
course was set (`general_induction_course_since`, recorded when the setting is filled in); the messages are sent by
`check_moodle_completions` (every 15 minutes), never at the door, so a tap is never held up by email. The member's
account page has an "Online general induction course" panel; their admin page shows "induction assumed" and the extra
entries (both in the audit log). The shadow site's nightly refresh imports with `--mark-inducted`.

## 5.10 Attendance, and deciding on trust and a key

Added 2026-11-07. A **visit** is a calendar day (Europe/London) on which a member's fob was used: tapping in at the
door (keyholder entry or non-keyholder check-in) or starting a session on a machine. Several taps on one day count once.

- **Members** see their own attendance: number of visits, first and last visit, and recent visit dates.
- **Admins** see each member's attendance on their admin page, and a **trust and key review** of members without a
  key, to help them decide. Granting trusted status and a key stays a manual admin decision.
- **Decided 2026-11-10 (01 §1.7 Q14): no threshold.** Nothing but the admin's judgement decides; once the checks for
  a key are met (5.2), it's discretionary. Trusted members must have seen the member at work, so the review shows,
  for each member, their **total hours in**, their **visits**, and the **trusted members who were in the space at
  the same time** (and for how long). *(2026-11-15: this said "there's no vouching button"; vouching by active
  members has since been added, see "Vouching" below. The overlap is still shown alongside it.)*
- Attendance is derived from the access log and usage sessions; nothing extra is stored.

### Vouching by active members (added and built 2026-11-15)

Members who are in the space regularly are the ones who've seen a newcomer at work, so they can vouch for members
waiting for trusted status. Vouching is **advice to the trustees, not a vote**: reaching the threshold only tells the
trustees, granting trusted status stays their discretionary decision (above), and keys are still handed over in
person (5.2).

- **Who can vouch: an "active" member.** That means a current member (active or honorary, not banned) whose fob was
  used (door tap, check-in, exit tap or machine session, as a visit above) within the last **N days**, where N is an
  admin setting, **"vouching: days since last fob activity"** (02 §2.8; 30 to start with). Trusted status isn't needed to
  vouch. A member who's no longer active can't vouch or change their vouches, but the ones they've already made
  still count while they're a current member. They stop counting if the voucher leaves or is banned.
- **Who is waiting:** current members (active or honorary, not banned) who aren't trusted yet and have visited at
  least once. A member never sees themselves on the list. Leaving and suspended members aren't listed.
- **The vouching page** (`/vouching/`, linked from the account page for active members; others are told why they
  can't vouch yet). It lists the waiting members with their name and approved photo, so they can be recognised
  (members with a private profile too, decided 01 §1.7 Q18), and their first visit. Each member has these buttons:
  - **Vouch**: "I've seen them at work and I'm happy for them to be trusted" (+1);
  - **Withdraw**: takes back the vouch or the concern, so they no longer count;
  - **I have a concern**: a discreet −1, shown as a small secondary action. It's not shown to the member or to
    other vouchers. An optional private note goes to the trustees only. A concern doesn't notify anyone; it shows in the review.
  A voucher sees only their own choice for each member: no counts and no other names, so nobody piles on and a
  concern can't be traced. The waiting member sees nothing about vouches.
- **One vouch or concern per voucher per member**, changeable at any time while the voucher is active. Each change
  (vouch, concern, withdraw, with who and when) is kept in a history that only trustees see.
- **Score = vouches − concerns**, counting only vouchers who are still current members. When a member's score first
  reaches the **vouching threshold**, an admin setting (02 §2.8; 3 to start with), the `trustees` role and the admins are
  notified (06 §6.5) with a link to the member's row in the trust and key review. It happens once per member: if the
  score falls back and reaches the threshold again, there's no new notification. Raising the threshold doesn't send
  any, and lowering it notifies members who now meet it the next time their score changes.
- **Trustees see everything** in the trust and key review and on the member's admin page: the score, the names of
  everyone who vouched and everyone who raised a concern (with any notes), with dates, and the history.
- **Once a member is made trusted** they leave the vouching list, and their vouches are kept as the record of who
  vouched. If trusted status is later removed, they reappear with their existing vouches.
- **Not stored per vouch:** whether the voucher was in at the same time; the review already shows the overlap.
- **Abuse:** vouches are only advice, so a group vouching for each other gets nothing automatically. The names are
  visible to trustees for exactly that reason.

**Built (2026-11-15)** in `apps/vouching` (`vouching.py` holds the rules):
- `/vouching/` (in the menu for members, and a card on the account page saying how many waiting members you haven't
  made a choice about) lists waiting members alphabetically with their photo (or initials) and first visit. **Vouch**
  and **Withdraw** are buttons; **I have a concern** opens a small form with the optional note. Each row updates in
  place (HTMX) and works without JavaScript too. A member who isn't active is told how to become so.
- "Fob activity" for being active is a door entry, check-in or exit tap (not a refused one), or the start of a machine
  session. Repeating the same choice adds nothing to the history; withdrawing when there's nothing to take back does
  nothing.
- The trustees' notification links to the member's row in the trust and key review, which has a **Vouches** column
  (score, who vouched, concerns with their notes, vouches from members who have since left or been banned shown as not
  counted, and when the trustees were told) and a link to show only members at or above the threshold. The member's
  admin page shows the same, with the history. Admin → Vouching → Vouch changes lists the whole history, read only.
- The two settings are in Settings → Vouching.

**Built (2026-11-09)** in `apps/access/attendance.py`:
- A visit is a UK calendar day with a keyholder entry, a check-in, a tap on the exit reader, or the start of a
  machine session. Refused taps don't count. (Corrected 2026-11-09: exit taps were left out at first.)
- Members see their visits on their account page (how many, since when, the last one, and the ten most recent).
- Admins see "N visits from … to …; M in the last 4 weeks; about H hours in" in the Access part of the member's
  admin page.

**Trust and key review: built (2026-11-10)**, replacing the trusted-status review list and its two threshold settings
(Members → "Trust and key review", for those who can change members):
- Lists active and honorary members who aren't key holders or banned and have visited at least once, **most hours in
  first**. Trusted members who haven't collected a key yet are listed too. Leaving and suspended members aren't.
- **Hours in** use the same estimate as "Who's in" (06 §6.7): a stay runs from a member's first fob activity (door
  tap or machine use) until they tap out, or until the "count a member as gone" timeout (4 hours) after their last
  activity if they don't, and never past the daily reset (4am). A tap out ends the stay whenever it comes before the
  reset, since it shows they were still there. Machine sessions count as activity throughout.
- **Trusted members in at the same time:** every currently trusted member whose estimated stays overlapped the
  member's, with the hours of overlap, most first (the first five named, the rest counted).
- **Checks for a key**, each ticked or crossed: email confirmed, ID checked, general induction confirmed, photo
  (approved or on the wall), an active fob, trusted, key deposit paid (or a pending Direct Debit).
- It's worked out when the page is opened; nothing extra is stored.
- **With vouching (built 2026-11-15):** a "Vouches" column and a link to show only members who have reached the
  vouching threshold (below).

## 5.11 Fire watch after hot work (added 2026-12-19; BBMS side built 2026-12-20)

Our insurers require the space to be **checked by eye for fire 60 minutes after any hot work**. Hot work means
welding, the kiln, and brazing or anything else with a gas flame. Soldering irons don't count. All hot work is done
in the **metal shop**.

What the insurers care about is that **the space stays occupied for the hour** after hot work, and that someone
looks for anything smouldering. They don't need to see records; they need our assurance that we enforce the rule.
So BBMS notices when hot work has happened, makes sure the people in the space know a check is due, and tells the
`fire safety` role when the rule is broken (below). It doesn't detect fire, and it doesn't replace the smoke alarms.
(Decided 2026-12-20.)

### The fire-watch node

A new device in the metal shop with a fob reader, a display and a large **"Hot work"** button. It's a one-off, so a
Raspberry Pi (or similar small Linux board) running ordinary Python is enough. It doesn't need the ESP32 firmware.
- **Inputs:**
  - a **current clamp** on each welder's supply, wired to the node, with a threshold set by an admin (live readings
    help choose it, as for an equipment reader in current mode). The welders have no fob readers, and adding them
    may be difficult, so the clamps are the only connection to the welders (decided 2026-12-20);
  - the **button**, for hot work with nothing to measure, such as a gas torch;
  - perhaps a **flame sensor** later, treated like the current clamp.
- **New device role:** `fire_watch`, next to `entry`, `exit` and `equipment`. It has its own API key and heartbeat,
  and it's monitored like the other devices (5.5). Monitoring matters here: a node that has gone quiet means watches
  are being missed.

### The watch

| State | When | What the fire-watch node shows |
|---|---|---|
| **Normal** | no hot work in the last watch period | "No hot work. Press the button before using a torch." |
| **Hot work** | a welder's current is above its threshold (or the flame sensor sees a flame) | "Hot work in progress" |
| **Watching** | hot work ended, or the button was pressed, less than 60 minutes ago | "Fire check due at 19:05 (in 23 min). Someone must stay until then." |
| **Check due** | 60 minutes have passed | "Fire check due now: look round the metal shop and the space, then tap your fob." |

- **The 60 minutes start** when a welder's current **drops below the threshold** (and stays below it for about a
  minute, so a pause between welds doesn't count), or when someone **presses the button**. Any further hot work,
  including another press, restarts the 60 minutes from then. The period is a setting (02 §2.8: "fire watch:
  minutes after hot work", 60).
- A tap on the fire-watch node **before the check is due** records who is doing the hot work. This is optional: the
  watch runs the same either way. ❓ Suggested: show "Thanks, Kim K. Fire check due at 19:05."
- **One watch at a time.** New hot work during a watch extends that watch; it doesn't start another.

### Ending a watch

A watch ends in one of these ways, and the record says which (and who, where known):

**Anyone can do the check**, including the person who did the hot work (decided 2026-12-20).

1. **Checked by fob:** any current member taps their fob on the fire-watch node once the check is due.
2. **Checked on the website:** while a check is due, BBMS shows a prominent **"Fire check done"** button. It appears
   at the top of every page for any logged-in member, with when the hot work ended and what to look for. Pressing it
   asks "Have you looked round the metal shop and the space?" before recording the check.
3. **Assumed by exit:** a member **taps out on the exit reader after the check is due**. It's safe to assume they'd
   have seen a fire on their way out. The record shows "assumed (exit tap)", not "checked".
4. **Timed out:** nobody did any of these within a set time after the check became due. The record shows "not
   checked", and the node goes back to normal. ❓ Suggested setting: "fire watch: give up after" **3 hours**.
   Nobody tapping out doesn't prove the space was left empty, so this is reported as "not confirmed", not as a
   breach (below).

A check before the 60 minutes are up isn't accepted. The fire-watch node says "Too early: the check is due at 19:05",
and the website button shows the countdown instead.

### The exit reader during a watch

- The exit node (5.4, "Occupancy screen") shows a banner while watching: **"Hot work in the metal shop ended at
  18:05. Someone must stay until the fire check at 19:05."**, and "Fire check due now" once it's due.
- **A tap out while watching** gets the notice on screen as well as the usual goodbye. If the member is the
  **last one in** (by the occupancy estimate, 06 §6.7), it shows a stronger warning: "You're the last one in. The
  fire check isn't due until 19:05: please stay, or ask someone else to." The door can't stop anyone leaving:
  tapping out is a courtesy, and the warning is only advice.
- A tap out after the check is due ends the watch (way 3 above): "Thanks: fire check recorded as you left."
- The **v2 `access`** and **`occupancy`** replies for exit and entry readers gain
  `"fire_watch": {"state": "watching", "hot_work_ended_at": <unix>, "check_due_at": <unix>}`, or `null` when
  there's no watch. The current door firmware (v1) can't show this, so only the exit node will.

### Rule breaches and records

- **A breach** is the space being left **empty during the hour**: the **last person taps out**, by the occupancy
  estimate (06 §6.7), before the check is due. BBMS notifies (06 §6.5) the `fire safety` role (a new role) and the
  admins at once: "Fire watch broken: the last person (Kim K.) left at 18:40, 25 minutes before the fire check was
  due. Hot work ended at 18:05 (welder 1)." Sent once per watch, key `<watch id>-left_empty`. The warning on the exit
  reader (above) comes first, so the member had the chance to stay.
- **Not confirmed:** a watch that **timed out** with no check and no breach is notified too, as a lesser message
  ("Fire watch not confirmed: nobody did the check after hot work ended at 18:05"), key `<watch id>-timed_out`. It
  may mean someone left without tapping out.
- **Records, for our own use** (the insurers don't need them): every watch is kept with when it started and why
  (which welder, the button, the flame sensor), who tapped in for hot work, when the check was due, how and when it
  ended and by whom, and any breach. Admins see the list under Fire watch → "Fire watches", so they can follow up a
  breach with the member concerned.
- The fire-watch node's own events (current up and down, button presses, taps) are logged like other device events,
  so a disputed watch can be reconstructed.

### Offline

The fire-watch node keeps its own timer and display, so it keeps working while BBMS can't be reached. It queues its
events, with the times they happened, and sends them when it's back (as the v2 offline events do, 09 §9.7). While
offline, a fob tap at the node to do the check is accepted on the spot if the fob is in its cached list of current
members, and sent later. The exit node and the website show the watch only as BBMS knows it.

### Device API (v2)

Documented for the firmware team in `docs/device-api-v2.md` ("Fire watch after hot work"):
- **`POST hot-work`** (fire-watch node only): `{"event": "started" | "ended" | "button", "source": "welder-1", "at":
  <unix>}`. A flame sensor is a source like a clamp. The node debounces `ended` (about 60 seconds below the
  threshold). A resent report is recorded once. The reply is the watch as BBMS now sees it.
- **`POST access`** from a `fire_watch` device: `fire_check_recorded`, `hot_work_noted`, `too_early` or `no_watch`,
  with the member's `display_name` and the watch.
- **`GET fire-watch`**: the current watch for the node's screen (and the readers by the door), with an `ETag`.
- **`check-in`** gives the node its sources and thresholds, and the watch period.
- **`GET allowed-fobs`** for a `fire_watch` device: every active fob (anyone may check), for the offline check.
- **Offline events** `hot_work` and `fire_check`. A check made once it was due counts even if BBMS has given up on
  the watch meanwhile.
- Entry and exit replies to `access` gain `fire_watch` and `fire_check` (`recorded`, `left_empty` or null), and
  `occupancy` gains `fire_watch`.
- The v1 API refuses a `fire_watch` device (`409`): it isn't a door.

### Built (2026-12-20)

`apps/firewatch` (`rules.py` holds the rules):
- **Models:** `HotWorkSource` (a clamp or flame sensor on the node: its name and threshold, set in the admin),
  `FireWatch` (one per watch: sources, who tapped in for the hot work, the times, how it ended and by whom, any
  breach) and `HotWorkEvent` (each report, for piecing a watch together).
- **Settings** (02 §2.8, "Fire watch"): minutes after hot work (60, 10–240) and give up after (180 minutes, 30–1440).
- **Device role** `fire_watch`, and the API above. The exit tap's effect is worked out in `decisions.decide`, so a
  v1 exit reader's taps count too (without the screen).
- **Website:** a banner at the top of every page for logged-in members while a watch runs: hot work in progress,
  the time someone must stay until, then "Fire check due now" with a **Fire check done** button. The button goes to
  `/fire-watch/`, where the member ticks "I've looked round the metal shop and the space" before it's recorded.
- **Notifications** to the `fire-safety` role (a group of that name; create it and add people) and the admins: a
  breach at once (`fire-watch-<id>-left_empty`), and a watch given up on without a check or a breach
  (`fire-watch-<id>-timed_out`).
- **Timeouts** are applied whenever anything looks at the watch, and by `check_devices` every 15 minutes.
- **Admin:** Fire watch → Fire watches (read-only, with each watch's reports) and Hot work sources.
- A hot work "in progress" for 24 hours (a lost `ended` report) is given up on.
- **The fire-watch node** (2026-12-20) is kept in its own repository, **fire-watch-node** (decided 2026-12-20):
  Python for a Raspberry Pi with an HDMI screen, a USB fob reader, the button on GPIO and clamps through an ADS1115.
  Its logic (`node.py`) has no hardware or third-party code, keeps its own timer and an offline queue, and is tested
  alone and against a BBMS development server. Its README covers wiring, setting up and calibrating, and trying it
  with `--fake`.
- **The exit node's banner and warnings** are shown on the fake exit node (09 §9.8), which is the reference for the
  real one.
- **A fake fire-watch node** to try it in a browser: `/dev/fake-fire-watch/` (09 §9.8).
- **Not built yet:** live current readings in BBMS for choosing a clamp's threshold (the README calibrates on the Pi
  instead), and anything for the kiln (open question).

### Open questions

- ❓ **The kiln** (left open, 2026-12-20) stays hot for hours after it switches off, and it may run unattended
  overnight. Does its 60 minutes start when its current drops, or does the kiln need its own rule?
- ❓ **Which welders**, and how many clamps the node needs.
- ❓ **Who is in the `fire safety` role** to receive the breach notifications.
