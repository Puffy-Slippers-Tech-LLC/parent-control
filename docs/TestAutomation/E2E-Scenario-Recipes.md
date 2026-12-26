# Customer E2E scenario recipes

[scenarios.json](../../tests/e2e/scenarios.json) owns customer-readable steps,
persistent case IDs, matrices and current readiness. This document supplies the
exact block compositions and finite data. The [documentation map](README.md)
separates recipe, block and runtime status ownership. Preserve these inputs and
compositions rather than duplicating them. Read the selected family's branches,
applicable finite-data rows and common
entry/time rules.

E2E-028, E2E-029 and E2E-034 are retired; former coverage IDs 140–150
remain engineering obligations outside the UI inventory. Preserve current
bindings and functional assertions. A block qualification does not establish
a complete scenario result; the inventory owns readiness.

## Save and use a running grant at the kiosk

These recipes exercise the [single-grant behavior](../Request-and-Use-Later-Design.md)
on the installed request surfaces.

Across the saved-time recipes, explicitly select the requested page after
opening or reopening the station. With an initial saved balance, the station
can already be on Approved time. Read the chosen child's displayed total,
timer caption and available action after each transfer. Establish daily time
in Parent before using the station total to measure the grant in a zero-daily
case. Observe the native sign-in or lock surface independently of the form's
result.

### Time allowance in the approved-time cases

These cases must not fail on variance. GNOME and Malcontent can make a measured
time differ by up to about a minute, and slow virtual machines add to that. The
rule covers cases 267–276 and every installed case that approves soft-app
time. It takes precedence over the shorter allowances in other cases.

- Check the outcome first: the caption, the button, and whether the child can
  sign in, unlock or keep playing. A time is only a rough check that the right
  amounts were added.
- A time that counts, or is worked out from elapsed time, may differ from the
  expected value by up to 90 seconds. One shared constant holds this allowance.
  Raise it if a correct product still needs more.
- Choose amounts so that the wrong outcome differs by at least four minutes.
  Grants and daily allowance are at least five minutes and all different.
- Start each step with at least three minutes left on each balance it needs,
  including soft-app time. Approve with soft apps off when the case uses none.
  Otherwise allow enough soft-app time for every step on the child's desktop
  that follows the approval. When testing the [soft-app end](../SystemDesign/Soft-App-Time.md#when-soft-app-time-ends),
  let it run out and observe the desktop lock.
- Prove running or paused with the caption and the button. A one-time grant saved
  has no clock, so two readings of it must be equal.
- The product's own limits keep their values, such as the five-second cutover.

### Approved-time states on installed desktops

Every state and transition of the [design](../SystemDesign/Approved-Time-States.md#every-state)
has a host test of the card and the broker. These installed cases prove them with
the real GNOME, GDM and Malcontent.

| Part of the design | Case |
| --- | --- |
| Nothing left; station Pause timer saves the game balance and warning; Use saved time restores access to the same open game; refused unlock and natural expiry | 267 |
| Saved game time stays fixed across reboot and a refused sign-in, adds to an existing approval, and comes back at fresh sign-in | 268 |
| Station Pause timer with daily allowance used up, with game time off; Request more time; Rest of the day and its explanation | 269 |
| Overlay Pause timer saves unused game time and locks the desktop; the saved capsule stays fixed and the same open game works after unlock; after game time ends, pause and resume the remaining grant with ordinary app limits | 270 |
| Daily allowance running alone and with a one-time grant waiting; Request & Use Later during play explained; sign-out from both; entering starts the saved grant and game clock; requests during Rest of the day keep or extend existing game time | 271 |
| Daily allowance paused alone, with a one-time grant saved and with one running; SIGN IN NOW and Pause timer at the station; leaving without Pause timer; a grant that adds nothing; a key press on the lock screen; a wrong password | 272 |
| Daily allowance runs out alone and with a one-time grant waiting; a grant saved from Nothing left, refused sign-in and Use saved time; a parent changes the daily limit | 273 |
| Daily allowance runs out with a one-time grant saved, which needs a key press on the lock screen | Host test |
| Midnight with a one-time grant saved, with one running and with Rest of the day, each with a daily allowance | 274, 275 and 276 |
| Status unknown and Try again | Installed engineering check |

### Kiosk grant saved and used after unlock or sign-in

Case **267**, `E2E-066/saved-time-retained-unlock`, covers the retained desktop
branch of [Scenario 1](../Request-and-Use-Later-Design.md#scenario-1-approve-in-the-kiosk-save-the-combined-grant-use-it-later).

Prepare Riley's allowed and soft-blocked native activities and Jamie's normal
approval route before starting the short grant. Enable screen-time control and
verify zero daily and granted time in Parent. Jamie approves a real twenty-minute
fixed grant with soft apps included. Riley signs in, submits recognizable work,
opens the soft-blocked activity, and leaves both open. Lock Riley's desktop and
switch through sign-in to the kiosk. Sample the running approved seconds twice.
Require a decrease consistent with elapsed time, no saved time or daily time,
and at least three running minutes at the second reading. Navigation and
preparation share the original grant deadline.

Select Riley and Jamie, enter exactly `5` in Custom Minutes, include soft apps,
and press Request & Use Later. Dismiss the pause-first explanation with Got it
and require that no parent prompt appears and that Approved time opens. Check that
the same timer has only counted down by the elapsed time. Press Pause timer and
compare the saved seconds with the last running reading, less the bracketed
pause interval and the [five-second transfer window](../SystemDesign/Screen-Time.md#saved-time-transfers).
Use the [time allowance](#time-allowance-in-the-approved-time-cases). Read the
saved game capsule twice before the next approval. Both readings must show
the same canonical seconds and the screen lock warning. Return to
Request time, select the same request and authenticate Jamie once in deferred
mode. Require that the saved balance grows by exactly 300 seconds, with zero
running and daily time. Cancel
to sign-in and observe the exhausted native restriction on Riley's retained
desktop. Return to sign-in, reopen the kiosk, and require the same saved seconds.

Use saved time once. Observe Timer running, then normal sign-in. Authenticate
Riley with the ordinary password and confirm the same session. Read the panel's
public second value against the elapsed interval bracketed by redemption and
the post-unlock reading, and verify the original soft-blocked activity through
its public action and result. Use the
shared [natural-expiry observer](E2E-Building-Blocks.md#natural-enforced-lock-qualification)
from that redeemed allowance, with the same time allowance, and observe the
native time restriction. Reopen the
kiosk, let any automatic recovery settle, and require zero running, saved and
daily balances and no Use saved time action. End at sign-in and restore the
owned baseline. The 3,600-second attempt budget includes preparation and cleanup.

Case **268**, `E2E-066/saved-time-fresh-login`, composes
`saved_time_fresh_login.PLAN` and `onpc_request_flow::saved_time_fresh_login`.
Prepare the same child app rules and zero daily time. Start at sign-in with no
child desktop and verify an empty Approved time page. Approve eight fixed
minutes for later and require exactly 480 saved seconds and zero running
seconds. Cancel a fifteen-minute immediate request at the native parent prompt
and require the same balance. Approve an immediate ten-minute request, observe
the kiosk return to sign-in and reenter. Require one running timer of 1,080
seconds less the bracketed elapsed time, with zero saved seconds. Measure its
decrease before the transfer.

Follow the retained branch's five-minute request, pause-first explanation,
running reread, measured pause and two equal saved game readings. Authenticate Jamie for the same request
after pausing and require exactly 300 seconds added to the saved balance.
After normal kiosk exit, request
one ordinary reboot using the [customer reboot route](../../tests/e2e/README.md#customer-reboot-observation-boundary).
Require a changed boot and fresh sign-in, then read the same saved balance with
zero running time. Try one fresh child password entry and require the normal
exhausted-time refusal. Return to sign-in, reopen the kiosk and confirm the
same balance again before redemption.

Use saved time once and require Timer running, normal return to sign-in, and
fresh password entry to the child desktop. Compare the public countdown with
the saved seconds less the interval between redemption and the panel read. Use
the soft-blocked activity, observe the original allowance expire and require
the existing restriction. Reopen the kiosk and verify the saved balance is
empty after any automatic recovery. Keep all observations in the same attempt and
restore the owned baseline.

## Pause and reuse approved time at the kiosk

Case **269**, `E2E-067/saved-time-kiosk-pause-reuse`, covers
[Scenario 2](../Request-and-Use-Later-Design.md#scenario-2-pause-existing-granted-time-in-the-kiosk-then-use-it-later).
It composes `saved_time_kiosk_pause_reuse.PLAN` and
`onpc_request_flow::saved_time_kiosk_pause_reuse`.

Enable screen-time control with zero daily time and verify a zero grant in
Parent. Jamie approves a real twenty-minute fixed grant at the kiosk with soft
apps off. Riley signs in and switches through sign-in to the kiosk, keeping the
locked desktop. Read
the running seconds twice, two seconds apart, and require a decrease consistent
with elapsed time. Click Pause timer. No parent prompt may appear. Compare the
saved seconds with the last running reading less the bracketed pause interval
and the [five-second transfer window](../SystemDesign/Screen-Time.md#saved-time-transfers),
with the [time allowance](#time-allowance-in-the-approved-time-cases). Reread, cancel to sign-in
and reopen the kiosk. Read Jordan's disabled Approved time, then require Riley's
unchanged saved seconds and zero running and daily time.

Use saved time, observe Timer running and sign-in, and unlock Riley's same
session with the ordinary password. Compare the panel countdown with the saved
seconds less the interval since redemption. Switch to the kiosk, compare the
running seconds the same way, pause and immediately use the new balance. Reopen
the kiosk, compare the running seconds again and pause a third time. Each pause
must start with at least three running minutes.

Cancel to sign-in. Jamie unlocks the retained Parent window, reselects Riley,
verifies that the one-time line and total equal the saved grant with zero
daily time, and confirms Revoke. Switch to the kiosk,
require Jordan's identical Approved time and Riley's empty page without Use
saved time. Press Request more time, observe the Request time page and save five
minutes without soft apps. With the timer stopped, choose Rest of the day and
press Request & Use Later. Dismiss the cannot-be-saved explanation with Got it
and require that no parent prompt appears. Cancel an immediate Rest of the day
request at the parent prompt and require the same 300 saved seconds. Approve
Rest of the day without soft apps and observe the automatic return. Reopen
the kiosk and require a single midnight grant with zero saved seconds. Observe
the until-midnight explanation via Pause timer. Choose 15 custom minutes
without soft apps and observe the same explanation via Request & Use Later and
Request & use now. Dismiss each with Got it, require that no parent prompt
appears, and compare the displayed end time before and after all three actions.
Confirm Riley's original desktop is still locked after
returning to sign-in. Restore the owned baseline.

## Pause from the child overlay and use the time at the kiosk

Case **270**, `E2E-068/saved-time-overlay-pause`, covers the pause variant of
[Scenario 3](../Request-and-Use-Later-Design.md#scenario-3-pause-save-and-use-time-from-the-child-overlay).
It composes `saved_time_overlay_pause.PLAN` and
`onpc_request_flow::saved_time_overlay_pause`. Case 271 covers the
[daily-time variant](#save-approved-time-while-daily-time-runs-and-start-it-by-entering-the-desktop).

Enable screen-time control with zero daily time and verify a zero grant in
Parent. Set a native app to Soft. Jamie approves a real twenty-minute fixed grant
at the kiosk with soft apps off so Riley can sign in. In Riley's desktop, open
the overlay and have Jamie approve fifteen more minutes with soft apps allowed
through the trusted Shell prompt. Require automatic return, a countdown of the
game time, and usable work in the app.

Reopen the overlay, select Approved time and read the total, running game
seconds and the screen lock warning. Click
Pause timer and Cancel the [lock confirmation](../Request-and-Use-Later-Design.md#overlay-lock-confirmation).
Require nothing saved, the same unlocked session and a decrease consistent with
the bracketed elapsed time. Click Pause timer again and choose **PAUSE & LOCK**.
Wait thirty seconds, then reveal the native lock and require the exhausted-time
shield instead of password entry. Return to sign-in and keep the locked session.

At the kiosk, select Riley and Approved time. Compare the saved seconds with the
last running reading less the bracketed confirmation interval and the
[five-second transfer window](../SystemDesign/Screen-Time.md#saved-time-transfers), with the
[time allowance](#time-allowance-in-the-approved-time-cases). Require zero running
and daily time, two equal saved game readings and the screen lock warning. Use
saved time and observe the return to sign-in. Unlock Riley's same session with
the ordinary password and compare the panel countdown with the saved game seconds
less the interval since redemption. Use the same open app again.

Observe the natural lock when the game time ends. Return to the station, where
the rest of the grant is still running and the capsule says that soft blocked
apps are not allowed. Pause, then use the saved time and unlock the same session.
Verify that the original game has closed and ordinary app limits block a new
launch. The overlay still shows that soft blocked apps are not allowed and the
game time lock warning is gone. Restore the owned baseline.

## Save approved time while daily time runs, and start it by entering the desktop

Case **271**, `E2E-068/saved-time-overlay-daily`, covers the daily-time variant
of [Scenario 3](../Request-and-Use-Later-Design.md#scenario-3-pause-save-and-use-time-from-the-child-overlay)
and the [saved app choice](../Request-and-Use-Later-Design.md#app-policy-revocation-and-other-lifecycle-operations).
It composes `saved_time_overlay_daily.PLAN` and
`onpc_request_flow::saved_time_overlay_daily`.

The history follows [every transition](../SystemDesign/Approved-Time-States.md#every-transition)
while daily allowance ticks, and the rules for
[Request & Use Later](../SystemDesign/Approved-Time-States.md#request--use-later-needs-a-stopped-timer)
and [Rest of the day](../SystemDesign/Approved-Time-States.md#rest-of-the-day-cannot-be-extended-or-saved).

Jamie enables 30 minutes of daily time for Riley and saves H and S as Soft
apps. Riley signs in. Approved time shows the running daily allowance and
offers Pause timer. In the overlay, choose 15 custom minutes with soft apps and
press Request & Use Later. Dismiss the pause-first explanation with Got it and
require that no parent prompt appears. Approved time has only counted down. Click
Pause timer and confirm sign-out. At the station, require Timer paused, **SIGN IN NOW**
and the same total. Jamie saves the 15 minutes there, soft apps
included. Require **SIGN IN NOW** and exactly 900 saved seconds beside
unchanged daily time. The soft-blocks capsule shows the same 900 game seconds
and the footer warns that the screen will lock when game time ends.

S was blocked before any game approval. Jamie then unlocks the retained Parent
window and hardens H while the grant is saved, leaving S Soft. Riley
signs in with one password entry and a fresh session identity. Entering starts
the saved grant. Use the final sign-in recipient check and the first usable
desktop reading to bound when both clocks resume. The panel counts down the
saved game seconds less the elapsed use. S opens and H stays blocked through
the normal command routes.

With that grant waiting behind daily allowance, Approved time shows Timer running
and Pause timer. Choose ten custom minutes and repeat the pause-first explanation
and the confirmed sign-out. At the station, require Timer paused, **SIGN IN NOW**
and the same grant: it was saved before the sign-out. The game balance has only
counted down until the pause. Jamie saves the ten minutes there, and exactly
600 seconds are added to both the grant and the saved game balance. Riley
signs in with a fresh session identity. Compare the countdown with the saved
game balance.

Approve Rest of the day from the overlay, soft apps excluded. Approved time
ends at midnight, the panel still counts down the game time already left, and
S still opens. Reopen Approved time and open the midnight
explanation through Pause timer. Keep Rest of the day with the same app choice,
and open the same explanation through Request & Use Later and Request & use now.
Dismiss each with Got it, require that no parent prompt appears, and read the same
midnight deadline. Choose Rest of the day with soft apps included and press
Request & use now. Jamie approves it in the trusted Shell prompt. The session is
the same and S opens. The capsule, the panel countdown and Approved time now
all end at midnight.

Use the [time allowance](#time-allowance-in-the-approved-time-cases) for every
comparison. The 3,600-second budget includes preparation and cleanup. Restore the
owned baseline.

## Save and use approved time at the station while the child is away

Case **272**, `E2E-068/saved-time-away-daily`, covers the same
[transitions](../SystemDesign/Approved-Time-States.md#every-transition) from the
station, with the child signed out or the screen locked and daily allowance left.
It composes `saved_time_away_daily.PLAN` and
`onpc_request_flow::saved_time_away_daily`. Each station reading gives the total
and the one-time grant part; daily allowance is the difference. The card always
offers exactly one action.

Jamie enables 30 minutes of daily time for Riley, who is signed out. At the
station, Approved time shows 30 minutes, Timer paused and **SIGN IN NOW**,
which returns to sign-in. Reopen the station and have Jamie save 20 minutes
through Request & Use Later, soft apps excluded. Require Timer paused, **SIGN IN NOW**
and exactly 1,800 + 1,200 seconds. Submit one wrong password for
Riley at sign-in, leave the renewed prompt and reopen the station. The same
saved amount and caption prove that nothing started.

Riley signs in with the correct password. The countdown equals that total less
the elapsed time, so the saved grant started once. Switch User without Pause
timer. At the station, require Timer running and **Pause timer**. Wait four
minutes and read again: the grant shrank by the interval and daily allowance
stood still.

Click Pause timer. The grant part is saved, accounting for the interval and the
[five-second transfer window](../SystemDesign/Screen-Time.md#saved-time-transfers).
Press **SIGN IN NOW**, then stay at sign-in so that the child is away for at least four
minutes, and unlock the same session through GDM. The countdown equals the saved
total less the elapsed time. Set the child's GNOME idle delay to four minutes
(the prepared baseline turns it off), switch away, and read the station. The time
away came off the grant, and daily allowance lost only the time at the desktop.

Click Pause timer again. Return to Riley's lock screen, reveal the password field
with one key press and go back to sign-in without unlocking. The station shows
Timer running and Pause timer, because GNOME counts daily allowance. The saved
amount is unchanged. That reading alone cannot tell a saved grant from a started
one, because daily allowance is used first. Wait five minutes, past the idle
delay. Timer paused and **SIGN IN NOW** with the same saved amount prove
that the key press did not start it. Unlock at the lock screen with the correct
password and compare the countdown. Switch away and require Timer running and
Pause timer: unlocking started the grant.

Keep the station open until that grant adds nothing. Require Timer paused, the
unchanged daily allowance, a grant part of zero and **SIGN IN NOW**. The same
session is retained throughout. Use the
[time allowance](#time-allowance-in-the-approved-time-cases) for every comparison.
The 3,600-second budget includes preparation and cleanup. Restore the owned
baseline.

## Run out of daily time, and change the daily limit

Case **273**, `E2E-068/saved-time-runs-out`, covers "Time runs out" and "A parent
changes the daily limit" in
[every transition](../SystemDesign/Approved-Time-States.md#every-transition). It
composes `saved_time_runs_out.PLAN` and `onpc_request_flow::saved_time_runs_out`.

Jamie enables six minutes of daily time for Riley. Riley signs in and submits
recognizable work. Observe the lock with the shared
[natural-expiry observer](E2E-Building-Blocks.md#natural-enforced-lock-qualification)
from the panel countdown. Require the exhausted-time shield on the lock screen. At
the station, require no approved time available and **Request more time**. Stay at
sign-in until the observer's interval for this lock has passed.

Jamie raises the limit to 20 minutes. The key presses on Riley's lock screen made
GNOME count again, so the new time is fourteen minutes less at most the time
since the lock. Riley unlocks the same session through GDM. Read the countdown and
observe the lock at the end of that daily time. Return to sign-in without touching
the lock screen, so nothing counts. At the station, require no approved time
available and **Request more time**. There, Jamie saves 15 minutes through Request
& Use Later, soft apps excluded. Require Timer paused, **Use saved time** and
exactly 900 saved seconds without daily time. Return to sign-in, where Riley's
correct password is refused. Reopen the station and require the same card. Use the
saved time and unlock the same session. The countdown equals 900 seconds less the
time since the click. Running out with a one-time grant saved needs a key press on
the lock screen and stays host-tested.

While that grant runs, Jamie raises the limit to 30 minutes. Riley returns to the
desktop. Approved time shows daily time again, at most ten minutes. The grant part
is the last countdown less the elapsed time, so the raised limit did not change
it. Without the moved end time it would be smaller by the added daily time.

Wait until that daily time has run out. Require the same unlocked session, Timer
running, no daily time, and a total that fell by the elapsed time. Observe the
lock at the grant's end time from a fresh countdown, the exhausted-time shield,
and no approved time available at the station. Use the
[time allowance](#time-allowance-in-the-approved-time-cases) for every comparison.
The 5,400-second budget covers the three real run-outs, preparation and cleanup.
Restore the owned baseline.

## Cross midnight with saved or running approved time and a daily allowance

Cases **274**, **275** and **276**, `E2E-068/saved-time-midnight-saved`,
`-running` and `-rest`, cover the midnight rows of
[every transition](../SystemDesign/Approved-Time-States.md#every-transition) with a
daily allowance. Only one child can play at midnight, so each history is its own
attempt. They compose the plans in `saved_time_midnight` and
`onpc_request_flow::saved_time_midnight`.

Each attempt follows the [preset guest clock](#natural-calendar-windows) and starts
30 minutes before an ordinary midnight, which then passes at normal speed. Read the
guest clock again after midnight and require the same midnight. Jamie enables the
daily time, and Riley signs in and submits recognizable work. In 275 and 276, Riley
asks Jamie for time from the overlay. Every request excludes soft apps.

- **274, saved.** Riley has 10 daily minutes. Sample the countdown, observe the
  natural lock at the end of daily time from that sample and return to sign-in
  without touching the lock screen. At the station, require no approved time
  available. There, Jamie saves 15 minutes through Request & Use Later. Require
  Timer paused, **Use saved time** and exactly 900 saved seconds without daily
  time. Keep the station open across midnight and wait 45 seconds after it for the
  form's 30-second balance refresh. Require the
  same button and saved amount beside the full 10 minutes. Riley signs in to the
  retained session. The countdown equals both parts less the elapsed time. Switch
  away and require Timer running and **Pause timer** at the station, with at most
  the time at the desktop taken from daily time: entering started the grant.
- **275, running.** Riley has 30 daily minutes and Jamie approves two hours now.
  Before midnight, Approved time shows Timer running, two hours of grant and the
  daily time less the time played. After midnight the same session stays unlocked,
  the end time in the countdown and in Approved time is the one from before, and
  Riley's original work accepts input. Daily time is 30 minutes less the time since
  midnight, so the grant part shrank by the time played before midnight.
- **276, Rest of the day.** Riley has 10 daily minutes and Jamie approves Rest of
  the day. The shorter allowance leaves time for sign-in and approval while
  keeping the grant longer than the remaining daily allowance. Before midnight,
  the countdown and Approved time end at midnight. After it, the same session
  stays unlocked, Riley's original work accepts input, and both show 10 minutes
  less the time since midnight, without a grant part.

Riley plays for at least four minutes before midnight in 275 and 276, so a daily
allowance that did not renew would be visible. Use the
[time allowance](#time-allowance-in-the-approved-time-cases) for every comparison.
The 3,600-second budget includes preparation and cleanup. Restore the owned
baseline.

<a id="c04b-baseline-public-use-slice"></a>

## Kiosk release notes and request return

Case **265**, `E2E-064/kiosk`, composes `kiosk_release_notes.PLAN` /
`KioskReleaseNotesJourney` and `onpc_kiosk_whats_new::run_case`. Its
`installed-release-notes-upgrade` prerequisite selects the genuine upgrade from
1.2 (DEB) or 1.3 (RPM) to the current build through the existing online snapshot
recipe. Both package archives and the activation recipe are bound before a fresh
installed restoration. There is no installation, history injection or
acknowledgement injection in the customer's steps. Ordinary installed cases
retain fresh-install preparation.

Jamie publicly enables Riley with zero daily time. Capture Parent's saved
time/app policy and zero grant, then enter the station and independently capture
Riley/Jamie, Custom `1.25` Minutes/75 seconds and soft apps included. Open
What's New through INFO03. Independently compare its installed-version title
and meaningful English document blocks with all packaged child records newer
than the verified predecessor and up to the current build, in version order.
Require Child 1.4 among those records and strictly between the predecessor
and the current build. Use immutable
packaged inputs as the content oracle; customer acceptance never reads private
installation history or acknowledgements. Parent-only notes are not an oracle.

Close normally and compare the entire captured request, including account,
duration, soft choice and usable Request action. Cancel to GDM, enter Jamie's
retained desktop through the qualified sign-in operation, and independently
require identical saved policy and zero daily/granted/total time. Sign out to
usable GDM. No approval, external navigation or additional About visit occurs.
The finite 1800-second functional budget covers the complete public journey
and worker shutdown; there is no short measured interval. Independent wrong-owner
refusal and installation-history probes remain in the existing qualification.

## Saved request presets and units

Case **264**, `E2E-063/saved-presets`, composes `request_presets.PLAN` /
`RequestPresetsJourney` and `onpc_request_presets::run`. Jamie enables Riley
with zero daily time through Parent and independently records the saved time/app
policy and zero grant. At the station prepare Jamie/Riley, Custom `1.25` Minutes
and soft inclusion; record shipped presets `[300, 900, 1800, 3600, 7200, 14400]`.

Add ten minutes through editor Save and main Save. Reopen Preferences and read
the sorted list including 600 seconds and the offered request choice. Select
that preset, delete it through Preferences and save; independently read Custom
`10.0` Minutes/600 seconds. Select Custom `0.1` Hours and read 360 seconds.
Read the restored shipped list and offered choices, then restore Custom `1.25`
Minutes/75 seconds with soft apps included. Cancel normally to GDM and reenter
without editing; compare the entire saved request with its pre-Cancel observation
and independently reread shipped presets. Cancel again, enter Parent, compare
the original saved policy and zero daily/grant/total, and sign out to usable GDM.

Use the qualified saved-preset, request-choice, Hours and Minutes shared API
operations. No request submission, approval, private product probe, time grant
or in-journey reset is part of this history. The 1800-second functional budget
includes sign-in, public reads and worker shutdown; no short measured interval
or local validation matrix is introduced.

## Saved warnings during play and after reboot

Case **266**, `E2E-065/warnings-play-renewal-reboot`, uses
`reminder_notifications.PLAN` / `ReminderNotificationsJourney` and
`onpc_kiosk_reminders::notifications`. Use
[pre-test daytime clock preparation](#pre-test-clock-preparation) before
fixture account sign-in.

Game time comes first, while Riley still has her untouched English defaults
([time until lock](../SystemDesign/Soft-App-Time.md#what-the-child-and-parent-see)).
FLOW18 saves Riley's A/H/S rules, a 10-minute daily allowance and an 8-minute
approval with soft apps, then signs her in fresh with S open and the panel
counting soft-app time ([its profile](#soft-app-time-ends-with-total-time-left)).
Close S normally, read the soft-app capsule on Approved time in her overlay and
open the native activity. With no soft-blocked app open, the panel still counts
soft-app time, as with S open, and its tooltip names game time. The shared
observer waits read-only until less than five minutes remain and no warning
shows, then needs at least 120 seconds. Observe the 1-minute and 15-second
defaults with their game wording and the panel never rising before the lock.
Each warning and the capsule project the same soft-app end. The desktop locks
at that end while total time is left. After an unlock without approval the
panel shows total time, at least the Parent total read after approval less
elapsed time, and its tooltip no longer names game time. Riley signs out. In
Parent's retained window, Revoke clears her one-time grant before the
zero-daily setup below.

This is the case's only soft-app approval. Its amounts meet the
[time allowance](#time-allowance-in-the-approved-time-cases), and all its time
comparisons use that allowance. Riley's later intervals use no soft-blocked
app, since her S rule matches neither the native activity nor the game. Their
approvals leave soft apps off, so those warnings count total time without game
wording.

Read both untouched four-row defaults, save zero daily time for both children,
and save German for Riley while Jordan keeps English. A real four-minute
approval starts the default-warning interval; arm the shared continuous observer
with at least 120 usable seconds and less than five minutes remaining. Observe
both naturally crossed 1-minute/15-second warnings, current localized bodies,
Critical urgency, distinct delivery identities, no repeated delivery and
removal at the original natural lock. The saved 5/10-minute defaults are checked
without waiting for their delivery.

Before further approvals, save Riley's sole 15-second reminder with literal
`Save your game now`. Independently read it across English/German saves and
require Jordan's entire original list unchanged. Renew eight minutes for each of
two intervals: fullscreen enabled/Critical/visible, then disabled/suppressed.
Launch the fullscreen game and verify two real moves before the warning.
Observe the warning's identity and visibility with the same game present.
The shared observer remains pinned through natural lock and checks disappearance.
After the next unlock, confirm the original child session is active and unlocked.
Close the prior fullscreen game before preparing the new interval.
Renewed intervals must produce new identities for the same saved reminder, with
no duplicate during an unchanged countdown. High urgency and the same banner's
suppression and restoration across fullscreen changes are exercised with
controlled timing in [the notification tests](../../tests/child/notifications.test.mjs).

Save Jordan's empty list and retain Riley's German custom list/fullscreen false.
Approve 10 minutes without soft apps so Riley can unlock the retained desktop
and sign out normally. In Parent, revoke that navigation grant and read back
zero time before rebooting. This avoids carrying a locked fullscreen desktop
into shutdown. Its GNOME Shell crash report blocked sign-in on Ubuntu 26.10.
Reboot normally from Jamie's desktop and independently observe a changed boot.
Read both saved choices before edits or approval; require no restored presets.
Renew Riley's eight-minute access and observe the retained custom warning again.
All three renewals still require five minutes remaining when the observer is
ready. The other three minutes cover approval return, entry and game setup.
Compare both children's original saved zero-daily policies and app rules, with
zero remaining grants after natural exhaustion; finish at usable sign-in.
The two-and-a-half-hour functional budget covers the game-time story, all four
real intervals, account/approval transitions, settings, reboot and worker
shutdown. Preparation and observer
budgets follow [explicit time preparation](#explicit-time-preparation) and the
[VM timing contract](../Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience).
The first live run and affected natural/fullscreen qualifications use only the
developer-selected Ubuntu family; registration supplies no Fedora acceptance.

## Saved child reminders after reboot

Case **263**, `E2E-062/saved-empty-reboot`, composes
`reminder_persistence.PLAN` / `ReminderPersistenceJourney` and
`onpc_kiosk_reminders::persistence`. Use the installed snapshot, public Parent
setup of 30 daily minutes for each child and no grants. Both children begin
with the four untouched defaults: 15 seconds, 1 minute, 5 minutes and 10 minutes,
all with empty custom text. Capture Jordan's complete reminder list and English
language at the station before Riley's edits.

In Riley's overlay add 75 seconds with literal `Save <work>!`, edit that same
stored ID to 90 seconds with `Save <work> & games!`, and save main Preferences.
At the station independently require the same ID, complete saved list, exact
literal text and trigger. Delete only that custom row in the draft, cancel main
Preferences, and reopen to require the entire saved list unchanged. Delete all
rows through the same guarded stable-ID operation, save and independently reopen
the empty list.

Use one normal owned reboot from Jamie's desktop; independently observe the
changed boot and usable GDM. Before any further preference edits, read Riley's
empty list at the station and her own overlay, and Jordan's original list and
language at the station and his own overlay. Preserve both children's request
choices, saved policy and zero grants, comparing public daily time with elapsed
use. Shared identity, draft, uncertainty, authentication and reboot guards remain
active. The one-hour functional budget includes account transitions, observations
and worker shutdown; no short measured countdown is part of this history.
Notification delivery, fullscreen behavior and local editing matrices are separate.

## Baseline public-use slice

The core baseline composes request, grant, app use, revocation and repeated entry
across supported Ubuntu and Fedora release families. It uses
`baseline_journey.PLAN` / `BaselineJourney` and `onpc_baseline_journey::run`.
The [operation catalogue](E2E-Building-Blocks.md#c04b-baseline-operation-applicability)
owns qualified scopes and current gaps. Complete-history evidence is target
specific; partial operations and supporting session identity do not establish
a complete customer result.

### Baseline inputs and public results

Use registered fixture roles rather than names as selectors: Riley is
`fixture-child` / worker `child`, Jamie is `fixture-parent`, and Jordan is
`existing-fixture-child` / worker `other-child`. Changing a qualified account
binding requires its own qualification. Keep Jordan as the untouched other-child
control. Begin with the matching installed snapshot, no grant, controls off and
default Allowed rules. Set policy through Parent and independently read saved
settings, balances, choices and app effects through public interfaces.

| Ordered slice | Inputs and independent public results |
| --- | --- |
| Parent setup | Enable Riley, set daily allowance zero, and require daily/grant/total 0/0/0. Save native A Allowed/precise, H permanent/precise and S conditional/version-pattern using the [compatible fixture profile](E2E-Building-Blocks.md#c04p1-compatible-fixture-applicability). Independently read all saved rules. |
| Kiosk rejection | Passwordless entry to one owned usable form with exact eligible UID sets; select Riley/Jamie, Custom `1.25` Minutes (75 seconds), soft included. Submit one wrong parent password, require explicit rejection and preserved choices, exit normally, then independently read grant zero and unchanged H/S rules. Timeout or prompt disappearance is insufficient. |
| Kiosk Cancel | Reenter and cancel a fresh authentication prompt without a password. Require no error, preserved choices, normal exit and the same zero-grant/unchanged-rule result. At zero time require the qualified child-entry denial. |
| First correct request | Fresh genuine Riley/Jamie approval, Custom `10` Minutes (600 seconds), soft included, fresh recipient proofs, explicit success and automatic GDM return. No secret enters product UI. |
| Child activity | Fresh child entry; grant-only countdown within elapsed/precision bounds. Complete A-primary and S-secondary real Submit/results; require H command denial, A still usable and saved rules unchanged. |
| Overlay negatives | Open the fixed-child overlay from that usable desktop. Select Jamie, 75 seconds and soft included. Separately reject one password and cancel a fresh prompt without one. Each result must preserve choices and the original activity and independently prove no added time. |
| Overlay approval | A fresh genuine Shell approval for that same 75-second request, explicit child-owned success and immediate return to the same usable activity. Independently observe remaining time, S use and H denial. MATE qualification cannot authorize Shell input. |
| Revoke | Parent revoke/Confirm; require grant zero, unchanged saved H/S rules, S no longer usable and the native time restriction. |
| Fresh request after switching | Switch to GDM, passwordless station reentry, remembered choices, a distinct challenge and a new correct 600-second soft-included approval with automatic exit. Require usable retained child/S and H still denied. |
| Restore | Set H/S Allowed and disable Riley's controls through Parent; independently read unchanged match rules, restored settings and zero daily/grant/total before owned envelope restoration. |

Revocation restores restrictions in this recipe; natural grant-only expiry is a
separate binding. Daily-only expiry qualification cannot replace it. App use is
by native command, preserving H's whitespace-path denial and distinct A/S
instances; no grid, Snap, Flatpak, fullscreen or real-game matrix belongs here.

Feature histories remain separate: Jordan's existing language Save/Cancel and
reentry, presets/Custom Minutes/Rest-of-day/soft choices and estimates, reminder
saved-ID/other-child isolation, and restricted About's installed information,
external-action absence and unchanged-request return. Preserve defaults by
deleting only the created reminder ID after its independent 75-second overlay read.
Sound/lightning stay disabled and mute absent. Saved-preset editing, Hours,
What's New and notification delivery keep their own customer scope.

Confinement lifetime checks also remain separate: wait 90 seconds in Jordan's
initial language chooser, then freshly observe the same chooser/session/choices
before Save; wait 45 seconds at a fixed Riley/Jamie/English/75-second
authentication challenge, reacquire both fresh same-challenge proofs, approve
once, observe automatic GDM and independently read the grant. These are human
pauses, not extended startup timers or additional arithmetic matrices.

<a id="commands-bounds-and-restoration"></a>

### Order, bounds and restoration

No baseline reset occurs between negative requests, approval and downstream
effects. The remembered transitions are exactly kiosk 75→600 seconds and
overlay 600→75 seconds with soft apps included and Jamie explicitly selected.
Every result retains the shared child/approver/form, owner, single-use-input
and independent-observation guards.

Read a fresh public grant-only countdown for the overlay estimate baseline.
Refresh the unchanged 75-second calculation through equivalent public decimal
edits `1.25` → `1.250` → `1.25`; each guest-clock bracket contains
the actual calculation. Negative comparisons retain the 120-second bound,
45-second read limit and total uncertainty below 75 seconds. Cached label
read time cannot stand for calculation time. Every positive Parent read binds
its own preceding estimate; its lower grant bound uses the calculation
bracket's start, with the original 600-second freshness limit, precision and
upper bound.

The initial full saved-policy read verifies A's existing Allowed/precise rule
without an identical rewrite. H/S access saves use the unfiltered App Limits
page and independent precise/version-pattern reads; restoration changes access
without changing match rules. The final initial-form read also supplies the
remembered-choice comparison. The shared `desktop_observation=False` binding
may omit duplicate same-user desktop observations only while fresh input
preflights and independent public results remain intact; defaults are unchanged.

The baseline opts into `prepared_request(compact=True)` for the first kiosk
request and its Cancel reentry. The first request retains its actual inputs and
initial eligible-account checks; its final complete read supplies the selected
choices and duration without two duplicate intermediate reads. Cancel reentry
freshly reads the remembered complete request and estimate without rewriting
unchanged choices. Its comparison endpoint and every fresh authentication proof
remain unchanged. Other callers retain the full preparation by default.

Each independent core history has an 1800-second worker bound. Observations
retain 90-second kiosk / 45-second other deadlines; recipient proofs remain
fresh for less than 30 seconds. The separate 90/45-second human waits keep
their own 1800-second bounds. Refresh balances/proofs after waits; estimates
allow at most 600 seconds, while the downstream countdown comparison allows
180 seconds and 60-second display precision. Allow real elapsed use rather
than demanding an unelapsed grant. Require positive observed time before app
and overlay work and finish within that remaining bound. A longer request
requires an explicitly qualified binding. Never replay uncertain input or proof.

Retain exact candidate package/source/inventory/assets, baseline/provider
identities, original failure and cleanup outcomes. Finish collection, private
capture reconciliation, worker/callback shutdown, lease release and owned
baseline restoration through the shared envelope. Restore feature edits publicly
within the history; outer cleanup never supplies a missing product result.

## Independent entry, actions and observations

Each case starts from its own clean declared computer state. Ordinary feature
cases use the installed version snapshot; installation and update cases install
their declared initial package in their own journey. No case depends on another
case's settings, approvals, windows, timing, account changes or result. Sharing
verified installed assets and compiled blocks does not share mutable case state.

Use synthetic role labels: Jamie = parent, Sam = other eligible parent,
Jordan = selected child, Riley = other child/unrelated standard user. A variant
using second child or second parent swaps the indicated roles in all its inputs.
These are readable aliases for registered fixture identities, never literal
account names required on a customer's computer. Limits initially are off,
allowances zero and app rules allowed. Prepare every tested policy through
Parent and every grant through the real system approval prompt.

The [UI mandate](../Mandates/UI-Automation-Mandate.MD#route-selection) owns
route selection. Cases 3, 4 and 180–182 use shared account helpers and independently
observe the app's discovery, empty-state, eligibility and selector fallback.
Case 1 is harness qualification. Retired IDs 140–150 remain engineering checks
in engineering tests.

Use the [bounded supporting-work contract](E2E-Building-Blocks.md#keep-supporting-work-bounded).
Reuse verified local fixtures, direct supporting commands and shared guards;
preparation ends when its prerequisite is established. Product action and
independent public results supply acceptance. Deliberate wrong-account/provider
refusals belong in safety qualification, not every consumer journey. Await fresh
results within deadlines, accounting for read latency.

Apply that scope to every family and finite branch below, including retained
completed cases. Desktop, greeter, authentication-agent and chooser observations
establish only the required account/session, safe input recipient and product
result. Do not add account-list tours, Shell-control inventories, prompt
open/dismiss cycles, keyring exercises or desktop-language/rendering checks to
ordinary transitions. Shared helpers own the provider details and refuse unsafe
or ambiguous input. Keep real graphical authentication where the tested result
is PAM enforcement or retained unlock; a recipe never requires a password field
on a provider surface that instead refuses entry before authentication.

Names, labels, roles, text and order below describe inputs/results, not selectors.
Use the catalogue's shared [Application UI API](Application-UI-API.md) binding
under the UI mandate for every product control. `setValue` selects canonical
account UIDs, duration tokens, language codes and rule keys; `setText` edits
literal fields, and `activate`/`close` invoke normal handlers. Dialogs and editor
operations use the same facade in both UI and E2E suites. Independently read
the required result after input. External authentication and supporting-tool
operations retain their provider adapters.

Every ordinary Parent launch or reopening uses PARENT01's direct
`oh-no-parent-control-parent` command, including launches inside FLOW01/P/P0
and case 6's denial check. No terminal is opened. App-grid search is reserved
for the explicit discovery/launch checks in E2E-003 and the unavailability check
in E2E-004/app-grid, using the full query `Oh No! Parent Control`. Reusing an
observed retained Parent window does not launch it again. Future app-grid
exceptions must be explicit in metadata and recipe.

Every ordinary child overlay launch or reopening uses REQUEST02's direct
`oh-no-parent-control-child` command. It observes the single form and fixed
child independently. E2E-012 tests one panel launch and
E2E-024/fullscreen tests panel launch from fullscreen play; these cases
use REQUEST13 where that route is under test and declare the exception in
their metadata. The later E2E-012 reopen and the windowed E2E-024 cases use
REQUEST02. Reusing an already open overlay does not launch it again.

Use the following common recipe notation. It expands to catalogue blocks; it
does not permit hidden setup or automatic repair after a failed step.

| Name | Exact composition and arguments |
| --- | --- |
| P / P0 | FLOW01(parent, child, source, entry, window) → PARENT04(required page). P0 is first fresh parent entry; P uses the case's observed retained desktop/window. After sign-out/reboot use fresh/new explicitly. |
| C / V(user) | FLOW15(user, source, entry, result). First entry is fresh; a previously retained desktop uses retained. Expected result is success unless denial is stated. |
| G | From desktop DESK03; from lock/rejected sign-in DESK11; from a closed station GDM01. Choose from the already observed source, never by trying routes. |
| request-entry | Overlay: C → REQUEST02. Station: G → REQUEST01. Limits must already be enabled, and overlay needs positive time. Reading persistence never runs FLOW04 choices first. |
| access-check | After success, TIME01 → FLOW08(A usable) → FLOW08(H denied). With limits off TIME01 requires absence. For a denied sign-in, GDM06 verifies that the child's sign-in was rejected for lack of time and no desktop access was granted. |
| leave-child | New-session variant: DESK04 after a successful visit. Retained variant: DESK03. After denial: DESK11. |
| repeat / watch | Iterate the finite table with new observations each time. watch(observer){input} = UI25 start and readiness → the named input once → UI26 finish; UI22 is this declared composite. |
| AppSet | FLOW19: P → FLOW03 for each explicitly named app/rule → G. Default assets are A (Always Allowed), H (Hard Blocked), S (Soft Blocked), N (nonmatching allowed). |
| approve-and-return | FLOW20(surface, child, approver, duration, soft choice, child entry): from the child's desktop for overlay or GDM for station, prepare the form, approve once and read the child's resulting countdown. It never changes daily allowance or saved app rules. |

The current source surface, retained desktops and open windows are explicit
outputs of this case's preceding blocks. Thread this ledger through every call.
After an AppSet prefix the parent is retained: subsequent P/FLOW13 calls must
use retained parent/new or retained window as observed, never P0's fresh entry.
Where two activities share a desktop use DESK10 to return to its already-open
window. Parent entry observes the intended management surface; singleton and
repeated-launch matrices remain shared UI or harness qualification.

AppSet is a mandatory public prefix for cases that assert hard/soft policy but
do not configure those rules in their listed steps: E2E-007, 009, 011's combined
app checks if used, 012–014, 021–025, 036, 038 and 039. Omit unused assets and
checks: countdown-only E2E-011 does not acquire an app-policy dependency.
Riley's activity is prepared with FLOW14 before an isolation action and revisited
with FLOW09 afterward. Only E2E-006/007/010/021/038 own retained other-user
continuity in the short cases; E2E-050/051 own continuity over repeated changes.
E2E-019 owns other-user launch independence. Other cases do not
append a generic unseen “other users unchanged” assertion.

Every expanded recipe also binds its entry and finish from the tables below.
`P`, `C`, `G` and a slash-separated block list are notation, not permission to
skip navigation: `PARENT03/PARENT12` means both reads, on their respective pages.
Before calling C from Parent use G; before calling P from a child desktop use
the declared leave-child route. A GDM-only operation such as REQUEST01 or
FLOW06 likewise uses G first when the current declared source is a desktop or
lock screen. These transitions are part of the expanded recipe, never fallback
inputs after failure. After sign-out/reboot invalidate old window
observations and use fresh entry. Never call P or read private state to inspect
an inactive child invisibly. In particular, returning after an expired grant
can restore blocks and close apps: finish a no-restoration observation **before**
leaving that child desktop. All scenarios finish with their final public result
recorded and no unanswered authentication prompt; ordinary exit blocks close
remaining forms before the common outer cleanup.

Activities must have recognizable public state, such as an unfinished synthetic
document or a real offline game level. APP03 proves interaction changes that
state. Game mode/level preparation uses APP05's shared supported commands or
shortcuts; settings-menu traversal is not a product assertion. Bind startup
options before FLOW08 launches and never relaunch a retained game to prepare it.
A later newly launched app cannot prove earlier work survived. When testing a new
launch beside an already-open app, use a declared supported new-instance route
and identify the new public window; merely presenting the old window is not a
successful new launch. Never
read processes behind a lock. Natural expiry is created by actual use and
elapsed time, not Lock, clock changes or synthetic usage. Correct-password
time-limit denial is app behavior. Ordinary wrong-password GDM rejection is
outside scope; case 272 submits one only to show that saved time stays saved. Wrong credentials in the product's selected-parent approval
prompt exercise the product's denial/choices/retry behavior.

## Finite data and execution budgets

Use public observations to bind actual values before actions. Expected results
come from the specification, not from accepting whichever outcome occurs.
Size functional observation, authentication and refresh budgets through the
[VM timing mandate](../Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience)
and the shared operation's guest, transport and outer limits. Reconcile an
insufficient existing binding within its implementation/qualification task;
these recipes grant no new runtime qualification. The default timed natural-expiry
observation bound is the earlier displayed balance plus 30 seconds, within the
case deadline, only when the named block has no stricter contract.
[TIME04](E2E-Building-Blocks.md#natural-enforced-lock-qualification) retains its
original sample's display upper bound plus 15 seconds; this default cannot widen
it. Later functional verification has its own budget.

D is the displayed daily balance, G is Parent's one-time contribution, and R
is the requested duration. G includes saved time and any part of the running
timer beyond D. Parent's total is D + G. Saved time appears in that total as
soon as it is saved and becomes usable when the child starts it. Compare
countdowns with the public usable balance when the timer is running. A fixed
request that extends a running fixed timer adds R to the usable time at approval.
The request estimate uses the applicable daily balance plus eligible fixed
credit and R. Compare bounded intervals using one display unit per observation,
measured elapsed time and the shared
[balance sampling allowance](E2E-Building-Blocks.md#child-desktop-countdown-qualification).
Small upward refreshes inside that interval pass; do not compare a later
countdown to an earlier estimate with exact equality. For an explicitly measured
small addition or decision delay, choose sufficiently precise public operands
and a declared margin that can distinguish the required effect. If bounds
overlap so widely that an incorrect result would pass,
choose a more precise public display or retain the assertion as unqualified.
Large durations test selection and displayed arithmetic without waiting to expire.

For asynchronous request estimates, apply the
[calculation-bracket rule](../Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience)
on both forms. `overlay-request-estimate` and `kiosk-request-estimate` force a
fresh fixed-duration calculation through the shared public change handler;
`request_composition._estimate_read_bounds` validates its guest-clock interval.
Use both endpoints when projecting a running balance, rather than dating the
calculation at the later form read. Daily use pauses outside the child's active
session while the fixed timer continues to run. Allow for the refresh from
completed daily usage and require the full uncertainty to distinguish the
requested addition.

| Data | Complete finite set / expected result |
| --- | --- |
| Daily presets (158) | Select/read 15 minutes. UI samples 0, 60, 90 and 1410 through the shared API operation; canonical preset-list completeness remains lower-layer coverage. |
| Daily custom (158) | Save custom 1 after preset 15; reopen and read the final saved 1. UI tests own invalid-input rejection, including preservation of the last saved value, and the complete custom boundary set. The API's 1440 allowance remains engineering coverage. |
| Daily saving (159) | From Jordan's enabled zero, save 15, then custom 5 followed promptly by 6; final saved value is 6. Save Riley custom 7, return and read Jordan=6/Riley=7. Close/reopen and repeat the per-child read. Real save ordering stays here; singleton-window and local validation coverage belong to shared UI. Popup, focus and per-keystroke presentation are not acceptance prerequisites. |
| E2E-005 profiles | Daily-only starts at 30 minutes without a grant. Grant-only starts at zero daily time and receives a real 20-minute approval. Combined starts at 30 minutes and receives a real 20-minute addition after daily-only access. Enabled edits are 30→40→0 minutes for daily-only/combined and 0→30→0 for grant-only. Read back the saved allowance, daily balance, one-time contribution and total after each edit. Account for elapsed time and completed-usage refresh when comparing the fixed contribution. At zero daily time, verify daily-only denial and successful entry with a positive grant. Prepare app assets and observers before approval. |
| Request presets (38/41) | Select 5 minutes, read its footer and actual approval prompt, then approve. UI tests own all 5, 15, 30, 60, 120, 240 choices on both surfaces. |
| Request custom (39/42) | Reject 0.09 locally, then request and approve 1.25 minutes (75 seconds). UI tests own valid 0.1, 0.5, 1.25, 1440 and invalid empty, abc, −1, 0, 0.09, 1440.1, comma decimal 1,5, including whole-second display conversion. |
| Rest of the day (40/43) | First approve a 1440-minute fixed grant, read its later deadline, then choose/approve Rest of the day. Read PARENT09 before and after: the replacement interval is shorter and the footer says until midnight. Calendar cases own the exact deadline check. No 24-hour wait. |
| Shared choices (58, 60) | Jordan custom 1.25, soft included; Riley custom 2.5, soft excluded. Seed station approver Jamie and each overlay approver Sam. Compare shared values and local selectors before edits in each direction. |
| Short time | Natural daily tests use 4 minutes and verify positive D before entry. Pending grant-only natural-expiry journeys use 10 minutes and recovery uses 20, unless their exact-value recipe overrides these inputs. Active reboot/update uses 20 minutes. Prepare fixtures and observers before issuance; these are finite preparation choices, not bypasses of observed balances. |
| E2E-038 soft-app end | Use the [FLOW18 preparation](#soft-app-time-ends-with-total-time-left): daily 10 minutes and a real 8-minute approval with soft apps, so the desktop locks at the soft-app end with total time left. |
| Station restriction routes | Super/Overview, Super-A/app grid, ordinary terminal shortcut; inspect available controls for Parent/settings launch. If no search field appears, no query is typed. About/report restrictions have their own cases. |
| Kiosk multiple/ineligible accounts (53/56) | Read exact eligible child/approver sets. Request and Cancel Riley/Jamie, then Jordan/Sam (the second fixture administrator is Casey). Final selection and actual selected-parent prompts cover both identities with two pairs; do not cross every child with every parent. |
| App transitions (13 and 16) | Allowed→Soft, Soft→Hard, Hard→Soft, Soft→Allowed, Allowed→Hard, Hard→Allowed: all six directed changes. Prepare 30 minutes of daily time with at least 900 seconds actually remaining before a 15-minute approval with soft apps allowed. Open work under Allowed before Allowed→Soft/Hard. Before Soft→Hard, obtain real soft approval and reopen the matching activity. With limits enabled, verify the refusal and revoke the grant before saving Hard. With limits disabled, temporarily enable, approve and open the app, then disable, preserving the activity. Verify the declared limit state before the tested save. Hard→Soft stays blocked without a new exception. Soft→Allowed and Hard→Allowed permit launches. Unchanged-block restoration is owned by 169. |
| Match/control/route matrix | Preserve all four precise/pattern × on/off cases. [E2E-019](#e2e-019) retains native/Flatpak rules and Allowed Snap use; Snap denial/closure is deferred under the [shared boundary](../Snap_Limitation.md#e2e-scope-decision). Alias, special-path, update and file-pattern data run only in their owning cases. |

The daily picker offers 50 presets; case 158 checks one installed choice.
Noninteracting combinations, such as every attachment size with every app launch
route, add no app-behavior coverage and are not multiplied. Every declared
interacting matrix is complete; this is a finite coverage model, not a claim
that arbitrary inputs, elapsed durations and user histories can be enumerated.
Setup is shared code, not prior execution. Group implementation work, but run
each numeric variant as an independent attempt. Long calendar
cases retain their declared acceptance prerequisites and budgets.

### Pre-test clock preparation

The installed journey sets a daytime clock at `setup-detached` when the plan
declares a positive daily balance, enabled positive allowance, or a time-control
operation that enables a positive allowance. Use `ordinary_daytime=True` for
custom sequences that need the same full-day margin. Preparation happens after
restore/setup and before parent or child input, policy changes, approvals or
timed observation. The shared calendar fixture disables network time
synchronization, sets noon on the next future ordinary day in the guest's
unchanged timezone and verifies the result. Snapshot restoration removes these
attempt-owned changes.

Journeys with extra preparation or a specific margin can bind the shared
`preset_ordinary_daytime` action at `setup-detached` and read back that margin.
Keep the existing lease, watch and one-use guards. Read-only fixture checks and
cases with no time-of-day dependency need no clock mutation.

Calendar-boundary cases keep their declared ordinary-midnight or seasonal
preparation under [natural calendar windows](#natural-calendar-windows).
After preparation, let time run normally: no further clock/timezone changes,
accelerated clocks, saved-usage edits or synthetic grants. Every real elapsed-use,
natural-expiry, grant-deadline, reboot and public-result assertion remains.

### Explicit time preparation

FLOW13 is a setup composition within this case, not an inherited fixture. It
starts in Parent for the selected child, verifies G=0, and uses only the
following public operations. If a recipe explicitly starts with an existing
grant, either preserve it or confirm Revoke as that recipe says; never silently
clear it. Allowances are total daily minutes, **not** a fresh balance. Read D
after every allowance save and fail preparation if the required margin is
absent. These ordinary profiles avoid midnight; calendar cases supply their
own scheduled profile.

| Profile | Allowance and real approval | Required visible result / finish |
| --- | --- | --- |
| daily-only | Enable, save 4 minutes; no approval. | D>0, G=0; GDM. |
| grant-only | Enable, save 0; pending natural-expiry journeys approve 10 minutes at the station, non-expiry journeys 20. | D=0, G>0; GDM. Recovery requests use 20 minutes unless an exact-value table overrides them. Completed cases retain their own declared inputs. |
| combined / grant-dominant | Pending non-expiry journeys enable/save 30, then request 20 additional minutes at the station. E2E-024's natural-expiry grant-dominant journey uses daily 10 and a 10-minute addition. | G>D>0 by a distinguishable margin; GDM. Completed cases retain their own explicit finite inputs. |
| daily-dominant | Enable, save 0; approve 10 minutes; while still enabled save 20. | D>G>0 at Parent and request time, with at least 300 seconds of G and a dominance gap over 90 seconds before the timed request; GDM. This allowance save restores soft launch blocks; it does not establish a soft exception. E2E-048 overrides both finite inputs. |
| soft-app time with total beyond it | FLOW18: save 10, request 8 minutes including soft apps, read the Parent balance, then enter and open S ([profile](#soft-app-time-ends-with-total-time-left)). | Finish on the child desktop with S open, the panel counting soft-app time and total time well beyond it. Its consumer observes the lock at the soft-app end. No policy save follows approval. |

Non-expiry form/catalogue cases use 30 daily minutes unless they need zero;
they observe the remaining margin rather than waiting for all that time.
FLOW20 argument qualifications likewise use a publicly saved 30-minute daily
base with at least 900 seconds actually remaining before approval; the exact
30/75-second additions do not limit time for child return and arithmetic reads.
Prepare the account/form, observers and any retained activity before approval.
The 900-second floor is an entry minimum; require enough actual usable time
for the complete declared authentication, automatic exit, child return and
independent comparison budgets, preserving the original approval interval.
Zero-daily consumers keep their own natural-expiry profiles.
Animation persistence is included in lifecycle cases 118/120, with Riley given
30 daily minutes and Jordan retaining the original active grant. Animation-enabled
locking uses E2E-008's 4-minute daily profile. Lifecycle active profiles
use a 20-minute grant, expired profiles 10 minutes. Prepare fixtures, observers
and unaffected settings before issuance; active cases require at least 300
seconds before their boundary and full remembered-choice tour. Expired cases
still cross the original deadline naturally before denial and recovery. The combined
idle journey (122) uses one 10-minute grant, an early 15-second idle interval and
a second idle interval through the original expiry; recovery is 20 minutes.
Prepare both children's rules, Riley's choices and reusable observers before
issuance. Restore only grant-altered choices after approval, then require at
least 300 seconds before the early idle interval and the subsequent full tour.
Its early return must still have positive time or preparation fails. Where a full
remembered-choice tour is declared (lifecycle active cases 116/118/120/124,
combined idle 122 and update reboot 138), saved choices are Jordan custom
1.25/soft included, Riley custom 2.5/soft excluded,
station approver Jamie, overlays Sam. Grant preparation changes request choices:
after that approval, explicitly reselect the intended saved values and Cancel,
without submitting, **before** capturing persistence expectations. Paired expired
cases 117/119/121/125 and update process/session cases 136/137 omit that repeated
preference preparation; their access, deadline, saved-rule and recovery or
activation checks remain required. Entering a
disabled or exhausted child's overlay is never a preparation shortcut.

For natural reminder delivery, prepare the saved threshold and text, game assets
and public notification observer before the final countdown approach. Use a
declared 10-minute public grant for the 30-second qualification intervals, with
at least 300 usable seconds when the observer is armed. Save zero daily time
when approved time is the limiting source. Prepare fullscreen and verify real
game input before the warning. Read the visible warning's body, urgency and
identity at delivery, or read the suppressed warning's public identity and
visibility while the original game remains fullscreen. Keep the original
warning deadline and require fresh observation of its delivery.

### Coverage and execution policy

Cover each distinct functional outcome in its owning layer under the
[UI/E2E allocation](UI-and-E2E-Coverage.md). Remove incidental GUI permutations;
E2E samples the installed component and retains every distinct backend or
OS result. For values sharing a backend mechanism, enumerate representative
inputs inside the owning case. E2E-019 owns baseline
launch rules; E2E-049 owns temporary exceptions on those same eight routes and
both request surfaces. E2E-048 owns elapsed time during authentication; gameplay
extension remains E2E-024. Long routines own the **ordered history**, not another
count of their individual transitions. Swapping an arbitrary display name or
running every feedback value with every app route adds no distinct behavior.

Use one installed snapshot preparation per invocation, independent restoration
per numeric case, and shared block code. Batch read-only values on the current
surface; do not batch independent cases into one mutable desktop. Each sequence
checks its intermediate result before the next change can conceal a defect.
Failed input is never repaired/replayed, and an incomplete stress loop cannot
pass from its final state. No random loops or open-ended soak are declared.

## Family compositions

Each numbered line below implements the matching inventory step. Inputs,
observations and prerequisite prefixes above are part of every expanded case.
Product controls use the Application UI API above. No step calls a private
product API, reads private state or invokes a fault control.

### E2E-002

Implementation status: Case 2 composes `package_journey.record_package_journey` with
`onpc_clean_install::run`. See the
[composition and qualification scope](E2E-Building-Blocks.md#clean-installation-journey).

**Install the app and begin managing a child.** Cases 2.

Bindings: installation = clean.

1. V(parent,fresh) → LIFE04(install) → FILE06(notice).
2. LIFE02 → GDM01 → UI13(personal accounts, station).
3. P0 → platform notice (`AccessibleUI.parent_platform_notice`: experimental unless the installed support map marks this family supported, otherwise absent) → PARENT03(defaults) → PARENT04(App Limits) → UI13(unblocked rows) → DESK03 → REQUEST01 → REQUEST03 → REQUEST12(cancel).

On Fedora KDE, use Plasma Login Manager for both administrator sign-ins. Read
the personal accounts and station tile on the fresh greeter after LIFE02.
Sign in with the default Plasma desktop, require the Fedora KDE experimental
notice, and read the same fresh settings. Switch User, click the station tile
once with Plasma selected, read the request form and Cancel to a usable greeter.
The greeter hides its session chooser when Plasma is the only visible
installed session; that session list then shows the selection.

### E2E-003

Implementation status: Cases 3 and 4 retain complete implementations and ready
inventory bindings.

**Parent discovery and navigation.** Cases 3, 4.

Bindings: children = existing-and-new / none.

1. Explicit app-grid discovery exception: V(parent,fresh) → SEARCH05(Parent, whole query) → PARENT02(existing child) → PARENT03(capture defaults) → PARENT04(App Limits); none: V(parent,fresh) → SEARCH06(Parent), no launch yet.
2. Existing: FIX01 (supporting account checkpoint) → UI13(new choice); none: FIX02 (supporting account checkpoint).
3. Existing: PARENT02(new) → PARENT04(Screen Limits) → PARENT03 → PARENT04(App Limits) → UI13(new child's defaults) → PARENT02(original) → PARENT04(Screen Limits) → PARENT03 → UI12(original defaults). None: UI05(Enter once to the observed app-grid result) → PARENT19. Account creation and the result's actual launch remain required; unchanged page revisits add no acceptance.

### E2E-004

Case 5 combines search unavailability and direct-command denial in one
standard-user session. Case 6 retains its historical ID with no executable and
points to case 5; this creates no replacement scheduling task.

**Standard user cannot manage policy.** Cases 5, 6.

Bindings: launch = app-grid / terminal (the stable `terminal` ID now means
direct command invocation, without opening Terminal).

1. V(standard,fresh) → SEARCH01.
2. UI21 → SEARCH03(full `Oh No! Parent Control` query once) → SEARCH04(unavailable product launcher and management window), no Enter. Record that independent denial before continuing. Unrelated web suggestions and intermediate split-query readbacks add no acceptance requirement.
3. PARENT01(denied) → UI11(management), as the same standard account. The shared command launcher closes Overview through its public API and observes closure before input. Read **Administrator access required** and its administrator-sign-in explanation, require no management access, then close the denial normally. Generic startup errors or successful command submission cannot establish access denial; a separate clear-desktop assertion is unnecessary.

### E2E-005

Implementation status: Cases 7 (`daily-only-new`) and 8 (`daily-only-retained`)
are implemented through `daily_access_case.DailyAccessJourney`,
`RetainedDailyAccessJourney` and the shared `onpc_allowance_case` worker.
Both passed on Ubuntu 26.04.
Case 9 (`grant-only-new`) also passed on Ubuntu 26.04 through
`grant_access_case.GrantAccessJourney` and
`onpc_allowance_case::grant_only_new`. Case 10 (`grant-only-retained`) is
implemented through `grant_access_case.RetainedGrantAccessJourney` and
`onpc_allowance_case::grant_only_retained` and passed on Ubuntu 26.04.
Case 11 (`combined-new`) is registered through
`grant_access_case.GrantAccessJourney` / `COMBINED_PLAN` and
`onpc_allowance_case::combined_new` and passed on Ubuntu 26.04.
Case 12 (`combined-retained`) is registered through
`grant_access_case.COMBINED_RETAINED_PLAN` / `RetainedGrantAccessJourney` and
`onpc_allowance_case::combined_retained` and passed on Ubuntu 26.04, along with
the affected case-11 fresh-session regression.

**Change screen limits while starting or returning to a child desktop.** Cases 7, 8, 9, 10, 11, 12.

Bindings: time = daily-only / grant-only / combined; session = new / retained.

1. P0 → FLOW03(allowed and hard targets) → FLOW02(profile allowance, final off). Retained: C(fresh) → FLOW08(allowed) → APP04 → P(retained).
2. UI17(on) → PARENT08 → PARENT09 → C(variant entry, expected access) → access-check. Daily-only and combined allow entry with daily time alone. Grant-only initially denies entry at zero. Grant profiles continue through G → FLOW06(20-minute fixed request with **Allow soft blocked apps** off) → P(retained) → PARENT09 → C. Compare the running desktop countdown with the daily-plus-contribution total, allowing elapsed time.
3. Save the positive allowance edit and then zero through PARENT06 → PARENT08 → PARENT09. Read the saved allowance and verify the sum. Compare the retained fixed contribution within the elapsed-time and completed-usage bounds. Use the declared child visits to verify daily-only denial at zero and continued access with a positive grant. Leave through the declared route before returning to P.
4. Repeat(off,on): UI17 → PARENT08 → PARENT09 → C → access-check → leave-child. Require zero grant contribution on both toggles and sample app launches with limits off. Read saved settings in Parent at finish.

In step 2 of case 7 on GDM, Jordan tries the
[Oh No! Parent Control session](E2E-Building-Blocks.md#child-station-session-rejection)
with 30 minutes available and the right password. The attempted session must
close and GDM must return automatically to the account list with GNOME
preselected. Jordan signs in without changing the selection and continues to
the countdown and app checks.

Case 8 starts Jordan with limits off, captures an Allowed app's usable work and
returns to Jamie's original Parent window through Switch User. Each child visit
compares the original desktop identity. The first enabled return also compares
and uses the original app, then closes it normally before sampling new Allowed
and Hard launches with limits on and off. The 40-minute allowance-only save
reads saved settings/balances without another desktop visit. Zero and re-enabled
zero require the specific retained sign-in time denial; limits off permits the
same desktop with no countdown. No child sign-out or replacement desktop occurs.

Case 9 obtains one real 20-minute Jamie approval for Jordan after the initial
zero-time denial. Fresh Jordan entries succeed at grant-only, 30-minute and
zero-daily boundaries. The fixed contribution carries through the 0→30→0
edits with elapsed time accounted for, and the running total governs each
countdown. Each visit ends with normal sign-out and a return to the same Parent
window/settings. Grant comparisons use the shared public
`time-explanation-refresh-read` operation and controller read brackets.
Allowed/Hard launches are sampled with the grant and with limits off. Off clears
the grant and countdown, and re-enabled zero denies entry.

Case 10 starts Jordan once with limits off and captures an Allowed app's usable
work before returning to Jamie's original Parent window. Enabling zero denies
the retained child entry. One real 20-minute approval restores access to that
same desktop and original work; the case resumes and closes the work normally
before sampling Allowed/Hard launches. Subsequent 30-minute and zero-daily
returns compare the original desktop and fixed contribution through the same
public refresh/read brackets as case 9. Every child departure uses Switch User.
Disabling clears the grant and countdown while preserving app blocks; re-enabled
zero denies retained access again. No child sign-out or replacement desktop occurs.

Case 11 starts with 30 daily minutes and no grant, checks fresh Jordan access
and Allowed/Hard launches, then obtains one real 20-minute Jamie approval.
Compare the request estimate and initial total with actual remaining daily time
plus the approved addition. The 40-minute allowance-only save increases daily
time and carries forward the fixed contribution within the elapsed and
usage-refresh bounds. The cut to zero leaves a positive contribution equal to
the total. Fresh child visits after approval and at daily zero show countdowns
consistent with the applicable total.
Every successful child visit ends with normal sign-out and return to the same Parent
window. Disabling clears the grant and countdown while app blocks remain; enabling
the saved zero allowance again denies fresh entry. Controller read brackets and
public refreshes bound grant comparisons independently of the guest clock.

Case 12 prepares Jordan's original desktop and usable Allowed work with limits
off. The first enabled return compares, resumes and normally closes that work
before checking Allowed/Hard launches. One real 20-minute addition and the
30→40→0 daily history carry forward the fixed contribution and original child
desktop. The 40-minute allowance-only save adds no child visit. Every child
departure uses Switch User and returns to Jamie's original Parent window and
settings. Limits off clears the grant and countdown while retaining app blocks.
Enabling the saved zero allowance again denies retained access. The desktop
remains the same and the grant stays cleared.

### E2E-006

Implementation status: Cases 13 and 16 passed on Ubuntu 26.04, Fedora 44 and Fedora 45.

**Change app rules while children use apps.** Cases 13 and 16.

Case 13 uses precise matching with limits enabled. Case 16 uses pattern
matching with limits disabled. Both cover all six directed changes. Former
case IDs 14 and 15 remain reserved. E2E-041 independently covers exact and
wildcard matching with limits enabled.

1. P0 → FLOW02(control, usable allowance) → FLOW03(permissive match setup) → G → FLOW14(child,Riley activities) → P.
2. For each transition in the app table, P → PARENT16 → PARENT08, then check the retained child sessions through APP02, FLOW08 (matching and nonmatching) and FLOW09 (Riley). In Soft→Allowed, visit Riley before Jordan and leave Jordan's successfully launched A open. Compare that same A again immediately before returning to Parent for Allowed→Hard, then check its closure and denied relaunch after the save. Prepare the open A for Soft→Hard through the separately declared approval. Finish each iteration's checks before the next save; phase step-2 owns the entire finite loop.
3. P → LIFE01(Parent) → PARENT02 → PARENT12 → UI12(final Allowed rule). This phase does not replay the transitions.

In case 13, approve 15 minutes with soft apps allowed and open A. While that
time runs, select Hard, read the refusal naming Jordan and offering Pause or
Revoke, dismiss it, and independently read the restored Soft row and match rule.
Return to Jordan and use the same open A with its original activity intact.
Revoke from Parent through PARENT17 and PARENT18. Return to Jordan and observe
that A closed before attempting another save. Return to Parent, save Hard and
read the saved row. A fresh launch of A is blocked. Continue the nonmatching app
and Riley checks in the same round.

Case 13 uses `app_rule_changes_case.PLAN` and case 16 uses
`DISABLED_PATTERN_PLAN` through the same `onpc_app_rule_changes::run` worker.
A has the precise rule in case 13 and
`/opt/onpc-test-fixtures/Applications/*.AppImage` in case 16. The latter matches
A, N and the legacy root-level S file; H and the active S are in immediate
subdirectories, outside the basename pattern. The separately Allowed active S
secondary window is the nonmatch. Riley's original activity is compared before and after resumed use
in every round. The worker has one 60-minute deadline and the case allows
65 minutes around it for preparation, collection and cleanup. This covers the
six rounds' transport, authentication and retained-work observations under the
[VM timing contract](../Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience).
The 15-minute approval gives the child and parent visits time to finish before
soft-app time ends. The product response bounds still apply.

In case 16, after setting daily 30, disable limits before the initial activities. Before
Soft→Hard, temporarily enable limits, independently read the daily margin,
approve 15 minutes with soft apps allowed and open A. Disable limits, revisit and
compare that original A activity before returning to Parent for the tested
Hard save. Independently read limits off before every tested save and after
the final Parent reopening. No other access or match save is added between
the six transitions.

### E2E-007

Implementation status: Case 17's `revocation_case.PLAN` /
`RevocationCaseJourney` and `onpc_revocation_case::run` passed on Ubuntu 26.04. Case 19 is registered through
`revocation_case.REMAINING_PLAN` and the same journey/worker, and passed on
Ubuntu 26.04. Cancel preserved balances, saved
rules and both original activities. Confirm cleared the grant with daily time
remaining, closed the original soft activity, preserved usable Allowed work and
denied both H/S command launches; Riley's original work remained usable.
Collection, worker cleanup and baseline restoration passed. Case 17 uses Jordan's
zero daily allowance,
a real 20-minute soft-included grant, original Allowed A/Soft Blocked S activities
and Riley's retained activity. Cancel compares both original child windows and
balances before further input; Confirm independently reads zero time and preserved
saved app rules before the retained GDM denial. Riley's original activity is then
compared and used again. No foreground immediate-lock acceptance is claimed.

**Cancel then confirm revocation with open apps.** Active cases 17 and 19.

Bindings: daily = zero / remaining; sessions = single. The removed multiple
variants retain their descriptions only in the open-question document.

1. Prepare reusable observers before FLOW13(profile, active grant) → FLOW14(one selected-child desktop,Riley); P opens the same child's Screen Limits. Use the finite non-expiry grant profile, with positive daily 30 where required; no wait for unused grant expiry.
2. PARENT17 → PARENT18(cancel) → PARENT09 → C(retained) → APP04(compare) → P.
3. PARENT17 → PARENT18(confirm) → PARENT09(G=0, total=D). D>0: C(retained) → APP02(soft closed) → FLOW08(allowed and blocked). D=0: C(retained,denied) → DESK11. FLOW09(Riley).

Case 19 saves Jordan's 30-minute daily allowance (at least 1500 seconds actually
remaining before approval) and obtains a real 20-minute addition with soft apps
included. Parent requires at least 900 daily seconds at each revocation read,
compares the daily balance, one-time contribution and their sum within the
public precision and elapsed read brackets, and checks unchanged saved
allowance/app rules. Cancel compares and uses both
original A/S activities. After Confirm, compare complete S-window absence against
its original account/session-bound capture before attempting either blocked
H/S command. Compare and use the original Allowed A window, then return normally
to Riley's original activity. The worker has 40 minutes and the case has 45
minutes for the complete preparation, authentication, observations and cleanup;
no product response bound or countdown is extended.

### E2E-008

Implementation status: Case 22 is registered through `natural_access.PLAN` /
`NaturalAccessJourney` and `onpc_challenges::natural_access`. The complete journey,
collection and owned cleanup passed on the selected Ubuntu 26.04 target; other target families have no acceptance credit from
that run.

**Natural daily exhaustion, retained unlock and fresh sign-in denial.** Case 22.

Bindings: entry = fresh-login. The separate unlock case 21 is removed; its
results remain intermediate checks in case 22, and its ID must not be reused.

1. FLOW13(short daily-only) → C(fresh) → PANEL02(on) → PANEL01(on) → TIME01 → FLOW08(allowed). The preference must preserve the prepared allowance and app access, allowing actual elapsed use.
2. TIME04(natural daily exhaustion with animation enabled, lock owns normal input). This existing wait owns the animation-enforcement check; no additional wait or effect-rendering assertion is required.
3. DESK08(native pre-authentication time restriction, no desktop access) → DESK11 → FLOW06(temporary time) → C(retained,successful and usable) → DESK04(normal sign-out, sign-in observed) → P → PARENT17 → PARENT18(confirm) → PARENT09(D=G=0) → G → C(fresh,correct-password time denial and no desktop access).

Keep every result along this route in one attempt; final sign-in denial alone
does not establish natural locking, refused unlock or successful approved recovery.
The finite recovery uses the existing ten-minute, soft-included station approval
so retained child recovery, normal sign-out and fresh Parent reads finish while
the grant is still positive. The 75-second request expired during those transitions.
Public Parent policy reads bracket the journey and revocation; the child countdown
reads bracket animation enablement with elapsed-time bounds. The original native
activity and retained session are independently checked after approval.

### E2E-009

Implementation status: Cases 23 and 24 are implemented in
`grant_work_recovery.py` and passed installed acceptance on Ubuntu 26.04.

**Recover unfinished work after grant-only time runs out.** Cases 23, 24.

Bindings: soft-apps = excluded / included.

1. FLOW13(grant-only, soft included) → C(fresh) → FLOW08(allowed,soft) → APP04(each).
2. TIME04 → DESK08(time denial).
3. DESK11 → FLOW20(kiosk, retained child, 20-minute recovery, variant soft choice) → APP04(allowed compare) → APP02(soft expected) → FLOW08(hard and soft launches). Compare this attempt's original activity captures after legitimate unlock; no separate FLOW11 qualifier. Prepare activity assets and TIME04 observation before the initial 10-minute approval; retain its real natural expiry.

Case 23 captures Riley's allowed and soft activity under the real 600-second,
soft-included grant. After natural lock and the native time restriction, its
1200-second, soft-excluded approval restores the same session and allowed work,
closes the captured soft activity and leaves both hard and soft launches denied.
Case 24 uses the same initial grant and natural-expiry history, then a
1200-second soft-included approval. Both original activities and the child
session survive. After comparing the original soft work, it closes that app
normally and verifies a new usable soft launch, continued hard denial and
the original allowed work.

### E2E-010

Implementation status: Cases 25 and 26 are implemented in
`switch_user_expiry.py` and passed installed acceptance on Ubuntu 26.04.

**Switch User while child time expires.** Cases 25, 26.

Bindings: foreground = parent / other-child.

Case 25 uses a ten-minute grant and compares its initial countdown with the
public request estimate using the
shared [sampling tolerance](E2E-Building-Blocks.md#child-desktop-countdown-qualification).
Zero daily time is read before approval. It enters the child directly after
approval, omitting the extra Parent balance round trip. The public authentication
observations bracket grant issuance on the controller's clock. Four 150-second
work intervals leave ample setup margin and cross the original latest deadline.
The original grant deadline, positive initial time, child denial
after expiry and continued use of the parent's original activity remain required.

Case 26 uses the same ten-minute grant and bounded work intervals. Before
grant preparation, FLOW14 captures the other child's native activity with limits
off and retains that desktop at GDM. After the initial child countdown, FLOW09
returns to that original activity before the grant's earliest expiry. Every
work interval and the final return compare against the immutable original
window/draft. The retained child must be denied after the original latest
deadline; FLOW09 then resumes the other child's same usable activity.

1. FLOW13(grant-only) → C(fresh) → TIME01 → V(foreground) → FLOW08 → APP04.
2. repeat until original interval passed: APP03 → TIME03(bounded interval).
3. C(retained,denied) → DESK11 → FLOW09(foreground).

The shared FLOW09/FLOW14 declarations and workers now qualify the finite
Jamie/Parent and Riley native submitted-draft history under
[distinct-user retained apps](E2E-Building-Blocks.md#distinct-user-retained-app-qualification).
Use the caller's earlier activity capture and retained entry; the qualification
history does not supply this family's expiry or complete-case acceptance.

### E2E-011

**Plan child activity with the remaining-time countdown.** Cases 27, 28, 29.

Bindings: time = daily-only / grant-only / combined.

All three current bindings passed on Ubuntu 26.04, Fedora 44 and Fedora 45.

1. FLOW13(profile) → P → PARENT09 → C(fresh) → TIME01 → FLOW08(allowed activity) → APP04.
2. DESK05 → DESK08(success) → TIME01 → APP04(compare retained activity). Compare the updated countdown against the earlier balance and actual elapsed time; return cannot reset the usable interval.
3. Use the activity through TIME02(minute and final seconds) → TIME04(natural lock). Remaining-time information must predict the end of usable desktop access. Countdown visibility across unrelated surfaces and tooltip wording remain child UI coverage.

Case 27 uses `countdown_daily.PLAN` / `CountdownDailyJourney`: six daily minutes,
zero grant, fresh Riley entry and the original native activity window/draft.
Capture the countdown before activity and compare it after legitimate same-child
unlock within 300 seconds, rejecting an increased display. Compare the original
window/draft before resuming Submit and independently reread its usable result.
Require at least two displayed minutes before progression, observe at most five
minute edges within 90 seconds each and resume normal Submit between edges until
`00:01`. After that reading, one observer in the guest reads the transition into
positive final seconds within 90 seconds and two successive decreases within
15 seconds each. It then observes the natural lock with no further app input.
Use guest monotonic read bounds and the two-second countdown tolerance. The last
positive exact-second reading predicts the lock with its upper bound plus 15
seconds. A missed sampling window is distinct from a stalled countdown or a late
lock. The observer returns the same-session lock and its measured read bounds.
The natural lock must retain input ownership after harmless Shift. No clock or
usage manipulation is allowed.

Case 28 uses `countdown_grant.PLAN` / `CountdownGrantJourney`: enabled zero
daily minutes and one real ten-minute station approval, with independent Parent
D=0/G>0/total=G readback before fresh Riley entry. After the station's automatic
GDM return, read the retained Parent window through its public Application UI API
without a second Parent sign-in or desktop tour.
After Riley submits the password, observe the usable child desktop through
`fresh-child-desktop` before reading the initial countdown. Launch and capture
the same native activity through the guarded command, then lock and legitimately
unlock the child session. At those boundaries, directly compare the original
public app window/draft instead of repeating unrelated Shell desktop tours.
Require at least 180 seconds initially and 120 seconds after unlock for resumed
work and progression. A missed margin fails preparation without
replacing the grant. Compare returned time and the original usable window/draft
as above. After resumed usable work, observe at most nine minute edges, each
within 90 seconds, using the same public sample/elapsed bounds until `00:01`.
Reuse case 27's guest observer for the final-second transition, two decreases and
natural lock. Keep this complete history and the original grant in one attempt.

Case 29 uses `countdown_grant.COMBINED_PLAN` / `CountdownCombinedJourney`: four daily
minutes and a real four-minute addition excluding soft apps. The countdown measures
the combined total through natural exhaustion.
Retain the actual pre-approval daily balance. Before fresh child entry, require
positive daily and one-time contributions and a total equal to their sum. Read
the retained Parent window through the public API after the station's automatic
GDM return, without another sign-in.
Wait for the active child desktop after authentication before reading the countdown.
Require at least three displayed minutes initially and two after legitimate
same-child unlock; compare the original native window/draft before resuming work.
Reuse case 27's minute progression with at most seven edges for the combined
eight-minute upper bound, then its final-second progression and natural-lock/input
ownership results. Each edge retains its 90-second deadline, seconds comparisons
retain 15 seconds and two-second tolerance, and TIME04 retains the final sample's
upper bound plus 15 seconds. No replacement approval, usage or clock manipulation
is permitted within this complete history.

### E2E-012

Both cases are registered through `panel_request_case.PanelRequestJourney`
and `onpc_request_flow::panel_request_case`.

**Request more time from the panel with the selected parent.** Cases 30, 33.

Retained bindings: case 30 pairs soft-apps = excluded with approver = first;
case 33 pairs soft-apps = included with approver = second. The opposite
parent-and-permission combinations (former cases 31 and 32) are removed;
their IDs must not be reused. Both retained journeys require the correct fixed
child, real selected-parent approval, time/app results and fresh authentication
for later requests. E2E-049 also retains both parents in its temporary-app journeys.

REQUEST13 uses the shared `child-panel` API to activate `child-request-button`
once from a desktop with no open request and independently observe the new
fixed-child request. Ordinary later entries use `command`. The [GNOME Classic
profile](../../tests/e2e/README.md#gnome-classic-coverage) reuses case 30.

1. FLOW13(combined, 30 minutes daily and 20 minutes approved with soft apps
   allowed) → C → FLOW08(soft) → APP04 → REQUEST13 once → REQUEST03(fixed child).
   That game time must last through every later step on the child's desktop,
   with at least three minutes left at the panel request, authentication and
   the later reopen. The daily allowance does not add game time. The lock when
   it ends belongs to [E2E-038](#e2e-038).
2. REQUEST04(approver, five minutes) → REQUEST06(soft choice) → REQUEST08 →
   REQUEST09 → AUTH01. Case 33 reads the five requested minutes in the game
   permission and a total consistent with those minutes plus the time still
   left when the prompt opened. Case 30 reads that soft-blocked apps get no
   added time and stay allowed for the time still left.
3. AUTH02(correct) → REQUEST11(success) → REQUEST12(automatic) → APP02(soft
   effect). Both cases recognize the same activity, which stays open, and
   close the app through its ordinary control. Then TIME01 reads the game time
   the prompt showed, counting down, and FLOW08 checks that a hard launch is
   denied and a new soft launch works. Close the soft app again after the
   launch check. Reopen with REQUEST02, require a fresh matching prompt, cancel
   authentication and independently observe preserved choices and return to
   the desktop.

### E2E-013

Case 34 uses `overlay_recovery.PLAN` / `onpc_overlay_recovery::run` with
30 minutes of daily time, the fixed Riley/Jamie request and the shared immutable
failure-effect comparisons. Case 36 uses `kiosk_recovery.PLAN` /
`onpc_kiosk_recovery::run` for the zero-daily station history below, with
independent child sign-in denial and Parent policy/time reads after each failure.
Its final soft-included request uses the shared 75→1200-second continuation.

**Authentication denial and cancellation retry.** Cases 34 (child-overlay) and 36 (kiosk).

Bindings: surface = child-overlay / kiosk. Each case is one recovery journey:
wrong password → separate cancelled request → fresh valid approval. Former
Cancel-only cases 35 and 37 are absorbed here; their IDs must not be reused.

1. P0 → FLOW02(overlay daily-positive or kiosk zero, no grant) → FLOW03(one hard-blocked and one soft-blocked target). Overlay C → FILE01 → FLOW04; kiosk G → FLOW04. Select an eligible parent, custom 1.25 minutes (75 seconds) and soft apps included. Capture the request choices and public daily/grant balances before submission; keep sufficient daily time for both overlay failures without exhaustion.
2. FLOW07(fixed wrong fixture approval credential). Require explicit rejection before safely dismissing the prompt. Independently check the usable form and remembered child/parent/duration/soft-app choices before editing. Read public time: no new grant or increase in usable time, allowing only ordinary elapsed daily use. Overlay FILE02(each blocked target over guarded SSH as the active child) → FILE06(denied) → REQUEST03. Kiosk REQUEST12(cancel form) → C(fresh,denied despite correct child password) → DESK11 → REQUEST01 → REQUEST03; recheck choices after normal reentry. Confirm both app blocks remain through public Parent App Limits while child entry is unavailable; do not inspect a hidden desktop.
3. Make a separate request on the same surface with the remembered choices and a fresh real approval prompt; FLOW07(cancel without password submission). Repeat every time, restriction and remembered-choice observation from step 2 independently. Neither failure may be hidden by the later success. Keep the same prepared policy and child state; no restore or reset between attempts. Kiosk exit/reentry is an ordinary customer transition, not a same-window continuity claim.
4. Before the final kiosk success, publicly select/read 20 minutes with the same parent and soft apps included; the overlay keeps its original 75-second addition on ample daily time. FLOW05(fresh request and correct parent approval) → C if kiosk → TIME01 → FLOW08(soft target usable, hard target denied). Require at least 300 seconds on kiosk child entry, the declared requested time addition, normal success/exit and usable child access. Only this final request may relax the soft block. Prepare app assets, return route and observers before approval; no added grant or expiry wait is needed.

On overlay reentry, select **Request time** before reading the remembered choices.
After approval, compare the panel countdown against the requested 75 seconds of
game time using the shared elapsed-time comparison. Verify the total addition
through the independent Parent balance read.

### E2E-014

Implementation status: cases 38–43 are excluded from automation scheduling under
the [unsupported native-gesture rule](../Mandates/UI-Automation-Mandate.MD#unsupported-native-gestures).
Their stable inventory IDs remain pending without executables or acceptance
credit. The following recipe records uncovered behavior, not an implementation
instruction. It is not an ordinary E2E prerequisite.
Local duration validation is independent and remains with the UI coverage owner.

**Shared duration boundaries and duplicate submission.** Cases 38, 39, 40, 41, 42, 43.

Bindings: surface = child-overlay / kiosk; choice = predefined / custom / rest-of-day.

1. FLOW16(enable and selected daily allowance) → request-entry(surface). Select the installed sample from the duration table with REQUEST04/05 → REQUEST03 → REQUEST08; full local validation belongs to the request UI capability tasks.
2. Invalid: REQUEST09(validation) → UI11(prompt). Valid: REQUEST09 → AUTH01(exact details) → AUTH02(cancel) → REQUEST11(cancel). Rest-of-day first obtains 1440 minutes with FLOW05, reopens and selects Rest of the day.
3. REQUEST10(representative) → AUTH01 → AUTH02(correct) → REQUEST11 → REQUEST12(automatic) → C if kiosk → TIME01 → UI12(expected time).

### E2E-015

Overlay consumers use `journey_blocks.native_usable_app` /
`onpc_app_rows::native_usable_app` for FLOW08's qualified native usable route.
APP04 uses the shared `native-activity` public reader and
`JourneyPlan.activity_checks` to bind the later read to its earlier immutable
window/activity capture before further edits. This supplies no complete overlay
case or cross-user retention acceptance; those remain with their consumers.

Current executable histories are case 46, `overlay_approved.PLAN` /
`onpc_request_exit_cases::run_overlay`, and case 49,
`kiosk_approved.PLAN` / `onpc_request_exit_cases::run_kiosk`.
Each independently checks Cancel, guarded surface close (legacy Escape), then
immediate approved exit, sharing one installed preparation and worker lifetime.
Both cases passed on Ubuntu 26.04, Fedora 44 and Fedora 45.
Cases 44/45 and 47/48 are retired. Their coverage belongs to cases 46 and 49
respectively.
Prepare Riley's enabled 15-minute daily allowance through Parent and independently
read 900 daily seconds with zero grant before fresh child sign-in. Verify the
baseline native fixtures through `fixture_actions(include_refusal=False)`, then
launch/use the native Allowed app by command and capture its immutable public
window/draft. On each new overlay entry with the positive allowance, select
**Request time** before reading its choices. Prepare the qualified Jamie/custom
75-second/soft-included choices on the open default form and independently
bound the estimate by the earlier balance and elapsed time.
Invoke Cancel once and require absent form and the original usable child desktop.
Compare the exact window/draft with the capture and submit the same draft again. Reopen,
independently read the remembered request and invoke the
owned request-surface API `close` through `onpc_request_exit::escape`. Repeat
the independent destination, original-window/draft and usable submission checks
before a third request obtains approval. Each intermediate result has its own
assertion. Close the app normally only after the approved-exit checks below.
Qualification-only refusal matrices stay in their capability owners.

Overlay FLOW04 uses `request_flow.prepared_request(surface='overlay')` /
`onpc_request_flow::prepare(..., 'overlay')`, composing the shared form leaves
with a fixed child and no child-selection input. The declared Riley/Jamie,
75-second, soft-included binding is qualified for an already-open default form
and a new entry with remembered choices; see the
[overlay qualification](E2E-Building-Blocks.md#overlay-flow04-invalid-submission-and-escape-qualification).
`overlay_choices.PLAN` is the finite capability qualification, not a complete
case wrapper. Case 46 reuses `KioskRequestJourney`, shared declarations,
`overlay_entry`, native activity endpoints and the normal installed-journey
lifecycle, keeping their separate Cancel/normal-close result assertions. The
stable `escape` binding names identify the latter API route. Mute and authenticated
overlay outcomes remain outside that slice.

Overlay FLOW05 now uses `request_flow.overlay_approved_request` /
`onpc_request_flow::overlay_approve` for the qualified Riley/Jamie, 75-second,
soft-included request, with explicit `exit='automatic'` or `exit='immediate'`.
FLOW07 uses `request_flow.overlay_rejected_request` /
`onpc_request_flow::overlay_reject` and `KioskRequestJourney` to compare preserved
usable no-error choices after rejection or password-free Cancel, leaving the
form open. A subsequent FLOW05 requires a new challenge. See the
[overlay composition qualification](E2E-Building-Blocks.md#overlay-immediate-exit-and-approval-compositions).
Consumers compose these shared declarations/workers and activity comparisons;
the qualification plans supply no complete-case acceptance. After the two
unapproved exits, case 46 reopens and independently reads the saved choices:
it then excludes soft apps and reads the Riley/Jamie, 75-second request and
its fresh estimate before a single approval. Take the immediate action after
explicit success, independently compare the same usable child activity, submit
the retained draft again and read the approved time through TIME01 before
closing the app. `KioskRequestJourney` binds the countdown to the immutable
public estimate at `open-estimate`, bounded by the earlier
900-second daily/no-grant balance, real elapsed child usage and the 75-second
request. Its `estimate` binding retains one-second public precision, minute
flooring and the shared [sampling tolerance](E2E-Building-Blocks.md#child-desktop-countdown-qualification)
within 180 real elapsed seconds.

Case 49 uses `kiosk_approved.PLAN` / `onpc_request_exit_cases::run_kiosk`, the shared
`approved_request(exit='immediate', explicit=True)` declaration and
`onpc_request_flow::approve` with a bound challenge and the immediate-success/exit leaf.
Prepare and independently read 900 daily seconds and zero grant through Parent;
the child has not yet entered. The first station entry uses the default form.
Prepare the same 75-second, soft-app-included
choices, Cancel and independently require absent form and usable GDM. Reenter
and select **Request time** before reading the remembered request. Invoke one
guarded surface close and independently require absent form and usable GDM again.
Reenter, select **Request time** and independently read the remembered choices,
then exclude soft apps.
Read the resulting 75-second request and capture its 975-second estimate and
guest monotonic timestamp before submitting. Observe explicit approval
and invoke the offered immediate action once, then independently require absent
form and usable GDM. Freshly sign in as the intended child and require its usable
desktop before TIME01. `KioskRequestJourney` compares an immutable countdown
with the explicit 975-second approved balance, one-second public precision,
minute flooring and the shared [sampling tolerance](E2E-Building-Blocks.md#child-desktop-countdown-qualification)
within 180 real elapsed seconds of the estimate.

**Request surface exit behavior.** Executable cases 46 and 49 cover the outcomes
formerly scheduled separately as cases 44–49.

Bindings: surface = child-overlay / kiosk; exit = cancel / escape / approved.

1. FLOW16 → C if overlay → FLOW08(allowed) → APP04; kiosk uses G.
2. Select **Request time** on overlay entry → FLOW04 → REQUEST12(cancel). Overlay APP04(compare) → APP03; kiosk GDM01.
3. Reenter → **Request time** → REQUEST03(remembered choices and estimate) → REQUEST12(escape). Repeat the independent destination and activity checks.
4. Reenter → **Request time** → REQUEST03(remembered choices and estimate) → exclude soft apps → REQUEST03(75 seconds and estimate) → REQUEST09 → AUTH02(correct) → REQUEST11 → REQUEST12(approved-immediate). Overlay APP04(compare) → APP03; kiosk GDM01 → child entry. TIME01 verifies approved time.

Case 49 prepares an enabled 15-minute daily allowance through Parent and reads
the public balance before switching to GDM, using the shared
`daily_station_entry` declaration/worker fragment. Initially enter the station, then use
FLOW04 with `entry=open`, `initial=default`, explicit fixture child/parent,
custom `1.25` minutes and soft apps included. The final approval adds 75 seconds
to total time, with soft apps excluded because this history uses only allowed
work. Independently compare the estimate with the earlier balance before each
exit. The two unapproved exits precede approval
and never reset the VM, policy, child usage or original work within the history.

### E2E-016

Implementation status: Cases 50–52 use `restricted_station.PLAN`,
`DENIED_PLAN` and `CANCELLED_PLAN`, with
`onpc_restricted_station::run(exchange[, 'denied' | 'cancelled'])`.
Case 50 exercises the three shortcut checks on the idle form. Cases 51 and 52
exercise those three checks on the prepared form after rejection or
authentication Cancel, compare the preserved choices and use normal Cancel
to reach usable GDM. Both-target qualification limits are recorded in the
[kiosk confinement design](../SystemDesign/Kiosk-Confinement.md#verification-scope-and-evidence-limits).
About/Help and report restrictions remain under
E2E-042 and E2E-045, outside this family's ordinary shortcut assertions.

**Restricted request station.** Cases 50, 51, 52.

Bindings: request = approved / denied / cancelled.

1. FLOW16(enable) → G → REQUEST01 → REQUEST03. Case 50 then checks each shortcut through UI05(route) → UI11(forbidden window) → REQUEST03.
2. FLOW04(entry=open) → REQUEST09 → AUTH02(outcome) → REQUEST11. Cases 51 and 52 check each shortcut on the remaining form after independently verifying the outcome.
3. REQUEST12(cancel or automatic) → GDM01.

### Local desktop acceptance composition

Use the following finite routes in the affected Ubuntu and Fedora VM families,
preserving the
[local desktop boundary](../SystemDesign/Kiosk-Confinement.md#local-desktop-boundary).
The catalogue owns qualified operations; this composition defines assertions
for affected candidate checks.

| Existing binding | Finite input and independent required result | Required verdict |
| --- | --- | --- |
| `check_e2e_public_desktop_selection` → `PublicDesktopSelectionQualification` → `PublicDesktopSelectionJourney` / `onpc_public_desktop_selection::run` | Jordan chooses Ubuntu (`ubuntu.desktop`) or GNOME (`gnome.desktop`) and reaches a usable ordinary Shell desktop. Direct station entry and ordinary chooser → Cancel → station must each yield `request-only`, with actual chooser disposition, selected desktop-file command, station UID/local Wayland session and manager/Kiosk process observations. Riley/Jamie request controls remain usable. An unexposed chooser is a finite no-route result; a chosen alternate desktop is not claimed denied when none was selectable. | Both result stages must be `request-only` after complete restoration and usable reentry. Preserve exposed-desktop observations, safe exit and ordinary positives. |
| `check_e2e_station_shortcuts` → `StationShortcutsQualification` → `StationShortcutsJourney` / `onpc_station_shortcuts::run` | For `overview`, `grid`, `run`, `terminal`, send Super, Super+A, Alt+F2, Ctrl+Alt+T once each on Jordan's desktop and once each in the usable Riley/Jamie station. Ordinary outcomes must be overview, app-grid, run and terminal respectively; each station outcome must be `request-only`, with a usable form after each input. | Fedora's permanent Ctrl+Alt+T → Ptyxis baseline binding supplies its ordinary positive. All four station outcomes must be `request-only`, alongside usable forms and all ordinary positives, after restoration. Require normal surface closure, Cancel/fresh entry and exact settings restoration. |

The [catalogue](E2E-Building-Blocks.md#public-desktop-selection) owns provider
qualification and [shortcut limits](E2E-Building-Blocks.md#request-session-shortcut-results).
Use product Application UI API results and the qualified external GDM/Shell
adapters, with their account, fresh recipient and single-use input guards.
Missing positives, unknown providers, timeouts, incomplete observations and
cleanup failures grant no defense pass. No remote provider, terminal/TTY
campaign or arbitrary-code execution claim belongs to this composition.

#### Candidate inputs and commands

Each integration wrapper uses `named_input(package_source=True)`: the selected
VM name and current package-source digest select its shared named bundle.
The maintained runner prepares missing inputs or verifies an existing bundle;
Ubuntu requires DEB and Fedora RPM. It independently verifies the installed
app-snapshot package and frozen recipe against the candidate, rejecting stale
inputs. Do not substitute an old report, saved preference or arbitrary artifact
override. See the [input dispatch](../../tools/test_commands.py) and
[installed snapshot checks](../../tests/integration/parent_setup_qualification.py).
Credentials and qualified native fixture preparation use the existing guarded
envelope; fixed input roles are Jordan (ordinary `other-child` entry), Riley
(`fixture-child`) and Jamie (`fixture-parent`). Public setup starts with Riley's
limits disabled and records settings before enabling them.

Use the selected target's affected route histories after a concrete change:

```sh
tools/run-tests system check_e2e_public_desktop_selection --vm 'u26,f44,f45'
tools/run-tests system check_e2e_station_shortcuts --vm 'u26,f44,f45'
```

Each journey retains its explicit 1800-second worker limit. Chooser,
full-destination and independent launch checkpoints use 120-second deadlines;
other existing UI/entry deadlines remain unchanged. The outer watchdog is not
pause-aware; human decisions are not a new startup-performance assertion.
Do not expand these finite inputs across request outcomes.

#### Controls, reuse and restoration

Reuse the both-target
[short confinement usability history](E2E-Building-Blocks.md#short-confinement-usability-history)
for unchanged applicable product scope: Riley/Jamie, 900 seconds daily, initial
zero grant, Custom `1.25` Minutes/75 seconds with soft apps included; separate
wrong-password and authentication Cancel zero-grant results; genuine approval
with independent 975-second expected-grant/elapsed-time check; normal exit and
fresh usable entry. Its registered selector is
`check_e2e_confinement_usability`, through `ConfinementUsabilityQualification`
and `ConfinementUsabilityJourney` / `onpc_confinement_usability::run`, with the
same 1800-second worker bound. If a concrete product change invalidates that
reuse, its own both-target installed prerequisite must run this selector before
completion; a later final task cannot supply a missing product gate.

The [basic-locale variant](E2E-Building-Blocks.md#short-confinement-usability-history)
adds only successful C/C.UTF-8-only discovery and its restoration to this same
history. It is separate engineering qualification for U01, not a customer case
or locale-discovery-failure result.

The separate `check_e2e_locale_discovery_auth` variant qualifies a failed locale
command and restoration on both Ubuntu/Fedora targets through
`LocaleDiscoveryAuthQualification`. It retains the same public no-grant controls,
genuine approval, independent time readback and restored usable request history;
it supplies engineering qualification, not complete customer-case credit.

Selection restores exact owned saved routing with current-value/boot/account
guards. Both route histories restore public policy and demonstrate Cancel and
fresh usable passwordless entry. The short history additionally restores grants
through public revoke/Confirm, zero allowance and limits off. Runner cleanup
restores the baseline and persistent VM configuration, leaves the owned guest
off and releases its lease. A restoration failure keeps the task open.

The separate U05 binding `check_e2e_kiosk_configuration_recovery` precedes that
same public history with one owned configuration interruption and supported
retry. Its [engineering fault and recovery boundary](E2E-Building-Blocks.md#interrupted-configuration-recovery)
preserves account/home identity and original expiry, observes refusal while
incomplete and never deletes product state to recover. It supplies no new
customer case. Ubuntu 26.04 and
Fedora 44 passed the complete history and owned cleanup without product changes.

Cases 50–52 retain their registered `restricted_station.py` approved/denied/
cancelled histories and 1800-second bounds. They exercise three shortcuts on the
idle form and after rejection or authentication Cancel. The local desktop
composition above owns Alt+F2, ordinary positives and selected-launch evidence.
Directly affected action/overlay/enforcement controls
are allocated by the [design owner](../SystemDesign/Kiosk-Confinement.md#bounded-confinement-usability-check).

### E2E-017

Implementation status belongs to the scenario inventory.
`disabled_child.PLAN` / `onpc_disabled_child::run`
keeps limits off, checks the exact eligible child choices,
selects the disabled child, independently reads
the unavailable form without authentication, and observes Cancel returning to GDM.
UI17's Parent Screen time limit binding
and PARENT08's saved/control snapshots have installed slice qualification,
including wrong-child refusal and owned cleanup. REQUEST04's exact eligible
kiosk child/approver selection and independent enabled-form readback have installed
slice qualification. `check_e2e_request_choices` also qualified disabled-child
selection, explanation, unavailable Request and absence of authentication after
public Parent disable/save preparation. Transient saving is not qualified.

**Kiosk selection and unavailable requests.** Cases 53, 54, 55, 56, 57.

FIX03's no-child profile qualifies the exact empty child set/explanation,
disabled Request and absence of authentication through
`check_e2e_kiosk_no_child`; wrong-entry refusal stays qualification-only.
Reuse `kiosk_no_child.PLAN`, `EmptyAccountFixture.prepare` and
`AccessibleUI.kiosk_request_form(no_child=True)`. Complete case 54 is registered
as `kiosk_no_child.CASE_PLAN` / `onpc_no_child::run`: direct station entry,
independent empty-form and unavailable-submission observations, then Cancel
and public GDM return.

Bindings: accounts = multiple / no-child / no-parent / ineligible-parent / disabled-child.

The multiple profile is qualified through `kiosk_multiple.PLAN` /
`onpc_kiosk_multiple::run` and `check_e2e_kiosk_multiple`. Reuse the guarded
canonical account profile,
public enable/save for both children, `select_kiosk_account`'s exact-set checks
and representative `MULTIPLE_MATE_BINDINGS` Cancel operations. The fixed slice uses
30 minutes with soft apps excluded for every pair and independently checks
preserved selections after each prompt. Complete case 53 uses
`kiosk_multiple.CASE_PLAN` / `onpc_kiosk_multiple::run`'s complete-case branch.
Use the two pairs in the finite-data table, independently read final selected
accounts/settings and observe matching real prompts. A final preserved-form
read precedes Cancel and GDM return; selector popup/collapse matrices are not
customer acceptance requirements.

The ineligible-parent profile uses `kiosk_multiple.INELIGIBLE_PLAN` with
`IneligibleApproverFixture` to add one fixed locked administrator before Parent
entry, preserving both eligible parents and both children. Its exact offered-set
checks and four real prompt/Cancel pairs belong to the fixed qualification
`check_e2e_eligible_kiosk_fixtures`. Complete case 56 uses
`kiosk_multiple.INELIGIBLE_CASE_PLAN` / `execute_ineligible` with the fixed setup
action and complete multiple-account worker, with the same representative-pair
acceptance, preserved form and Cancel/GDM return.

The no-parent profile's composition is qualified through
`kiosk_no_approver.PLAN` / `onpc_kiosk_no_approver::run` and
`check_e2e_kiosk_fixtures`, including the
starting parent observation, locking, Cancel/GDM/reentry and repeated empty-form
readback. Reuse `NoApproverFixture.prepare`,
`AccessibleUI.kiosk_approver_baseline` and
`AccessibleUI.kiosk_request_form(no_approver=True)` for complete case 55.
Its complete binding is `kiosk_no_approver.CASE_PLAN` / `onpc_no_parent::run`.
Wrong-entry refusal is qualification-only.

1. Account profile is the declared setup. Enable available targets with FLOW16 except disabled-child and no-parent. No-parent keeps default limits off: first enter the request station and observe a listed parent, detect all eligible parents through the OS account service, temporarily lock that detected set regardless of names/count, Cancel to GDM and reopen the station. The observed parent must belong to the detected set. Preserve children/station and restore accounts through outer cleanup. No inaccessible administrator setup or hidden enabled-policy fixture is needed. Other profiles use G → REQUEST01.
2. Read each enabled selector's exact eligible set, then REQUEST04 for representative child/approver pairs covering both identities. Independently read the selected accounts and loaded child settings; the matching real approval prompt verifies the selected approver's effect. Use canonical selector values without popup/focus navigation. The API surface close ends the request form, including retained `escape` bindings. Disabled/empty uses UI02/03 without input.
3. REQUEST03 → REQUEST08. Available: REQUEST09 → AUTH01 → AUTH02(cancel) → REQUEST11. Unavailable: UI02(disabled) → UI11(prompt); no-child/no-parent then use REQUEST12(Cancel) and independently observe usable GDM. No-parent specifically requires the missing-eligible-parent explanation and empty parent list; it makes no isolated screen-time enforcement claim with its also-disabled child. One complete unavailable-form read is sufficient; do not repeat it without an intervening product action.

### E2E-018

**Remember each child's choices across both request forms.** Cases 58 and 60.

Both histories save Jordan's 1.25 minutes with soft apps included and Riley's
2.5 minutes with soft apps excluded. Jamie stays local to the station and
Casey to each child's overlay. The
[catalogue](E2E-Building-Blocks.md#overlay-choices-transferred-to-kiosk)
owns the qualified FLOW12 bindings and immutable endpoint checks.

- Case 58 starts with each child's overlay, transfers to the station and
  compares each destination before editing. It reselects Jordan and Riley in
  the open kiosk and compares both requests again with the original captures.
- Case 60 starts by setting each overlay's local approver. It then saves each
  child's choices in the station and transfers to that child's untouched
  overlay through fresh sign-in. After saving and comparing Riley's choices,
  sign in again as Jordan and compare the reopened overlay with Jordan's
  original station capture.

Case 58 represents retired case 59 and case 60 represents retired case 61.
Both surviving cases exercise two distinct children, selector retention and
independent readback. Standard authentication guards apply to each fresh entry.

### E2E-019

**Use supported launch routes under app rules.**

Give Jordan a 30-minute daily allowance for enabled cases, or independently
read limits off and zero allowance for disabled cases. Save and read the
declared rule before the child signs in. Prepare no grant. Jordan exercises
the declared route and Riley independently uses the same app with untouched
settings. The [catalogue](E2E-Building-Blocks.md#native-fixture-preparation)
records the qualified operations and fixture profiles.

| Cases | Public results |
| --- | --- |
| 62, 86, 98 | With limits enabled and an Allowed rule, both children open and submit a draft through the native, Snap or Flatpak grid, respectively. Normally close the app and observe absence before repeating through the exact command. |
| 64 | Jordan attempts the exact visible launcher once and the test observes complete window absence. When GNOME reports `No results` for the exact query, a guarded command checks the app-specific execution refusal and the test records that route. Riley opens and uses the app from the grid. |
| 68 | Both children use the exact Allowed native desktop entry, submit a draft and normally close the app. Remove only the owned desktop entries. |
| 70, 78 | Verify hard denial through the exact native desktop entry and soft denial through the Files executable, respectively. The denied route requires continuous owned-window absence and a recognized desktop. Riley opens and submits through the same route. Remove owned desktop entries and dismiss Files as applicable. |
| 81, 83, 84, 85 | Native commands cover Allowed with limits off, hard denial with limits off and soft denial with limits both on and off. Denied commands require an attributed permission refusal and complete owned-window absence. |
| 100, 102 | For hard and soft Flatpak rules, observe GNOME's completed `No results` for the exact query, then invoke the exact system command and require an app-specific administrator-policy refusal and complete window absence. Riley uses the grid with untouched settings. |
| 93, 105, 107, 109 | Disabled-limits Snap and Flatpak Allowed commands and Flatpak hard/soft command refusals exercise the app rule without a time restriction. |

The representative cases cover retired variants as follows. Native 66 maps
to 64 and 84, 72 to 70 and 84, 74 to 78 and 236, 76 to
70 and 78, 80 to 62, and 82 to 64 and 83. Snap 92 is combined into 86.
Flatpak 104, 106 and 108 are combined into 98, 100 and 102, respectively.
(E2E-049 covers [temporary access on the Files route](#e2e-049).)
Previously removed IDs 63, 65, 67, 69, 71, 73, 75, 77, 79, 87, 89, 91, 99,
101 and 103 remain reserved. Snap blocked cases 88/90/94/95/96/97 remain
pending under the [documented Snap decision](../Snap_Limitation.md#e2e-scope-decision).

### E2E-020

Implementation status: Cases 110 and 111 are implemented through
`catalogue_update_case.py`. Both select the verified catalogue fixture DEB or RPM
pair matching the product package; case 111 removes and reinstalls the same 2.0
package. Installed qualification is recorded in the
[catalogue](E2E-Building-Blocks.md#native-launch-denial-qualification).

**Catalog update/disappearance between display and save.** Cases 110, 111.

Bindings: change = update / remove.

1. FLOW16(usable time) → PARENT10 → PARENT16(Hard Blocked) → PARENT13 → UI16(match draft covering the declared updated target).
2. LIFE04(app update/remove through shared administrator SSH commands); Parent's editor stays open.
3. PARENT15(save in the still-open editor) → LIFE01(Parent) → PARENT02(Jordan) → await Jordan's loaded App Limits. Update: PARENT12 → C → FLOW08. Remove: UI13(app absent) → LIFE04(reinstall) → LIFE01(Parent) → PARENT02(Jordan) → PARENT12 → UI12(retained rule) → C → FLOW08. The supporting package command needs no foreground change or editor-reactivation step. Reopen Parent only after saving the retained draft; switching children reuses cached catalogues.

### E2E-022

Executable bindings are tracked in the [scenario inventory](../../tests/e2e/scenarios.json).

**Customer lifecycle persistence and resume.** Cases 116, 117, 118, 119, 120, 121, 122, 124, 125.

Bindings: app-restart / sign-out-in / reboot / suspend-wake each retain active
and expired returns. Idle has one active-to-expired journey (122), absorbing
case 123; that removed ID must not be reused.

1. FLOW16 → FLOW03 → FLOW13(grant-only with boundary-specific duration) → C → TIME01 → FLOW08(allowed) → APP04. Cases 116/118/120/124 also restore and capture each request surface's declared choices after grant issuance through FLOW04 → REQUEST03(capture) → REQUEST12.
2. app-restart: LIFE01(Parent), request exit/entry on both surfaces; sign-out: DESK04; reboot: LIFE02; idle: TIME03; suspend: LIFE03. Routes use the current session ledger.
3. TIME03 only for remaining expired wait; active return requires the original positive deadline.
4. P → PARENT03/PARENT12 → UI12 before edits. Active cases read complete remembered choices on both forms through request-entry → REQUEST03 → UI12 before editing. Expired child denial → DESK11 → FLOW06(real 20-minute recovery, including station entry). C → TIME01 → FLOW08; APP04 only on retained desktops.

For each paired boundary, the **active** case (116/118/120/124) owns the complete
remembered-choice comparison on both forms: shared duration/custom text and soft
choice, plus each surface's own remembered parent and any selectable child.
The **expired** case (117/119/121/125) omits that repeated preference tour and its
preparation. It still reads saved allowance/app rules, proves the original
deadline elapsed without reset, requires refused entry before replacement,
and verifies allowed work, soft/hard restrictions and usable recovery afterward.
Select replacement inputs and authenticate the intended parent explicitly;
never assume a remembered default. No pre-expiry overlay visit is added solely
to inspect preferences. The combined idle case 122 keeps its existing checks.

Case 125's retained return before sleep uses the shared unlocked-session identity
check and independently compares the original usable work before reading the
countdown. Shell's Activities control is not a prerequisite for that return;
the original session, authentication, grant deadline and post-sleep recovery
checks remain required.

Cases **118 and 120** also absorb former E2E-037 cases 162 and 163.
Before the declared boundary, publicly enable positive daily time for Riley,
save Jordan's countdown animation **on** and Riley's **off** through PANEL02,
and independently capture both values with PANEL01. Compare public time and app
rules before/after these preference writes, allowing actual elapsed time.
Case 118 signs each child out and back in normally; case 120 uses its existing
single reboot and fresh sign-in for each child. After the boundary, read both
values before editing and require Jordan on / Riley off with unchanged time
limits and app access. Preserve Jordan's original positive grant deadline and
the existing request/policy/launch results; account visits add no approval or
expiry wait. Case 22 alone owns the animation-enabled natural-lock check.

Case 122 uses one continuous preparation and the same original grant:

1. Prepare reusable fixtures, observers and unaffected choices before issuance.
 Perform step 1 with zero daily allowance and one real 10-minute grant. Restore
 and capture both forms' saved choices after issuance without a second approval;
 record the original deadline and recognizable Always Allowed work. Require at
 least 300 seconds before starting the early idle interval and full choice tour.
2. TIME03(15-second idle) → C(retained) → TIME01 → UI12(positive reduced time,
 original deadline) → APP04(compare). Read Parent settings and both forms
 before editing. Access remains usable; all navigation consumes the same grant.
3. TIME03(idle through original deadline) → DESK08(specific time denial).
 No reset, sign-out, clock change or intervening approval separates the returns.
4. DESK11 → REQUEST01 → REQUEST03(compare saved choices before editing) →
 FLOW04(entry=open, real 20-minute recovery) → FLOW05 → C(retained) → TIME01 → FLOW08 →
 APP04(compare original work). Confirm saved allowance/app rules and positive
 usable time. Never compare old work on a newly created desktop.

### E2E-023

Implementation status: Windowed case 126 and fullscreen case 127 are implemented
in `game_access_case.PLAN/FULLSCREEN_PLAN` / `GameAccessJourney` and
`onpc_app_rows::game_access`. Both complete customer journeys passed on Ubuntu 26.04.

**Zero allowance to kiosk approval, real gameplay and expiry.** Cases 126, 127.

Bindings: gameplay = windowed / fullscreen.

1. FLOW16(zero,on) → FLOW03(game Always Allowed).
2. G → C(fresh,denied).
3. With game assets, mode binding and expiry observer already ready, DESK11 → FLOW06(real 10-minute grant).
4. C(fresh) → TIME01 → FLOW08(game) → APP05(mode,level) → APP03 → APP04.
5. TIME04(game natural lock).
6. DESK08(time denial) → DESK11 → FLOW20(kiosk, retained child, 20-minute recovery, game preserved) → APP04(compare original pre-expiry activity) → APP03. Game-mode/activity and retained approval bindings remain required; no separate FLOW11 qualifier.

Both cases use Jordan/Jamie, soft apps included, the exact Allowed/precise
game row and fixed level 1. One move and immutable game capture precede expiry;
after retained return, compare that same endpoint and progress before a second
move and independently read `Moves: 2; token: 2`. No relaunch supplies retention.
For fullscreen recovery, the shared unlocked-session observer replaces the
hidden Activities marker. Shared overview operations reveal the panel for the
public countdown read, then return to the same game before comparison and use.
The 3600-second functional budget covers setup and recovery; countdown comparisons
allow 300 seconds for each entry without extending
the original countdown's natural-lock deadline.

### E2E-024

Both compositions are implemented in `tests/e2e/game_time_extension.py`, using
the same game, approval, countdown comparison and natural-expiry operations.

**Additional time accumulates during gameplay.** Cases 128, 131.

Bindings: daily-dominant/windowed (128); grant-dominant/fullscreen (131).
The opposite pairings (cases 129 and 130) are removed; do not reuse those IDs.
Both time calculations, both game modes and fullscreen request access remain
required, with unchanged game progress through the extended natural expiry.

1. FLOW13(dominant profile) → FLOW03(game Always Allowed) → C → TIME01 → FLOW08(game) → APP05(mode,level) → APP04.
2. Windowed: REQUEST02. Fullscreen: REQUEST13(panel API launch while the game remains fullscreen). Both select Jamie, Custom `1.25` Minutes (75 seconds), soft apps excluded. Then REQUEST08 → FLOW05 → TIME01 → UI12(compare the new usable countdown with the earlier usable balance plus 75 seconds, allowing elapsed time).
3. DESK10(game) → APP04(compare) → APP03 → TIME04(extended natural expiry).

Resolve game assets/mode and arm observers before issuance. Case 131 uses the
finite daily-10/addition-8 grant-dominant profile and approves the eight minutes
with soft apps blocked. The fullscreen overlay reads back that duration and
soft-app choice before preparing the 75-second request. Case 128 approves ten
minutes with soft apps blocked, then saves a fifteen-minute daily allowance.
The game is Always Allowed, and both cases read the countdown for total usable
time. Read Parent's daily time, one-time contribution and total before the child
visit. Case 128 requires at least 300 seconds of retained grant
contribution and daily time exceeding it by more than 90 seconds. Case 131
requires at least 300 seconds of daily time and a live timer exceeding it by
more than 90 seconds. Use the request's calculation bracket to account for
elapsed time before comparing the requested addition and resulting countdown.
Both cases retain actual gameplay through extended natural expiry. The
[scenario inventory](../../tests/e2e/scenarios.json) owns the registered
bindings and their current readiness.

### E2E-025

Implementation status: Cases 133–135 use
[`expired_daily_replacement.py`](../../tests/e2e/expired_daily_replacement.py)
and `onpc_lifecycle::expired_daily_replacement`. Retained unlock covers
exclusion and inclusion of earlier soft work (133 and 135). Case 134 covers
fresh sign-in with inclusion. Case 132 is retired and its ID is reserved.

**Replace an expired grant before returning with daily time left.** Cases 133, 134, 135.

Bindings: soft-apps = excluded / included; entry = new-login / retained-unlock.

1. Ready app assets and expiry observer; FLOW13(grant-only,10 minutes,soft included) → C → TIME01 → FLOW08(soft) → APP04. Require at least 300 seconds on the initial child countdown before opening the soft app.
2. Leave the child desktop before the original grant ends. Retained: switch to GDM and observe the locked child session. Fresh: sign out to GDM. TIME03 waits through the original approval's deadline while the child is away. Then P → PARENT06(daily 30,still enabled) → PARENT08 → PARENT09(D>0,G=0).
3. G → FLOW06(20-minute replacement with variant choice) → C(declared entry). The station estimate includes the daily balance plus the replacement minutes. On return, the child panel counts down the new soft-app minutes if included, or the combined time if excluded. Retained additionally checks APP02/APP04(expected earlier soft activity); included compares and resubmits the original draft, then closes that window normally. FLOW08 independently checks new hard/soft launches and usable A.

### E2E-026

Implementation status: Cases 136, 137 and 138 are implemented. Reboot case 138
uses [`update_process_case.REBOOT_PLAN`](../../tests/e2e/update_process_case.py)
and `onpc_customer_reboot::run_reboot_case`, adding fresh post-update desktops
and complete remembered-choice comparisons for both children on both forms.
Session case 137 uses
[`update_process_case.SESSION_PLAN`](../../tests/e2e/update_process_case.py) and
`onpc_customer_reboot::run_session_case`, sharing the process case's saved-rule,
original-grant-deadline, native app and request-readiness checks. Only Jordan
has enabled limits and a running affected child session; normal sign-out/fresh
entry renews it while the original Parent window remains open.

**Customer package update and activation.** Cases 136, 137, 138.

Bindings: activation = process / session / reboot.

For process case 136, the developer chose the existing automatic broker restart
without extra app-reopening instructions. Reuse the
[qualified Fedora process profile](E2E-Building-Blocks.md#automatic-process-update)
and its actual completion/no-reboot result. Preserve the public saved-value,
grant and usable/denied-app results below; the capability slice supplies no
complete-case acceptance.

For session case 137, the developer chose no added update instructions. Reuse the
[qualified Fedora session profile](E2E-Building-Blocks.md#session-update), its
exact completion without a restart notice and normal sign-out/fresh sign-in for
each named affected child. Retain the complete case's saved values, original
grant deadline, usable request forms and enforcement results below.

1. V(parent,fresh) → LIFE04(earlier release install) → LIFE05(notice) → FLOW16 → FLOW03 → FLOW06(20-minute grant) → C → FLOW08. Reboot case 138 additionally prepares both forms with FLOW04/REQUEST03/REQUEST12 and captures the intended saved values after that approval.
2. P → LIFE04(update package) → LIFE05(exact affected users/surfaces).
3. P → PARENT03/PARENT12 → UI12 → ABOUT01(version) → UI18; C → TIME01 → FLOW08. Case 138 additionally uses request-entry(each) → REQUEST03 → UI12 before edits for the complete remembered-choice tour.

All three cases follow their **actual** activation instructions for every named
affected user/surface and independently prove those apps usable again. Compare
saved allowance and app rules before edits, require positive reduced grant time
at the original deadline, and exercise allowed work and denied soft/hard launches.
Process/session cases 136/137 shorten only the preference tour: open each
affected request form, read readiness and intended target before closing normally;
they need no full duration/custom/soft/selector persistence matrix. Reboot case
138 owns that complete comparison on both forms using the explicit saved values.
No route inherits another case's update, activation or enforcement results.
The installed upgrade history (system 287) owns package/migration/internal-state
matrices. Do not repeat those probes or add a standalone update qualifier for
each recipe step. Keep the actual update, all required activation, public
saved-value comparisons and usable/denied app outcomes above in each journey.

### E2E-027

Implementation status: Case 139 passed on Ubuntu 26.04, Fedora 44 and Fedora 45.

**Install through remove, reinstall and purge.** Cases 139.

Bindings: lifecycle = continuous.

Case 139 is implemented in
[removal_journey.py](../../tests/e2e/removal_journey.py), sharing the finite
[package lifecycle](../../tests/e2e/package_lifecycle.py) and installed journey
envelope. The qualified 75-second approval occurs after the child block/form
observations and immediately before the positive-grant read and removal; expiry
cannot substitute for clearing a positive grant. Retained/default assertions and
the four-minute → five-minute reapplication binding below remain independent.
Before comparing the overlay's saved request choices, select Jamie through its
local approver selector. Kiosk and overlay approver defaults have separate
[OS-user ownership](../SystemDesign/Frontends.md#request-selector-state); this
selection must preserve the shared 75-second custom duration and soft-app choice.
After the child signs out and returns to the station, open **Request time**
explicitly. With daily time left, the station can open on **Approved time**.
Read the same saved request choices before approving without editing them.
After remove or purge, graphical entry uses the product-free Parent/child
binding and proves the station is absent. After reinstall, entry again requires
the installed station; absence must never be accepted for an installed stage.
The recreated kiosk home has fresh local selectors: select Riley and Jamie
before reading Riley's retained shared request choices, without editing them.

1. V(parent,fresh) → LIFE04(install) → FILE06(notice) → LIFE02.
2. FLOW16 → FLOW03 → both forms FLOW04/REQUEST03/REQUEST12 → FLOW06 → C → FLOW08.
3. P → LIFE04(remove) → FILE06(notice) → LIFE02 → C(fresh) → FLOW08(formerly blocked,usable).
4. V(parent,fresh after the removal reboot) → LIFE04(reinstall) → LIFE05 → P(new window) → PARENT03/PARENT09/PARENT12(retained choices,zero grant) → request-entry(kiosk) → REQUEST03 → REQUEST12(cancel) → FLOW16/FLOW03(reapply) → C → FLOW08. P → LIFE04(purge) → LIFE05 → LIFE04(reinstall) → LIFE05 → P(new window) → PARENT03(defaults) → G → REQUEST01 → REQUEST03(fresh shared defaults). A removed product has no Parent window to launch; package work uses the shared administrator SSH helper. A disabled child has no overlay entry until limits are publicly enabled.

System 6 owns the package-file, ownership, PAM/service, internal retention and
cleanup matrices. Reuse its maintained package mechanics without repeating
those probes or adding separate remove/reinstall/purge qualification histories.
Close Parent through UI18 after reading the positive grant and again after
reapplying policy, so background reads end before removal and purge stop the broker.
All four phases above remain one continuous customer journey, including the
public notices, retained/default values, grant clearing and actual child use.

### E2E-030

Implementation status: Case 151 retains its complete implementation and ready
inventory binding.

**Identify the installed product and return to management.** Cases 151.

Bindings: surface = parent.

1. FLOW01(child) → ABOUT01(product, installed version and license information).
2. ABOUT03(previous child/settings observation). Close only About and compare the selected child and settings before further input.

Link clickability and the full information-control matrix belong to shared UI
coverage. This journey identifies the installed release and license and resumes
management. Apply the [external-link acceptance contract](../Mandates/UI-Automation-Mandate.MD#product-integrations):
no link invocation or external-handler/license-opening obligation is required.

### E2E-031

Implementation status comes from the inventory. Shared attachment, Privacy and
window-switch qualification does not replace complete customer composition.

**Feedback drafts, validation and attachment review.** Executable cases 152,
154 and 155; historical case 153 points to 152 without a separate executable.

Bindings: flow = draft-reopen / validation / attachments / diagnostic-export.

1. P0; draft: FEED01 → FEED09(empty rejection) → UI16(body,email) → FEED10(dialog) → FEED09(recovered valid state) → FEED04(bold) → UI16(emoji) → FEED06(single file) → FEED03; attachments: FEED01 → FEED06(two files) → FEED07; export: FEED01 → FEED09(finished diagnostics and Download available) → FEED08 with invalid-path, write-failure and successful-export results.
2. Draft: DESK10(feedback) → FEED05 → FEED10(dialog,compare) → FEED10(app-exit,reset). Attachments: FEED13(remove one) → FEED07(remaining file). Never FEED11.

Case 152 binds `parent_feedback_draft.PLAN`: first reject an empty send, author
body/reply and independently read recovered valid state after normal reopening.
Continue with that usable draft: type `body-first`, apply bold to
`Synthetic`, then append the emoji through the shared `body-smoke` binding.
The full formatting/removal/undo matrix stays in UI tests using the same worker
composites. Supply the `single` fixture (`Synthetic note.txt`, 26 bytes)
through the attachment API and independently read its metadata. The shared
`FeedbackDraftJourney` compares the complete formatted draft and reply address
after window switching, Privacy and dialog reopening, then observes empty text,
reply address, formatting and customer-file list in the first feedback read after
Parent exits/relaunches, before any new input. That complete read proves reset;
another unchanged empty-state read adds no result. Fresh diagnostics remain
separate from the customer draft.

The validation portion formerly scheduled as case 153 rejects an empty send,
then types the shared ordinary body and reply.
Closing/reopening must retain the authored body/reply and recover the usable
draft after the refused empty submission. The full ASCII/emoji, hidden-character,
reply and excessive-formatting matrices stay in UI tests. No backend reset or
valid submission is permitted. Stage bindings live in
`parent_feedback_draft.VALIDATION`, composed by the same draft worker through
an existing scoped journey. `FeedbackDraftJourney` inherits the shared
`FeedbackValidationJourney` checks before comparing the later formatted draft.
The guarded invalid-only Send route supplies rejection evidence; FEED11 valid
delivery remains outside this recipe. Error-report review on all three surfaces,
diagnostic privacy, byte bounds and role authorization retain their separate
customer/engineering obligations; this local case does not establish them.

Case 155 reuses shared `attachment_composition.diagnostic_export` and its matching
`onpc_feedback_read::diagnostic_export` for explicit-path export, receipt-bound FILE08
inspection and independent same-dialog/draft return. `DiagnosticExportJourney`
compares copied public endpoint/PID and `synthetic-first` body/reply/attachments
and controls. `diagnostic_export_actions` retains the Save owner through bounded
ZIP inspection and cleanup; qualification code is not a consumer API.
`parent_diagnostic_export.PLAN` / `onpc_feedback_privacy::_diagnostic_export`
compose the complete case. Open feedback and edit the synthetic body/reply.
Submit an empty path and check the API refusal. Export to the fixed
`~/Downloads/Unwritable` destination and require the app's exact save error.
`diagnostic_export_actions` independently checks absence of output after
the refusal and failed write. Then export to the fixed writable path and
inspect the archive. Compare captured same-dialog drafts after refusal,
failure, successful export and Privacy. ZIP inspection
also rejects the declared synthetic account, email, body and file-content values.
No valid Send or original-log inspection is permitted.

### E2E-032

Allocation: former case **156** is a pending host UI obligation under the
[mock-sending decision](UI-and-E2E-Coverage.md#feedback-sending-allocation).
Its ID is retained without an E2E executable or installed acceptance.

**Send synthetic feedback and observe the app's success response.**

Use the existing Parent component preview with a fake successful HTTP response.
Keep the actual editor, validation, encoding and result handlers. Enter the
declared synthetic body/files, leave reply empty, read Privacy, select Send,
explicitly confirm Send Anonymously, observe and manually dismiss thanks, then
reopen and require the submitted draft, reply and files cleared.

This absorbs former case 214 without another submission. Former case 220 keeps
the synthetic reply-address/follow-up-note branch in the request component
owner. No message reaches the service or an inbox; real sending is optional
integration work, never a prerequisite here.

### E2E-033

Allocation: former case **157** is a pending host UI obligation under the
[mock-sending decision](UI-and-E2E-Coverage.md#feedback-sending-allocation).

**Finish feedback in the background after a retryable response.**

In the existing Parent component preview, return a retryable response from the
fake sender, send once with anonymous confirmation when applicable, and observe
actual retry state. Close only the ordinary feedback dialog, keep Parent alive,
and release a successful response for the same frozen submission. Require no
unsolicited feedback or thanks window, then reopen and observe the cleared
draft. If reopened while still sending, await the actual result, dismiss thanks
and reopen again. No second Send or success inferred only from elapsed time.
Use test-local response/release controls; no VM Internet isolation, real network
connection or new retry scheduler is needed.

This one submission absorbs former E2E-047/background case 215; that case ID
must not be reused. Former case 156 retains visible app confirmation.

### E2E-035

Implementation status comes from the inventory. Case 159 uses
`save_order.PLAN` / `onpc_feedback_states::run_save_order`, with one Parent
window, both named-child saved values and restart readback.

Parent desktop preparation belongs to the shared installed envelope, with no
case-specific idle step; see the [shared entry contract](../../tests/e2e/README.md#shared-system-and-account-entry-helpers).

Parent reopening uses `onpc_lifecycle::reopen(journey, 'parent', prior_window,
'management')` with a fresh `prior-window` observation. Bind the stages in
`journey_blocks.parent_reopen()`, also used by `app_restart.PLAN`, including
`initial-selection`, before selecting each child
to compare saved values. Qualification covers only this LIFE01 slice.

**Choose allowances and save edits.** Cases 158, 159.

Bindings: flow = boundaries / save-order.

Cases 158 and 159 compose `journey_blocks.allowance_selection` and
`onpc_allowance_selection::select`, the same block used by host UI through
`tests.support.gui_blocks.select_allowance`. Case 158 saves preset 15 and then
custom 1 through this block; reopening reads the final saved 1. Case 159 starts from
Jordan's enabled saved zero, selects 15 minutes and verifies saved 15.
Choose Custom with the same block, then perform rapid 5→6.
Riley's custom 7 entry and the named-child/rapid-save qualifications reuse the
same block. Case 159 uses the customer bindings of `custom_save_entry` and
`ordinary_custom_save` (`qualification=False`); refusal exercises and the
qualification's extra child reload stay in the harness checks. The rapid editor
guard checks selected-child identity while navigation is inhibited by saving.
Both children's final values are independently read before and after reopening.
The current API bindings require installed requalification. All UI and E2E tests follow the
[mandatory sequence](../Mandates/UI-Automation-Mandate.MD#target-identity-and-provider-exception);
popup/highlight/cancellation assertions and alternate choice-selection routes
are excluded.

1. P → PARENT03(off,zero) → FLOW16(allowance=0,final=on).
2. boundaries: save preset 15, then custom 1 through PARENT06 → PARENT08 → PARENT03 → UI12; save-order: PARENT06(rapid edits) → PARENT08(saved final value) → PARENT02(other), retaining real save ordering. Local rejection and repeated-launch singleton behavior remain shared UI coverage.
3. LIFE01(Parent) → PARENT02(each child) → PARENT03 → UI12(last accepted values).

### E2E-036

Case 161 checks local zero-balance Revoke availability without a customer
journey. It is excluded
from E2E scheduling and has no executable inventory binding. Its current owner
is `tests/ui/test_preview_smoke.py::test_parent_zero_balance_keeps_revoke_unavailable_with_limits_on_and_off`,
which owns its behavior coverage. Preserve the stable case ID without replacement
E2E scheduling. Case 160 retains the actual daily-only
revocation result below.

**Revoke when there is no active grant.** Cases 160, 161.

Bindings: balance = daily-positive / zero-total.

1. Case 160: Set a positive daily allowance before approving soft-app time. Open and capture the soft app in the child's desktop. Return to Parent, turn limits off and back on, and read the saved daily allowance with G=0 (PARENT08 → PARENT09).
2. PARENT17 → PARENT18(cancel) → C → APP04 → P → PARENT17 → PARENT18(confirm).
3. PARENT09(D unchanged,G=0,total=D) → C → APP02(soft closed) → FLOW08(allowed usable,soft/hard denied).

### E2E-037

Implementation status: Standalone cases 162 and 163 are removed and their IDs
must not be reused. Absorbing journeys remain pending; this is no acceptance pass.

**Remember the child panel option within existing journeys.**

[E2E-022 cases 118 and 120](#e2e-022) own explicitly different saved choices for
both children after sign-out/return and reboot, respectively, with unchanged
time limits and app access. [E2E-008 case 22](#e2e-008) uses animation during its
existing time-exhaustion journey to confirm normal locking. There are no
standalone preference journeys or additional exhaustion waits. Local menu
mechanics and repeated toggles remain child UI coverage; effect rendering is
outside acceptance.

### E2E-038

The [shared composition](../../tests/e2e/daily_soft_expiry.py) implements
the eight paths from the lock. The inventory owns registration status. These
cases are the installed check of
[When soft-app time ends](../SystemDesign/Soft-App-Time.md#when-soft-app-time-ends).
FLOW18 reads back all saved app rules, then prepares the daily allowance in the
same Parent window before switching to sign-in for approval.

**Lock the desktop when game time ends and check what closes the game.** Cases 164, 165, 166, 167, 168, 169, 170, 277.

Bindings: restore = approve-with-games / unlock / fresh-login / allowance-edit / toggle / app-save / revoke / approve-without-games.

Use [pre-test daytime clock preparation](#pre-test-clock-preparation) before
fixture account sign-in, and the
[time allowance](#time-allowance-in-the-approved-time-cases) for every comparison.

1. FLOW18(soft-app time, total beyond it) → FLOW08(allowed) → APP04; prepare Jordan's other-child activity with FLOW14 before FLOW18 for Riley. Case 166 closes S normally first.
2. TIME04 from the child countdown, which counts soft-app time: the desktop locks while total time is left. Then perform exactly the case's sequence in the table below. Do not visit Parent to learn that soft-app time ended.
3. On the resulting child desktop, APP02(expected existing apps) → FLOW08(new launches) → TIME01, **then** FLOW09(Jordan,other-child). There is no implicit extra unlock before those checks.

| Case / restore | Path from the lock | Required child result |
| --- | --- | --- |
| 164 approve-with-games | DESK06 → DESK08(one wrong attempt) → DESK11 → station Approved time (game still open) → FLOW06(20 minutes with soft apps; the prompt shows one soft-app number, 20 minutes) → C(retained) | The same S is still open and usable, A is still open and the panel counts about 20 minutes of new soft-app time. |
| 165 unlock | DESK08(success) | S has closed, new H/S launches are denied and A is still open. |
| 166 fresh-login | No S open at the lock → DESK08(success) → FLOW08(S) → APP04(A) → DESK04 → C(fresh) | The desktop locks all the same. After the unlock A is open and S is denied; after a fresh sign-in new H/S launches are denied and A launches. |
| 167 allowance-edit | DESK11 → P(retained) → PARENT06(10→15 minutes) → C(retained) | The save is accepted while the one-time grant runs. The return closes S and denies new H/S launches; A is still open. |
| 168 toggle | DESK11 → P(retained) → UI17(off) → PARENT08 → UI17(on) → PARENT08 → C(retained) | The grant is cleared. S is still open and usable; after closing it normally new H/S launches are denied. |
| 169 app-save | DESK11 → P(retained) → PARENT13(unchanged S rule) → PARENT15(Save) → C(retained) | The save is accepted after soft-app time ended. The return closes S and denies new H/S launches; A is still open. |
| 170 revoke | DESK11 → P(retained) → PARENT17 → PARENT18(confirm) → C(retained) | Before Revoke the one-time grant still runs; after it G is zero and D is unchanged. S has closed, new H/S launches are denied and A is still open. |
| 277 approve-without-games | DESK11 → station Approved time (game still open) → FLOW06(20 minutes without soft apps; the prompt says soft-blocked apps are not allowed) → station Approved time → C(retained) | Before any unlock Approved time no longer says the game is open, and the capsule says soft blocked apps are not allowed: the approval closed S ([ONPC-CORE-REQUEST-010](../Specification.md)). After the unlock S is gone, a new S launch is denied, A is still open and the total includes the 20 minutes. |

### E2E-039

The `overlay-lock`, `overlay-switch`, `overlay-signout` and `overlay-close`
compositions use `overlay_lock_case.OverlayLockCaseJourney` and
`onpc_request_flow::overlay_interruption_case`. Runtime bindings belong to the
[inventory](../../tests/e2e/scenarios.json).

The `kiosk-close` composition uses `station_close_case.StationCloseCaseJourney`
and `onpc_request_flow::station_close_case`. Both children have 30-minute daily
allowances; Riley has the named A/H/S rules and requests Custom 1.25 minutes
with Soft apps included from Jamie. Normal Close under the real pending prompt
returns to GDM. On station reentry with daily time left, open Request time and
read Riley's unchanged child, approver, duration and soft-app choice before
changing the selected child. Check Jordan's untouched default choices as well.
Parent independently compares both balances and saved policy. Riley's H/S command
launches remain denied. After a fresh zero-grant balance read, reenter the station,
open Request time and compare Riley's remembered choices before editing the
request. Request 15 minutes with soft apps included from Jamie, authenticate in a
fresh prompt and verify usable GDM. On retained Riley entry, compare the panel
countdown with the game time shown in the prompt. Verify Hard denial and usable
Soft work independently. Final Parent readback checks Riley's positive one-time
grant against the approved duration and the total against the refreshed request
estimate, allowing for elapsed time and display precision. Check Jordan's
unchanged settings, app rules and zero grant. Case 175 passed on Ubuntu 26.04,
Fedora 44 and Fedora 45.

**Leave a pending approval and request again.** Cases 171, 172, 173, 174, 175.

Bindings: flow = overlay-lock / overlay-switch / overlay-signout / overlay-close / kiosk-close.

1. FLOW16(surface appropriate daily) → FLOW04 → REQUEST03(capture) → REQUEST09 → AUTH01.
2. FLOW17(declared route). Return normally and require the old prompt to be absent.
3. Before new approval, compare Parent balances via PARENT09, saved request choices via REQUEST03/UI12 and child app results via APP02/FLOW08. Allow ordinary elapsed time, but no extra grant or relaxed app access from the cancelled request. At the station compare both children.
4. FLOW05(new authentication). Check successful time and hard/soft app results independently.

For cases 171–174, the cancelled overlay request is Custom 1.25 minutes with
soft apps included. Reopening the overlay with daily time left starts on Approved
time. Open Request time and compare the full remembered request before making any
edits. Case 172 resumes the original app and draft after Switch User. Case 173
requires a new desktop session after sign-out and keeps it on retained return.
Case 174 reopens the overlay in the same desktop session. Request 15 minutes
with soft apps included from the same parent so game time covers the remaining
child steps. Check the panel countdown against the game time shown by the fresh
approval prompt. Verify the hard app stays blocked and the soft app works.
In Parent, compare the one-time grant with the approved duration and the total
with the refreshed request estimate, accounting for elapsed time and display
precision under the [time allowance](#time-allowance-in-the-approved-time-cases).
Cases 171–174 passed on Ubuntu 26.04, Fedora 44 and Fedora 45.

Historical cooldown cases 176/178 remain pending and excluded from scheduling
with no executables because successful requests no longer impose a waiting
period. Former report cases 206/207 and same-child
station case 177 remain removed; none of these IDs may be reused. Genuine
request-error review/decline still needs a public error route under FEED15.
Immediate repeat requests with fresh authentication reuse E2E-012's panel-request
history and broker tests rather than a replacement task. The existing
delayed-approval modules retain their supporting history; E2E-048 remains
excluded under its separate save-failure decision and gains no acceptance here.

### E2E-040

Implementation: case 180 uses `account_changes.AccountChangeJourney` /
`PLAN`, `account_fixture.SpareChildrenFixture` and
`onpc_account_changes::remove_selected`. Case 181 uses
`account_changes.LAST_CHILD_PLAN` / `onpc_account_changes::remove_last_child`
with the independent one-spare profile. Case 182 uses
`account_changes.APPROVER_PLAN` / `onpc_account_changes::ineligible_approver`
and `account_fixture.SpareApproverFixture`; its complete two-form history passed
on Fedora 44.

**Refresh accounts and remembered selections after account changes.** Cases 180, 181, 182.

Bindings: change = remove-selected / remove-last-child / ineligible-approver.

The duplicate add-child binding (case 179) is removed; its ID must
not be reused. Completed [case 3](E2E-Building-Blocks.md#parent-discovery-block-contracts)
retains adding a child while Parent stays open, selecting it and checking its
settings. Shared account preparation remains for the branches below.

1. V(parent,fresh) → ACCOUNT01 → ACCOUNT02 only for declared initial spare account preparation. Use FLOW16(on,declared allowance) for every child whose request form will be inspected (30 minutes unless the finite branch below specifies otherwise), then P or request-entry → PARENT03/REQUEST03(capture). For removal cases all removed children are signed out first; no personal account is borrowed from another test.
2. ACCOUNT01 → ACCOUNT02(variant change). Parent stays open; request windows exit with REQUEST12 before the change.
3. UI13/PARENT19 → PARENT03 → UI12 on the still-open Parent surface, or request-entry → REQUEST03 → UI13(eligible fallback). Account commands need no window switch. Case 180 requires both results in order: automatic Parent fallback in the same window, then independent fallback on reopening the station, with each screen showing Riley's own values before editing.

Case 180 absorbs former case 183; that ID must not be reused. Prepare and remove
the spare child once for both screens, using the finite data below. Cases 181
(no surviving child) and 182 (ineligible approver) remain independent journeys.
Shared account mechanics come from `system_accounts` and the guarded E2E
account-fixture transport. Case 180 owns the missing finite spare-child profile
and create/remove binding; case 182 adds only the spare-approver/role binding.
Validate changed destructive/credential guards in the existing direct owner
before mutation, then observe preparation and the actual change in each complete
journey. No fixture-only qualification or repeated backend authorization matrix
is part of case acceptance. Shared code reuse never reuses another case's state.

### E2E-041

Implementation context: The search/filter composition is implemented in
[search_filters.py](../../tests/e2e/search_filters.py). Case 185 composes saved
matching, rejection and child launches in
[match_editor_case.py](../../tests/e2e/match_editor_case.py) through
`onpc_fresh_thirty_allowance::match_editor_case`. Case 186 composes reopening,
precise-override redisplay, rejected-save recovery and child launches in
[match_reopen_case.py](../../tests/e2e/match_reopen_case.py) through
`onpc_fresh_thirty_allowance::match_reopen_case`; other matching flows remain pending.

Case 188 uses [special_paths_case.py](../../tests/e2e/special_paths_case.py)
and `onpc_fresh_thirty_allowance::special_paths_case`. With Jordan's thirty-minute
daily allowance and no grant, FILE05 copies both Allowed special-path sources.
Parent saves Hard for H and C, then Jordan enters fresh and requires attributed
command denial for both originals and both identical copies, plus N's independent
Submit/readback and normal closure. Jordan signs out, Parent returns to the retained
window and saves Soft for H and C; the same child results must hold without an
exception. Parent finally restores Allowed before the child-owned copies' guarded
content/identity cleanup. No copy is attempted while its source is blocked.

Case 187 uses [shared_launchers_case.py](../../tests/e2e/shared_launchers_case.py)
and `onpc_fresh_thirty_allowance::shared_launchers_case`. It reuses the qualified
[native readiness](E2E-Building-Blocks.md#native-fixture-preparation) and distinct
A/Alias rows, then keeps the same Jordan-selected Parent
window through three child visits. Save A Hard then Alias Allowed. Next save
Alias Hard before changing A to Allowed. Finally allow both for recovery. Each
visit reads both saved choices before Jordan enters fresh. In each blocked
round, Jordan tries the launcher still marked Allowed. This exercises the
shared-target bypass in both directions, using the exact target's attributed
command denial when the launcher is hidden. The recovery reads both precise match rules
and requires Submit/readback and normal closure for both launchers. Jordan logs
out between visits. Parent returns through the
qualified retained desktop/window entry without reopening or child reselection.

**Search the app list and edit match rules.** Cases 184, 185, 186, 187, 188, 189.

Bindings: flow = search-filters / match-editor / match-reopen / shared-launchers / special-paths / pattern-files.

Native identities/defaults come from FIX06's [finite native declaration](E2E-Building-Blocks.md#native-fixture-preparation)
and `tests/fixtures/native_assets.py`. Reuse `native_fixtures.fixture_actions()`
for fresh baseline verification and `check_catalogue()` for the public initial defaults;
preparation assigns no policy.
Case 189 composes [pattern_files_case.py](../../tests/e2e/pattern_files_case.py)
and `onpc_fresh_thirty_allowance::pattern_files_case`: save S's wildcard and Hard
choice, add both version-file profiles through their guarded administrative
placement/readback binding, and enter Jordan to check both matching denials and
the existing nonmatch's usable result. Guarded TIME03 waits 60 real seconds before
the new nonmatch's single launch/Submit/readback/close. After child sign-out, the
same Parent window rejects S's different-directory pattern, exposes its report
and preserves the earlier wildcard/Hard rule before identity-owned copy cleanup.
The native profile belongs to Jordan; bind selection, App Limits entry and
public row operations to that same child as described in the native contract.
Case 184 opens Parent directly and selects Jordan through FLOW01, then reaches
App Limits. Its shared child-selection read verifies Jordan's initial disabled,
zero-allowance settings. Search/filter behavior needs no enabled time limit,
allowance write, balance readback or child desktop. The qualifier's 30-minute
setup is not this case's prerequisite. Carry the explicit `existing` child
binding through selection and catalogue observations. The scoped qualifier
covers the public
access/match legend through `AccessibleUI.expand_policy_legend` /
`read_policy_legend` and `onpc_app_rows::legend`, with independent full reads,
wrong-entry refusals and unchanged policies. Reuse caller-owned stages from the
[public policy legend contract](E2E-Building-Blocks.md#public-policy-legend);
`PolicyLegendJourney` owns qualification, not the complete case lifecycle.
The search/filter case uses final displayed rows and unchanged policy; it does
not repeat the separate legend content qualification.
The native launchers are already Jordan-only per-user inputs.

Case 184 owns `search_filters.PLAN`, composing the
shared operations through `onpc_fresh_thirty_allowance::search_filters`.
`native_fixtures.CataloguePolicyJourney` compares caller-declared immutable row
endpoints and exact query/match/access intersections before durable replies;
the plan's `catalogue_checks` declares the initial, name, filtered and unchanged
row checks. The current shortened composition remains unverified on Fedora 44;
qualification of another setup does not cover it or other matching flows.

1. Search-filters: FLOW01(Jordan) → PARENT04(App Limits) → PARENT12(assets). Enforcement variants: FLOW16(ample daily) → PARENT04(App Limits) → PARENT12(assets).
2. Run the corresponding finite catalogue subrecipe below using PARENT10/11/13/15/16, UI16, shared FILE05 commands and LIFE01.
3. PARENT12 → UI12(saved/expected rule). Search-filters ends with the complete unchanged-policy comparison. Enforcement variants then use C → FLOW08(declared positive and negative targets).

### E2E-042

Case 190's original Parent Help/About control checks are reallocated to
`tests/ui/test_about_release.py::test_about_displays_release_notices` and shared
UI coverage. Its stable ID remains pending and excluded from E2E scheduling,
with no executable binding or replacement E2E scheduling. Rewriting it as
About information and management return
would duplicate [case 151](#e2e-030), which owns that installed customer result.
Case 192 uses `kiosk_about.PLAN`,
`request_composition.KioskRequestJourney` and `onpc_kiosk_about::run`; case 193 uses
`command_help.PLAN`. Current executable status belongs in the inventory.

Overlay information uses `journey_blocks.overlay_license_read(links='summary')`
and `onpc_about::overlay_license` with the same finite binding. The fragment
enters owned About, reads product/version, license and legal-notices information,
then closes only About and reads the returned form. The full link-control
qualification remains shared UI scope; case 191 supplies its own entry,
finite choices, capture/return
endpoints and phases through `KioskRequestJourney.request_checks`.

Case 191 declares `overlay_about.PLAN` and `onpc_parent_about::run_overlay`. Fresh
Parent entry saves a 30-minute allowance with limits on, then fresh child entry
opens the overlay directly. FLOW04 selects Jamie, custom 1.25 minutes and soft
apps included before capture. The information fragment reads installed information,
closes only About and compares the captured form. Normal Cancel
returns to the child desktop. Setup/capture, information and unchanged-form
return occupy separate recorder phases; no qualification lifecycle is imported.

**Read Help, About and command usage on each surface.** Cases 190, 191, 192, 193.

Bindings: surface = parent-links / child-overlay / kiosk / command-help.

1. Active request cases 191–192: FLOW16(on,30) → request-entry(surface) → REQUEST03(capture); command-help case 193: V(parent) → qualified desktop. Case 190 has no E2E composition.
2. Overlay ABOUT01(product/version, license and legal notices); kiosk also reads its offered contact information within the restricted station. Link-control completeness/clickability belongs to shared UI coverage; no external links are invoked here. Command INFO02(each fixed command/manual).
3. Request cases: UI18(About) → REQUEST03 → UI12. No external handler is launched or closed. Command-help observes no product window after the fixed command sequence.

Kiosk binds FLOW16 to fresh Parent entry with limits initially off, a saved
30-minute allowance and limits on. After GDM/station entry, FLOW04 selects
Jordan, Jamie, custom 1.25 minutes and soft apps included before the form
capture. About reads product/version and all five offered legal/contact values,
with no external action controls. Close About once, compare the captured form,
then Cancel normally and independently observe usable GDM. The three phases
separate setup/capture, information reading and unchanged-form return.

Command-help binds INFO02 to `/usr/bin/oh-no-parent-control-parent --help`,
`/usr/bin/oh-no-parent-control --help`, `man oh-no-parent-control-parent` and
`man oh-no-parent-control`, in that order. Run each fixed command through the
guarded VM SSH transport as the parent fixture account and capture its bounded
stdout stream, without a terminal window or GUI text projection. Read each
help's usage, identifying description and help option; read each manual's
command identity, purpose, NAME, SYNOPSIS and DESCRIPTION. Independently require
no management/request window after the sequence; Shell-control or clear-desktop
checks after every command are not additional customer outcomes.
Each command has a 45-second deadline; durable observations retain only semantic
results, never raw command text. The complete consumer is `command_help::execute` and
`onpc_command_help::run`.

### E2E-043

Implementation: case 194 uses `offline_approvals.PLAN` /
`OfflineApprovalsJourney` and `onpc_offline_approvals::run`. The current
both-screen journey passed on Ubuntu 26.04, Fedora 44 and Fedora 45, including
collection, owned cleanup and baseline restoration.

**Use local controls and approvals while offline.** Case 194.

Binding: surface = both. Case 195 is absorbed into this continuous
journey; case ID 195 must not be reused.

1. P → LIFE06(disconnect) → FLOW16 → FLOW03(hard/soft/allowed).
2. request-entry(child-overlay) → FLOW04(entry=open, including estimate read) → FLOW05(soft included) → TIME01 → FLOW08(soft usable, hard denied).
3. DESK04(normal child sign-out) → P(retained) → PARENT09(current daily and grant) → G → request-entry(kiosk) → FLOW04(entry=open, including estimate read) → FLOW05(soft included) → C(fresh) → TIME01 → TIME02 → FLOW08(allowed/soft usable, hard denied).
4. P → PARENT09(verify station grant) → PARENT17 → PARENT18(confirm) → PARENT09(no grant) → C → FLOW08(allowed usable,soft/hard denied) → LIFE06(reconnect).

Use one child, one parent and one ordinary native app per rule. Save a
30-minute daily allowance, require at least 900 seconds actually remaining,
and save the three app rules once while offline.
Use [pre-test daytime clock preparation](#pre-test-clock-preparation) before
customer input so the desktop's midnight cutoff cannot shorten the daily
balance used for the comparison across request surfaces.
Start with no grant. Request 15 minutes from the overlay and 20 minutes from
the station, both with soft apps included. Read each combined-time estimate
before fresh local authentication and observe success before the form exits.
On each child return, check positive game time against the approval prompt's
soft-app time and the guest clock, use the soft app and require hard-app
refusal. The station approval adds its 20 minutes to the game time still
running from the overlay approval, including time spent signed out in the
elapsed interval. Observe countdown progression after the station approval and
retain the allowed app's work for the later revocation check.
After normal sign-out, verify the overlay's addition and the continuing first
grant against the earlier public balances and the overlay estimate's calculation
bracket. Use Parent's refreshed daily balance and one-time contribution to
project the usable total through the station's estimate calculation bracket.
Keep daily time as the floor as the fixed timer elapses. Use the station
approval and Parent's total read brackets to verify the second addition before
revoking it.
Do not reset, revoke or reconnect between approvals. The positive daily
allowance keeps the final desktop usable after the single revocation, so prove
soft-app closure/refused relaunch, retained allowed access and hard refusal
before reconnecting. Internet remains unavailable throughout all product steps;
test-control connectivity alone does not establish Internet access.
Keep one shared Internet-isolation lifetime across both approvals, final
revocation and all app results. The existing finite `offline_controls` qualifier
restores Internet on exit and cannot be invoked as this complete history.
LIFE06 can reconnect directly after the final child result; no Parent visit is
needed just to run the shared system operation.

### E2E-044

Implementation status: Cases 196/197/198 use `ordinary_daily_reset.PLAN`,
`ordinary_rest_of_day.PLAN` and `ordinary_fixed_grant.PLAN`, respectively, and
passed their complete Ubuntu 26.04 journeys. Case 200 uses
`spring_forward_paired_grants.PLAN`; case 203 is registered through
`fall_back_paired_grants.PLAN`. Both use the shared `seasonal_paired_grants`
history and passed on Ubuntu 26.04 with the twenty-minute preparation window.

**Use time across local day and daylight-saving boundaries.** Cases 196, 197, 198, 200, 203.

Bindings: ordinary calendar with daily-reset / rest-of-day / fixed-grant;
spring-forward / fall-back with paired-grants. Each seasonal case uses two
children in one continuous attempt, as specified in the
[natural calendar table](#natural-calendar-windows). Cases 201/204 are absorbed;
199/202 are removed. Those IDs must not be reused. Separate daily-renewal proof
on the two transition dates is no longer scheduled.

1. V(parent,fresh) → TIME05 → FLOW13(calendar profile) → P → PARENT09(capture) → request-entry/REQUEST08/REQUEST12 only for the declared grant estimate → C → TIME01.
2. TIME03(to declared real boundary) with APP03 where active use is needed; observe the child's expected countdown or lock first. G → V(parent,retained) → TIME05 → P → PARENT09 → UI12(calendar arithmetic). TIME05 reads the clock through the shared command helper; no desktop calendar or Settings interaction is needed.
3. C → TIME01 or GDM06(time denial), as specified by the calendar table; FLOW08(allowed) when usable.

### E2E-045

Implementation context: case 205 is registered through
`parent_error_report.PLAN` / `onpc_fresh_thirty_allowance::parent_error_report`.
Child-overlay and kiosk report acceptance remains uncovered under FEED15 after
the cooldown cases 176/178 were excluded; former cases 206/207 stay removed.

**Review or decline an error report.** Case 205.

Bindings: surface = parent. Request-surface review and decline require a genuine
public request error; no qualifying route is established. Case IDs 206/207 must
not be reused.

The Parent editor entry reuses the guarded PARENT13 operations and public input
route in [the Save/Cancel slice](E2E-Building-Blocks.md#match-editor-save-and-cancel).
The rejected input for native fixture `A.desktop` is
`/opt/onpc-test-fixtures/Rejected/*.AppImage`, outside its native target directory.
First save and capture `/opt/onpc-test-fixtures/Applications/Exact*.AppImage` as
the last confirmed rule. `rejected_parent_rule.PLAN` declares the
qualification through `onpc_app_rows::rejected_parent_rule`; the reusable
`parent_reports.report_review` / `onpc_feedback_privacy::review_parent_report`
binding starts from the automatic report, reads the fixed public explanation
and `Error` category, replaces body/reply with `Synthetic feedback first` and
`first@example.invalid`, checks available actions without sending, reads Privacy
and closes normally. Repeat from an independently opened editor/report, then
compare the exact confirmed rule. This qualification supplies no case acceptance.
Case 205 composes that same review, then repeats the rejected input and uses
`parent_reports.report_close` / `onpc_feedback_privacy::close_parent_report`
to read the new automatic report and close it directly without editing or sending.
Both normal closures compare the exact last-confirmed rule through
`ParentReportJourney`; Parent offers no report-choice toggle.
The qualification and case use `match_rules.match_edit` /
`onpc_app_rows::match_edit` for both the confirmed wildcard and rejected Save;
report handling remains a separate fragment.
Precise overrides on apps with suggested patterns retain the documented reload
limitation; this fixture/custom-wildcard comparison makes no claim about that branch.

1. P → PARENT04(App Limits) → PARENT10(declared app) → PARENT13 → UI16(rejected pattern) → PARENT15(error).
2. FEED03 → UI16(synthetic body) → FEED05 → UI02/11(Parent actions) → UI18(report) → UI01(original destination).
3. Repeat the same rejected Save and close the automatic report directly. Parent offers no report-choice toggle.

E2E-047's reallocated local sending checks use the existing component error-report
entry and fake sender. They require no installed request-error prefix. Installed
request-error review/decline remains uncovered until a genuine public trigger is
qualified; do not manufacture an error by repeating a successful request.

### E2E-047

Allocation: former cases **216, 218–221** are pending host UI obligations under
the [mock-sending decision](UI-and-E2E-Coverage.md#feedback-sending-allocation).

**Finish or stop feedback in different app flows.**

Bindings: flow = app-exit / overlay-stop / kiosk-stop / overlay-success / kiosk-success.

Background reconnection is combined into [E2E-033 / case 157](#e2e-033),
without a separate submission for former case 215.

Reuse the existing Parent/request component entry, actual dialog controls and
fake sender. Perform the exact lifetime branch in
[Sending, background completion and report exits](#sending-background-completion-and-report-exits).
Read actual sending/retry/success states; dismiss only an observed thanks
dialog. Preserve each branch's cleared/preserved/reset draft and exit-callback
ordering without claiming a real desktop/GDM destination. No VM connectivity
change, public-error trigger or real service prerequisite is required.

### E2E-048

Removed from E2E execution and regression selection by developer decision on
2026-11-09. The six former scenarios and their save-failure investigation
are no longer maintained.
This anchor preserves historical references; it schedules no journey and
creates no prerequisite for another case.

### E2E-049

The native grid/child-overlay binding uses `native_temporary_access.PLAN`.
The native desktop/child-overlay binding uses `DESKTOP_PLAN`.
It places one verified A, H or S desktop entry per launch and removes that entry
after the independently observed result. H/S retain their distinct executable
and secondary window, preserving A's original activity. The same guarded GIO
desktop-entry API attempts each launch and a 15-second complete window
absence proves denial; no launcher-visibility assertion is added.
The native command/station binding uses `COMMAND_KIOSK_PLAN` with the same
finite approvals and app assertions. The native Files/station binding uses
`FILES_KIOSK_PLAN`, selecting `route=files` in the same worker. Files selects
each exact argument-free executable; native H/S default to distinct hard/soft
fixture windows while A retains its original primary work. Denial requires
15 seconds of complete absence of that app's window, with the selected Files
recipient still present, followed by Files dismissal. The included S window's
owner-bound activity is captured and compared with the same activity after the
replacement exclusion.
These bindings use the shared `onpc_request_flow::flatpak_temporary_access` worker's native
binding, with the request surface explicit; the command binding selects
`route=command` in that same worker. Station approvals return to the
retained child through the enclosing journey's declared sign-in challenges and
compare its original Allowed activity before the next app checks.
Each binding uses the same guarded approval operations for Jordan and the
selected approver. The three durations are listed below. Native grid/command
H/S launchers use the secondary fixture window so the original Allowed work
remains independently observable. Blocked native grid entries either use the
exact visible launcher or record attributed command denial after GNOME completes
the exact search with `No results`.

The Flatpak command/station binding uses `flatpak_temporary_access.PLAN` /
`TemporaryAccessJourney` and `onpc_request_flow::flatpak_temporary_access`.
The Flatpak grid/child-overlay binding uses the same module's `GRID_PLAN` and
the same worker with `route=grid`. Its per-stage overlay bindings keep each
request's selected approver, duration and Soft choice fixed through authentication.
It composes the shared allowance, app, station and approval operations below.
`JourneyPlan.kiosk_requests` binds each request's stages to its declared parent,
duration and Soft choice while retaining the same child. The shared
observer refuses a changed request during authentication; the password owner
admits only the exact scoped request and consumes two fresh recipient proofs.
Both Flatpak routes bind A/H/S to distinct `primary`/`hard`/`soft` fixture
windows. Allowed policy captures include the child-session owner, and each
resubmission reads the same original window before and after the public action.
Runtime readiness and executable bindings remain in the inventory.

Snap cases 239/242 are deferred from active scheduling under the
[shared Snap boundary](../Snap_Limitation.md#e2e-scope-decision).
Their denial and temporary permission results below are future remediation
targets. Keep their IDs pending without executables or passing credit.
The six native and Flatpak cases cover both request forms across six launch
routes.

**Change temporary app permission on every supported launch route.** Cases
231, 233, 236, 238, 239, 242, 243 and 246.

Bindings: route = native-grid / native-desktop / native-file-manager /
native-command / snap-grid / snap-command / flatpak-grid / flatpak-command;
surface = child-overlay / kiosk. Retain these eight bindings:

| Launch route | Desktop request (child-overlay) | Station request (kiosk) |
| --- | --- | --- |
| native-grid | 231 | — |
| native-desktop | 233 | — |
| native-file-manager | — | 236 |
| native-command | — | 238 |
| snap-grid | 239 | — |
| snap-command | — | 242 |
| flatpak-grid | 243 | — |
| flatpak-command | — | 246 |

Case 231 covers native grid and cases 236 and 238 cover native kiosk approvals.
Retired IDs 232, 234, 235, 237, 240, 241, 244 and 245 remain reserved.

1. FLOW16(Jordan,on,30) → AppSet(A,H,S for the declared route) → C(fresh) →
 FLOW08(A usable,H/S denied). Leave A with APP03 → APP04. All later child
 returns retain this desktop; S supports a separate new-window launch.
2. Run three rows, each as request-entry(surface) → FLOW20(entry=open) →
 APP02/APP04(existing activities) → FLOW08(S via declared route). Requests
 add five minutes for the Flatpak bindings and 0.5 minutes for the other
 bindings, except Sam's inclusion, which adds 15 minutes on every binding:
 **Jamie/exclude → Sam/include → Jamie/exclude**. Sam's game time must last
 through the third row and its checks; 0.5 minutes would lock the desktop
 after 30 seconds. After the first row the countdown compares with the
 estimate. After the inclusion it shows the 15 minutes of game time, and
 after the third row the same game time still counting down, with at least
 three minutes left when that row's request is ready.
 The Flatpak countdown comparison allows a two-minute difference from the
 expected time, accounting for elapsed time. This tolerance requires an added
 request of at least five minutes and adds no further sampling or rounding
 allowance. The developer explicitly selected this coarser comparison on
 2026-11-06; the app effects and authentication results remain required.
 Native bindings use the shared one-minute sampling allowance, display
 precision and real elapsed time; a small upward refresh within those bounds
 passes. Artificial stress inputs are not part of these app-access journeys.
 Every row requires fresh authentication in a real prompt identifying the
 selected approver, including Jamie's later repeat. Initial exclusion keeps
 S unavailable; inclusion opens S and records a new activity. The third row's
 prompt says how long soft-blocked apps stay allowed. The included S activity
 stays open; close it through its ordinary control, then a new S launch
 through the declared route works and records a new activity.
 After each row A remains usable and a new H launch remains denied. For a
 blocked Flatpak grid entry, require hiding and the recipe's explicit command
 denial witness. Do not validate native or Snap launcher visibility. An included
 grid entry must become launchable.
3. P → PARENT12(A,H,S) → UI12(original saved choices). Temporary approval
 must not rewrite the parent's access selections. Finish after the third
 row's result; no natural wait for the game time or the long combined grant.

Both approvers and all three permission results remain inside each case.
Retained baseline rule permutations remain in [E2E-019](#e2e-019). This family
owns temporary permission, existing-window effects and fresh launches on the
declared route.

### E2E-050

All four one-cycle bindings use `homework_game_case.HomeworkGameJourney` /
`onpc_homework_game::run`, with explicit retained or fresh departures and the
windowed or fullscreen cycle.
Current executable bindings live in the [scenario inventory](../../tests/e2e/scenarios.json).

**Alternate homework, games and time sources over repeated sessions.** Cases 247, 248, 280 and 281.

Bindings: surface-order = overlay-first; departure = retained / fresh;
cycle = windowed (cycle 1) / fullscreen (cycle 2). Order is
overlay-first-retained, overlay-first-fresh (windowed), then
overlay-first-retained-fullscreen and overlay-first-fresh-fullscreen. Removed
starting-order copies 249/250 must not be reused. Each case is one
uninterrupted attempt with **one complete cycle**, retaining every row and
intermediate result. The cycles were once consecutive in one attempt; they are
independent cases to bound each attempt, so continuity from one cycle into the
next is no longer asserted. Budget: 5400 seconds including setup and cleanup. Use the shared
[pre-test daytime clock preparation](#pre-test-clock-preparation), then verify
enough time before local midnight to finish. Never adjust the clock after input.

Child-owned work uses the [qualified FILE08/09 binding](E2E-Building-Blocks.md#child-owned-saved-work),
including Save/reopen and independent public activity. Checked 196 supplies
attachment-source mutation only. Recovery composes TIME04, retained FLOW20 and
the case's earlier work/game observations; it does not require another FLOW11
qualification history.

1. FLOW16(Jordan,on,0) → AppSet(W Always Allowed editor, S Soft Blocked real
 offline game, H Hard Blocked). Prepare Riley's unrestricted W activity with
 FLOW14. No grant exists. Stage a synthetic notes file for Jordan; FILE08
 opens it and FILE09 records each cycle's distinct text when access permits.
2. Execute every row of the repeated-routine table below for the variant's
 cycle **N** (1 or 2). `first` is overlay and `second` is kiosk. The six
 approvals in rows 2/3/4/5/7/8 use Jamie/Sam/Jamie/Sam/Jamie/Sam in cycle 1 and
 the reverse parents in cycle 2. Every request uses a fresh system prompt. Before editing,
 REQUEST03 compares shared fields with that child's latest choices on either
 form, and the parent selector with this surface's own remembered parent.
3. P → LIFE01(Parent) → PARENT02(Jordan) → PARENT03/PARENT09/PARENT12 reads
 enabled/zero allowance/zero grant and the original W/S/H choices. Make the
 final FLOW09 visit to Riley here, then end the attempt.

| Cycle row | Exact composition / finite input | Required result before the next row |
| --- | --- | --- |
| 1 Homework on daily time | FLOW16(on, allowance=60×cycle) → PARENT09 → C(fresh entry) → FILE08(W file) → FILE09(replace with `homework cycle N`, Save) → APP04 → FLOW08(S/H denied). | D≥300 seconds, G=0; usable work and blocked game. Reopen the saved file after a fresh sign-in; only retained entry compares an old window. |
| 2 Earn game time | request-entry(first) → FLOW20(10 minutes,include) → FLOW08(S usable) → APP05(windowed,level 1 in cycle 1; fullscreen,level 1 in cycle 2) → APP03 → APP04. | The approval adds ten minutes to usable time, accounting for elapsed time. W survives any retained return and the game is playable. |
| 3 More game time | request-entry(second) → FLOW20(5 minutes,include); retained S: APP04 → APP03; S ended by declared sign-out: FLOW08(S usable) → APP05(cycle mode,level 1) → APP03 → APP04. Then FLOW08(H denied). | The second approval adds five minutes to usable time and to the game time left. Fresh departure ends old windows normally and requires a new playable game. |
| 4 Return to homework | request-entry(first) → FLOW20(15 minutes,exclude) → TIME04(at the game deadline) → retained unlock → APP02(S closed) → FLOW08(S denied) → FILE09(W,`work again cycle N`,Save). | The approval keeps the game time left. Jordan's desktop locks at the game deadline while usable time remains. Unlocking closes the game and preserves the work. |
| 5 Game break and refused allowance edit | request-entry(second) → FLOW20(8 minutes,include) → FLOW08(S usable) → APP04; P → PARENT09 → PARENT06(custom 60×cycle+1) → PARENT08(read and dismiss the refusal) → PARENT03/PARENT09 → C. | The explanation says the change must wait or the parent can pause or revoke. The saved allowance is unchanged, and the positive grant contribution falls only by elapsed time within the shared allowance. With game time still running, the retained case continues the same game and work. The fresh case reopens saved work and plays in a new game window. H is still blocked. |
| 6 Turn limits off, then on | P → UI17(off) → PARENT08 → C → TIME01(absent) → FLOW08(H/S denied); P → UI17(on) → PARENT06(0) → PARENT08/PARENT09 → C(time denial). | Off removes time restriction but preserves app blocks. After turning limits on, save zero with no running grant. Correct credentials alone cannot enter. No hidden-app claim behind the lock. |
| 7 Short approved visit to natural exhaustion | With W file, game route/mode and TIME04 observer ready, G → FLOW20(kiosk,8 minutes,include in cycle 1; exclude in cycle 2) → FILE08/APP04(W) → FLOW08(S expected) → APP03 → TIME04 → DESK08(time denial). | Require at least 300 seconds on child entry for the work/game checks. Actual activity ends in a natural lock at this original deadline. A retained work window is still not inspected behind that lock. |
| 8 Recover, then finish this cycle | G → FLOW20(kiosk,20 minutes,opposite soft choice to row 7,retained unlock) → APP04(W captured in row 7) → APP03; APP02(S closed) when row 7 left S open and replacement excludes it; FLOW08(S expected,H denied). Then leave-child → P → PARENT17/PARENT18(confirm) → PARENT09 → C(time denial) → G. Visit Riley with FLOW09 after cycle 1's revocation, and in every variant after the final Parent read. | Both variants retain their row-7 work through this natural lock. Replacement permission has the declared game result; unused positive grant is explicitly revoked to leave D=G=0. Riley's same activity works. No recovery-expiry wait is added. |

At **each departure from Jordan to another account/station**, retained uses
DESK03 and fresh uses DESK04 while access is positive. The latter case therefore
tests saved work and new windows after departure, not survival through sign-out.
After natural lock both variants have a retained locked desktop: replacement
approval uses retained unlock, then the next departure again follows the
variant. Overlay requests alone never sign out. Declare each window's lifetime
in the ledger and branch APP04 versus FILE08 from that recorded action, not
from whichever app happens to appear. Use a supported new-instance launch for
S when an old S window is being preserved. Fullscreen panel entry uses DESK12's
shared API binding without reveal/focus choreography. Stage the synthetic file,
resolve supported game modes and arm deadline/notification observers before
row 7 starts its timed grant; only the required public entry and work/game
checks remain afterward. If navigation exhausts a required margin,
preserve the failure instead of inserting an unplanned grant.

The [shared timing allowance](#time-allowance-in-the-approved-time-cases)
applies to the total estimate and the panel's time to lock. At the station,
start with Parent's refreshed total, subtract elapsed time down to the daily
balance, and add the request. In row 5, bracket the refused edit with fresh
balance reads while Jordan is away, and finish the return and play within the
eight-minute break. The daily allowance stays in place until row 6.
Row 7's observer readiness precedes issuance. Later activity
checks and replies retain the original expiry deadline.

### E2E-051

Implementation: `family_routines.FamilyRoutinesJourney` / `PLAN` in
`tests/e2e/family_routines.py`, paired with `onpc_family_routines::run` in
`tests/integration/graphical_smoke/lib/onpc_family_routines.pm`.
The inventory owns case 251's executable binding.

**Alternate two children's work and game routines without mixing their choices.**
Case 251; first child = Jordan. Removed reversed-start case 252 must not be reused.

One continuous attempt, **two rounds**, two child visits in every round;
5400-second bound. Each child has W Allowed, S Soft and
H Hard; use distinguishable W text and different game progress. All departures
retain desktops. Parents Jamie and Sam alternate management visits, each using
their own normally opened Parent window. A later visit reselects the named
child and reads current settings before changing anything; neither parent
assumes its earlier displayed values are still current.
Use the shared [pre-test daytime clock preparation](#pre-test-clock-preparation)
before that history, retaining the full 5400-second margin before midnight.

Number the management visits 1–4 in actual visit order: Jamie manages odd
visits, Sam even visits. Approval uses Sam on overlay and Jamie at the station,
independently of the managing parent. These are explicit selected-parent inputs
to FLOW20; no remembered selection is silently substituted.

1. AppSet for both children → FLOW16(each,on,120) → G. For each child:
 FLOW15(fresh) → FILE08(own synthetic notes file) → FILE09(`child role initial`,Save)
 → APP04(capture own W) → DESK03. These independently supplied W observations
 are the inputs to later FLOW09 visits, not an earlier test's windows.
 Set Jordan's request custom 1.25/soft included, Riley's custom 2.5/soft
 excluded, station approver Jamie, overlays Sam, using FLOW04/REQUEST12.
2. Round 1 visits Jordan then Riley; round 2 visits Riley then Jordan.
 Before editing the selected child, capture the untouched peer's current
 Parent balances/app rules, visit its same W through FLOW09, and read its
 remembered request choices with REQUEST03; close through REQUEST12 without
 saving. These observations are the independent comparison inputs after the
 selected child's changes. Then, for the selected child:
 P → PARENT03/PARENT09/PARENT12(capture both children separately) →
 UI17(off) → UI17(on) → PARENT05(selected allowance) → PARENT08/PARENT09.
 Turning control off clears that child's prior grant and game time before the
 allowance save. Follow the
 table's time/permission route, then FILE09(own W,`child role round N`,Save)
 → APP04 → FLOW08(S expected,H denied); when included, APP05(windowed,level 1)
 → APP03 → APP04 records playable game progress. Return to Parent, select the peer,
 read **before** any edit and compare with the peer's last observation;
 FLOW09(peer,W) and REQUEST03 on its declared next request-entry verify
 independent work and remembered choices. Close that form with REQUEST12.
3. After round 2, make Riley daily-only through UI17(off/on) with its saved
 allowance still 120 → PARENT08/PARENT09(D≥300,G=0). Require unchanged saved
 app/request choices, usable retained W and restored S/H launch blocks. Read
 Jordan before that edit and compare afterward; its original grant must remain.
 Then confirm Revoke for **only Jordan**, the grant-only child. Jordan can no
 longer unlock; Riley continues the same work on daily time with S/H blocked.
 PARENT03/PARENT09/PARENT12 on both children and FLOW09(Riley) finish the case.

| Round | Jordan | Riley |
| --- | --- | --- |
| 1 | Daily 60; overlay request 100,include: game. | Daily 0; kiosk request 120,include: game. |
| 2 | Daily 0; kiosk request 120,exclude: homework. | Daily 120; overlay request 15,exclude: homework. |

These are deliberately recomposed rounds: each child uses both forms, daily and
grant-only time, and opposite temporary-app choices. Across the children, daily
and grant-only access each occur with inclusion and exclusion. Riley's final public off/on
transition supplies the daily-only finish without a third round or approval.

Use FLOW20 for each actual approval, then explicitly save the child's preferred
custom value (1.25 or 2.5) and the row's soft choice with FLOW04/REQUEST12 without
another approval. These values identify each child's remembered choice
independently of the approved duration. Jordan's 100 minutes of game time cover
the 90-minute attempt, including the later peer visits before round two clears
Jordan's grant. Riley's 120-minute game grant runs until visit 3 clears it.
Before peer-comparison visits require its usable balance to exceed 300 seconds;
allow only elapsed-time reduction of its grant and measured active daily use.
No unexpected allowance, app-rule or request-choice change is tolerated. If a
peer naturally expires before this check, that is a failed preparation margin,
not evidence of cross-child interference and not an invitation to grant time
silently. Work/game names describe activities, not nonexistent product modes.

Use each request's guest calculation bracket to compare that child's countdown
within elapsed bounds. The panel shows game time during an included grant and
total time for the excluded grants in this case. On the next Parent visit, read
Jordan's approved total to check that the game grant kept the daily time.
Peer checks use the refreshed Parent total
for the running timer while the contribution is positive. Compare daily time
using the peer's measured active-session intervals.
Await the selected child's saved-state result before changing account or
reading the peer. Keep the independent owner and window binding on both
parents' returns.

### E2E-052

**Implementation:** `tests/e2e/lunar_access_case.py` / `onpc_app_rows::lunar_access`;
case 253, historical selector `appimagelauncher-login-autostart`, one independent
1800-second attempt. The same case uses OS-specific supplied packages and shared
command-only game operations. Qualified on Ubuntu 26.04, Fedora 44 and Fedora 45.

Use Jamie/Jordan fixture roles after ordinary installed-snapshot restore.
Ubuntu retains the original Lunar AppImage, AppImageLauncher integration,
same-directory version pattern and supplied sign-in autostart. Fedora uses the
installed system Flatpaks `com.lunarclient.LunarClient` and
`com.mojang.Minecraft`; both have precise policy identities. Fedora setup creates
only its finite attempt-owned standard Lunar autostart entry, refusing unsafe
or mismatching files; outer snapshot restoration removes it. Neither route
installs games or forces upgrades. Ubuntu resolves the stable
desktop alias within `Applications/Lunar Client-*.AppImage`, accepting newer supplied
versions. Its idempotent CLI integration and missing first-run configuration
handling prevent optional AppImageLauncher dialogs before sign-in. Normal vendor
auto-updates remain enabled; the wildcard accepts replacement Lunar versions.
Verify the supplied
[profiles and command ownership](E2E-Building-Blocks.md#lunar-client-preparation-and-observation-gate).

Game launch, running/absent status, policy denial and stop use commands and OS
interfaces. Flatpak status binds the stable app ID, instance and owner;
Ubuntu's native Lunar status binds the verified AppImageLauncher parent,
mounted executable and process start times. Stop exactly that observed instance,
then independently require absence. No game GUI, tray, accessibility tree,
screen-reader setting, window keyboard input, signed-out surface, vendor account,
Settings or gameplay check belongs to this case. Parent policy and real approval
continue through the product Application UI API. N remains the unrelated allowed
native fixture with its existing normal input/result.

| Step | Composition and required result |
| --- | --- |
| 1 — allowed control | P0 → enable limits and select 120 daily minutes → PARENT09 reads positive daily time and zero grant; both launchers Allowed. Switch to G → C(fresh). Independently observe the owned Lunar instance started at sign-in within 180 seconds, stop it and require absence. Launch each normal command once, independently require the expected running identity, stop each and require absence. |
| 2 — soft, no grant | G → P(retained) → FLOW03(Lunar,version pattern on Ubuntu or precise Flatpak identity on Fedora,Soft) and FLOW03(Minecraft,Soft). One saved-policy and balance read confirms both Soft and zero grant. G → C(retained). Invoke each same command once; require specific public policy denial and independent absence. FLOW08(N,usable); daily time keeps the desktop usable. |
| 3 — active time-only reboot | FLOW20(overlay,Jordan,Jamie,15,exclude,same child). Visit Parent read-only to establish the positive grant, return to Jordan and reboot through LIFE02. Jordan signs in first, without opening Parent or changing policy. Require Lunar absent, both same-command specific denials and independent absence, then usable N. Only afterward visit Parent read-only to confirm the original grant remains positive, then return to Jordan. |
| 4 — explicit soft permission | FLOW20(overlay,Jordan,Jamie,15,include,same child). Invoke both same normal commands; independently require their expected running identities. Stop them by command and require absence. No app-policy or allowance edit. |
| 5 — retained soft-app access | While step 4's game time is still running, FLOW20(overlay,Jordan,Jamie,15,exclude,same child) adds total time and keeps the game time left. Repeat step 3's read-only balance visits, reboot and child-first normal sign-in. Observe and stop the owned Lunar autostart instance and require absence before launching either normal command. Independently observe, stop and require absence of each normal launcher instance before revisiting Parent. |

Ubuntu denial is EACCES/EPERM for the exact original AppImage through
AppImageLauncher. Flatpak denial is its explicit administrator-policy message,
with a failing command result. Neither generic startup failure nor an absent
instance alone proves enforcement. Preserve the working Allowed/autostart and
explicit-soft-approval controls so missing inputs cannot masquerade as denial.

Before each reboot, read the fresh balances in the retained Parent window and
require more than 600 actual grant seconds at reboot for slow boot,
authentication and both launcher checks. After the child results, require a
positive one-time contribution and compare the full saved app policy. Match
versioned AppImageLauncher rows by their exact Lunar wildcard and policy so
regenerating a desktop ID preserves the comparison. Match the stable alias and
other apps by desktop ID. Verify the
original running deadline by comparing the displayed total across the reboot
using the elapsed read bounds and display precision. Daily use can consume part
of the elapsed time shown in that total. Proceed directly from step 4 to step 5
so the 15 minutes of game time cover both rounds of child checks. Leave Parent
closed until the child checks finish and keep the policy and grant untouched
throughout that interval. No private product probe, synthetic grant, mid-journey
clock change or service restart supplies acceptance. Reuse ordinary account
readiness, fresh credential proofs, watch and owned cleanup.

## Additional finite branch recipes

### App catalogue and matching

Every row starts in the selected child's App Limits and finishes by reading
saved rows and, when stated, using the app as the child.

| Case | Exact block/data expansion |
| --- | --- |
| 184 search-filters | PARENT10 exact-name query → PARENT11 precise plus Allowed → UI13/UI12 exact expected intersection of the real declared catalogue; clear query/restore filters and compare PARENT12 initial policies. Compose `onpc_app_rows::search` / `filter` / `read_rows` with caller-owned stages and `journey_blocks.filter_screens`; use `native_fixtures.catalogue_rows` for the exact expected set. The native profile is Jordan-bound (`existing` text/filter child bindings and `existing-parent-app-rows`); unprefixed rows target Riley. A fresh case plan owns its lifecycle, rather than inheriting `CatalogueJourney`. UI's `test_preview_smoke.py::test_catalogue_query_and_representative_filter_results` checks each query source, individual categories, empty sets and representative query/filter intersections, without multiplying independent choices. |
| 185 match-editor | FLOW16 gives Jordan 30 daily minutes. Read A's precise rule; PARENT13 → UI16 → PARENT15 saves `Applications/Exact*.AppImage`, then PARENT16 sets Hard Blocked. Save `/opt/onpc-test-fixtures/Rejected/*.AppImage` and observe the real broker's failed-save report; close it with `parent_reports.report_close` before comparing the exact confirmed wildcard and Hard Blocked access. Sign Parent out, enter Jordan's fresh desktop, then FLOW08 proves A's command launch denied with no window and N's unrelated command launch usable through Submit and normal closure. UI qualification owns the precise target/basename, empty/unrelated input, Cancel and Reset matrix, including exact explanations and unchanged values. |
| 186 match-reopen | FLOW16 gives Jordan 30 daily minutes. Save A's `Applications/Exact*.AppImage` and select Allowed; LIFE01 → PARENT02(Jordan) → PARENT12 verifies the exact remembered wildcard and Allowed access. Save S's precise `Applications/Versioned/Lunar Client-3.7.17.AppImage`; select Riley then Jordan and read S's suggested `Applications/Versioned/Lunar Client-*.AppImage`. Reselect precise, reopen Parent through LIFE01 and select Jordan, then read that suggested pattern again. Reselect precise before A's rejected `/opt/onpc-test-fixtures/Rejected/*.AppImage` Save. Close the report with `parent_reports.report_close`, compare A's original custom wildcard/Allowed and S's restored suggested pattern. Reselect S's precise rule before setting Soft Blocked; independently compare precise/Soft. Sign Parent out and enter Jordan fresh: FLOW08 proves S command denial with no window and A command launch, Submit/readback and normal closure. Redisplay records the current limitation, not desired new behavior. |
| 187 shared-launchers | Jordan's A and Alias share `Exact Fixture.AppImage`. FLOW16(30 daily minutes) → App Limits → read both initial Allowed rows. Save A Hard then Alias Allowed → read both choices → C → Alias grid launch denied. Return to the same Parent window → block Alias then allow A → read both choices → C → A grid launch denied. Return → allow Alias → read both choices and precise match rules → C → both usable and closed. Sign Jordan out between visits and preserve Parent's original session, window, selected child and settings. |
| 188 special-paths | FILE05 copies Jordan's H `Applications/Whitespace/Path With Spaces.AppImage` to adjacent `Copied Path With Spaces.AppImage` and C `Applications/Comma/Path,With,Commas.AppImage` to adjacent `Copied,Path,With,Commas.AppImage` while Allowed, using the qualified `native-space` and `native-comma` profiles. PARENT16(Hard for both) → C → FLOW08(originals and identical copies, denied), with distinct N usable. Repeat under Soft with no exception, then restore Allowed for guarded FILE05 cleanup. These supported path cases do not assert universal copied-program control. |
| 189 pattern-files | Save `Applications/Versioned/Lunar Client-*.AppImage` for S's current `3.7.17` executable. The existing same-directory nonmatch is `PrismLauncher.AppImage`. FILE05's separate `native-version-next` / `native-version-nonmatch` additions copy the verified root-level `LunarClient-3.8.0.AppImage` source and existing nonmatch to `Versioned/Lunar Client-3.8.0.AppImage` and `Versioned/NewPrismLauncher.AppImage`; FLOW08 matching denied and existing nonmatch usable. Allow the declared 60-second refresh interval through guarded TIME03 before the new nonmatch's single launch. APP02 observes that launch's actual result; an absent window before launch is not refresh readiness. A failed uncertain launch is not retried as if it never happened. A pattern unable to preserve existing nonmatches must report failure and retain the previous rule. |

No screenshot geometry or file/process introspection supplies an app result.
FIX06 verifies reusable baseline sources; FIX04 transfers attempt inputs only.
At the declared journey checkpoints, FILE05
performs copies/renames and LIFE04 performs package changes through shared
commands; Parent's UI performs rule changes. Supported asset identities and normal
launch commands must be specified before implementation; absent assets or
inaccessible required public observations leave the consumer pending.

### Soft-app time ends with total time left

FLOW18 approves 8 minutes with soft apps on a 10-minute daily allowance. The
Parent balance read after the approval must show a total at least four minutes
beyond soft-app time. The child then signs in fresh and opens S. FLOW18 ends at
the child countdown, which counts soft-app time: about 8 minutes less the time
since approval, at least three minutes, and at least four minutes below the
total. The consumer observes the lock at the soft-app end from that desktop
before its declared path ([E2E-038](#e2e-038)). No allowance edit, top-up or
policy save may manufacture that state; an infeasible profile stays
unqualified.

The already-open hard-blocked-app preservation branch of approval has no
declared reproducible customer setup in this catalogue. Retain its exact
engineering obligation; do not secretly open a blocked process, alter policy
outside Parent, or count soft-app preservation as that branch.

Case 139 saves daily allowance 4 minutes and H Hard Blocked before removal.
After reinstall, read the retained 4-minute allowance, H rule and zero grant
before editing. Reapply by changing the enabled allowance to 5 and H from
Always Allowed to Hard Blocked, observing both saves. Selecting an already-set
toggle without a change cannot demonstrate reapplication.

### Pending approval and account changes

FLOW17 is qualified separately for each route. Lock, Switch User and sign-out
use the shared system helpers with explicit source-session checks; app close
requires a real supported way to close the requesting app while the
system prompt remains open. Escape on the system prompt merely cancels
authentication and does not qualify app-close or session-leave.

Use shared lock/switch/sign-out commands even when an approval modal is open;
accessibility of Shell menus is not a gate. If the supported system route itself
is unavailable, retain the case pending with that blocker. Do not replace app
Close/Cancel, natural expiry or normal sign-out with a signal, forced termination
or private callback. On return, inspect the original balance and
restriction before new approval, and require a new system prompt.

After any completed request and its cleanup, a later request may begin immediately
and must obtain a new selected-parent prompt and real authentication. Request-error
review/decline requires a genuine public prerequisite; no
repeat-request refusal is available. Reallocated component sending checks use
their existing request preview independently of those installed gaps.

Accounts in cases 180–182 are disposable spare accounts, prepared independently
for each journey; case 180 shares its preparation across both screens.
Shared account operations validate administrator authority through AUTH04.
The ordinary two-child baseline is protected. Implement the shared finite
profiles, then independently prepare and read them in each complete attempt:
two eligible registered spares for 180 and
one for 181, with the same guarded Parent/station bindings. Recipe role names
Jordan/Riley identify those disposable inputs, never permission to delete the
baseline accounts. `SpareChildrenFixture(count=2)` supplies case 180's profile;
`count=1` exposes the independent one-spare preparation for case 181. Preparation
and both public eligible-set/fallback results are accepted in case 180 on
Fedora 44. Case 181 independently passed its one-spare preparation, removal and
same-window automatic empty result on Fedora 44.
An engineering empty-list mutation cannot replace either customer setup.
Case 182 independently prepares and reads the registered spare Sam
administrator before its role change, without a separate fixture qualification;
retain Jamie and the last-administrator/station protections.
Remove only signed-out spare children, retaining an administrator to finish the
journey. For 180, Jordan and Riley are the only eligible children. Save Jordan's
daily allowance as 30 minutes and Riley's as 15 minutes through Parent. Save
distinct request choices through the public form: Jordan Custom 1.25 minutes,
soft apps excluded; Riley Custom 2.5 minutes, soft apps included. Read back each
child's saved values, then leave Parent selecting Jordan and let the station
remember Jordan before exiting it normally. Keep Parent open and Jordan logged
out; remove Jordan once through ACCOUNT02. Require automatic Parent selection
of Riley and Riley's saved 15-minute allowance/settings before any edit. Reopen
the station and independently require Riley selected with Custom 2.5 and soft
apps included before editing or requesting. Jordan's 30-minute allowance or
request choices must not leak into either result. No reset or second removal
separates the checks. For 182, both station and overlay remember Sam before
ACCOUNT02 changes Sam to standard. Reopen both forms and independently require
Sam excluded and the first currently eligible parent automatically selected
before any edit or manual selection, following the
[selector-state rule](../SystemDesign/Frontends.md#request-selector-state).
Require the complete offered set to match the independent OS eligibility read;
Jamie remains eligible but need not be first (Casey precedes Jamie in this fixture).
Case 181 independently prepares only spare Jordan, observes that
exact eligible set and initial settings in Parent, and removes the signed-out
spare once while retaining the administrator and the same Parent window.
Without reopening, refreshing or activating the picker, require automatic
empty choices/selection, the disabled picker's `(None)` label and the
no-eligible-child explanation. No request form or allowance edit is needed.

### Feedback local values

Cases 152–155 run without external submission. Public state or validation
messages must establish the result; a private draft, DOM, transport payload or
collector read is never substituted.

Attachment inputs use the shared
[explicit-path handoff](E2E-Building-Blocks.md#attachment-chooser-handoff)
with prepared finite file batches and independent app results. For diagnostic
export, prepare exact destination permissions through shared commands and
supply the fixed path to `exportLogs`. Inspect the saved archive through
FILE08's bounded reader, then independently reread the feedback draft.

| Owner | Complete finite data and checks |
| --- | --- |
| 152 formatting/draft | `body-smoke`: ordinary text, bold first word, emoji; public range attributes and exact text. Include one file and reply address for preservation and app-exit reset. UI owns heading, all inline formats, numbered/bulleted list, quote, code, link, clear/reapply and undo/redo through the same `onpc_format` composites and public semantic readers. |
| 153 text/email | Empty-send rejection followed by authored body/reply retained through normal dialog reopening, permitting the parent to continue preparing the report. UI owns empty/whitespace/valid body, reply variants, 5000/5001 UTF-16 ASCII and emoji, hidden controls and excessive formatting, including invalid-send preservation. |
| 154 attachments | Submit the declared two-file batch, read accepted names and sizes and remove the unwanted file. The shared tests cover preservation after an empty selection, five/six files, 5 MiB/5 MiB+1 per file, no-diagnostics 8 MiB/8 MiB+1 total, atomic rejection and names 180/181/hidden characters. Empty filename remains engineering validation. |
| UI original file change | Attach the shared 26-byte text file by path. Change the original to 34 bytes and confirm the original attachment size. Remove and re-add it and read the new size. Byte immutability beyond public metadata remains transport coverage. |
| 155 diagnostic ZIP | Open Feedback through FEED01 and observe finished collection and the available Download control. Exercise invalid-path refusal and unwritable-destination failure, then recover through FEED08. Bind FILE08 to the exact newly saved ZIP and inspect its system information and component folders and contents. Independently reobserve the preserved draft in the same dialog. |
| 155 privacy | FEED05 reads what is sent, optional logs/files/email and retention disclosure. Review exported synthetic data for forbidden personal values. Absence in one archive is not a proof of every producer's sanitization; all privacy, date-retention and byte bounds keep their engineering tests. |

Formatting complexity and hidden-character sets require fixed reviewed input
fixtures; no random text, unbounded payload or screenshot-only validation.
The exact total including diagnostics is tested only when its size is publicly
available; otherwise the deterministic no-diagnostics 8 MiB boundary supplies
the customer case and combined-byte limits remain engineering qualification.
Removing diagnostics and adding them again uses UI17 → FEED09 → FEED03.
Kiosk has no chooser/download/preview route; its in-app Privacy remains readable.

### Sending, background completion and report exits

Routine sending follows the developer's
[component allocation](UI-and-E2E-Coverage.md#feedback-sending-allocation).
Reuse the existing Parent/request previews' fake HTTP sessions; the actual
editor, encoder, retry controller and result handlers run, while no message
contacts the real service or an inbox. No recipient profile, inbox access or
external-send authorization is required. Real sending is separate optional
integration work, never routine E2E acceptance. A fake response proves app
behavior under that response, not live service acceptance or email delivery.
One action is issued once; uncertain input is never replayed.

For Parent feedback or a Parent error report with an empty reply address,
FEED11 first opens the anonymous-send confirmation. Explicitly choose Send
Anonymously once before expecting sending, retry or an app success result. The
initial Send alone creates no submission; Add Email Address returns without
sending. A nonempty valid reply address, child-overlay report or kiosk report
uses direct Send. This required confirmation is part of the same
component submission, not a second Send or permission to repeat one.

Read the owned confirmation and explicitly dismiss it; no fixed inspection
wait is required. Preserve the original report exit as pending before dismissal
and independently observe its destination afterwards. Exact confirmation wording
and local dialog lifetime checks remain with the shared feedback UI owner.

Review the exact current body, reply address and attachments before Send.
Reuse Privacy evidence for the unchanged reviewed profile and qualified surface;
do not reopen the disclosure in every send, retry or exit qualification. Case
156 retains the ordinary-feedback disclosure visit; the station without-logs UI check retains
its component request-surface disclosure result. Genuine installed request-error
Privacy bindings remain unqualified after retirement of cases 176/178. A changed
disclosure or surface binding still needs its affected qualification. Reusing
Privacy evidence never substitutes for the current draft or another case's
send result. Fake-sender checks need no external submission permission.

Before Send, ready the retry/status observer and the test-local response/release
controls in the existing preview. The original submission's retry
deadline must cover the declared Close, stay/Stop or reconnection sequence with
margin. Leave a report open when testing retry/reconnection; when testing Stop,
independently observe its retry state before activating Stop sending and close
once and observing actual dialog closure and the recorded exit callback. A terminal
send failure or lost report cannot stand in for that result. These functional
observations retain finite host UI timeouts without extending the product retry
window or issuing another Send. Timing arithmetic stays in the existing
deterministic transport tests; no production clock or sender is replaced in an
installed customer journey.

| Case | Exact branch after preparation and one Send |
| --- | --- |
| 156 ordinary success | Leave the optional reply address empty and explicitly confirm Send Anonymously. FEED09(success and owned confirmation without reply follow-up) → FEED14(manual dismissal) → FEED01 → FEED03(cleared). |
| 157 retry/background | Fake retryable response → actual retry → close ordinary feedback while Parent stays alive → release fake success for the same frozen submission. Require no unsolicited window, reopen and verify cleared draft; if still sending, await result, dismiss thanks and reopen. No second Send or elapsed-time inference. |
| 216 app-exit | Fake retryable response → actual retry → close feedback → exit Parent. Relaunch the preview normally and require reset draft with no resumed outbox or retry from the exited process. No live-service delivery claim. |
| 218 overlay-stop / 219 kiosk-stop | Fake retryable response → actual retry and explicit Stop action → activate Stop once → require dialog closure, stopped pending retries and the recorded close-overlay/sign-out callback. No warning/stay dialog, installed request-error trigger, Internet isolation or installed destination credit. |
| 220 overlay-success / 221 kiosk-success | Fake success → actual owned thanks while original report-exit callback remains pending → manual dismissal → report closed and callback recorded once. Case 220 uses the synthetic reply address and observes the follow-up note. No real desktop/GDM or service-acceptance credit. |

The [documented Stop action](../SystemDesign/Logging-and-Feedback.md#feedback-and-diagnostic-export)
matches `FeedbackDialog._hide_draft`: closing a busy error report directly stops
pending retries and ends that report. Cases 218/219 test that action. They do not
require an additional warning or a stay-open choice. Ordinary Parent feedback
has a different Close lifetime: case 157 requires its retry to continue while
Parent stays running. Public failure-trigger and sending-authorization gates
remain prerequisites only for their distinct installed or optional real-send
owners; they do not gate routine component sending. This reconciliation
qualifies no pending operation.

### Natural calendar windows

Calendar cases run on an independently prepared computer in its declared
timezone during a real eligible window. TIME05 only reads the clock. Scheduling
waits happen before the case starts; no artificial clock or saved-usage change
is allowed during the customer journey. The developer authorizes pre-test guest
clock preparation for these calendar cases as described below.
Every case has a 3600-second execution bound. Calendar work is the fixed final
preparation; it does not select whichever case happens to fit today's date.
Prepare separate eligible windows in the selected case order. Independent cases cannot reuse
an earlier case's state. Each seasonal case prepares both children before the
same offset change and observes both within that one attempt; it does not
schedule separate grant journeys at the same transition.

For cases **196, 197, 198, 200, 203 and 274–276**, the developer explicitly authorized a
preset guest clock instead of waiting for the host's calendar window. After the
restored guest's normal setup and before any parent/child input, the shared
[`calendar_fixture.preset_ordinary_midnight`](../../tests/e2e/calendar_fixture.py)
disables network time synchronization through `timedatectl` and sets the clock
on the next future ordinary day in the unchanged timezone. Cases 196 and 197
start at 23:48 and 23:45, respectively. Case 196 requires seven minutes at
allowance readback to finish the initial child session and exhausted-balance
checks. Case 197 requires ten minutes at allowance readback, eight minutes at
approval and five minutes at the initial countdown. Case 198 starts at 23:42,
leaving eight minutes for setup before the fixed-grant approval window opens.
Cases 274–276 start at 23:30. Cases 200 and 203 use the same module's
`preset_spring_forward` and `preset_fall_back` to start twenty elapsed minutes
before the next matching one-hour offset change more than an hour away. The
unchanged timezone, transition and 23- or 25-hour day length are read back
independently.
Declare and independently read back that date/window. Make no further clock adjustments:
each case must cross its real calendar boundary at normal speed and retain
its own elapsed-use, deadline, access and denial assertions. Case 196 must
consume the actual minute, reach zero and lock naturally, then regain daily
time and usable original work after midnight; case 197 must expire naturally
at midnight without renewed access.
Keep clock-discontinuity checks and all public result assertions. Owned snapshot
restoration removes the preparation; neither saved usage nor product state is
edited. Preparation alone supplies no calendar case with acceptance credit.

Prepare identities, policies, assets, clock observations and both return routes
before approaching the scheduled boundary. For the paired seasonal cases,
finish Jordan's Rest-of-the-day approval first. Wait at the greeter until two
and a half minutes before the eligible interval, then prepare Riley's request
in a fresh kiosk session. Observe the ready request and independently confirm
the clock is in the eligible interval before opening authentication. Keep the
required margin for both pre-change public observations. Post-change readback
and eventual denial use their functional budgets
while retaining the original UTC deadlines and the one-hour case bound.

| Cases | Window and expected public comparison |
| --- | --- |
| 196 daily-reset | Start before ordinary local midnight. Exhaust one minute naturally with no grant, read D=0, cross midnight and read the renewed daily allowance. Correct-password child entry works again. No full-day wait. |
| 197 rest-of-day | Request shortly before ordinary midnight and observe grant expiry and time refusal there. |
| 198 fixed-grant | Set zero daily allowance and wait in the Parent desktop until ten minutes before ordinary midnight. Enter the station, read the estimate for a 1200-second request, and start approval in that fresh station session. Complete approval with at least five minutes left for child entry; require the first usable child/countdown witness at least two minutes before midnight. Read again near two minutes before and promptly after midnight, retain original submitted work and continued usable access, then observe natural lock and correct-password time refusal at the original elapsed deadline. No restart or extra time is granted by midnight. |
| 200 spring-forward / 203 fall-back paired-grants | Use Jordan with Rest of the day and Riley with a fixed 10-minute grant, both with zero daily allowance. Approve both before the actual offset change; Riley's approval must be within five minutes before it so the grant spans the jump and expires within the attempt. Record each child's public remaining time, request estimate and usable access before the change. After the change, read each child's remaining time and confirm usable access while positive. Jordan's grant targets the next local midnight, including the timezone's 23/25-hour day arithmetic; Riley's grant retains its original elapsed deadline without an added or lost hour. Both balances decrease only by actual elapsed time within declared display precision. At Riley's original deadline, observe natural lock and correct-password time refusal with zero remaining grant, then revisit Jordan and verify positive remaining time and continued usable access. No full-day wait or midnight renewal claim. |
| 40 / 43 replacement | Independently covers replacing a fixed grant extending past midnight with Rest of the day on both request surfaces. It does not need a calendar-window wait. |

A prepared calendar profile declares the actual date, timezone, transition
window and expected displayed intervals before execution. Missing window or
public precision is a gate, not permission to sample another day and call it
the same case. Detailed timezone arithmetic and malformed timestamps retain
their fast technical coverage.

The [production clock binding](../SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities)
now resolves the system timezone's transition rules. Both cases retain the
actual-local-midnight expectation and independent fixed-grant comparison;
an injected test timezone supplies no installed acceptance. Cases 200/203 sample
Jordan first before the transition, then Riley, cross with Riley active,
read Riley then Jordan afterward, and return to Riley for natural expiry.
One-second numeric countdown values are bracketed by guest monotonic clock
reads with a two-second tick margin; request estimates allow their declared
precision of at most sixty seconds. Both pre-transition approvals retain their
original UTC deadline comparisons. Jordan's final usable work follows Riley's
zero-grant readback and correct-password time refusal.

### E2E-053

Case **254**, variant `latest-install` (`history=latest-install`), implements the
continuous [Chinese kiosk lifecycle](#chinese-kiosk-language-lifecycle)
below through `chinese_lifecycle.PLAN` and `onpc_chinese_lifecycle::run`.
It starts product-free on Ubuntu 26.04 or Fedora Workstation 44, using the same
journey and all declared assertions. The shared native package helper selects
APT/DEB or DNF/RPM for the selected distribution.
After the untouched chooser/form observations, cancel the station normally,
enable Jordan with zero daily time through Parent, and return before saving
Chinese. After each real approval, independently read positive granted time
bounded by that request's public estimate and unchanged saved allowance/app rows
in Parent; sign out normally before the next kiosk entry. Checked Chinese is read
through public Preferences on both entries. On the second entry, select Request
time before reading the persisted Chinese form because a remaining grant can
open the station on Approved time. No extra reboot is performed.

### Chinese kiosk language lifecycle

One continuous latest-install case preserves the three first-presentation,
authentication and reentry symptoms below. Independent multilingual histories
belong to the [acceptance decomposition](#personal-language-acceptance-decomposition).
The complete case is qualified on Ubuntu 26.04; Fedora 44 remains unqualified
until that same installed journey passes. Scope metadata grants no acceptance.

Use the [current-package installation binding](E2E-Building-Blocks.md#customer-package-install-composition)
and LIFE02 for one fresh latest-source installation and one reboot, without
an older package or upgrade. Shared Chinese setup and authentication bindings
belong to the [catalogue](E2E-Building-Blocks.md#chinese-language-preparation-and-desktop-language-setup).
Partial first-presentation or two-prompt qualification does not establish the
complete history.

`ChineseCurrentInstallJourney` in
[chinese_current_install.py](../../tests/e2e/chinese_current_install.py) supplies
the fresh-install sequence through the initial form, using
`ChinesePresentationMixin` and shared renewal/notice/form operations.
Initial observations precede generic chooser setup; Cancel exposes the Chinese
form without saving a preference.

After Parent setup, `kiosk-language-jordan-jamie-chinese` binds Jordan's
already Chinese form, exact offered approvers and Jamie's selected result.
`request_flow.chinese_request` / `onpc_request_flow::prepare_chinese` and
`kiosk_approved_flow.chinese_approval` /
`onpc_request_flow::approve_chinese` supply the fixed Chinese request/challenge.
The separate native-auth qualifier uses English input before explicitly saving
Chinese; that qualifier's preparation cannot replace this case's untouched
first-presentation assertions.

Finite inputs: selected child Jordan; approver Jamie; child desktop locale
`zh_CN.UTF-8`; product language `zh-Hans`; Jamie and kiosk station desktop
language English; two ordinary 75-second, soft-app-included requests. Jordan
must be the independently observed default selected child on the first kiosk
entry, with no saved product language preference. Use one latest verified
current-source package asset; if that input or the real reboot-required result is
unavailable, retain the gate rather than inject state. Chinese system locale,
translation and font assets are installed by `tools/prepare-vm` and only
verified by the attempt under the
[language preparation contract](E2E-Building-Blocks.md#chinese-language-preparation-and-desktop-language-setup).

| Phase | Shared composition and independent public result |
| --- | --- |
| Declared setup | Start from the product-free baseline with independently verified Chinese locale/authentication assets and one verified current-package transfer/readback. Use DESK13(Jordan, `zh_CN.UTF-8`) for the account setting, then explicit session renewal and fresh child entry to confirm that locale before product installation. Shell translation and font rendering are outside acceptance. Keep Jamie/station English and Jordan's product language unset. No older product is installed, and no private preference writes or synthetic grants are used. |
| Install latest, no reboot | From the declared administrator session, LIFE04 installs the latest verified current-source package once. Independently require successful completion, the expected installed version, the final reboot notice and unchanged boot. Do not reboot before the tested kiosk entry or replace this installation with an app snapshot. Navigate through the shared greeter/kiosk entry blocks and independently require Jordan as the default selected child. On the very first presentation, require the reboot-required prompt's message and buttons in Simplified Chinese, with no English first-run language dialog displacing it. Observe this before any automatic language-setup handler or Parent policy setup acts. |
| Reboot and first kiosk presentation | Exit through the public prompt/session flow and perform LIFE02 in the same attempt. Independently confirm a changed boot and fresh usable greeter. Use existing public Parent policy blocks for any required request eligibility after this reboot, leaving Jordan's personal language unset. Reacquire fresh kiosk observations. Before saving any product language for Jordan, require Jordan still selected, the first-run language preference dialog already Chinese, Chinese selected by default, and the underlying kiosk/request surface Chinese from its first usable presentation. Compare bounded representative headings, child/approver/duration/Request labels and dialog actions against independently specified Chinese expectations. A later language switch cannot repair an English initial presentation. |
| Save Chinese and approve | Use the shared public chooser operations to select/save `zh-Hans` and independently observe completion. Set/read the ordinary Jamie/Jordan/75-second/soft-included request through REQUEST04/05/06, then REQUEST09. AUTH01 must observe both the product-owned Chinese request context and the real MATE agent's Chinese Authenticate/Cancel buttons and system-owned explanatory/password text. Use the qualified Chinese provider binding and unchanged secret-safe AUTH02 route for a real approval; independently require the Chinese granted result and ordinary automatic exit/access result. |
| Fresh kiosk re-entry and approve again | Leave the approved destination through the declared shared session route and enter a new kiosk session, without another reboot or changing the station/administrator language. Reacquire fresh ownership/control observations; require Jordan, persisted Chinese preference, Chinese form and no first-run chooser. Submit the same finite request again. Independently require the new native PolicyKit prompt's buttons, system-owned text and product message all Chinese before credential input, then real AUTH02 approval and the ordinary translated result/exit. The first prompt alone does not cover this regression. |

Record first-presentation and both native-prompt observations separately. Use
public IDs for owned controls and the scoped qualified native provider adapter
for PolicyKit. Observe native translations directly, including text the product
does not control; locale environment readback, a mocked agent or product message
alone is insufficient. Do not patch the dialog, rewrite system strings or read
password content. Generic `complete_language_setup` must not dismiss/save the
chooser before the initial-language assertions. Preserve the shared request,
authorization and policy results, ordinary owned cleanup and the uninterrupted
latest installation → Chinese pre-reboot prompt → reboot → first kiosk → approval
→ fresh kiosk → approval history.

### Personal-language acceptance decomposition

Language acceptance consists of independent complete histories, each with its
own continuous attempt and public outcomes:

| Scope | Owning recipe |
| --- | --- |
| Representative installed default/native names, Cancel/reopen and checked translated text | E2E-054; LANG01 / UI owns full chooser matrices; untouched Chinese first presentation belongs to E2E-053 |
| Administrator/two-child choices, account/approver changes, shared form state, relaunch/session renewal and offline packaged German/CJK/Hebrew | E2E-054 |
| Exact mixed-script ordinary feedback draft and enabled policy across English/Hebrew/English | E2E-055 |
| Translated overlay approval and original-activity return | Overlay language presentation |
| Selected-child kiosk language/approver isolation | Kiosk language presentation |
| Panel language/time refresh and natural expiry without reset or grants | Panel language and expiry |
| Latest-package install, Chinese pre-reboot prompt, one reboot, untouched Chinese chooser/form and two real approvals across fresh sessions | E2E-053 |

Every scenario retains unchanged account/application names, numeric values,
synthetic content, selections and policy/time comparisons where relevant.
Distinct chooser Save/Cancel and validation outcomes remain with
[UI coverage](UI-and-E2E-Coverage.md); that allocation does not replace the
representative installed Hebrew logical-text and functional checks. The developer's
2026-10-05 decision removes visual inspection for this and all future tasks;
apply the [presentation acceptance rule](../Mandates/UI-Automation-Mandate.MD#input-and-independent-results).
Host UI checks also follow the result-oriented scope. Public text cannot claim
pixel rendering, glyph order, clipping, font legibility or visual alignment.
Missing required public text or identity observations remain gates. Focus proofs
remain input guards only; keyboard traversal is not a separate language outcome.

### E2E-054

Personal-language persistence.

One complete case: Jamie product language `zh-Hans`, Jordan `de`, Riley
`he`; all three desktop languages and the station remain English. Through
public Parent setup, give each child a 60-minute daily allowance with zero grant
and capture its app-policy rows. Record exact initial values before each child
session; compare active time using declared monotonic elapsed bounds.

Observe representative untouched English default/native names before saving
choices. Save Jamie's Chinese in Parent, select Riley then Jordan and
independently require Chinese management text and the selected account's policy.
Read the checked Chinese choice after reopening Parent and at the final visit.
Use public child/station Preferences for Jordan German and Riley Hebrew.
For one declared candidate change (Riley Hebrew → German), Cancel and reopen
to require Hebrew. Switch kiosk Jordan → Riley → Jordan and change Jordan's
approver from Jamie to Casey and back. The form follows the selected child.
Keep duration 75 seconds and soft apps included; compare accounts/numbers
without submitting. Riley's overlay and kiosk must show the same saved Hebrew.

Use InternetIsolation before the multilingual changes/readbacks and independently
confirm isolation. Close/relaunch Parent and Riley's overlay, exit/re-enter kiosk,
and renew Riley's desktop session through public qualified routes. Require
persisted choices, representative German/CJK/Hebrew customer text and no
repeated first-run chooser without downloads. Restore Internet through its
shared owner after rereading Riley's offline policy, then independently read
both children's public policy and app values.

E2E-054 `account-offline`, case 255, binds this complete history in
`tests/e2e/language_persistence.py`. The earlier history passed on Ubuntu 26.04.
Both policy captures use a 2400-second
monotonic history bound, with two seconds of public refresh/formatter tolerance.
Read full policy at the initial and Chinese language captures, on returning to
Riley offline and for both children after reconnection. Use the scoped child
selection and persisted chooser read when relaunching Parent.
App IDs and rules remain exact across languages. App names follow the parent's
language under [ONPC-CORE-APPS-002](../Specification.md): capture each child's
Chinese names at its first Chinese readback and require those exact names on
subsequent Chinese readbacks; English readbacks retain the English capture.
The overlay retains its independent Casey approver while the station retains
Jamie. German/Hebrew forms retain Custom `1.25`, 75 seconds and included soft apps.
The
[language catalogue](E2E-Building-Blocks.md#personal-language-selection)
owns shared binding qualification.

### E2E-055

One complete Parent English → Hebrew → English history on Ubuntu 26.04 or
Fedora Workstation 44 for Jamie, selecting Riley with its recorded 60-minute
allowance, zero grant and captured app rules. Both distributions use the same
installed journey, public operations and assertions.
At each language, use representative translated management/feedback context to
continue the same work and independently compare the exact mixed Hebrew/Latin
draft and child policy. Stable IDs and accessibility observations identify safe
inputs; label completeness and inherited-dialog translation matrices belong to
shared UI tests. This is a saved-work history across language changes.

Use exact body `שלום Alex 75` and reply `rtl-check@example.invalid`.
After entry, close the dialog normally, change language through Preferences and
reopen; compare retained body/reply before new input. Preserve account names,
app identities and numeric policy at each functional result boundary, and compare
app names within each language as described below. No Send or
external-link action. Public dialog reopening must preserve the actual draft;
host fixtures or privately restored content cannot replace this history.

E2E-055 `parent-hebrew`, case 256, binds the complete finite history in
`tests/e2e/parent_presentation.py` and `onpc_parent_presentation::run`.
One original English policy capture precedes draft entry. Save Hebrew and later
English once each; use the current-language readback before reopening feedback
and comparing the retained draft and final policy/name/numeric balances. About
is a supporting information visit; no chooser Cancel or duplicate read matrix
is required by this customer history.
Every feedback read compares the immutable original `synthetic-rtl` capture
before any later input. Account names, app identities and rules remain exact
against the original English policy. App names follow desktop-entry translations
as required by [ONPC-CORE-APPS-002](../Specification.md#application-access):
capture Hebrew names at the first Hebrew policy read and compare them exactly
at the Hebrew final read; both English return reads compare names against the
original English capture. Policy reads use a 600-second monotonic history bound
and two-second refresh/formatter tolerance; the entire case deadline is 900 seconds.

### E2E-059

Overlay language presentation is case **260**, `overlay-hebrew`, implemented by
`overlay_presentation.PLAN` / `OverlayLanguageHistoryJourney` and
`onpc_request_flow::overlay_language_history`. The complete history has a
900-second deadline. Check the request form's total-time estimate before
approval. After approval the panel shows the time until the game-time lock.
Compare its canonical seconds with the requested 75 seconds and the elapsed
time since the pre-approval read. After English restoration, compare with the
first game-time sample adjusted for elapsed time. Allow two seconds of panel
refresh latency.

One complete Riley overlay English → Hebrew → English saved-work history,
with Jamie selected, 75 seconds and soft apps included. Capture the native
activity and synthetic content through the existing approval/return binding.
Use representative translated request context to continue the request and
independently compare unchanged account identities, the 75-second custom request,
included soft apps and original activity content across public language changes.
Use representative request text in Hebrew and restored English; full dialog/label
matrices remain UI-owned. Repeated About and error-report tours are removed.
The exact mixed-script ordinary feedback draft history remains in E2E-055;
error-report closure ends its draft under the
[specification](../Specification.md#feedback-and-error-reports).
While Hebrew is selected, perform one genuine 75-second soft-included approval.
The desktop/native Shell agent remains English; the product request/result is
Hebrew. Require correct recipient/secret guards, ordinary translated success,
return to the same usable activity with unchanged content and the expected
game-time increment. Reopen the overlay once, restore English and independently
compare the original request choices and representative English text before
normal Cancel return to that same activity. Compare remaining time against the
approved deadline and actual elapsed use; language restoration must not reset
time. This completes English → Hebrew → English without saving Hebrew again or
repeating request preparation. Do not send feedback.

### Kiosk language presentation

`E2E-060/kiosk-hebrew` (case 261) binds this recipe to
`kiosk_presentation.PLAN` and `onpc_request_flow::kiosk_language_history`.

One complete restricted kiosk English → Hebrew → English history for Riley,
Jamie, 75 seconds and soft apps included, with English station desktop.
In Hebrew, change approver Jamie → Casey once while requiring Riley's checked
language and translated request text to remain unchanged. Keep Riley, the custom
75-second duration and included soft apps fixed; the declared approver is the only
changed request field. Restore English through public Preferences with Casey
still selected and compare Riley's unchanged duration and soft-app choice.

Require representative installed Hebrew and restored English request context,
literal account names, request numbers and station restrictions. Stable IDs and
matching accessible observations remain input guards; complete label/dialog
matrices stay in UI tests. Repeated About and error-report tours are removed;
E2E-055 retains its exact mixed-script ordinary feedback draft history.
Error-report drafts end on closure under the
[specification](../Specification.md#feedback-and-error-reports).
No external-link activation. Ordinary translated kiosk approvals remain in
E2E-053's continuous Chinese case.

### Panel language and expiry

Case **262**, `E2E-061/panel-expiry`, binds this recipe through
`panel_expiry.PLAN` / `PanelExpiryJourney` and
`onpc_request_flow::panel_language_expiry`. The catalogue records its
[complete accepted scope](E2E-Building-Blocks.md#complete-panel-language-and-expiry-history).

One uninterrupted Riley child history with an initial 10-minute daily-only
allowance, zero grant and recorded app-policy rows. Use the declared native
activity, capturing its synthetic content. Change English → Hebrew → English
through overlay Preferences. After each language save, close the overlay and
independently observe refreshed remaining-time language, elapsed time and the
same usable activity on that child desktop. The next Preferences visit performs
the next language change; omit the extra unchanged reopen and manual lock/unlock.
E2E-011/022 retain their session-resume and lifecycle results. Tooltip/menu content
and each label combination are child UI obligations.

Use representative Hebrew and restored English time/request context to continue
the activity. Compare public time with actual elapsed
bounds at each transition; choices cannot reset time, grant extra access or
alter saved policy. Observe genuine minute and final-second progression through
TIME02, then use the activity until natural TIME04 expiry. Require the lock to
own harmless normal input and desktop access to end; manual locking cannot
substitute. Declare exact sample windows/tolerances in the finite case plan
before execution; missed windows fail rather than restoring or resetting time.
The case bounds each language transition by 180 seconds and compares canonical
seconds against controller-bracketed elapsed time with two seconds of tick
tolerance. At most nine minute edges, each within 90 seconds, reach `00:01`;
the final-second transition has 90 seconds, followed by two independent
15-second progression windows, each with two seconds of tolerance. App activity
continues between minute samples. Natural expiry retains the final displayed
upper bound plus 15 seconds. The complete attempt has a 1,200-second deadline.
After the same-lock input check, return normally to Jamie and independently
compare the original saved policy/app rules and exact zero daily/grant balances.

The [complete family review](UI-and-E2E-Coverage.md#complete-scenario-family-review)
records the customer outcome and allocation decision for every registered,
pending, retired and future-language family. This recipe document owns its
finite compositions; shared UI owns local control matrices.

### E2E-056

Case **257**, variant `parent` (`surface=parent`), is one continuous English
fresh-install history on Ubuntu 26.04 or Fedora Workstation 44.
LIFE07's three-surface
qualification supplies shared operations, not this Parent reboot result.
`fresh_parent_restart.PLAN` composes `package_installation`, public restart
reads/actions and `prefixed_stages('return', fresh_desktop('parent'))` through
`record_package_journey` and `onpc_customer_reboot::run_parent_notice`.

| Phase | Finite actions and independent results |
| --- | --- |
| Actual installation | Start from the product-free baseline of the selected supported distribution, authenticate Jamie graphically and install the verified current-source package once through LIFE04's shared native package helper. Read successful completion and the final reboot notice separately. On Fedora, require the notice as the final nonempty product-scriptlet line; DNF's own framing may follow. Retain this boot; no upgrade, app snapshot, private marker or injected error supplies the history. |
| Parent before reboot | Launch installed Parent directly. Require one owned modal before management or language setup, with `Restart the computer for Oh No! Parent Control to work properly.`, `Close` and `Reboot now`. Activate Close once; observe the administrator desktop, no Parent management and unchanged boot. Reopen directly and independently read the same owned modal and exact instructions on that boot. |
| Reboot and usability | Activate the Parent modal's Reboot now once through normal system authorization. Require a changed boot digest and fresh usable GDM before new graphical administrator authentication. Launch fresh Parent, finish ordinary English language setup if needed, and require an available child selector with no restart modal. No command-reboot fallback, uncertain-input replay or policy setup precedes the notice. |

Use the common 45-second public-result waits and the shared 330-second boot-change
deadline within the 1800-second case budget. Require all seven declared assertions,
worker-title reconciliation, collection, worker shutdown, owned cleanup, baseline
restoration and preservation. The command-reboot continuity regression remains
`check_e2e_customer_reboot`; Child App and kiosk are cases 258–259 below.

### E2E-057

Case **258**, variant `child` (`surface=child`), is one continuous English
fresh-install Child App history on Ubuntu 26.04 or Fedora Workstation 44.
`fresh_child_restart.PLAN` composes LIFE04's
`package_installation`, LIFE07's shared `restart_reentry('overlay')`, fresh
desktop challenges and public postboot setup through `record_package_journey`
and `onpc_customer_reboot::run_child_notice`.

| Phase | Finite actions and independent results |
| --- | --- |
| Actual installation | Start product-free on the selected supported distribution, authenticate Jamie graphically, install the verified current-source package once through the shared native package helper and read completion/final reboot notice. On Fedora, require the notice as the final nonempty product-scriptlet line; DNF's own framing may follow. Preserve the installation boot. |
| Child App before reboot | Sign Jamie out and authenticate Riley into the ordinary desktop through the installed GDM route. Keep controls disabled; launch `oh-no-parent-control-child` directly without requiring a panel. Read one owned modal before language setup or a usable request: `Restart the computer for Oh No! Parent Control to work properly.`, `Close`, `Reboot now`. Close once, independently require blocked request, exit normally and observe the same child desktop/boot. Reopen directly and read the same modal again. |
| Reboot and usability | Activate the Child App modal's Reboot now once. Independently require a changed boot and usable GDM. Authenticate Jamie afresh, open Parent and finish English language setup. Verify Riley's untouched disabled zero allowance, then save enabled 30 minutes through ordinary public controls. Sign Jamie out, authenticate Riley afresh and launch Child App. Finish English language setup if needed, require that the restart modal is absent, and select Request time. Independently require enabled Request for the fixed correct child. |

Use the common 45-second public-result waits, shared 330-second boot-change
deadline and 1800-second case budget. Require all eight assertions, worker-title
reconciliation, collection, worker shutdown, owned cleanup, baseline restoration
and preservation. No private marker, app snapshot, command-reboot fallback,
uncertain input replay or policy setup before the notice supplies acceptance.
The shared reentry extraction affects `check_e2e_restart_notice` and Parent
case 257; retain those regressions and `check_e2e_customer_reboot`.

### E2E-058

Case **259**, variant `kiosk` (`surface=kiosk`), is one continuous English
fresh-install request-station history on Ubuntu 26.04 or Fedora Workstation 44.
Jordan is the initial child and Jamie
the declared approver. `fresh_kiosk_restart.PLAN` composes LIFE04's package
installation, LIFE07's shared `restart_reentry('kiosk')`, passwordless station
entry and fresh administrator authentication through `record_package_journey`
and `onpc_customer_reboot::run_kiosk_notice`.

| Phase | Finite actions and independent results |
| --- | --- |
| Actual installation | Start product-free on the selected supported distribution, authenticate Jamie graphically, install the verified current-source package once through the shared native package helper and read completion/final reboot notice. On Fedora, require the notice as the final nonempty product-scriptlet line; DNF's own framing may follow. Preserve the installation boot. |
| Kiosk before reboot | Sign Jamie out normally and enter the newly created station before child policy setup. Read one owned modal in Jordan's initial English language before a chooser or usable request: `Restart the computer for Oh No! Parent Control to work properly.`, `Close`, `Reboot now`. Close once, require the blocked result, exit normally and observe usable GDM on the same boot. Reenter the station and independently read the same modal again. |
| Reboot and usability | Activate kiosk Reboot now once through normal system authorization. Independently require a changed boot and usable GDM. Authenticate Jamie afresh, open Parent and finish ordinary English language setup; verify Jordan's untouched disabled zero allowance, then save enabled 30 minutes through public controls. Sign out normally and enter a fresh kiosk. Complete ordinary English language setup if needed and select Jamie through the shared public account operation; independently require usable child/approver selectors, Jordan/Jamie selected, enabled Request and no restart modal. |

Use the common 45-second public-result waits, shared 330-second boot-change
deadline and 1800-second case budget. Require all seven assertions, worker-title
reconciliation, collection, worker shutdown, owned cleanup, baseline restoration
and preservation. No app snapshot, marker injection, command-reboot fallback,
uncertain input replay or policy setup before the notice supplies acceptance.
Retain `check_e2e_restart_notice` and `check_e2e_customer_reboot` regressions.


### E2E-075

Case 286 uses the [station entry and layout history](E2E-Building-Blocks.md#greeter-entry-unlock-and-return-compositions)
on Kubuntu and Fedora KDE with [GNOME and Xfce installed](../../tests/integration/Environment.md#tagged-third-party-apps).
After checking Riley's layout, keyboard entry and the Xfce refusal, check
that the desktop menu excludes **Oh No! Parent Control**. Jamie chooses
Plasma on the same greeter and signs in. On Kubuntu Jamie then signs out.

On Fedora also open the station by typing its account name through
**Other…**. Finish with Jamie's desktop locked. At the station cancel one
approval, approve 20 minutes for Riley, return to the same desktop with
Jamie's password and read Riley's balance in the Parent App.

## Coverage ownership and remaining limits

Prepare only the state required by the selected journey through existing guarded
helpers. Do not replay their qualification histories or add internal sanity
matrices to the recipe. A continuous journey keeps observations on both sides
of a transition when they establish distinct access, recovery, isolation or
retained-work results. The [UI/E2E family allocation](UI-and-E2E-Coverage.md#complete-scenario-family-review)
owns duplicate review, primary assertion ownership and absorbed, removed or
reallocated coverage. Use that review with the selected finite recipe;
this document does not maintain a second family ownership table.


The [engineering reconciliation](E2E-Building-Blocks.md#inventory-reconciliation)
retains every displaced internal assertion, including retired E2E IDs 140–150,
injected feedback transport behavior, inactive hard-blocked-process branches,
account authorization/storage protection, package ownership/migration failures,
diagnostic production/retention/privacy, and disabled future mute behavior.
Unsupported-OS/reserved-account installation refusal needs its separate package
environment qualification; this Ubuntu 26.04 customer runner does not simulate
another distribution by changing release files.

The [expiry coverage allocation](UI-and-E2E-Coverage.md#expiry-coverage-allocation)
delivers expiry/revocation TA through these same canonical cases and shared
operations. Do not add migration-only aliases, prerequisite expiry tours or
engineering matrices to the recipes. If earlier work has accepted the complete
exact case, reuse its closed canonical row; partial qualification leaves only
the distinct recipe outcomes pending and supplies no complete-case credit.

Engineering obligations 147/148 reuse their executable requester-disconnect,
broker concurrency and private-bus owners under the
[allocation record](UI-and-E2E-Coverage.md#reuse-of-system-coverage),
with no duplicate E2E implementation tasks. The remaining
engineering briefs target only missing assertions under their existing owners.
Obligation 140's enforcement-readiness failure and explicit sign-in recovery
belong to `package::test_enforcement_startup_failure_recovery` (system 314).
Its Ubuntu qualification, same-boot canary ordering and unchanged parent/child
state are recorded by the [engineering owner](E2E-Building-Blocks.md#inventory-reconciliation);
it supplies no customer scenario acceptance credit.
Obligation 141's policy-reconciliation failure and Parent-query recovery belong
to `package::test_broker_policy_startup_failure_recovery` (system 315). The same
engineering owner records Ubuntu qualification, unchanged sign-in protection,
independent recovered publication and unchanged parent/child state; this is not
customer scenario acceptance.
Obligation 143's real usage-service outage and identical-query recovery belong
to `session::test_usage_reader_failure_recovery` (system 302), under the same
[engineering owner](E2E-Building-Blocks.md#inventory-reconciliation). This has no
customer countdown or scenario acceptance credit.
Obligation 144's actual kiosk password-agent loss and fresh authenticated retry
belong to `authorization::test_kiosk_agent_failure_recovery` (system 316).
The same engineering owner records Ubuntu qualification of denial with usable
request controls, no grant/control changes, unchanged other accounts, exact
agent restoration, safe exit and independent Parent balance readback after one
fresh approval. This supplies no customer scenario acceptance credit.
Obligation 145's installed broker storage failure and identical-save retry belong
to `enforcement::test_broker_save_failure_recovery` (system 317), implemented by
`system_enforcement.broker_save_failure_recovery`. The same engineering owner
records Ubuntu qualification of restored prior time/app policy, real native
denial, unchanged other accounts, exact fault removal and a successful retry.
The existing deterministic rollback and extension-manager cases remain reused;
this engineering history supplies no customer scenario acceptance credit.
Obligation 146's stale-identity recovery belongs to
`test_authorization._authenticated_request_revalidates_live_state`, within
`authorization::test_method_role_matrix[ListManagedUsers-parent1]` (system 28).
The same engineering owner records Ubuntu qualification of stale child-role
refusal without writes, exact eligibility restoration, a fresh authenticated
300-second grant on the same caller, unchanged other accounts and owned cleanup.
Existing deletion/approver/preference assertions remain in that history; retired
selectors are not restored. This supplies no customer scenario acceptance credit.
Obligation 149's real policy-notification unavailability and identical-save retry
belong to `system_enforcement._native_policy_transition`, within
`enforcement::test_kiosk_execution_confinement` (system 267). The same engineering
owner records Ubuntu qualification of restored prior account/rule state, actual
child denial and peer allowance during failure, exact native-tool restoration,
successful retry and unchanged other accounts. This does not acknowledge arbitrary
daemon generations or package-removal activation and supplies no customer E2E credit.
Obligation 150's real partial child-app closure and retry belong to
`system_enforcement.partial_termination_retry`, registered as
`enforcement::test_partial_app_termination_retry` (system 318). The same
engineering owner records Ubuntu qualification of the original closed/surviving
app set across a broker failure, preserved old time and strict policy, and a
successful retry with no app recreation or other-child/parent process/state
changes. The installed production graph uses one local signal refusal under the
existing exclusive broker fixture; normal process discovery and policy writes
remain real. This adds no customer scenario or authentication acceptance credit.
Apply [system reuse](UI-and-E2E-Coverage.md#reuse-of-system-coverage)
at case, step and acceptance level while keeping the complete public journeys.

Requirement references identify the clauses exercised by each family, not
complete proof of every clause in a compound requirement. Public balances,
activation, repeated authentication and recoverable request errors have customer
owners. Status-read/activation failures, authentication-agent failures and
authorization beyond the available interfaces retain their engineering owners;
seeing a successful window cannot establish those failure or security contracts.

The [child home isolation history](E2E-Building-Blocks.md#child-home-isolation-history)
owns the finite unavailable-home, healthy-child request and restored-child request
check. Its engineering probes preserve authoritative policy and diagnose the
refused integration change; public kiosk approvals and independent Parent time
readback establish usable requests. This does not expand the customer scenario
inventory or qualify unrelated extension failures.

The [missing-scenery history](E2E-Building-Blocks.md#requests-with-missing-optional-scenery)
owns the representative optional-artwork fault, genuine approval with independent
time readback, exact image restoration and usable fresh reentry. It is installed
engineering coverage on both declared targets, without adding a customer scenario
or presentation acceptance matrix.

No pixel/layout/scale/style pass gate, generic GDM password test, website
filtering, unrelated networking test, remote device management or unsupported
copied-program guarantee is added. A missing feature, public route, observation,
asset or date window remains an explicit pending obligation only for its
scheduled owner. Optional real sending does not gate routine mocked checks;
the two removed open questions do not restore execution tasks. A passing subset
never marks its complete variant ready.
