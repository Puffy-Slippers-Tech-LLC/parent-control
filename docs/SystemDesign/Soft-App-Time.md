# Soft-app time

[System design overview](../System-Design.md)

Read this for how long **Allow soft blocked apps** lasts, what happens when it
ends, and what the child and the parent see. This document owns soft-app time:
its amounts, its end, its part in Pause timer and the broker design behind it.

Status: approved. The broker keeps soft-app time on the grant record, in
approvals, Pause timer, saved-time starts, `GetGrantStatus`, the settings guard
and desktop entry, and locks at every soft-app end. The panel and the reminders
count soft-app time while any is left and hold at zero until the lock.
Approved time shows soft-app time and a game still open, and the parent prompt
shows the soft-app time that results. The hints on Approved time say that
the screen will lock when game time ends. An approval with soft apps blocked
keeps the soft-app time left. Not implemented yet: its parent prompt still
says that the soft-app time left ends, and during **Rest of the day** the
station and the overlay still send **Rest of the day** when the soft-app
choice differs, instead of only with soft apps while soft-app time ends
before midnight.

Related owners:

- The [specification](../Specification.md#application-access) owns expected
  customer behaviour.
- [Approved time states](Approved-Time-States.md) owns the Approved time card
  and the GNOME and Malcontent facts.
- [Screen time](Screen-Time.md) owns grant arithmetic, saved-time transfers,
  reminders and the countdown.
- [Application policy](Applications.md) owns launch blocks, running-app
  matching and session-entry reconciliation.
- [State](State.md#saved-time-grant-records) owns the grant record.

G-numbers cite the GNOME and Malcontent behaviour recorded in
[Approved time states](Approved-Time-States.md#what-gnome-and-malcontent-do).
*Source only* marks GNOME behaviour read in upstream source and not observed.
Everything else is product design.

A parent who approves 30 minutes with **Allow soft blocked apps** gives the
child 30 minutes of access to those apps. If two hours of daily allowance are
left, the child can still use the desktop for two and a half hours, with normal
app limits after the first 30 minutes. When the 30 minutes end, the desktop
locks, whether a soft-blocked app is open or not. The child unlocks and carries
on with the two hours, or first asks for more time and keeps an open game.

The rule: **soft-app time is the approved minutes, counted on the clock from
the moment the grant starts. Only Pause timer stops it.** While any is left on
a running grant, the child counts as playing, with or without a soft-blocked
app open: the panel and the reminders count soft-app time, and the desktop
locks when it ends.

## Soft-app time

A one-time grant is one end time, and GNOME uses daily allowance underneath it
(G7, G11, G12). The grant's own part holds still while the child plays on daily
allowance, so it cannot measure how long soft apps were open. Allowing them for
the whole grant would add the daily allowance left at approval to the approved
minutes, and Pause timer could still save the full one-time grant afterwards
([grant arithmetic](Screen-Time.md#grant-arithmetic-and-usage-identities)).
The broker therefore keeps a second end time for a running grant, the soft-app
end time.

- Soft-app time left is the time until it, or zero.
- It runs on the clock like the grant itself (G11): in an allowed app, at the
  lock screen, signed out and across a restart.
  [Leaving without Pause timer](Approved-Time-States.md#leaving-without-pause-timer-saves-nothing)
  saves none of it.
- It is never later than the grant's end time, so it never exceeds the total.
  It is not a third part of the total, which stays **Daily allowance left** +
  **One-time grant left**.
- Midnight and a changed daily limit add none. Revoke and turning control off
  or on clear it with the grant.

With unbroken use and an immediate second approval, the numbers look like
this. Time at the lock screen and the station is left out.

| Event | Daily allowance left | One-time grant left | Total left | Soft-app time left |
| --- | ---: | ---: | ---: | ---: |
| Parent approves 30m with soft apps allowed | 2h | 30m | 2h 30m | 30m |
| Soft-app time ends | 1h 30m | 30m | 2h | 0m |
| Parent approves another 30m with soft apps allowed | 1h 30m | 1h | 2h 30m | 30m |
| Soft-app time ends again | 1h | 1h | 2h | 0m |

## Approvals

Every approval adds its minutes to the total, with or without soft apps and
with or without daily allowance. Soft-app time follows one rule: an approval
with soft apps allowed moves the soft-app end time later by the approved
minutes, and an approval with soft apps blocked leaves it where it is. A saved
grant holds soft-app seconds instead of an end time, and the same rule
applies to them. The soft-app end time is never later than the grant's end
time.

| Approval | Soft-app time |
| --- | --- |
| Fixed minutes, soft apps allowed | Adds the approved minutes to the soft-app time that is left, running or saved. One-time grant time from earlier approvals gains none. |
| Fixed minutes, soft apps blocked | Adds none and keeps what is left, running or saved. With none left, matching apps close under the [approval rule](../Specification.md#requesting-and-approving-access), and no lock follows before the total runs out. |
| **Rest of the day**, soft apps allowed | Until midnight. The desktop then locks at midnight, although the new day's allowance has started. |
| **Rest of the day**, soft apps blocked | Adds none and keeps what is left, running or saved. |
| **Request & Use Later** | The same amounts, kept with the saved grant until it starts. |
| A native timer from outside the product | None. |

An immediate approval starts a saved grant together with the new minutes,
or replaces it with **Rest of the day**, so its saved soft-app time starts
then too.

- A child has 15 minutes saved for later with soft apps allowed and asks for
  5 more minutes without them. Approved now, 20 minutes start with 15 minutes
  of soft-app time. Approved for later, 20 minutes are saved with 15 minutes
  of soft-app time.
- A child playing with 15 minutes of soft-app time left is approved 30
  minutes without soft apps. The game stays open for those 15 minutes, and
  then the desktop locks. After the unlock the game closes and the 30 minutes
  continue with normal app limits.
- A parent who wants soft-app time to end early uses Pause timer or Revoke.
  An approval never shortens it.

During **Rest of the day** the
[app-choice exception](Approved-Time-States.md#rest-of-the-day-cannot-be-extended-or-saved)
is the only request that changes soft-app access: **Rest of the day** with
soft apps allowed while soft-app time ends before midnight.

The parent prompt shows the soft-app minutes asked for and the soft-app time
that results, for example **Soft-blocked apps allowed for 30 minutes more, 45
minutes in total**. With no soft-app time left the two are equal, and it gives
one number: **Soft-blocked apps allowed for 30 minutes**. **Rest of the day**
gives no number. With soft apps blocked and soft-app time left, it says that
they get no more time and how long they stay allowed: **No added time for
soft-blocked apps** and **Soft-blocked apps stay allowed for the 15 minutes
left.** With none left it says only **Soft-blocked not allowed**. The result
is calculated when the prompt opens, with the time left counted to the
nearest minute, so less than half a minute counts as none. Running soft-app time keeps counting while the
parent decides, and the approval adds the minutes to what is then left.

## When soft-app time ends

At the soft-app end time the broker restores the saved hard and soft launch
blocks and locks the child's unlocked desktops through logind, as Pause timer
does. It does not look for a running soft-blocked app: the lock comes with or
without one, when the [countdown](#what-the-child-and-parent-see) the child
sees reaches zero. An open app stays open behind the lock. With daily
allowance used up, the soft-app end time is the lock-out time. GNOME locks
then (G15), and the apps stay open behind that lock.

If a lock cannot be confirmed, the broker closes the matching apps at once.
With none open, the child's work continues on total time. GNOME Shell skips
the lock while the lock screen is disabled, and reports no lock for an account
without a password
([screen shield](https://github.com/GNOME/gnome-shell/blob/50.6/js/ui/screenShield.js),
*source only*).

| Child action | Result |
| --- | --- |
| Unlocks with time left and no new soft-app time | Matching soft-blocked apps close before the desktop appears. Other work stays open. |
| Gets an approval with soft apps allowed at the station, then unlocks | The same apps are still open. Soft-app time is the newly approved minutes. |
| Cancels, or enters a wrong password | The desktop stays locked and the apps stay open. |
| Has no time left | The ordinary screen-time refusal. The child can ask at the station. |
| Signs out or restarts | The apps end. Keeping one open needs the same locked session. |

## Pause and resume

**Pause timer** saves the unused soft-app seconds with the one-time grant, at
the same verified cutover. Saved soft-app time never exceeds the saved grant.
Neither runs down while saved.

**Use saved time**, **SIGN IN NOW** and entering the desktop start both
together. The soft-app end time is the start plus the saved soft-app seconds,
so signing in also starts the soft-app clock, and the desktop locks when it
ends.

- Pausing 10 minutes into 30 minutes of soft-app time saves about 20 minutes.
- Pausing after soft-app time has ended saves the one-time grant with no
  soft-app time.
- A one-time grant that adds nothing has nothing to save, so its soft-app time
  keeps running to its end time. This can happen after midnight renews the
  allowance (G19). A **Request & Use Later** approval that clears such a grant
  saves its soft-app time left with the new minutes, as Pause timer would,
  never more than the saved grant.
- Where Pause timer signs the child out, the app ends. Where it locks, or the
  child is already away from a locked desktop, the app is still open once the
  saved grant starts again with soft-app time.

The saved-time actions, their conditions and their recovery are those of
[Approved time states](Approved-Time-States.md#every-transition) on both
surfaces. Soft-app seconds travel in the same
[saved-time transfer](Screen-Time.md#saved-time-transfers), so a retry or
restart keeps the original start and the same soft-app end time.

## What the child and parent see

- **Time until lock.** The child panel and the reminders use one number: the
  time until the desktop locks. While soft-app time is left on the running
  grant, that is soft-app time, with or without a soft-blocked app open.
  Otherwise it is total time. Opening or closing an app never changes it. The
  countdown in the dock shows it, and the tooltip says which time it is.
- **No jump before the lock.** When soft-app time reaches zero, the panel
  stays at zero until the desktop locks, so total time does not show before
  the lock. If no lock follows within the panel's 15-second lock window, as on
  an account whose lock cannot be confirmed, the panel moves on to total time.
- **Reminders.** Each [reminder](Screen-Time.md#remaining-time-notifications)
  in the child's preferences, such as 5 minutes left, compares its time with
  the time until lock. With 30m of soft-app time and 2h 30m in total, the
  desktop locks in 30 minutes, and the 5-minute reminder appears 5 minutes
  before that lock. Reminder times, delivery and rearming are the same for
  both kinds of time. After the lock, total time returns and rearms the
  reminders. Soft-app time that starts with less left than a reminder time
  shows the nearest reminder at once. While the lock comes from soft-app time,
  default text names it, such as **5m left for games**. Below one minute it is
  **15s left, save your games!**, as for total time. The text does not say
  that the desktop will lock. [Approved time](#the-hint-below-the-capsules)
  does. Custom text appears as written.
- **Approved time.** The formula keeps its two numbers. The app-choice capsule
  carries soft-app time as the length of that state: **Soft blocked apps
  allowed for 24m**, counting down while it runs and standing still while it is
  saved, and **Soft blocked apps not allowed** when none is left, also while the one-time grant still
  runs. `GetGrantStatus` reports it, and the forms advance it between reads
  like the other numbers.
- **One number everywhere.** The panel, the reminders and the capsule all
  count the time to the soft-app end time on the broker's grant record. When
  a reminder says **5 minutes left for games**, the capsule reads **Soft
  blocked apps allowed for 5m**.
- **A game still open.** When soft-app time is over and a soft-blocked app is
  still open behind the lock, Approved time says: **Your game is still open.
  Ask for more game time to keep playing. If you sign in now, it will close.**
  It takes the place of the hints to sign in or pause, because signing in
  would close the game. `GetGrantStatus` reports the open app. The broker
  checks for it only when the child's desktop is locked and entering with
  time left would close it: soft-app time has ended, or a saved grant without
  any would start. It uses the test that decides the lock.
- **Parent settings.** The [settings guard](../Specification.md#application-access)
  refuses a save only while soft-app time runs. Saved or used-up soft-app time
  leaves settings editable while the one-time grant runs. A changed daily limit
  therefore never has to move a soft-app end time.
- **Both request surfaces** behave the same. After the lock the overlay is out
  of reach, so the child asks at the station.

### The hint below the capsules

While soft-app time is left, running or saved, the hint below the capsules on
Approved time says that the screen will lock when it ends. Each hint has a
second wording for that, short enough to fit the same space. Without soft-app
time the hints stay as they are.

| Card state | Hint | Hint while soft-app time is left |
| --- | --- | --- |
| **Timer running**, **Pause timer** offered | Click the big green button to pause your timer. You can use the rest of your time later! | Your screen will lock when game time ends. Click the big green button to save the rest for later! |
| **Timer paused**, daily allowance left | You still have daily allowance left. Just sign in, and your timer will start automatically. | Just sign in to start your timer and game time. Your screen will lock when game time ends. |
| **Timer paused**, only a saved grant, at the station | Click the big green button to start your timer. Then you can sign in again! | Click the big green button to start your timer, then sign in. Your screen will lock when game time ends. |
| **Timer paused**, only a saved grant, in the overlay | Add saved time to the timer | Add saved time to the timer. Your screen will lock when game time ends. |
| **Rest of the day**, which shows no hint under **Approved until 23:59** | None | Your screen will lock when game time ends. |

The message for [a game still open](#what-the-child-and-parent-see) is
unchanged. It appears only after soft-app time has ended.

## Broker design

**Record.** The [grant record](State.md#saved-time-grant-records) holds a
soft-app end time on a running grant and soft-app seconds on a saved one.
Every approval and transfer computes them with one formula: soft-app time
after it is the soft-app time left plus the soft-app time added, never more
than the grant. The time added is the approved minutes with soft apps
allowed, the whole grant for **Rest of the day** with soft apps allowed, and
nothing for an approval with soft apps blocked or for Pause timer. Soft apps
stay allowed after an approval exactly when soft-app time is left, and only
an approval that leaves none closes matching apps. An end time that has passed
stays on the record while its grant runs, and tells desktop entry to close
apps. Soft apps are allowed while soft-app time is left on the running grant.
The settings guard uses that one test. The grant record first ships in v2.1
with soft-app time, so there is no earlier record to convert and no migration
step.

**Soft-app end.** The broker's
[30-second pass](Applications.md#soft-app-end) applies soft-app end times. It wakes early for the next one, and whenever a
grant change sets a new one, so there is no second timer and no suspend hook.
Broker startup and desktop entry also apply an overdue end time. The pass
takes the grant transaction lock and reads the record again, so a new approval
or a pause wins over a stale wake-up. It applies each end time once, and tries
a failed one again on the next pass. Desktop entry after the end applies it
too, so a pass that runs late, as after a suspend, does not lock the desktop
the child has just entered. A grant reissued with the same end, as after a
changed daily limit, keeps it applied. It always asks for the lock and makes no
running-app check first. It reuses the verified filter write, the logind lock
with its confirmation, and app termination. GNOME does nothing
when an end time passes during use (G13), so this is the one deadline the
broker enforces itself. GNOME enforces total time.

**Desktop entry.** [Session-entry reconciliation](Applications.md#session-entry-reconciliation)
decides by soft-app time:

| State at entry | Effect |
| --- | --- |
| Running grant with soft-app time left, or one that never had any | Keep the policy and running apps. |
| Soft-app end time passed, grant paused or grant expired | Restore and verify hard and soft blocks, then close matching apps. |
| No grant (zero duration) | No transition. |

`EnterDesktop` runs it when it lets the child in, after starting any saved
grant. That is the PAM `account` step, which follows accepted credentials, so
a wrong password closes nothing (G17). GDM finishes the step before it reports
the sign-in or the unlock
([worker](https://github.com/GNOME/gdm/blob/50.0/daemon/gdm-session-worker.c),
[session](https://github.com/GNOME/gdm/blob/50.0/daemon/gdm-session.c),
*source only*), so the apps are closed before the desktop appears. G18 only
observed that a change made in the step is in force within the same second.
The child extension's `PrepareOwnSession` after unlock is the second pass and
shares the same code. Soft-app time needs no PAM gate of its own.

**Time until lock.** One own-session query serves the panel and the reminders.
It returns the soft-app time left on the running grant, otherwise zero. It
reads the soft-app end time that `GetGrantStatus` reports to the capsule, and
makes no running-app check. The extension asks on its regular refreshes. The
panel and the reminders count the answer down. At zero the panel
[holds](#what-the-child-and-parent-see) until the lock lands, and afterwards
both use total time. The hold lives in the panel alone. The
[deadline calculation](Screen-Time.md#countdown-and-expiry-enforcement) and
the extension's own lock request stay tied to total time.

The running-app check keeps two users: the message for a game still open
behind the lock, and the Parent's **Revoke** while soft-blocked apps run.

## Accepted limits

- Soft-app time is clock time, not play time, like the one-time grant. Both
  run on while the desktop is locked (G11).
- Every approval with soft-app time also adds its minutes to the total. There
  is no approval for soft-app time alone.
- The lock at the soft-app end also comes when no soft-blocked app is open. A
  child doing other work unlocks and carries on with normal app limits.
- An approval with soft apps blocked does not end soft-app time early. The
  lock at its end still comes. During **Rest of the day** with soft apps
  allowed, a parent who wants to end soft-app time and keep the rest of the day
  revokes, then approves **Rest of the day** with soft apps blocked.
- After midnight, a **Request & Use Later** approval that clears a grant that
  adds nothing keeps no more of its soft-app time than the saved minutes. With
  15 minutes of soft-app time left, saving 5 minutes keeps 5 minutes of it.
  The parent prompt counts the soft-app time left before that cap.
- The broker remembers an applied end only while it runs. A broker restart
  while the grant still runs applies a passed end again, so the desktop can
  lock once more after soft-app time has ended.
- The lock screen is GNOME's and does not say why it locked. The hints on
  Approved time do. The reminders before it name game time only.
- GDM ignores a refusal from the `account` step at an unlock. If the step
  fails there, the child enters with the app still open. The pass after unlock
  tries again and reports the failure. A fresh sign-in is refused.
- A request still waiting for the parent when soft-app time ends is cancelled
  by the lock, as by any lock. The app stays open and the child asks again at
  the station.
- Each app decides how it behaves behind the lock. Its launch block is back, so
  an app that starts helper programs there can fail.
- The [Snap limitation](../Snap_Limitation.md) applies as it does to every
  launch block.
- The panel and reminders need the child extension. The pass, the lock and the
  entry step do not. The
  [proposed gate for a disabled extension](BypassChallenges/Child-Disables-Extension.md)
  is a separate design.

## Acceptance

Check outcomes first. Times are rough checks that may differ by about a minute.
Choose amounts under the
[time allowance rule](../TestAutomation/E2E-Scenario-Recipes.md#time-allowance-in-the-approved-time-cases).

- With daily allowance left and soft-app time running, the panel shows
  soft-app time with no soft-blocked app open. Open and close one: the panel
  does not change. Open it again and let soft-app time end. A soft-app
  reminder appears before the lock, the capsule on Approved time reads about
  the same time as the reminder, and the desktop locks while total time is
  left. Unlock without a new approval: the app is closed, a new launch is
  blocked, other work is still open and the panel shows total time.
- Repeat with a new approval at the station before the unlock. Approved time
  first says the game is still open, and the prompt shows one soft-app number.
  Afterwards the same app is still open, soft-app time is about the new minutes
  and the total still includes the earlier one-time grant. A wrong password
  before that approval leaves the app open.
- Approve more soft-app time while some is left. The prompt shows the new
  minutes and the total.
- Approve more time with soft apps blocked while soft-app time is left, now
  and for later. The prompt says that soft-blocked apps stay allowed for the
  time left, the game stays open, soft-app time keeps its end, and the desktop
  locks at that end. With none left the prompt says they are not allowed and
  matching apps close.
- During **Rest of the day** with soft-app time that ends before midnight, a
  request for **Rest of the day** with soft apps reaches the parent. With soft
  apps allowed until midnight, a request without them explains that the child
  can already use the computer until midnight and sends nothing.
- Repeat with no soft-blocked app open. The desktop locks all the same. After
  the unlock other work is still open, a launch is blocked, and the desktop
  stays usable until the total runs out.
- While soft-app time is left, running or saved, the hint on Approved time
  says that the screen will lock when game time ends.
- Pause during soft-app time, wait and resume. The saved soft-app time holds,
  starts once and is about the unused amount. Repeat with none left: normal app
  limits apply after the resume.
- Sign out and in, restart the broker and suspend across a running soft-app
  time. The original end time still applies, and ended soft-app time stays
  ended.
- A parent's settings save is refused while soft-app time runs, and accepted
  once it has ended or been saved, while the one-time grant still runs.
- At the broker layer, cover an interrupted transfer, a stale wake-up, a lock
  that cannot be confirmed and a failed close at entry.
