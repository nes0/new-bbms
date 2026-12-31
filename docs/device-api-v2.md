# Device API v2: reference for the firmware team

Base path `/api/devices/v2/`. JSON in and out, `snake_case` keys. Design background: spec 05 §5.4 and the build
brief, spec 09.

## Rules that apply everywhere

- **Auth:** `Authorization: Bearer <device key>`. Missing or wrong key: `401 {"error": "invalid_device_key"}`.
- **Money** is integer **pence**. **Times** are **unix seconds** (UTC), both ways.
- **The HTTP status describes the transport; the body describes the decision.** Every decision, allowed or refused,
  is `200` with a body. **Anything other than 200 means "BBMS couldn't decide": use your cache** (and for `304`, keep
  what you have).
  - `400 {"error", "detail"}`: malformed request (`bad_json`, `bad_card`, `bad_field`, `bad_event`, `bad_status`,
    `bad_request`, `too_many_events`). Don't retry unchanged.
  - `404 {"error": "session_not_found"}`: the session isn't on this device's machine.
  - `409 {"error": "wrong_device_role"}`: a machine endpoint called by a door reader, or the fire watch's by another
    device. `{"error": "no_equipment"}`: a machine reader whose `device_id` matches no machine.
- **Retries are safe.** `end`, `meter` and `offline-events` are idempotent: resend after a timeout.
- Every request counts as a heartbeat.
- **Cards:** send `card` as the decimal card number printed on the fob (1-10 digits, leading zeros optional, e.g.
  `"0001234567"`) **or** the full 12-hex tag (`"700012d68733"`, either case). Anything else is `400 bad_card`.
  BBMS adds no vendor prefixes and applies no legacy rules.
- **Names** (`display_name`, `in_use_by`) are given name plus family-name initial ("Kim K."). What may be shown is an
  open trustee question.

## Suggested timings

| What | When |
|---|---|
| `check-in` | at boot, then every `heartbeat_seconds` (300) |
| session `heartbeat` | straight after a tap-in, then every `session_heartbeat_seconds` (60) |
| `meter` | every 60 s while the motor runs, and when a session ends |
| `current` | every 2 s while `machine.meter.report_current` is true |
| `sounder` | every 2 s while `machine.sounder.tuning` is true |
| `allowed-fobs` | when check-in returns `refresh_cache` or a `cache_version` you don't hold |
| `firmware/manifest` | when check-in's `firmware.version` isn't the version you run, and nobody is using the device |

The two intervals are admin settings in BBMS (300 and 60 to start with, limits 60–3600 and 15–600 seconds). Always
use the values from the latest check-in, and the machine's `minimum_minutes` from the latest `machine` object.

## `POST check-in`

```json
{"event": "boot", "firmware_version": "1.0.3", "cache_version": "9f2c41d0", "firmware_update": null}
```
`event` is `boot` or `heartbeat`; `cache_version` is `null` if you hold nothing. `firmware_update` is optional: see
[Firmware updates](#firmware-updates).

```json
{"server_time": 1793914428, "heartbeat_seconds": 300, "session_heartbeat_seconds": 60,
 "cache_version": "9f2c41d0", "commands": ["refresh_cache"], "firmware": {"version": "1.0.4"},
 "machine": {"...": "equipment readers only"}}
```
The **fire-watch node** also gets `hot_work` (its sources and the watch period) and `fire_watch`: see
[Fire watch](#fire-watch-after-hot-work).

`commands` can contain `refresh_cache`, `purge_cache`, `reboot`, `retry_firmware`, `disable`. Each admin-queued
command is sent once. `disable` is sent at every check-in while the device is disabled. `firmware` is only there
when an admin has chosen a firmware for this device.

### The `machine` object
(also in `access`, `end` and `machine-status` responses)

```json
{"name": "Red laser", "config_version": 7, "hourly_rate_pence": 300, "minimum_minutes": 15,
 "status": "working", "status_note": "", "status_since": 1793900000,
 "in_use_by": "Kim K.", "session_id": 1234,
 "meter": {"mode": "current", "current_threshold_amps": "2.50", "report_current": false},
 "sounder": {"frequency_hz": 2880, "volume": 100, "tuning": false}}
```
`status` is `working` or `out_of_order`. `in_use_by` and `session_id` are `null` when idle. The threshold is a decimal
**string**, and `null` in `session` mode. `config_version` goes up whenever anything you show or use changes.
`report_current` is true while an admin is watching the machine's live current (see `POST current`); it doesn't
change `config_version`.

`sounder` is the sounder's **saved** settings, chosen by ear while commissioning the reader (see `POST sounder`):
`frequency_hz` (1000-6000) is the main note: a fob read plays it; switching on plays a note a minor third below
(× 5/6) then it; switching off, it then the lower note. `volume` (0-100) is percent of full loudness, of the
amplitude: 50 is 6 dB quieter, 10 is 20 dB quieter, 0 silent. Set the PWM duty to asin(volume / 100) / π (50% at
100, 16.7% at 50, 3.2% at 10). If `sounder` or any field of it is missing, use 2880 Hz and 100. A change to the saved
settings bumps `config_version`; `tuning` doesn't.

## `POST access`
`{"card": "0001234567"}`. Always `200` with `{"allowed", "reason", "display_name"}` (`display_name` is `null` for an
unknown fob). Door and exit readers also get `in_space`: how many are in the space after this tap, `fire_watch` (the
[watch](#the-fire_watch-object), or `null`) and `fire_check`: what an exit tap did to a watch, `"recorded"` (it ended a
due check: show "Thanks: fire check recorded as you left"), `"left_empty"` (the last one out before the check was
due: BBMS has told the fire safety team) or `null`. Show the watch's notice with the goodbye, and a stronger warning
when `in_space` is 0 and the watch is still `hot_work` or `watching`.

**Door and exit readers**
| `reason` | `allowed` | Meaning |
|---|---|---|
| `ok` | true | open the door |
| `checked_out` | true | exit reader |
| `checked_in` | false | visit recorded; door stays shut |
| `not_member`, `not_keyholder`, `email_not_confirmed`, `no_induction`, `no_photo` | false | refused (`email_not_confirmed`: a key holder whose email address isn't confirmed; `no_induction`: one whose general induction isn't confirmed yet) |
| `unknown_fob`, `fob_lost` | false | |
| `enrolled` | false | an admin was waiting for a new fob on this reader and it has been captured for `display_name`; show "Fob registered" |
| `device_disabled` | false | |

**Machine readers**: `ok`, `in_use` (+ `in_use_by`), `not_member`, `out_of_order`, `not_trained`,
`course_incomplete`, `insufficient_credit`, `unknown_fob`, `fob_lost`, `enrolled`, `device_disabled`. All include
`machine`.
Allowed responses add:

```json
{"allowed": true, "reason": "ok", "display_name": "Kim K.", "session_id": 1234, "resumed": false,
 "session_reason": "", "balance_pence": -120, "hourly_rate_pence": 300, "machine": {"...": ""}}
```
`resumed: true` means that member already had the open session (you lost track, e.g. after a reboot).
`session_reason` is `maintenance` when a team member taps in on an out-of-order machine (no fee).

## `POST sessions/{id}/heartbeat`
Body `{}`. Open session:
`{"open": true, "elapsed_seconds": 754, "fee_so_far_pence": 75, "balance_pence": -75}`.
Already ended (200, not an error): `{"open": false, "ended_by": "tidy-up", ...the end summary}`; go back to idle.

## `POST sessions/{id}/end`
Tap-out `{"card": "..."}` or the end button `{"ended_by": "button"}`. If you couldn't reach BBMS when it happened
and are sending this later, add `"ended_at": 1793913600`: the session ends then, not when the request arrives. A
time that isn't within the session (before it started, or in the future) is ignored. If BBMS closed the session
itself in the meantime (an hour without a heartbeat), you get the usual `already_ended: true`.
```json
{"ended": true, "already_ended": false, "duration_seconds": 3720, "fee_pence": 310, "removed": false,
 "session_reason": "", "balance_pence": -310, "machine": {"...": ""}}
```
If the card isn't the session owner's: `{"ended": false, "reason": "in_use", "in_use_by": "Kim K."}` (or
`unknown_fob`); keep the session going. `removed: true` means 60 seconds or less: free and hidden. Ending twice
returns the same summary with `already_ended: true`.

## `POST machine-status` (out-of-order button)
`{"status": "out_of_order" | "working", "session_id": 1234, "note": ""}`. Only works while that session is open.
Responses: `{"changed": true, "machine": {...}}`, `{"changed": false, "reason": "not_tapped_in"}`, or
`{"changed": false, "reason": "no_change"}`. The member's session carries on.

## `POST meter` (machines in `current` mode)
`{"seq": 4183, "active_seconds": 55, "session_id": 1234}` (`session_id` may be `null`; `active_seconds` 0-86400).
Responses: `{"accepted": true}`, `{"accepted": false, "reason": "duplicate"}` (same `seq` already stored; arriving
out of order is fine), `{"accepted": false, "reason": "session_metered"}` (that machine times tap-in instead; stop
sending). Keep `seq` increasing across reboots and resend unsent readings. If `idle_auto_end_minutes` is set, BBMS
ends a session whose motor has been still that long, at the last moment it ran.

## `POST current` (live current, any machine reader)
While `machine.meter.report_current` is true, measure the current once a second, as for the hour meter, and send what
you measured since the last report every 2 seconds, oldest first: `{"amps": [0.12, 3.41]}` (1-60 numbers, amps,
0-1000). The last is taken as measured just now and the others a second apart. Send it in `session` mode too: an admin
may be choosing a threshold before switching the machine to `current`. Show the reading on the screen meanwhile.
Responses: `{"accepted": true, "report_current": true}`, or `{"accepted": false, "report_current": false}` once the
admin has stopped or the 15 minutes they switched it on for are up: stop sending. Readings that fail to send are
dropped; don't queue them. Reporting is switched on in the admin, so a reader learns of it at its next check-in or the
next tap.

## `POST sounder` (sounder tuning, any machine reader)
While `machine.sounder.tuning` is true, an admin is choosing the sounder's note and volume on BBMS's admin page,
standing at the reader. Start as soon as a `machine` says so (an admin taps a fob to start it at once; the tap is
handled as usual), then call this every 2 seconds with what you last played and that play's `play_id` (`null`
before playing anything): `{"frequency_hz": 3100, "volume": 80, "played": 6}`.

Reply: `{"tuning": true, "frequency_hz": 3150, "volume": 80, "pattern": "fob", "play_id": 7}`. Whenever `play_id`
differs from the last you played, play `pattern` at those settings and report it as `played` next time. `pattern`
is `"fob"`, `"on"`, `"off"` or `"all"` (the three in turn, with a pause between). Show the setting being tried on
the screen ("Sounder tuning: 3150 Hz, 80%"); taps and the Stop button work as usual.

`{"tuning": false}` ends it: go back to `machine.sounder`. Stop too when a `machine` arrives with `sounder.tuning`
false, and on a 404 (an older BBMS). Any other failure: keep calling at the same pace and play nothing new.
`machine.sounder` always holds the saved settings, never those being tried. Tuning ends when the admin saves or
cancels, or by itself after 15 minutes with no change from them.

## `GET allowed-fobs`
```json
{"cache_version": "9f2c41d0", "fobs": [{"card": "0001234567", "tag": "700012d68733", "display_name": "Kim K."}]}
```
Sorted by card number. `tag` may be `null`. Door and exit: keyholders who may open the door. Fire-watch node:
every active fob (anyone may do the check). Machines: members who
could start a session ignoring credit and machine status. Send `If-None-Match: "<cache_version>"` (the `ETag`) to get
`304`.

## `POST offline-events`
`{"events": [...]}`, at most 500 per call. Event `id` is yours: unique per device (e.g. boot counter + sequence).
```json
{"id": "a1b2-17", "type": "door", "card": "0001234567", "occurred_at": 1793910000, "allowed": true}
{"id": "a1b2-18", "type": "session", "card": "0001234567", "started_at": 1793910000, "ended_at": 1793913600,
 "ended_by": "tap", "motor_on_seconds": 3100}
```
The fire-watch node sends two other types (and not `door` or `session`):
```json
{"id": "c3-4", "type": "hot_work", "event": "ended", "source": "welder-1", "occurred_at": 1793910000}
{"id": "c3-5", "type": "fire_check", "card": "0001234567", "occurred_at": 1793913700}
```
A `fire_check` counts if it was made once the check was due, even if BBMS has since given up on the watch; its
result is then `fire_check_recorded`, or `too_early`, `no_watch` or `already_checked`.

Response: `{"results": [{"id": "a1b2-17", "result": "recorded"}]}` where result is `recorded`, `duplicate`,
`unknown_fob`, `overlap` or `invalid` (or a fire check's result, above). **Delete every event that has a result**; only a non-200 means try again.

BBMS keeps each event as it was sent, so you can add fields of your own for whoever looks at it later. The ESP32
machine reader adds `"clock": "estimated"` when it didn't know the time for certain (it started up without BBMS and
was switched off again before BBMS came back): such times are early by however long the reader was off.

## `GET qr`
A QR code for the device's page (raw bytes, `ETag`, `?format=json`). Format: spec 05 §5.4.

## `GET occupancy` (entry and exit readers)
Who's in the space now, for a screen by the door; machine readers get `409 wrong_device_role`.
```json
{"in_space": 2, "as_of": 1793910000, "version": "3be1f0a2", "fire_watch": null,
 "people": [{"id": 12, "name": "Kim K.", "since": 1793908200, "using": ["Red laser"], "photo": "9c0d11e4"},
            {"id": null, "name": null, "since": 1793905000, "using": [], "photo": null}]}
```
Most recent arrival first. `since` is `null` for someone only known from a machine they're using. A person with
`id: null` has a private profile: show "a member". `photo` is `null` when there's no photo to show; otherwise it's the
photo's version, which changes when the member's photo does. Poll every 30-60 s with `If-None-Match: "<version>"`
(the `ETag`); `304` means nothing on the screen has changed. `fire_watch` is the
[watch](#the-fire_watch-object) for the banner (05 §5.11), and part of the version.

## `GET photos/{id}` (entry and exit readers)
A person's photo from `occupancy`, square. `?size=16..200` (default 64), `?format=rgb565` (default), `png` or
`jpeg` (baseline). `rgb565`: bytes 0-1 width, 2-3 height (little-endian), then width × height pixels, each a
little-endian 16-bit RGB565 value, row by row from the top left (as an ESP32 holds a `uint16_t`; with TFT_eSPI's
`pushImage`, call `setSwapBytes(true)`). The `ETag` is `"<photo version>-<size>-<format>"`: keep the photo and send
`If-None-Match` to get `304`. `404 {"error": "no_photo"}` when the member isn't in the space now or has no photo that
may be shown; `400 bad_field` for a bad size or format.

A working example of a screen using `occupancy` and `photos/{id}` is the fake exit node, `/dev/fake-exit/` on a
development server (spec 09 §9.8).

## Fire watch after hot work

Spec 05 §5.11. A device with the `fire_watch` role (the node in the metal shop: a Raspberry Pi or similar with a fob
reader, a display, a "Hot work" button, a current clamp on each welder and perhaps a flame sensor) reports hot work.
Each end of hot work, and each press, starts the hour again. The check is due an hour (`watch_minutes`) after the
latest; anyone can then do it with a fob tap on the node, on the website, or by tapping out at the exit reader.

### At `check-in`
```json
"hot_work": {"watch_minutes": 60,
             "sources": [{"source": "welder-1", "name": "MIG welder", "current_threshold_amps": "2.50"}]},
"fire_watch": null
```
A source with `current_threshold_amps: null` is a flame sensor (on/off). Admins set the sources and thresholds in
BBMS (Fire watch → Hot work sources); always use the latest.

### `POST hot-work` (fire-watch node only)
```json
{"event": "started", "source": "welder-1", "at": 1793910000}
```
- `started`: a source's current went above its threshold (or the flame sensor saw a flame).
- `ended`: it stayed below for about **60 seconds** (so a pause between welds isn't the end). Debounce on the node.
- `button`: the "Hot work" button (`source` not needed).

`at` is optional (now if missing; a time in the future counts as now). Resending the same report is harmless:
`{"recorded": false}`. Reply: `{"recorded": true, "fire_watch": {...}}`. Unknown `event`, or a missing `source`:
`400`. Another device: `409 wrong_device_role`. While BBMS can't be reached, keep timing yourself and queue the
reports as `hot_work` offline events.

### `POST access` on the fire-watch node
`{"allowed", "reason", "display_name", "fire_watch"}`:

| `reason` | `allowed` | Show |
|---|---|---|
| `fire_check_recorded` | true | "Thanks, Kim K. Fire check recorded." |
| `hot_work_noted` | true | "Thanks, Kim K. Fire check due at 19:05." (first tap before the check is due: who's doing the hot work) |
| `too_early` | false | "Too early: the fire check is due at 19:05." |
| `no_watch` | false | "No hot work. Press the button before using a torch." |
| `unknown_fob`, `fob_lost`, `device_disabled` | false | |

Offline, accept a tap once the check is due if the fob is in your `allowed-fobs` list, and queue a `fire_check`.

### `GET fire-watch` (fire-watch node, entry and exit readers)
`{"fire_watch": {...} | null}`, with an `ETag` (`If-None-Match` → `304`). Machine readers get `409`.

### The `fire_watch` object
```json
{"state": "watching", "started_at": 1793906000, "hot_work_ended_at": 1793910000, "check_due_at": 1793913600,
 "sources": ["MIG welder"], "hot_work_by": "Kim K.", "left_empty": false}
```
`state` is `hot_work` (in progress: no times yet), `watching` (until `check_due_at`) or `check_due`. `null` means no
watch. `left_empty` is true once the last person has left before the check (a breach, already reported).

## Firmware updates

An admin uploads a firmware release to BBMS and chooses the devices that should run it (admin > Access > Firmware
releases). A release is a version name and a set of files; BBMS doesn't know or care what is in them.

1. **Check-in** says which version the device should run: `"firmware": {"version": "1.0.4"}`. No `firmware` key
   means nothing has been chosen: carry on as you are. If the version is the one you report as `firmware_version`,
   there is nothing to do.
2. **`GET firmware/manifest`** lists the chosen release's files:
   ```json
   {"version": "1.0.4", "files": [{"path": "reader.py", "size": 23771, "sha256": "9c1f…64 hex characters"}]}
   ```
   Paths are relative, lower case, `.py` or `.mpy`, and may have folders (`font/big.py`). The list is the whole
   firmware: a file you hold that isn't in it should be removed.
3. **`GET firmware/files/{sha256}`** returns one file's bytes (`application/octet-stream`, with `Content-Length`).
   Fetch only the files whose SHA-256 differs from what you hold, and check each download against the manifest's
   `size` and `sha256` before using it. Both endpoints answer `404` if nothing is chosen for this device, or the
   chosen release has no such file (the admin changed the choice while you were downloading: start again at the
   next check-in).
4. **Tell BBMS how it went.** Success needs nothing special: once your `firmware_version` at check-in equals the
   chosen version, BBMS shows the device as up to date. If an update fails, send
   `"firmware_update": {"version": "1.0.4", "error": "why, in a few words"}` with each check-in until it stops being
   true. BBMS shows the error to the admin (250 characters at most), and ignores one for any version but the chosen
   one.
5. **`retry_firmware`** in `commands` means an admin wants a failed update tried again. A device that refuses to
   retry a version it has had to roll back should forget that refusal.

What BBMS expects of the device, since it can't enforce it:
- Update only when nobody is using the device (no open session).
- Keep the old firmware until the new one has checked in successfully, and go back to it if that doesn't happen.
- Never let an update replace the code that does the going back.

The ESP32 machine reader does all of this; its loader (`app/main.py` in the firmware repository) describes how.

## Open questions
- **Offline machine use:** may trained members start sessions while BBMS is unreachable, given credit can't be
  checked? The API supports either; the firmware decides whether to start sessions offline. The ESP32 machine
  reader does, unless `offline_use` is false in its settings; its README says how it judges that BBMS is unreachable.
- **Display names:** what readers may show (trustees).
- **Card format:** which of decimal or hex the new readers give. Both work.
