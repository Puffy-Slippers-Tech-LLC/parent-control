# Request and Use Later design

This design defines the single-grant flow shared by the kiosk and child overlay.
The [functional specification](Specification.md#saving-pausing-and-using-approved-time)
owns the product requirements. The
[saved-time engineering checks](../tests/integration/README.md#saved-time-engineering-checks)
own installed engineering qualification and the
[E2E scenario recipes](TestAutomation/E2E-Scenario-Recipes.md#save-and-use-a-running-grant-at-the-kiosk)
own the installed customer journeys. The
[Approved time states](SystemDesign/Approved-Time-States.md) design owns what
the Approved time card shows and does in every state.

## Customer contract

A child has at most one approved-time grant. It is **running**, **paused**, or
absent. Today's daily allowance is independent and remains available when
approved time is paused.

On **Request time**, the chosen action determines whether the new grant runs
or is saved. The table applies to fixed-duration requests.

| Action | No grant | Fixed timer running | Paused grant | Rest of the day running |
| --- | --- | --- | --- | --- |
| **Request & use now** | Start the new minutes | Add the new minutes and keep running | Start the saved plus new minutes | Explain. Nothing changes. |
| **Request & Use Later** | Save the new minutes | Explain to pause first. Nothing changes. | Add the new minutes to the saved grant | Explain. Nothing changes. |
| **Pause timer** | — | Save the remaining approved time | — | Explain. Nothing changes. |
| **Use saved time** | — | — | Start the whole saved amount | — |

The first two actions require the selected parent's approval. Pause and Use
saved time act on already-approved time. Merging minutes and changing state
commit together.

### Request & Use Later needs a stopped timer

**Request & Use Later** is for a moment when nothing is ticking. While the card
says **Timer running**, from daily allowance or from a fixed grant, the click
opens the [pause-first explanation](#explanations) and sends no request. This
holds on both surfaces.

A deferred approval therefore only adds minutes to the saved grant. It never
locks the child out, ends a running grant or changes running time. If it fails,
the saved grant stays as it was.

- A child at the desktop always has a timer running. In the overlay the click
  therefore explains in practice, and the request is made at the station after
  **Pause timer**. The card can lag a few seconds behind GNOME and still say
  **Timer paused** there. The broker then refuses the request, as it refuses a
  pause, and the form reads the status again.
- A locked child can still be using daily allowance, because one key press on
  the lock screen makes GNOME count. The station then explains too. The child
  waits for the idle delay, or uses **Pause timer**, which signs them out.
  **Use saved time** follows the same rule.
- A fixed grant that no longer adds time counts as stopped. The approval saves
  the new minutes and clears what is left of that grant in the same step.

### Deadline grants

**Rest of the day** is available through **Request & use now**, including when
time is saved. On successful parent approval, it replaces the entire current
grant, running or paused, with access until the next local midnight. The saved
balance is cleared as part of that replacement. Denial, cancellation, or a
verified failure before replacement preserves the prior grant.

This approval covers the remainder of today. Near midnight, the resulting
interval can be shorter than the grant it replaces. It ends at midnight
regardless of how much the child uses.

While it is running, no request or pause can give the child more time today.
**Request & use now**, **Request & Use Later** and **Pause timer** stay enabled
and all open the same [explanation](#explanations), whatever duration is
chosen. The grant ends at midnight, or earlier if a parent revokes it or turns
screen-time control on or off.

The one exception adds soft-app time. If the child chooses **Rest of the day**
again with **Allow soft blocked apps** while soft-app time ends before midnight,
**Request & use now** asks the parent. Approval keeps the midnight end and
allows soft-blocked apps until midnight. A request without them would change
nothing, because an approval with soft apps blocked keeps the soft-app time
left ([approvals](SystemDesign/Soft-App-Time.md#approvals)), so it opens the
explanation. A deadline without recorded soft-app time has none left.

A deadline that does not end at midnight can only come from outside the
product. **Pause timer** and **Request & Use Later** explain its actual end time.
**Request & use now** replaces it with the new grant, because more time can help
there, and the parent sees that the deadline will end. Only fixed-duration
credit carries forward into further fixed approvals.

## GUI specification and supplied drafts

The two surfaces share **Request time** and **Approved time**. Keep the child
selector shared across both tabs and the approving-parent selector on Request
time. Both forms follow the [opening-tab rule](Specification.md#saving-pausing-and-using-approved-time)
for the initially selected child.

### Request time

![Request time layout reference](images/request-and-use-later/request-more-time.png)

For a fixed-duration request, show one **Estimated remaining time** line in
the footer. It combines today's remaining daily time, the existing fixed
grant (running or saved), and the requested minutes. Use the same estimate
for **Request & use now** and **Request & Use Later**. For example, 1h 18m
including the request plus 58m 15s saved shows **Estimated remaining time:
2h 16m 15s**. Opening the flyout keeps that estimate in the footer. The
flyout contains only the **Request & Use Later** button.

**Rest of the day** shows the local midnight deadline in the footer. While
**Rest of the day** is already running, the footer shows **Approved until**
midnight for every chosen duration, because no estimate could come true.
**Request & Use Later** stays enabled for **Rest of the day**, and its click
explains. It is disabled while the time status is loading or unavailable, and
when the request would exceed the accumulated-credit limit. The parent prompt
identifies any deadline or saved balance being replaced, the selected action,
and its app-policy effect. Loading, validation and request status use the same
footer line.

An immediate approval closes the overlay or returns the kiosk to sign-in after
the usual confirmation. The timer is already running. A successful deferred
approval shows the updated total and saved state on Approved time.

### Approved time

The [Approved time states](SystemDesign/Approved-Time-States.md) design owns
the card's states, its status capsule, the button for each state and every
move between them, on both surfaces. It also owns what starts a saved grant,
including the child entering the desktop.

The page shows the remaining total above **Daily allowance left** +
**One-time grant left**. For example, 7m 54s of daily time and 1h 5m 9s saved
display beneath a total of **1h 13m 3s**. During daily use, the daily balance and
the total count down together while the saved balance stays fixed.
Busy, unavailable, or recovering status uses the
existing progress or retry treatment. Refresh after each action and bind replies
to the selected child.

When **Pause timer** signs the child out, the
[broker](SystemDesign/Broker.md#allowance-pause) performs the sign-out.
**SIGN IN NOW** starts any saved grant, then returns to the overlay's desktop
or returns the station to sign-in after the three-second countdown. GNOME
controls when daily usage is charged.

![Running layout reference](images/request-and-use-later/approved-time-running.png)

The drafts illustrate layout. The [states design](SystemDesign/Approved-Time-States.md#every-state)
defines the display and actions. Reuse
the established accessible [control IDs](TestAutomation/Application-UI-API.md#shared-request-form-and-language-chooser)
for retained actions, duration formatting and the
[localization workflow](SystemDesign/Localization.md).

### Explanations

Three informational dialogs replace a request or pause that cannot help. They
are the same on both surfaces. The first matching row applies:

| Situation | Request & use now | Request & Use Later | Pause timer |
| --- | --- | --- | --- |
| **Rest of the day** is running | Until midnight, except for [soft-app time until midnight](#deadline-grants) | Until midnight | Until midnight |
| **Rest of the day** is the chosen duration | Parent prompt | Cannot be saved | Usual action |
| The card says **Timer running** | Parent prompt | Pause first | Usual action |
| **Timer paused**, or nothing left | Parent prompt | Parent prompt | Not offered |

Until midnight:

> **You can already use the computer until midnight.**
>
> Take a break whenever you like. You can come back at any time until midnight.
> Asking for more time or pausing your timer won't give you any extra time
> today.

Cannot be saved, a title without further text:

> **Rest of the day can't be saved as it won't give you any extra time today.**

Pause first:

> **Pause your timer first**
>
> Your timer is still running. If you want to ask for more time and use it
> later, please pause your timer first.

**Got it** and Escape return to the form. On the pause-first explanation,
**Got it** also switches to **Approved time** and flashes **Pause timer** three
times. Opening a dialog only changes the form. It leaves the grant and the child's session as they were. **Timer
running** is the card's own status, so a dialog and the capsule always agree.
An explanation comes before the check of a custom duration. If the status is not
known yet, **Request & use now** continues to the parent prompt, which names
what the approval replaces.

Other deadline grants reuse the until-midnight dialog with their actual end
time for **Pause timer** and **Request & Use Later**.

### Overlay lock confirmation

With daily allowance used up, **Pause timer** on a running fixed grant asks
the child to confirm the lock. The broker locks after the confirmation.
Cancelling leaves the grant as it was, subject to elapsed time. If a failure
occurs after the screen locks, the refreshed form shows the error when the child
can return. **Request & Use Later** never locks and asks for no confirmation.

While daily allowance is ticking, **Pause timer** shows the sign-out warning
instead: it saves any running grant and signs the child out. See
[Pause timer](SystemDesign/Approved-Time-States.md#pause-timer).

A saved grant starts when the child next
[enters the desktop](SystemDesign/Approved-Time-States.md#entering-the-desktop-starts-a-one-time-grant-saved),
or with **Use saved time** at the kiosk. A child locked out of an open desktop
with daily time exhausted starts it at the kiosk. **Use saved time** there
returns to sign-in with the timer already running. Ordinary password
authentication still applies.

## Customer scenarios

### Start saved time with a new approval

With zero daily time remaining, Riley has **58m saved** and requests **1h**
with **Request & use now**. On approval, the single timer starts at **1h 58m**.
Reopening Approved time shows **Timer running** with the current remainder and
**Pause timer**. Pausing saves the unspent part of that same grant. A later
**Use saved time** starts it once.

### Replace saved time with access until midnight

Riley has **1h 58m saved** and requests **Rest of the day**. The parent
prompt explains that approval replaces those saved minutes with access until
midnight. If Jamie approves at 11:55 p.m., Approved time shows one grant
ending at midnight. **Pause timer**, **Request & use now** and **Request & Use
Later** all explain that Riley can take a break and come back at any time until
midnight. If Jamie approved without soft-blocked apps, Riley can still ask for
**Rest of the day** again with them while their time ends before midnight. At midnight the grant expires and nothing
carries over. If Jamie cancels the first request instead, Riley still has **1h
58m saved**.

### Scenario 1: approve in the kiosk, save the combined grant, use it later

Riley has zero daily time and a fixed timer running. At the kiosk, **Request &
Use Later** explains to pause first. Riley uses **Pause timer** with 18m left,
and the 18m is saved. Jamie then approves another 20m with **Request & Use
Later**. The kiosk shows **Timer paused** with 38m. Waiting and rebooting leave
that amount intact. **Use saved time** starts the 38m and returns to sign-in.

### Scenario 2: pause existing granted time in the kiosk, then use it later

Riley pauses a fixed timer at the kiosk with 18m 42s of approved time
remaining. The same amount is available after exiting or reopening the kiosk.
Starting it and pausing it again saves only the unspent remainder.

### Scenario 3: pause, save and use time from the child overlay

With daily time exhausted, Riley pauses a timer from the overlay. On
confirmation the screen locks and the remaining approved time is saved. Riley
starts the grant at the kiosk.

On another day Riley is playing with 30m of daily time and no grant. **Request &
Use Later** in the overlay explains to pause first. Riley uses **Pause timer**,
which signs Riley out. At the kiosk, Jamie approves 15m with **Request & Use
Later**. The next time Riley enters the desktop the 15m starts and adds to the
daily time left.

## State and time arithmetic

Use one grant state per child. A fixed running grant tracks the native
AccountsService `ActiveExtension` and how many of its seconds were approved
as fixed time. A paused grant stores only the fixed seconds left. A deadline
has an end time and contributes zero fixed seconds.

Let `D` be the remaining daily allowance, `A` the live extension's remaining
seconds, `B` the existing fixed credit, and `N` the new fixed seconds. For a
running fixed grant, `B` is `max(0, A - D)`, limited to the approved fixed
credit. For a paused grant, `B` is the saved amount. Otherwise `B` is zero.

- The fixed-request footer estimates `D + B + N` in either request mode.
- A deferred fixed approval saves `B + N`. It needs a stopped timer, so `B` is
  the saved amount, or zero without a saved grant. A new fixed timer runs for
  `D + B + N`. Extending a running fixed grant retains usable time with
  `max(D, A) + N` and carries forward prior fixed credit that a later usage
  capture may confirm, subject to the
  [credit ceiling](SystemDesign/Screen-Time.md#saved-time-transfers).
- An actual pause saves `B` at the cutover and requires a positive `B`.
  A fixed grant that daily time covers has a `B` of zero. A deferred approval
  then saves `N` once that grant has been cleared.
- **Use saved time** starts a timer of `D + B`.

Usable time stays `max(D, A)`. Paused time contributes only after it starts.
Running time elapses through lock, sign-out, suspend and reboot. Parent includes
saved time in the one-time grant contribution. Editing an enabled allowance
shifts a running fixed timer by the sampled change in daily balance. Saved
seconds and local deadlines stay as they were. See the
[allowance calculation](SystemDesign/Screen-Time.md#saved-time-transfers)
and [commit and recovery rules](SystemDesign/Broker.md#authorization-and-grant-transactions).
Daily renewal grants no fixed credit.

Keep the per-request bounds. Use one accumulated-credit limit for running
and paused time that leaves room for the largest daily allowance in the
native duration. Check what is known before authentication or locking, then
verify the destination at commit. A saved grant can start even at the highest
daily allowance, and an overflowing request leaves the current grant intact.

## Broker and native enforcement

For both surfaces, resolve the current state once and calculate one
destination from the action table. Use the same transition rules for
estimates and commits. Keep authorization and native effects at their
existing boundaries. Approval to run, **Use saved time** and the start of a
saved grant when the child enters the desktop share native activation and
app-policy effects. Approval to save is one durable record write. Only when a
fixed grant that adds nothing still has a future end time does it use the native
stop of **Pause timer**, without a lock, to clear that grant.

Before the parent prompt, the broker refuses a deferred request while daily
allowance is ticking, a fixed grant still adds time or a deadline is running.
From the overlay it also refuses while any daily allowance is left, ticking or
not. `PauseGrant` already follows this rule for daily allowance, and both
share it. A child at the desktop therefore never receives a saved grant. The
form then refreshes the status. After approval, the existing binding to the
observed grant is enough. A child who starts using daily allowance during the
prompt at the station does not change what is saved. The form alone keeps **Request & use now**
from asking during **Rest of the day**, because the parent still decides and the
broker must be able to replace other deadlines.

### Wire contract

Keep the existing [D-Bus methods and signatures](../data/dbus-1/com.puffyslippers.OhNoParentControl1.xml).
Every mutation, including the legacy immediate entry points, uses the same
one-grant rules. Project one settled state into the existing status fields
with at most one positive running or saved amount. The `GetGrantStatus` reply is
`(ttuuuuustubub)`. Its last three values say whether GNOME is counting the
child's use, how much [soft-app time](SystemDesign/Soft-App-Time.md#soft-app-time)
the one-time grant has, left on the running grant or otherwise saved, and
whether a game is still open that entering the desktop would close. Soft-app
time is zero with no grant and for a deadline without recorded soft-app time.
The form shows it beside the timer capsule, warns about the open game, and
needs soft-app time for the [app-choice exception](#deadline-grants). `EnterDesktop` lets the root PAM helper
start a saved grant as the child enters the desktop, then closes apps whose
soft-app time has ended. The
[broker interface](SystemDesign/Broker.md#broker-interface-and-roles) describes
both methods. `GetTimeStatus` continues
to report usable time when no approval is being estimated. A deferred approval
has one successful result, because it never locks. **Pause timer** keeps the
result that tells the overlay whether it locked. Keep the old reply field for
compatibility and leave it empty. Use the existing [package activation rules](SystemDesign/Lifecycle.md#package-activation-and-session-renewal)
to bring the broker and forms onto the same behavior.

### Caller and session binding

Keep the [broker role rules](SystemDesign/Broker.md#broker-interface-and-roles),
selected-parent authentication and local session checks. The kiosk can pause
or start approved time for its selected child and refuses to lock an active,
unlocked child desktop. The overlay acts for its signed-in child. A pause that
needs a lock uses the public logind lock before computing time to save. Every
amount uses the broker's own
[daily arithmetic](SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities),
which charges the open stretch of use. The child's extension supplies none of them.

### Serialization and status reads

Reuse the broker transaction lock and stale-revision checks. Bind approval to
the observed grant and its replacement terms, and check the live native tuple
as well as the broker record before effects. Recalculate for ordinary elapsed
time. Renew consent if the source was replaced or the local midnight shown in
the prompt has passed. The broker's own confirmed lock for **Pause timer** lets
that operation finish.

Status reads report unavailable while recovery prevents a verified result.
After a lost reply, refresh status before retrying.

## Persistent state and recoverable transactions

Keep the existing broker-private store and account binding. The settled record
tracks either a running fixed tuple with its credit ceiling and soft-app end
time, or paused seconds with their soft-app seconds. A retired tuple may remain as evidence for session-entry
app policy. AccountsService supplies the live running timer. A transition
intent records its source and destination for recovery.

### The pause step

When ending a live timer to save time, lock and capture usage with the existing
[saved-time transfer safeguards](SystemDesign/Screen-Time.md#saved-time-transfers).
Use one verified cutover. If the source expires naturally before the cutover,
it contributes zero. Publish the saved balance only after the native timer
has ended. If the source timer survives a failed transition, it remains the
only grant and the new seconds are uncredited.

### Revisions, recovery and invalidation

Reuse verified native writes and the durable intent to finish or resolve
interrupted transitions before publishing settled status. Reserve paused time
before publishing the running timer, so another action cannot start it.
Retry an uncertain start with its original deadline, so recovery cannot
restart spent time. While the result is uncertain the broker withholds grant
actions. Revoke, a screen-time toggle or account invalidation withdraws the
grant and prevents recovery from bringing it back. Upgrade, removal and purge
follow the [package lifecycle contracts](SystemDesign/Lifecycle.md#startup-sign-in-and-update-lifecycle).

### Existing records and native writes

Keep [package migration](SystemDesign/Data-Migration.md#package-lifecycle)
limited to stored data. In the broker, resolve old intents and native time
repairs first. Preserve a single grant as it was, using the first trusted
sample as the credit ceiling for an older fixed timer without one.

For an old record with both a live timer and saved minutes, reserve the
saved minutes during a one-time reconciliation. Merge a fixed timer into
them through the existing pause cutover when a trusted sample and a
representable total are available. That automatic merge saves no soft-app
time. The upgrade does not lock an active desktop. If it cannot
merge safely, or the old timer is a deadline, let the timer run to its
original expiry and then publish the saved grant. Until resolved, report
recovery in progress, with the parent's Revoke still available. Use existing
recovery triggers.

An unmatched live native tuple establishes an OS access deadline and confers
zero fixed credit. If a new native timer appears while the product grant is
paused, treat it as a conflict. Recheck the tuple and verify removal before
returning to settled paused status or accepting a grant action. Native
admission reads the live OS state independently of the broker lock.
Qualify this conflict handling on supported desktops, including the native
Ignore path, before release.

## App policy, revocation, and other lifecycle operations

The grant carries [soft-app time](SystemDesign/Soft-App-Time.md): an end time
while it runs and seconds while it is saved. Each approval changes it as the
[approvals table](SystemDesign/Soft-App-Time.md#approvals) says. When the end
time passes, the broker restores launch blocks and locks the desktop, with or
without a soft-blocked app open ([soft-app end](SystemDesign/Applications.md#soft-app-end)).
Pause saves the unused seconds and follows the existing natural-expiry policy
on session entry. **Request & Use Later** stores its soft-app seconds without applying
them. Starting saved time starts its soft-app time against the parent's current
rules. Current hard blocks remain in force. Revoke clears the grant and follows the
[existing strict-policy and termination rules](SystemDesign/Broker.md#authorization-and-grant-transactions).

## Acceptance for the redesign

- For the same fixed request on either surface, verify that the footer
  combines daily, approved and requested time in one line, whether the flyout
  is open or closed. Update the host UI checks to use `kiosk-request-status`
  and verify that the flyout contains just the deferred request button.
  Retire `kiosk-request-already-saved` and `kiosk-request-save-hint` with their
  labels.
- Approve 1h now with 58m saved, at the kiosk with zero daily time and in the
  overlay with positive daily time. Verify one running grant with 1h 58m of
  approved time at approval, plus any daily time. Verify that Pause saves the
  unspent approved time.
- While daily allowance or a fixed grant is ticking, verify on both surfaces
  that **Request & Use Later** opens the pause-first explanation, sends no
  request and changes nothing. After **Pause timer**, verify at the kiosk that
  the same request adds its minutes to the saved grant.
- With 1h 58m saved, verify that cancelling Rest of the day preserves the
  saved grant. Approval replaces it with a single deadline at local midnight,
  even when the interval to midnight is shorter. On both surfaces, verify
  that **Pause timer**, **Request & use now** and **Request & Use Later** stay
  enabled and open the same explanation, keep the same end time, and leave the
  session's lock state unchanged. **Use saved time** is absent. Expiry or
  recovery cannot restore the replaced balance.
- With **Rest of the day** running and soft-app time that ends before
  midnight, verify that choosing it again with soft apps allowed reaches the
  parent prompt. Approval keeps the midnight end and allows soft-blocked apps
  until midnight. Without soft apps, with soft apps allowed until midnight, or
  with a fixed duration, the request opens the explanation.
- With **Rest of the day** chosen and not running, verify that **Request & Use
  Later** is enabled, explains and sends no request.
- Extend the existing scenarios to check denial, failed pause, lost reply,
  reboot and repeat use. Each settled result shows at most one grant, and a
  failed deferred approval cannot leave a second balance. With no daily time,
  show that a fresh sign-in starts a paused grant and opens the desktop, and
  that a locked-out retained desktop stays locked until the grant is started at
  the kiosk.
- At the owning layers, check that the broker refuses a deferred request in
  every running state, that an immediate fixed approval replaces a deadline
  without saving any of the deadline's time, that an allowance decrease cannot
  create credit, and that 24h saved can start with daily time remaining.
  Cover overflow, app-policy enforcement, and legacy or conflicting native
  state through the [existing coverage routes](TestAutomation/README.md#saved-time-coverage).
