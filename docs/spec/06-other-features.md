# 6. Other features

## 6.1 Member profiles and directory

**Profile** (member edits their own): social links (Twitter, Facebook, GitHub, IRC, website; Google+ ⇒ drop),
tagline, description, **skills** chosen from a fixed list with icons (MIDI, 3D printing, Arduino, coding, electronics,
laser cutter, welding, woodworking, audio, CAD, arts & crafts, retro computing, PCB design, PC building, social media,
networking, graphic design, biology, sewing, printing), and a **photo**.

**Photo workflow:** upload → cropped to a 500 px square plus a 200 px thumbnail → stored as *pending* → an admin approves
(replaces the live photo) or declines (member is emailed). Members can mark the photo private (only members see it).
Members in `active`/`payment-warning`/`honorary` status may see protected photos.

**Directory** (`/members`):
- logged-out visitors see active, non-leaving members who have **not** chosen `profile_private`;
- logged-in members also see private ones;
- a member page shows the public profile; private profiles are hidden from logged-out visitors.

⚠️ Verify: is the logged-out public directory still wanted? It reveals who is a member.

**Groups** (`/groups`): lists each role with its title, description, contact email and members.

### Build status (2026-11-08)

Built in `apps/profiles`. Choices made while building:
- **Profile** (`/account/profile/`): tagline, "about you", skills (the legacy list and keys, 21 skills), website,
  GitHub, X (Twitter), Facebook and IRC (a nickname only: legacy linked to freenode, which has closed; Google+ is
  dropped). Pasted profile addresses and "@name" are trimmed to the username. "Keep my profile private" and "only
  members see my photo" are on the same page. Every member has a profile (made with the member; the import makes
  them from `profile_data`).
- **Photos:** JPEG, PNG or WebP up to 15 MB, turned the right way up, cropped to a square from the middle (no
  cropping tool), stored as 500 px and 200 px PNGs with the camera's metadata (e.g. location) removed. A new upload
  replaces one waiting. Approving and declining are in the admin (Members → Member photos, which opens on the
  waiting ones), for anyone with the "change member photo" permission; approving sets "photo approved" (logged in
  the audit log) and declining emails the member. A member can delete their own photo (a key holder is warned it
  stops their fob opening the door). Photos are served only through BBMS, after checking the viewer may see them.
  The optional photo at registration (03 §3.1) became a "next step" on the account page instead: a file on the long
  registration form is lost whenever another field has an error.
- **Who sees photos marked "only members":** members who may be in the space (active, leaving, honorary), and
  admins who approve photos. Legacy also allowed payment-warning, which no longer exists.
- **Directory** (`/members/`): photo (or initials), name, key holder and trustee (the `trustees` role) badges, with
  a name search and a skill filter. Listed: active and honorary members who aren't banned. **Members** (active,
  leaving, suspended, honorary, or staff) see everyone listed; people who are still setting up or have left don't
  see it. **Visitors** see it only if the new setting "show the member list to visitors" is on (**off** to start
  with, pending the trustees' decision, 01 §1.7 Q7), and never private profiles. A member can always see their own
  page.
- **Member page** (`/members/<id>/`): photo, tagline, description (plain text with line breaks), links, groups
  (members only), skills with icons. The icons are legacy's (The Noun Project, CC BY), credited at `/credits/`;
  "arts and crafts" has no icon, as legacy's had no licence file.
- **Groups** (`/groups/`, members only): each role's title, description, contact email and Discord channels
  (linked on Discord, 06 §6.14; a group can have several, as groups are broader than the server's topics), edited in
  the admin (Users → Groups), where a role can also be hidden from the page. The import fills them from legacy's
  roles (its private role email isn't shown, so isn't kept; its Slack channel names are dropped with Slack).
- Admins are told in their notifications when a photo is waiting for approval (06 §6.5).

## 6.2 Storage: boxes and lockers

Boxes and lockers follow **different rules** (decided 2026-11-06).

### Today
- Boxes are all the same size (**19 L**). The legacy code still has volume units, a 19-unit allowance, £5 deposits
  and box assignments, but these are obsolete: the £5 deposit is hidden from members, and nobody tracks which box belongs to whom.
  Members label their box clearly with their name.
- The box fee is charged through a **virtual equipment item, "Member Box"**, marked as requiring an induction, with a
  one-off access fee. Paying that "induction fee" records a payment (reason `induction`) and a paid induction for the
  item. Confirmed on production (2026-11-07): equipment id 41, slug `19l-box`, induction category `Box`, access fee £15,
  created 2023-04-02. The first box payment recorded through it is dated 2024-09-04; box fees paid before then were
  taken outside BBMS, so those members won't be flagged automatically and the storage team ticks them.
  Production check (2026-11-07, `migration/queries/member_box_check.sql`): 15 members would be flagged (8 active,
  1 leaving, 6 left), all £15 and all paid (Direct Debit 8, card 4, credit 3); no failed payments, duplicates or
  other equipment sharing the `Box` category.
- Lockers aren't in BBMS today.

### Boxes (decided 2026-11-06: a simple flag)
- BBMS records only **whether a member has paid for a box**: a "box paid" flag on the member, with the date and the
  payment it came from. There is **no box inventory**: no box numbers, locations, assignments, claiming or releasing.
  Members label their own box with their name, as now.
- **Fee:** one-off and **non-refundable** (a setting; currently £15). Paying it sets the flag.
- **Paying:** a member without the flag can pay the box fee themselves, by credit, Direct Debit or card (the amount
  is worked out by the server). The storage team or an admin can also set the flag and record a fee paid outside
  BBMS (cash or bank transfer), or clear the flag with a reason (audit-logged).
- ❓ Does the flag stay if a member leaves and later rejoins? Suggested: yes, a box is paid for once per member.
- **At cutover** (decided 2026-11-07): members with a **paid** induction for "Member Box" get the flag (08 §8.2), and
  the "Member Box" equipment item is removed. The box fee setting starts from that item's access fee.
- The storage team can see a list of members with the flag, and of flagged members who have **left**, so they can
  check the space for boxes labelled with those names.

### Lockers (inventory admin-editable)
- Each locker has a **location** in the space (a managed list, e.g. "Workshop wall") and a **number**. Location +
  number is unique and is how people refer to it ("Workshop wall locker 12").
- Each locker has a **size**, from a managed list of locker sizes (physical sizes, e.g. "Large").
- **Default rents are set per size and location** (changed 2026-11-07): each combination of location and size has
  its own **default monthly rent**, e.g. "Large lockers on the Workshop wall: £8; Large lockers in the Office: £10".
  A locker can only be added once its size and location have a default rent (or it has its own advertised price).
- Admins add, move, renumber and resize lockers. A locker can't be removed while it's rented; a locker that has ever
  been rented is **retired** rather than deleted, so its history is kept.

- **Status** of each locker: **available**, **rented**, **reserved for trustees**, or **out of use**. Members can
  only rent available lockers. Admins can mark a locker reserved (with a note of what for) or out of use (e.g.
  broken), but only while it isn't rented. This is how a trustee **overrides the availability advertised for an
  empty locker**: reserved and out-of-use lockers aren't shown to members. "Rented" isn't stored: it means the
  locker has an open rental.
- **Limit:** members may rent up to a **maximum number of lockers** (a setting; ❓ suggested 1). Admins can set a
  **different limit for an individual member** at their discretion, with a reason. The override is audit-logged and
  shown on the member's admin page.
- **Rent:** charged **monthly** while the member holds the locker. There are two kinds of price override (changed
  2026-11-07), both set by a trustee in exceptional circumstances (including £0), each with a reason and
  audit-logged:
    - **What one member pays for their locker** (an override on the **rental**): e.g. a reduced rent for a volunteer.
      It belongs to that rental, so it **ends automatically when the rental ends** and the next renter pays the
      default.
    - **The price advertised for an empty locker** (an override on the **locker**): e.g. a cheaper price for a
      locker with a dented door. Members see it on the lockers page, and whoever rents that locker next pays it: it
      moves onto their rental (as above) and is cleared from the locker.
    - So the price a renter pays = their rental's override if set, otherwise the default rent for the locker's size
      and location.
    - ❓ When an admin changes a default rent, should existing renters pay the new rent? Suggested: yes, from
      the first charge at least 30 days after they've been emailed about it. (Built 2026-11-08 as suggested: a lower default applies at once; a higher one is emailed and applies from the first charge 30 or more days later. Renters with an override aren't affected.)
- **Renting (self-service):**
    1. The member picks an **available** locker, within their limit.
    2. They need a way to pay monthly: a Direct Debit mandate, or member credit (with or without Direct Debit as a
       backup). Card-only payers can't rent until they set one up.
    3. The first payment is taken immediately. ❓ Suggested: a pro-rata amount for the days until their next
       payment day, then the full rent on each payment day.
    4. The locker becomes **rented** to them straight away.
- **Monthly billing:** locker rent is billed on the member's **payment day** by the nightly billing job (03 §3.6),
  alongside their subscription. A Direct Debit member gets **one** GoCardless payment per payment day covering
  their subscription and rent, so they see one debit and pay at most one failure fee. Honorary members, who pay no
  subscription, still pay locker rent, and so do suspended members, who keep their lockers (decided 2026-12-17).
- **Unpaid rent:** if a rent payment fails, the member and the storage team are notified and it's retried as the
  Direct Debit retry policy says (03 §3.6). ❓ Suggested: after **30 days** unpaid, the storage team may empty the
  locker and release it.
- **Giving it up:** by the member, or by the storage team or an admin. Rent stops from that day. ❓ Suggested: no
  refund for the rest of the month already paid. The rental's price override ends with it and the locker becomes
  available at its default rent.
- **When a member leaves**, rent stops when their membership ends, and the storage team is told to clear and release
  any lockers they held (and, if they'd paid for a box, to look for a box labelled with their name).

### Pages
- **Members:** available lockers by location and size with their monthly rent; their own lockers and locker limit;
  whether they've paid for a box, with a button to pay if not.
- **Storage team and admins:** every locker with its status, holder, rent (overrides marked) and start date;
  filters by location and status; lockers with unpaid rent; lockers held by members who have left; members with
  the box flag, and flagged members who have left.

❓ Should the **storage team** also manage the locker inventory (locations, numbers, sizes, rents, reservations), or
admins only? (Built either way: it's ordinary admin permissions, given to the storage role or not.)

### Lockers: build status (2026-11-07)

Built (`apps/storage`):
- **Inventory** in the admin (Storage): locations, sizes, the **default rent for each size in each location** (in
  pounds), and lockers with their number, size, availability and advertised price. A locker with a rental history
  can't be deleted, only retired.
- **Both price overrides** and **availability** as described above. Changes go through one set of rules, which
  refuse what isn't allowed (e.g. reserving a rented locker, an override without a reason) and record every change,
  with who, when, old and new value and the reason, in a read-only "locker changes" log.
- **Limits:** the usual limit is a setting (02 §2.8, starting at 1); a trustee can give a member their own limit,
  with a reason, which shows on the member's admin page. Lowering a limit doesn't take lockers away.
- **Rentals in the admin:** the storage team or an admin gives an available locker to a current member (within their
  limit), changes what that member pays, and ends the rental.
- **Pages:** members see available lockers by location with their monthly rent, and their own lockers, rent and
  limit (`/lockers/`, linked from the account page). The admin's locker list shows status, holder, rent (overrides
  marked) and start date, filtered by status (including "rented by someone who has left"), location and size.

Built with billing (03 §3.6): **monthly rent charges** with the subscription (one Direct Debit for both), unpaid
rent (the storage team is emailed when a rent payment finally fails), rent charges not yet billed are cancelled when
a rental ends, and rentals end when a member leaves. Built 2026-11-08: **self-service renting** and **rent notice** (below).

### Self-service renting: build status (2026-11-08)
- On `/lockers/` a member (active or honorary, within their limit, with a confirmed email address) picks an
  available locker, sees what they'll pay, and rents it. **Any payment method** (decided 2026-12-22): rent is paid
  the same way as the subscription (03 §3.7). Only a Direct Debit payer without a mandate is told to set one up.
- **First payment** (the suggested rule): the rent for the days from today to the member's next payment day
  (rent × days ÷ days in that month's cycle, rounded to the penny); renting on the payment day itself pays a whole
  month. It's taken at once: by Direct Debit for a Direct Debit payer, otherwise **from credit** (also for PayPal,
  standing order and cash payers, who top up by card or PayPal first if they need to; a credit payer with too little
  and a mandate as backup is billed by Direct Debit). Too little credit and no backup, or GoCardless unreachable, and
  nothing is rented: no locker before the money is there. A first payment
  under **£1** (renting the day before the payment day) isn't taken, as GoCardless can't collect less. It's recorded
  as a locker-rent charge marked "first rent", whose amount billing never recalculates; from the payment day the
  full rent is billed with the subscription as before. An honorary member with no payment day gets today's.
- A member can **give up** their own locker from the same page: rent stops that day, no refund.
- The member is emailed when they rent; the storage team is emailed and notified when a locker is rented or given up.
- Lockers given out by the storage team in the admin are still billed from the next payment day, with no first
  payment.
- **Rent notice:** each rental keeps the default rent the member agreed to. When an admin changes a default rent,
  renters without an override are emailed; a lower rent applies at once and a higher one from the first charge 30
  or more days after the email. Charges are billed at the rent for their date. The members' page and the admin show
  an upcoming rise.

**Box flag (built 2026-11-08):** members have a "box paid" date and the payment it came from. Recording a box fee
payment in any way (card, Direct Debit, credit, cash or manual, in the admin or through the member's own pages)
sets it. A pending Direct Debit counts; if it finally fails the flag goes. The storage team can tick it for a fee paid
outside BBMS, or clear it, on the member's admin page (Storage), giving a reason each time; both are logged in "locker
changes". The member list can be filtered by box (paid, paid but left, none). A member with the flag isn't offered the
fee again, and sees their box status on their account page. When a member leaves, the storage team is told if they paid for a box.
The legacy import sets it from a paid "Member Box" induction.

Related policies: *member storage*, *3-week bins*.

## 6.3 Proposals and voting

**Built** (`apps/proposals`). Decided with the user 2026-11-08: current members vote; a quorum setting; a secret
ballot; new proposals announced by email and on Discord.

- **Write** (trustees, in the admin: Proposals and voting → Proposals): title, description (markdown), start date
  (today or later) and end date (on or after the start). Default window: today to three days from now. Voting is open
  from the start of the start date to the end of the end date (UK time). A proposal can be changed or deleted only
  until voting starts. The list page links to the admin for those allowed to add proposals.
- **Read**: members (anyone who sees the member directory: active, leaving, suspended or honorary, and admins), at
  `/proposals/`. The description's markdown is shown safely: raw HTML is shown as text and only http(s), mailto and
  on-site links are kept (`apps/core/markup.py`).
- **Vote** (current members: **active, leaving or honorary**, not banned, and not storage-only accounts with the
  `storage-box-user` role): **For (+1)**, **Neutral (0)**, **Against (−1)** or **Abstain**. Members can change their vote
  while voting is open. Votes are stored as integers (abstain: no value, flagged). The account page lists open
  proposals the member hasn't voted on.
- **Secret ballot**: a member sees their own vote and how many members have voted so far; everyone sees the totals
  once voting has closed. The admin shows who voted, never how.
- **Opening** (`update_proposals`, hourly): when voting opens, the number of members who can vote and the quorum
  setting are fixed on the proposal, every voter is emailed, and the bot posts in the Discord announcement channel
  (`DISCORD_ANNOUNCEMENT_CHANNEL_ID`).
- **Counting** (the same job, after the end date): for, neutral, against, abstentions. **Quorum** (Settings →
  Proposals, `proposal_quorum_percent`, default 0 = none): at least this percentage of the members who could vote
  when it opened must vote, abstentions included. A proposal **passes** if the quorum is met and more members voted
  for than against (`result = for − against`). The result is posted on Discord; a Discord failure is retried by the
  next run.

⚠️ Still open: the constitution's quorum rule (01 §1.7, Q2): set the quorum setting once it is known.

## 6.4 Expenses (reimbursement)

**Built** (`apps/expenses`, 2026-11-08).

- **Claim** (`/expenses/claim/`; members, for themselves only): category (legacy's list plus "other"), description,
  amount (in pence; at most the "largest expense" setting, £1,000 like legacy), date of purchase (not in the future),
  receipt (**required**: JPEG, PNG or PDF, up to 10 MB). Photos of receipts are re-saved, which removes the camera's
  metadata (e.g. where it was taken); PDFs are kept as sent. Receipts are private files with random names, served
  only through BBMS (`/expenses/<id>/receipt/`, sandboxed).
- Everyone who can approve expenses is told about each new claim, in BBMS and by email (legacy emailed a fixed
  trustees@ address).
- **Approve** (the "approve expenses" permission: admins, or a role given it): **credits the amount to the member's
  credit** (a `balance` payment from `reimbursement`, reference = the expense id), so the member can spend it or request
  a withdrawal. It can only happen once; **nobody decides on their own claim**.
- **Decline**: needs a reason, which the member is sent. Approved and declined are final: a mistake is put right
  with a correcting payment.
- The member is told in BBMS (legacy's keys `<id>-expense_approved` / `<id>-expense_declined`) and by email.
- A member can **withdraw** a claim still waiting; it's deleted with its receipt.
- **Lists** (`/expenses/`): members see only their own claims; those who can approve, and the `finance` role ("see
  all expenses" permission, given by the import), see everyone's, filtered by member and status, sorted, 25 a page.
  The admin (Expenses) is a read-only record; decisions are made on the expense's page, next to the receipt.
- **Which machine** (requested by the trustees, 2026-11-08): a claim can name the machine it was for (optional; a
  part, a repair, its consumables). Approvers and finance can set or correct it on the expense's page at any time,
  and filter the list by machine. Approved expenses for a machine count against what it has made (04 §4.9).
  Legacy had no such link, so imported claims have none until someone sets it.

## 6.5 In-app notifications

- Created by the system (trusted status granted, expense approved/declined, device offline, …), deduplicated by a hash.
- `/notifications`: member's list; mark read/unread (own notifications only).

- **On members' phones (added 2026-12-24):** a member can turn on notifications for a device on `/notifications/`; from
  then on every notification in their list also arrives on that device (Web Push), and tapping it opens it (marking it
  read). The site is installable (Add to Home Screen); on an iPhone or iPad push only works from the installed app.
  Devices are per member: a member can turn one off, or every one (a lost phone), and signing out of a device turns
  it off there. What's sent is only what the list shows. Built in `apps/notifications/push.py`; the shadow site never sends.

### Build status (2026-11-08)

Built in `apps/notifications`. Anything that wants to tell a member something calls one function, `notify(member,
message, kind=, key=, url=)`; `notify_role(role, ..., admins=True)` tells everyone in a role (and the admins:
superusers and the `admin` role). Choices made while building:
- **A notification** is plain text (escaped when shown), with an optional link to a page on this site (anything else is
  refused, so a notification can't send a member elsewhere). It's unread until the member reads it, or follows its link.
- **`key` stops repeats** (legacy's `hash`): a member can have only one notification with a given key, and a second
  is quietly dropped. Leave it out for something that can happen again.
- **`/notifications/`** lists the member's own, newest first (25 a page, "show only unread", "mark all as read"),
  with mark read or unread on each. The page header shows how many are unread. The admin has a read-only list.
- **Who is told what:**

  | When | Who is told | Key |
  |---|---|---|
  | Made trusted | the member (with the email) | `trusted_status`: once ever, as legacy |
  | A member changes their address | the `trustees` role and the admins | one per change |
  | An address change is approved or declined (by an admin, in the queue or on the member's page) | the member | none |
  | A trustee checks a proof of identity | the member, and by email (03 §3.1) | none |
  | A member uploads a photo | the admins | one per photo |
  | An admin adjusts a machine session's times | the member: old and new times and any refund or extra charge (05 §5.6) | none |
  | A machine's team is told (reported out of order or fixed, due for a service) | the machine's role; the admins if it has none | none |
  | A monitored device is quiet for over an hour (05 §5.5) | the `acs` role and the admins | one per outage |
  | A member claims an expense (§6.4) | everyone who can approve expenses, except the claimant | `<id>-expense_submitted` |
  | An expense is approved or declined (§6.4) | the member | `<id>-expense_approved` / `<id>-expense_declined` (legacy's) |
  | A trainer or admin signs a member off on a machine (05 §5.8) | the member | none |
  | A waiting member's vouching score reaches the threshold (05 §5.10; built 2026-11-15) | the `trustees` role and the admins | `<member id>-vouch_threshold`, once per member |

- Proposals don't use notifications: voters are emailed when voting opens, and the bot posts on Discord (§6.3).
  The account page lists open proposals the member hasn't voted on.
- Notifications aren't emailed or sent to Discord; the emails in §6.6 are separate.
- The import brings in legacy's notifications (08 §8.2), read and unread, keeping their `hash` as the key.

## 6.6 Email

| Email | Trigger |
|---|---|
| Welcome | Status leaves `setting-up` |
| Payment warning | Status → `payment-warning` (legacy, see 03) |
| Suspended | Status → `suspended` |
| Left | Status → `left` (mentions any lockers to empty, and their box if they paid for one) |
| Subscription paid from credit failed — trying Direct Debit | Nightly billing |
| Subscription payment failed (insufficient credit) | Nightly billing |
| You are now a trusted member | Admin grants trusted |
| Proof of identity checked / please send again (with the trustee's note) | A trustee records an ID check (03 §3.1); new |
| Photo declined | Admin declines photo |
| New expense (to trustees) / expense approved / declined | Expenses |
| Feedback (to trustees) | Member submits feedback form |
| Withdrawal request (to trustees) | Member requests credit withdrawal — **change: don't email bank details** |
| Password reset | Forgotten password |
| Confirm your email address | On joining, and when asked for again (03 §3.1). **Built** |
| Confirm your new email address / a change was asked for / your address was changed | Changing the login email: the link goes to the new address, a warning to the old one, and a notice to the old one once it's done (03 §3.1). **Built** |
| Group notification | See below |

**Group email** (`/notification_email/create`): admins can email **all active members**; `laser` role holders can email
**all laser-trained members**; anyone with a role can send a test to themselves. Generalising this to every equipment team was **decided
2026-11-09: who may email which groups is an admin setting** (built, below).

### Group email: build status (2026-11-09)

Built in `apps/group_email`.
- **Who may send to whom** is a list of rules the admins edit (admin → Group email → Who can send group emails). A
  rule names who can send and which group they can email:
  - **Who can send:** the members of a role; **each machine's team** (the role that looks after it); or **each
    machine's trainers**. One "each machine's team" or "each machine's trainers" rule covers every machine, so it
    answers "any equipment team can email its trained members" without a rule per team.
  - **Which group:** all current members, trusted members, key holders, the members of a role, the members trained on
    a machine, or the members waiting for training on a machine (paid, not yet signed off). Machines that share an
    induction category share these groups. A machine's team or trainers can email only about their own machines. A
    role can be given one machine, or (left empty) every machine it looks after.
  - **Admins** (superusers) may email every group: they set the rules anyway.
  - Senders must be current members (active, leaving or honorary) and not banned.
- **Who gets it:** current members (active, leaving or honorary), not banned, with their login turned on. Suspended
  and left members don't.
- **The import** adds one rule matching legacy: the `laser` role may email the members trained on `laser`. Legacy's
  "admins email all members" needs no rule.
- **Sending** (`/group-email/`, linked from the account page for anyone who can send, and from a machine's page
  for those who can email its trained or waiting members): choose the group, write a subject and a plain-text
  message, then **Send me a test** (to yourself only, marked "[Test]") or **Check who it goes to**, which shows how
  many members will get it. The send button appears only after checking, and sending a different group from the one
  checked shows the check again instead of sending.
- One email, **blind-copied** in batches of 50 (nobody sees anyone else's address, and batches stay under mail
  providers' recipient limits). **Replies go to the sender.** A footer says who sent it and to which group.
  Legacy sent one email per member from a queue; batches are sent straight away, so a few hundred members take a few
  seconds.
- **A record** of every group email (sender, group, subject, message, how many got it, how many the mail server
  refused) is kept, read-only, at admin → Group email → Group emails. Senders see theirs on the page.
- Nothing is sent during a dry run (the shadow site, 08).
- Not built: there's no opt-out. Group emails are about membership and the machines members use.

## 6.7 Activity

- `/activity`: door and equipment activity for a chosen day (previous/next day navigation), visible to **every member**.
  This is agreed policy (confirmed 2026-11-05).
- Offline entries uploaded by v2 devices appear at the time they happened, marked as offline (05 §5.4).
- Non-keyholders' door **check-ins** appear too (05 §5.2), so the page shows everyone who tapped in, not just keyholders.
- **Live occupancy** (added 2026-11-07): a "who's in now" view. A member counts as **in the space** from their entry
  tap (keyholder entry or check-in) until they tap the **exit reader** (05 §5.2), or until they've had no fob activity
  (taps or machine sessions) for a set time. Because tapping out is a courtesy, the count is a best estimate.
  The timeout is an **admin setting** (decided 2026-11-07; default 4 hours after their last fob activity, with
  everyone cleared at 4am). Logged-in members see the names (agreed policy: members may see who's in the space).
  Showing a **public count** on the website (e.g. "3 people in the space", never names) is an **admin on/off
  setting** (decided 2026-11-07).
- Dropped: the "reveal door key" button (the emergency PIN is defunct) and the Pusher real-time feed.

### Build status (2026-11-08)

Built in `apps/access` (`activity.py`, `activity_views.py`). Choices made while building:
- **`/activity/`** ("Who's in" in the header), for members (anyone who sees the member directory): the "in the space
  now" panel at the top, refreshed every minute with HTMX, then the chosen day (today by default; previous / next
  day and a date picker, never the future), newest first: front-door entries, check-ins, tap-outs and machine
  sessions started that day (with their length), each with the member's photo or initials. Offline taps are marked
  "recorded offline". Refusals aren't shown (legacy showed only successful taps too). Members who aren't in the
  directory (e.g. leaving) are shown by name without a link or photo.
- **In the space now**: from an entry tap or check-in until a tap-out; gone after the timeout without fob activity
  (door taps and machine use, including heartbeats); everyone gone at the reset hour. **Also**: anyone with a machine
  session running now counts as in, even without a door tap (someone let them in), shown as "using the …".
- **Settings → Who's in**: the timeout (4 hours), the reset hour (4am) and the public count (off).
- **Public count** (when on): "N people are in the space now" on the home page for visitors, and
  `GET /occupancy.json` → `{"in_space": N, "as_of": "<time>"}` (any website may fetch it), 404 when off. Never names.
- **On the readers by the door** (built 2026-11-09): entry and exit readers' tap replies carry the count, and
  `GET occupancy` and `GET photos/{id}` serve the list with photos for a screen by the door (05 §5.4, "Occupancy
  screen"). Private profiles are counted without a name or photo there.

## 6.8 Resources and policies

- `/resources`: index of policy documents; `/resources/policy/{name}` renders a markdown policy (public).
- Current policies: rules, code of conduct, grievance procedure, member agreement, member storage, 3-week bins,
  permaloan, trusted member.
- **New:** keep policies as markdown files in the repo (reviewed via pull request), or make them editable by admins ❓.

### Build status (2026-11-09)
- Built as markdown files in the repo (`apps/core/policies/`), the way the member agreement and rules already were;
  making them editable by admins can come later if the trustees want it. All eight legacy policies are there, with
  their wording unchanged (only headings and lists fixed so they render). ⚠️ Some wording is out of date and is for
  the trustees to update: the mailing list and IRC (now Discord), and boxes "up to 19 L" (06 §6.2).
- `/resources/` lists them (core rules, then other policies) and `/resources/policy/<name>/` shows one; both are
  public. Logged-in members also see a pointer to Discord and to the feedback form. Every page's footer links to
  the resources page, and for logged-in members to the stats and feedback pages.

## 6.9 Feedback

A member-only form whose comments are emailed to the trustees.

Built 2026-11-09: `/feedback/` (footer link) for current members. The comments are emailed to everyone in the
`trustees` role and also kept (admin → Feedback, read-only), so nothing is lost if the email can't be sent. Legacy
emailed the original developer rather than the trustees.

## 6.10 Admin tools

- **Members list** (`/account`, admin): paginated, sortable, toggle "show left members".
- **Roles** (admin): create/edit roles; add/remove members.
- **Key fobs** (admin today; a permission a role can be given): issue free to an active member, mark lost, found
  again.
- **Physical keys** (admin): record the key deposit and the key issued and returned.
- **Trust and key review** (admin): members without a key, with their visits, hours in, the trusted members who
  were in at the same time and the checks a key needs; no threshold (05 §5.10). **Built** (2026-11-09; reworked
  2026-11-10), with a vouches column (2026-11-15, 05 §5.10).
- **Vouching** (members, built 2026-11-15): active members vouch for, or raise a concern about, members
  waiting for trusted status; trustees are told at a threshold and see who vouched (05 §5.10).
- **Log viewer**: dropped; replaced by hosted logging and error tracking (01 §1.8).
- **Settings** (admin only): prices, limits, grace periods and names listed in 02 §2.8.

In the new system, most of these should be the framework's **admin interface** rather than hand-built pages.

## 6.11 Authentication

- Login with email + password; "remember me".
- Forgotten password → emailed reset link.
- **New:** the email address is confirmed by a link (03 §3.1) and can be changed by the member, with their password.
- Banned users can log in but are refused on every protected page. **New:** refuse at login with a clear message.
- **New:** rate-limit login and password reset; optional 2FA for admins.
- BBMS is also the **single sign-on provider for Moodle** ("Log in with BBMS", 6.12).

### Build status (2026-11-09)

Built in `apps/signin`. Choices made while building:
- **Banned members are refused at login** with "This account has been banned, so you can't log in. If you think
  that's a mistake, please contact the trustees." It's only said once the password is right, so it reveals nothing
  to anyone else. A member banned while logged in is logged out on their next page, with the same message (this
  replaces Moodle's separate "you can't log in to Moodle" page in practice, though that check stays).
- **"Remember me"** ("keep me logged in on this device", ticked to start with): unticked, the login ends when the
  browser closes; ticked, it lasts Django's default two weeks.
- **Rate limits**, counted in the database (the site runs several workers, each with its own memory):
  - logins: 5 wrong passwords for one email address in 15 minutes, then that address waits 15 minutes; 30 failures
    from one visitor's IP address in 15 minutes. A successful login clears the address's count;
  - password reset emails: 3 for one address an hour, 10 from one visitor an hour;
  - two-factor codes: 5 wrong codes for one member in 15 minutes, then back to the login page.
  The limits by email apply whether or not there's an account, so the messages never show who has one. Email
  addresses and IP addresses are stored only as keyed hashes, and attempts are deleted after a day. Limits per IP
  address need `CLIENT_IP_HEADER` (the proxy's header with the visitor's address; deployment §5.4); without it they
  are off, as every visitor would seem to come from the proxy and one limit would lock everyone out.
- **The admin site's own login page isn't used**: `/admin/login/` sends people to the normal login page, so every
  login is limited and checked the same way.
- **Two-factor login** is open to **every member** (Account → "Two-factor login"), not only admins: codes from any
  authenticator app (TOTP, 6 digits every 30 seconds), set up by scanning a QR code and entering a first code. Each
  code works once. Turning it on gives **10 one-off recovery codes**, shown once and stored only as hashes; new ones
  can be made, and it can be turned off, with the member's password.
- With two-factor on, the password alone doesn't log in: the code must follow within 5 minutes.
- **The admin site**: anyone with two-factor on gives a code before using it, even in a session that started before
  they turned it on. The new setting **"admins must use two-factor login"** (Settings → Logging in; **off** to start
  with, so admins can set it up first) sends any admin without it to set it up before the admin site opens.
- **Lost phone and recovery codes**: an admin switches the member's two-factor off in the admin (Logging in →
  Two-factor logins → action), after checking who's asking. Only who has it on is shown there, never the secret.
- TOTP is written out in `apps/signin/totp.py` (about 40 lines, checked against RFC 6238's test values) rather than
  adding a package; the QR code uses `segno`, already used for device screens.

## 6.12 Moodle (online training) integration

Added 2026-11-07. The space runs **Moodle** on a separate server, with online training courses for some of the more
complex or fragile machines.

### Today
Moodle's only link to BBMS is its **"External database" login**: it reads BBMS's `users` table directly over MySQL
(a `moodle` MySQL account and a firewall rule for Moodle's server, <moodle-server-ip>), so members use the same email and
password on both. Nothing in the BBMS code knows about Moodle. This **can't continue** with the new system (different
database, different password format, no open database port), so Moodle's login must change at cutover (08).

### Single sign-on: "Log in with BBMS" (decided 2026-11-07)
- BBMS acts as an **OpenID Connect provider** (Django: `django-oauth-toolkit` with OIDC). Moodle uses its built-in
  **OAuth 2** login with a custom "BBMS" service, shown as a "Log in with BBMS" button. Passwords live only in BBMS.
- Claims sent to Moodle: `sub` (the member's BBMS id, which never changes), `email`, `email_verified`,
  `given_name`, `family_name`. Moodle maps `sub` to the user's **ID number** so BBMS can find them later.
- Moodle's own sign-up and password login are switched off (admins keep a local fallback login).
- ❓ Who may log in to Moodle? Suggested: any BBMS account that isn't banned, including members still setting up,
  so they can do online training before or soon after joining.
- ⚠️ Verify on the space's Moodle version: OAuth 2 login (Moodle 3.3+), mapping a claim to ID number, and how
  existing accounts (created by the database login) are switched to OAuth 2 and linked. Rehearse on a copy of Moodle.

### The general induction course (decided 2026-12-03)
- The general induction can also have a Moodle course (an admin setting). Members whose induction was assumed by the
  legacy import must complete it within a grace period of entries (05 §5.9). Completion is checked like an equipment
  course's (below): the member's button, and the 15-minute job, which also checks members in a grace period.

### Linking equipment to courses
- Each piece of equipment can have a **Moodle course** (its course id). The equipment page and the member's training
  list show a link straight to that course on Moodle, and whether the member has completed it.
- Machines that share an induction category (5.8) normally share a course.
- The Moodle site address is a setting.

### Checking completion
- BBMS asks Moodle through its **web services API** (`core_completion_get_course_completion_status` for a user and
  course; `core_user_get_users_by_field` to find the Moodle user by ID number, falling back to email). BBMS uses a
  dedicated Moodle web-service account and token with the minimum permissions; the token is a BBMS secret.
- ⚠️ Each linked course must have **course completion** set up in Moodle.
- BBMS **stores** each completion (member, course, completed at, last checked). **Machine access and sign-off use
  the stored record only; BBMS never calls Moodle while a fob is being checked**, so a Moodle outage can't block
  machines.
- When BBMS checks:
    1. when a member presses **"I've finished the course, check now"** on the equipment page;
    2. when a trainer opens their sign-off list (5.8);
    3. every **15 minutes**, a scheduled job checks members waiting for sign-off on machines with a course.
- Later, optionally: a Moodle webhook plugin could notify BBMS the moment a course is completed.
- Once recorded, a completion stays until an admin clears it. ❓ Should online training expire and need redoing
  (e.g. every 2 years) for some machines? Suggested: no, not at first.
- ❓ Members already signed off on a machine before its course was added: suggested, they **keep access** without the
  course, unless an admin ticks "require the course for existing users" on that equipment.

### Build status (2026-11-09)

Built in `apps/moodle` (and `apps/equipment` for the sign-off). Choices made while building:

**"Log in with BBMS"**
- BBMS is an OpenID Connect provider (`django-oauth-toolkit`), with **only** the endpoints Moodle needs: `/o/authorize/`,
  `/o/token/`, `/o/userinfo/`, the discovery document and the key list. The toolkit's own pages for registering
  applications and tokens are **not** switched on, so no member can register an application of their own.
- Moodle is registered once, with `manage.py setup_moodle_sso`, which prints the endpoints and the client secret (shown
  once; BBMS keeps a hash). Members aren't asked "do you allow this?", as Moodle is the space's own site.
- Claims: `sub` (the member's BBMS id), `email`, `given_name`, `family_name`, `name` and `email_verified`. Tokens last
  10 minutes and are signed with `OIDC_RSA_PRIVATE_KEY`; without that key the provider is off.
- **Only a confirmed email address may sign in to Moodle** (03 §3.1), so `email_verified` is always true. Without
  that, anyone could join BBMS with another person's address and, if Moodle links logins to existing accounts by email,
  take over that person's Moodle account. A member who hasn't confirmed is sent to a page that explains and offers a
  new link. Imported members keep legacy's confirmed flag; the rest are asked to confirm.
- Who may log in: any account with a working login, a **confirmed email** and that **isn't banned** (including
  members still setting up), as suggested. A banned member sees a short "you can't log in to Moodle" page.
- PKCE isn't required, as Moodle's generic OAuth 2 login doesn't send it; the client has a secret, which is what
  protects the code. ⚠️ Verify against the space's Moodle version.

**Course completion**
- BBMS asks Moodle for two things only (`core_user_get_users_by_field`, `core_completion_get_course_completion_status`)
  with a dedicated account's token (`MOODLE_TOKEN`). Moodle's address is an admin setting (Settings → Moodle).
- It finds the Moodle user by **ID number** (the BBMS id), then by email, and remembers who they are
  (`MoodleAccount`; spec 02 puts this on the member, but a separate table keeps the members app untouched).
- A finished course is stored as a `TrainingCompletion`, and the member is told in their notifications. Machine access
  uses **only the stored record** (05 §5.3). An admin can **clear** a completion (Equipment → Training completions →
  action); it then only comes back if Moodle reports the course finished again *after* it was cleared.
- **When BBMS checks:** the member presses "I've finished the course, check now" on `/account/training/` (not more than
  once every 30 seconds per course); a trainer opens the sign-off list (Inductions → "Waiting for training", up to 25
  members at a time); and every 15 minutes (`manage.py check_moodle_completions`) for members who have paid and are
  waiting. A check that finds Moodle unreachable stops there, so an outage costs one timeout, not one per member.
  Moodle refusing one member's question doesn't stop the others: a member who has logged in to Moodle but not joined
  the course ("usernotenroled") is told to open the course and press "Enrol me" (fixed 2026-12-24).
- **Sign-off needs the course** (05 §5.8): the admin refuses to mark someone trained until their course is recorded,
  where the machine has one. The sign-off list shows each member's course status. A member signed off before the course
  was required keeps access (the equipment's "course required for existing" flag changes that).
- `/account/training/` (linked from the account page) lists each course, the machines it unlocks, a link to it on
  Moodle, and whether the member has finished it. Each machine's page (`/equipment/<slug>/`, 05 §5.7, built
  2026-11-09) also shows its course, whether the member has finished it, and the "check now" button.
- Not built: the optional Moodle plugin that would tell BBMS the moment a course is finished.

## 6.13 Membership statistics (requested by a trustee, 2026-11-07)

A trustee asked for a member total and a picture of its history, to see the trend.

- **Now:** totals by status (active, leaving, honorary, suspended, setting up), plus joiners and leavers this month.
- **Trend:** a chart of members month by month, with joiners and leavers per month.
- **How history is kept:** the new system records **every status change** with its date, and takes a **daily
  snapshot** of the totals, so the trend is exact from cutover onwards.
- **Before cutover:** the legacy system doesn't record status history, so the trend is **reconstructed** from paid
  subscription charges (members who paid each month), join dates and the last payment of members who left. It's
  labelled as estimated on the chart.
- The legacy stats page (members by payment method, spread of subscription amounts) stays.
- ❓ Who can see membership statistics? Suggested: totals and the trend for every member (as the stats page today);
  money figures (4.9) for finance and admins only.
- Charts are drawn in the browser with a small charting library; no extra service is needed.

### Build status (2026-11-09)
Built on the existing stats page (`/stats/`, every member, as suggested; the money figures stay on the finance pages):
- **Members now:** totals by status, and joiners and leavers so far this month.
- **Month by month** (the last 24 months): a line of members (active or leaving) at the end of each month, and bars
  of joiners and leavers, with the figures also in a table. Chart.js from a CDN; without it the table still works.
- **History:** every status change is recorded (`MemberStatusChange`, written whenever a member is saved with a new
  status, so no code path can miss it), and `snapshot_members` records the totals each night (`MembershipSnapshot`).
  A **joiner** is a member who becomes active or honorary from setting up (or is created that way); a **leaver**
  becomes left.
- **Estimated months** (before the first snapshot, dashed on the chart and marked in the table): members = those
  with a paid subscription charge that month; joiners in the month of their first paid charge; leavers (members
  now left) in the month after their last. Honorary members aren't in the estimate as they pay no subscription.

## 6.14 Discord (requested 2026-11-08)

Discord is now the space's **main way of talking**, and every new member must join the server. Topic channels there
(3D printing, audio, laser, kiln, metalwork, woodwork, …, mostly private) mirror the old BBMS groups; members choose
them on Discord itself (Channels & Roles). The server has a public welcome channel and a channel only former
members can see.

Decided with the requester (2026-11-08):
- **Linked accounts.** A member links their Discord account from BBMS (Discord's OAuth2, scopes `identify` and
  `guilds.join`); BBMS adds them to the server if they aren't on it. One BBMS account per Discord account.
- **It blocks activation.** A member who is setting up can't set up their payment, so can't become active, until
  they've linked Discord and are on the server. Trustees can tick "Discord not needed" for someone, sparingly.
  Members who joined before this aren't held up.
- **Roles follow membership.** BBMS gives the **member** role while someone is a member (active, leaving,
  suspended, honorary) and takes it away when they leave, giving the **former member** role instead (it opens the
  left-members channel). Topic roles are left to Discord.
- **Nickname.** Set to the member's real name when they link, so members know who's who. After that it's theirs to
  change (some members are known by another name at the space).
- **Welcome message.** When BBMS adds someone to the server, its bot posts a welcome for them in the welcome
  channel. The text is a setting (Settings → Discord) with `{mention}`, `{name}`, `{first_name}` and `{space}`; only
  the new member is notified (no @everyone or role pings from the text).

### Build status (2026-11-08)

Built in `apps/discord`:
- `/account/discord/`: link, rejoin the server (if they've left it) or unlink. The account page shows "Join our
  Discord server" as the first next step, and the payment page waits for it.
- The roles are updated when a member's status changes (after it's saved), and the nightly `sync_discord` job puts
  right anything else: an admin's edit, a role changed by hand, a call that failed, a welcome that couldn't be
  posted. It also notices members who have left the server. Admins can run it for chosen members from the members
  list ("Update their Discord roles now").
- The groups page links each group to its topic channels: a group can have several (e.g. a woodwork group with
  #woodwork, #wood-lathe and #tablesaw), each with its name and, to make it a link, its channel id (Users → Groups).
- Members see each other's Discord username on member pages.
- BBMS keeps the member's Discord id and username, never their Discord token (used once, to add them).
- Configuration (environment): `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET` (the application's OAuth2 page; add
  `https://<site>/account/discord/done/` as a redirect), `DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`,
  `DISCORD_MEMBER_ROLE_ID`, `DISCORD_FORMER_MEMBER_ROLE_ID`, `DISCORD_WELCOME_CHANNEL_ID`, and
  `DISCORD_ANNOUNCEMENT_CHANNEL_ID` (new proposals and their results, §6.3). The bot needs "Create
  Invite", "Manage Roles", "Manage Nicknames" and "Send Messages" in those two channels, with its role above the
  member and former-member roles. Without the settings, development and tests use a fake (`/dev/discord/`), and a
  live site doesn't ask members to link Discord (a deploy check warns).
- ⚠️ At cutover: existing members aren't linked. They can link from their account page; the trustees may want to ask
  them to, so the member / former-member roles become BBMS's job.
