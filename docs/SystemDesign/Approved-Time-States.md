# Approved time states

[System design overview](../System-Design.md)

Read this for what the **Approved time** card shows and does in every
combination of daily allowance and one-time grant, on the request station and
in the child overlay. This document owns the states, the button for each state
and the moves between them.

Related owners:

- The [specification](../Specification.md#saving-pausing-and-using-approved-time)
  owns the customer requirements.
- [Request and Use Later](../Request-and-Use-Later-Design.md) owns the request
  actions, parent approval and the grant transaction.
- [Screen time](Screen-Time.md#grant-arithmetic-and-usage-identities) owns the
  broker's time arithmetic and usage capture.
- [Front ends](Frontends.md#approved-time-on-both-request-surfaces) owns loading,
  refresh and dialog mechanics of the shared form.

## The state machine

![Approved time state machine: three daily allowance states across, three one-time grant states down, and Rest of the day outside the grid](../images/approved-time-states/state-machine.svg)

Columns are the three states of daily allowance. Rows are the three states of
the one-time grant. Each box shows the card's status and its button. The two
**Request & Use Later** arrows start where nothing is ticking and no one-time
grant is saved. With a one-time grant saved and nothing ticking, the approval
adds its minutes and the state stays. Other parent approvals, midnight and a
changed daily limit can apply in almost any state. They are listed under
[every transition](#every-transition) and not drawn.

## Terms

| Term | Meaning |
| --- | --- |
| Counting | GNOME is adding the present moment to the child's daily use. This depends on GNOME's own state, not on what is on the screen. |
| Daily allowance ticking | GNOME is counting and daily allowance is left. |
| Daily allowance paused | Daily allowance is left and GNOME is not counting. |
| Daily allowance used up | No daily allowance is left today. |
| One-time grant | The child's approved time. The specification's *saved time* is a one-time grant saved. |
| One-time grant saved | A one-time grant the product holds and has not started. GNOME and Malcontent do not know about it, so it has no clock and cannot run down. |
| One-time grant running | A started one-time grant. It is one end time on the clock, stored in Malcontent's `ActiveExtension`. |
| One-time grant waiting | A running one-time grant while daily allowance is ticking. Its end time runs on the clock, and its part of the total holds still while daily allowance is spent first. |
| Lock-out time | The clock time at which GNOME locks the child out. GNOME keeps one such time. |
| Entering the desktop | GDM lets the child in: a new sign-in, an unlock, or coming back to an open desktop through the sign-in screen. |
| Station, overlay | The request station (kiosk session) and the child overlay. Both show the same card. |
| Rest of the day | A grant until local midnight. It replaces any other one-time grant. |

## What GNOME and Malcontent do

The design rests on the behaviour below. It was observed on Fedora 44 (GNOME
Shell 50.6, Malcontent 0.14.0) and Fedora 45 (GNOME Shell 51.1) without the
product installed, and checked against the
[Shell time-limit source](https://github.com/GNOME/gnome-shell/blob/50.6/js/misc/timeLimitsManager.js)
and the
[Malcontent session-limit source](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent/session-limits.c).
The product's own behaviour is never used as evidence for it.

### Counting

- **G1** GNOME counts whenever the child's session is not idle and the computer
  is awake. The lock and the account in front do not decide it.
- **G2** Locking marks the session idle at once, so counting stops.
- **G3** One key press on the lock screen makes GNOME count again on the locked
  screen until the idle delay passes. Typing the password is such a key press.
  Coming back to the child's lock screen from another account also starts the
  count, before any key press.
- **G4** Going to another account does not stop a count that is already
  running. An untouched, unlocked desktop keeps counting for the whole idle
  delay.
- **G5** Signing out stops the count and loses nothing. A normal restart also
  records the interrupted stretch.

### Recording and the lock-out time

- **G6** A stretch of use reaches Malcontent when it ends, and whenever the
  child's daily limit or one-time grant changes while GNOME is counting.
  Between those moments Malcontent's record leaves the open stretch out.
- **G7** The lock-out time is the later of "daily allowance runs out" and the
  one-time grant end time. Before midnight GNOME never reports a lock-out time
  after midnight.
- **G8** GNOME recalculates the lock-out time at sign-in, when a stretch is
  recorded, when Malcontent announces a change, and at midnight. It does not
  recalculate when the child unlocks or comes back.
- **G9** Malcontent announces changes only while its timer service runs, and
  the service exits 30 seconds after its last request. While GNOME is counting,
  a change always arrives, because GNOME's own recording starts the service.
- **G10** Shell's `dailyLimitTime` is 0 while GNOME is not counting and the
  lock-out time while it is. From outside the session, logind's idle flag
  matches GNOME's counting state, and logind reports when the flag last
  changed. logind's user state and "session in front" do not match.

### One-time grants

- **G11** A one-time grant is one end time. It keeps running while the screen
  is locked, while the child is signed out, across a restart and across
  midnight.
- **G12** Daily allowance is used underneath a one-time grant whenever GNOME
  counts.
- **G13** A one-time grant that ends before daily allowance runs out adds
  nothing. When its end time passes during use, nothing happens.
- **G14** A one-time grant set while the child is locked out takes effect at
  once, and the child's password works again.

### Nothing left, signing in and unlocking

- **G15** At the lock-out time GNOME locks the screen and refuses to unlock it,
  even with the correct password. On that screen it does not check the password
  at all.
- **G16** GNOME does not refuse sign-in. With nothing left it starts the
  session and locks it within a second.
- **G17** Unlocking runs the same check as signing in: the `auth` step, then
  the `account` step. Coming back through the sign-in screen does the same and
  opens no new session. A wrong password runs the `auth` step alone.
- **G18** A one-time grant set in the `account` step is in force when the
  desktop appears: from the first reading at sign-in, and in the same second at
  unlock. With daily allowance used up, a fresh sign-in then opens the desktop
  unlocked.

### Midnight

- **G19** At midnight GNOME starts the new day's allowance in full, even in the
  middle of a stretch. A one-time grant keeps its end time. The child is not
  locked or interrupted, and the total time left is the same just before and
  just after midnight.

## Rules

### Ask GNOME whether it is counting

Daily allowance is ticking when GNOME is counting and daily allowance is left.
The card reads GNOME's own state for this (G10). A locked screen, the station
being in front, or the child being away prove nothing (G1, G3, G4).

### Show what GNOME will enforce

The card shows the remaining total above **Daily allowance left** +
**One-time grant left**. The formula always has its two numbers. A part that
adds nothing shows **0m**.

- Total: daily allowance left plus the one-time grant contribution.
- Daily allowance left while GNOME counts: the daily limit, minus the use
  Malcontent has recorded today, minus the part of the open stretch that is not
  recorded yet. That part begins at the latest of three times: when logind says
  the stretch began, the end of Malcontent's last record, and the start of
  today (G6, G10).
- One-time grant left: the full balance for a saved grant. For a running grant,
  subtract the daily allowance left from the time until the grant ends and
  floor the result at zero.

Only one part ticks at a time on the card. Which one depends on whether GNOME is
counting, not on whether the station or the overlay shows the card:

- GNOME counting, daily allowance left: daily allowance ticks. The lock-out time
  stays put, so a running one-time grant's part holds still.
- GNOME not counting, daily allowance left: daily allowance holds still and a
  running one-time grant's part ticks until it adds nothing.
- Daily allowance used up: a running one-time grant ticks, counting or not.

Underneath, a running one-time grant always runs on the clock (G11), and daily
allowance is used whenever GNOME counts (G12). While the one-time grant adds
time, the total drops one second each second in every case. It is clock time,
not guaranteed play time: time away comes off the one-time grant part unless
Pause timer saves it.

The status capsule beside the **Remaining time** heading says **Timer
running**, tinted green, when either part is ticking, and **Timer paused**,
tinted red, when time is left and nothing is ticking. Centered below the
breakdown, a second capsule shows whether the one-time grant has
[soft-app time](Soft-App-Time.md#soft-app-time) left, running or saved:
**Soft blocked apps allowed for 24m** with a green open lock while some is
left, and **Soft blocked apps not allowed** with a red closed lock otherwise, also while the one-time
grant still runs. It takes the timer capsule's green or red tint to match. The time counts down while it runs and stands still while it
is saved. Saved soft-app time starts as soon as the grant starts.

The [footer hint](Soft-App-Time.md#the-hint-in-the-footer) describes what the
child can do with the time left. While soft-app time is left, running or saved,
the footer also says **Your screen will lock when game time ends.** A deadline
shows its end time in the footer, above the lock warning when one applies.

When soft-app time is over and a soft-blocked app is still open behind the
lock, the footer says **Ask for more game time. Signing in now closes your game.** It takes the
place of the hints to sign in or pause in every state with a timer
([a game still open](Soft-App-Time.md#what-the-child-and-parent-see)).

### Entering the desktop starts a one-time grant saved

When the child enters the desktop with daily allowance left and a one-time
grant saved, the grant starts. A new sign-in, an unlock and coming back through
the sign-in screen behave the same (G17). Password, automatic, fingerprint and
smart-card sign-in have the same requirement. A wrong password or cancelled
authentication leaves the grant saved. After successful authentication and
account validation, a saved timer may already be running when the login
manager refuses the selected desktop and returns the child to the greeter.
G18 observed the grant in force when the desktop appeared.
[Current GDM entry binding](Screen-Time.md#gdm-entry-binding)

It starts exactly as **Use saved time** starts it: the one-time grant ends at
that moment + daily allowance left + the amount of the one-time grant saved.
Daily allowance and the one-time grant then count as one unbroken period.
Daily allowance starts counting only when the desktop opens, so the seconds in
between come off the one-time grant. A loss of up to 10 seconds is acceptable.

- A key press on the lock screen does not start it. The child is not in the
  desktop.
- **Request & use now** is unaffected and starts at once, wherever the child
  is.
- **A child in the desktop has no one-time grant saved.** Entering starts it,
  and **Request & Use Later** needs a stopped timer. Only a failure leaves one
  saved: the sign-out of Pause timer fails after the grant was saved, the entry
  step fails during an unlock, or a raw console switch skips the sign-in screen.
  The child then plays on daily allowance, and the child panel shows that time
  only. The card still shows the one-time grant saved.
- If the desktop fails to open after the check passed, that counts as leaving
  without Pause timer.

With daily allowance used up, a one-time grant saved starts only at the station
with **Use saved time**. GNOME never checks the password on the locked-out
screen, so nothing can start there (G15). Signing in, and going through the
sign-in screen, follow the same rule: the product refuses them, and the one-time
grant stays saved. After **Use saved time** the child signs in or unlocks as
usual (G14).

Entering waits while the product finishes another change or recovers from an
interruption. If that does not finish in time, the sign-in or unlock is refused
and nothing is lost. The child tries again. A one-time grant saved that cannot
be read also refuses entry, because the product cannot tell what to start.

GDM ignores a refusal from the `account` step at an unlock. The product
therefore checks that it is ready in the `auth` step, which can refuse a sign-in
and an unlock alike, and starts the grant in the `account` step. Only a problem
that begins between the two steps of an unlock can still let the child in. The
child then plays on daily allowance and the one-time grant stays saved.

### Request & Use Later needs a stopped timer

**Request & Use Later** goes to the parent only when the card says **Timer
paused** or nothing is left. While the card says **Timer running**, the click
explains to pause first and nothing changes. An approval then only adds minutes
to the one-time grant saved. It never locks the child out and never changes
running time.

- In the desktop a timer is always running, so the overlay explains in practice.
  The child uses Pause timer and makes the request at the station. The broker
  refuses the request from the overlay while daily allowance is left, even if
  the card has not caught up with GNOME yet.
- A locked child who touched the keyboard is counting (G3). The station then
  explains too, until GNOME stops counting or Pause timer signs the child out.

### Rest of the day cannot be extended or saved

While Rest of the day is running, **Request & use now**, **Request & Use Later**
and **Pause timer** all show the same explanation and nothing changes. The only
request that reaches the parent is **Request & use now** for Rest of the day
with soft-blocked apps allowed while their time ends before midnight. It keeps
the midnight end and gives soft-blocked apps time until midnight. A request
without them changes nothing, because an approval without them keeps their
time ([approvals](Soft-App-Time.md#approvals)), so it shows the explanation. With soft-blocked apps allowed until midnight, their time ends
at midnight too, and the desktop locks then, with or without one open, although
the new day's allowance has started ([soft-app end](Applications.md#soft-app-end)).

When Rest of the day is chosen and not running, **Request & Use Later** explains
that it cannot be saved.

[Explanations](../Request-and-Use-Later-Design.md#explanations) owns the wording
and which dialog appears first. It also covers a deadline from outside the
product that does not end at midnight.

### Pause timer

Pause timer always ends in a state where nothing ticks, with any one-time grant
saved. Rest of the day is the exception.

| Situation | What Pause timer does |
| --- | --- |
| Daily allowance ticking, or daily allowance left with a one-time grant running in the overlay | Warn, then save any running one-time grant and sign the child out. |
| Daily allowance used up, one-time grant running | Lock, then save the one-time grant. The overlay asks first. The station just saves. |
| Daily allowance paused, one-time grant running at the station | Save the grant while the daily allowance is paused. |
| Rest of the day | [Explain](#rest-of-the-day-cannot-be-extended-or-saved) that the child can come back until midnight. Nothing changes. |

- **Pausing daily allowance means signing out.** A lock is undone by one key
  press on the lock screen or by coming back to it (G3). Only sign-out stops
  the count for good (G5). A running one-time grant is saved first, because its
  end time would keep running while the child is signed out (G11).
- **Pausing a one-time grant with daily allowance used up means lock first,
  then clear the grant.** The lock makes GNOME record the stretch, which starts
  Malcontent's timer service, so the clear reaches GNOME (G6, G9). GNOME then
  refuses to unlock until the one-time grant saved is started (G15). At the
  station the child's desktop may be idle already, so a Malcontent request
  comes first to start the service.
- **Pause timer saves everything that is left of the one-time grant, with daily
  allowance spent first.** For a pause without a lock, the broker calculates
  the one-time grant part shown on the card at the
  [five-second cutover](Screen-Time.md#saved-time-transfers). If the transfer
  fails, **PauseAllowance** stops before signing the child out.
- A confirmed **PauseAllowance** action still saves the running grant and signs
  the child out if GNOME stops counting before the action runs.

### Leaving without Pause timer saves nothing

Lock, the idle delay, sign-out through GNOME's menu, suspend, lid-close and
restart do not save a running one-time grant. Its end time stays where it is
and daily allowance waits, so every minute away comes off the one-time grant
part (G7, G11). Only Pause timer saves what is left.

### A one-time grant that adds nothing

A one-time grant is shown as running while it still adds time. Once it adds
nothing, the status and button follow daily allowance only, and the formula
shows the one-time grant as **0m**.

- With daily allowance used up, the one-time grant stops adding time exactly
  when its end time passes. GNOME locks and the card shows that nothing is
  left.
- With daily allowance left, the one-time grant can stop adding time before its
  end time passes: when the child was away without Pause timer for as long as
  the one-time grant part was worth, or at midnight (G13, G19). The card then
  shows **Daily allowance paused** or **Daily allowance running** with the
  usual button. Nothing happens on the desktop.

### Midnight

Nothing extra happens at midnight. GNOME keeps the one-time grant end time and
starts the new allowance in full (G19). The card follows the same formula with
the new allowance. The child's total never gets smaller at midnight: the new
allowance takes the place of one-time grant time, so only the one-time grant
part shrinks. Pause timer saves the part the card shows at that moment.

### A parent changes the daily limit

While a one-time grant is running, the product moves the one-time grant end
time by the same amount as the daily limit, so the one-time grant part stays
what it was. Without that step GNOME would move only the daily allowance end
(G7), and the one-time grant part would change by the opposite amount. A
one-time grant saved and Rest of the day are left as they are.

### Keep GNOME's lock-out time current

GNOME does not recalculate when the child comes back (G8), and a change can
miss GNOME while Malcontent's timer service is stopped (G9). Whenever the child
comes back, and after every change to a one-time grant or limit, the product
has the open stretch recorded through Malcontent, which always triggers a
recalculation.

### Nothing left

GNOME provides the lock, not the sign-in block. It will not unlock at the
lock-out time (G15), but it starts a new session and locks it a second later
(G16). Blocking sign-in with nothing left is the product's job. A one-time
grant saved does not open the desktop by itself once daily allowance is used up.
The child starts it at the station first.

## Every state

A child never has a running one-time grant and a one-time grant saved together,
and Rest of the day replaces both, so the list is complete.

| State | When | Card shows | Button | Click does |
| --- | --- | --- | --- | --- |
| **No one-time grant** | | | | |
| Daily allowance paused | Daily allowance left, GNOME not counting | Timer paused | **SIGN IN NOW** | Station: back to sign-in. Overlay: closes back to the desktop. |
| Daily allowance running | Daily allowance left, GNOME counting | Timer running | **Pause timer** | Warning, then sign out. |
| Nothing left | Daily allowance used up | No approved time available | **Request more time** | Opens Request time. |
| **One-time grant saved** | | | | |
| Daily allowance paused, one-time grant saved | The child is away from the desktop with daily allowance left | Timer paused | **SIGN IN NOW** | Starts the whole one-time grant saved, on top of daily allowance left. Entering the desktop does the same. |
| Daily allowance running, one-time grant saved | Daily allowance is ticking and the one-time grant saved has not been started: after a key press on the lock screen, or after a [failure](#entering-the-desktop-starts-a-one-time-grant-saved) | Timer running | **Pause timer** | Warning, then sign out. The one-time grant stays saved. |
| Daily allowance used up, one-time grant saved | Daily allowance used up. The child is signed out, or locked out of an open desktop | Timer paused | **Use saved time** | At the station. Starts the one-time grant saved. The child can then sign in or unlock. |
| **One-time grant running** | | | | |
| Daily allowance paused, one-time grant running | The one-time grant runs on the clock while daily allowance waits | Timer running | **Pause timer** | Station: saves what is left of the one-time grant. Overlay: warns, then saves the grant and signs the child out. |
| Daily allowance running, one-time grant waiting | The child is in the desktop with daily allowance left. The card counts daily allowance down first | Timer running | **Pause timer** | Warning, then save the one-time grant and sign out. |
| Daily allowance used up, one-time grant running | Daily allowance used up. The child is playing on the one-time grant, or is away while it runs | Timer running | **Pause timer** | Overlay: confirm, then lock and save the one-time grant. Station: save the one-time grant. |
| **Outside the grid** | | | | |
| Rest of the day | Rest of the day approved | Timer running, **Approved until** midnight | **Pause timer** | Opens the explanation "You can already use the computer until midnight." The request buttons follow the [app-choice exception](#rest-of-the-day-cannot-be-extended-or-saved). |
| Status unknown | GNOME's state cannot be read | Time status unavailable | **Try again** | Reads the status again. |

The action for saved time reads **SIGN IN NOW** while paused daily allowance
remains and **Use saved time** when daily allowance is used up. While daily
allowance ticks, Pause timer is the only button on the card.

On the Request time tab, **Request & Use Later** reaches the parent from four
states: Daily allowance paused and Nothing left, and the same two columns with a
one-time grant saved. With daily allowance left, these paused states permit
deferred requests only at the station. The overlay treats the allowance as in
use even if GNOME has yet to count the latest input.

**At the station.** The child's desktop can still be counting while the station
is in front (G4), and a locked-out child who touched the keyboard is counting
too (G3). So the station can show any state of the middle column, and it shows
the truth: **Daily allowance running**, with Pause timer signing the child out
while the station stays in front. **SIGN IN NOW** appears, and **Request &
Use Later** reaches the parent, once GNOME stops counting.

## Every transition

| From | What happens | To | Notes |
| --- | --- | --- | --- |
| **Pause timer** | | | |
| Daily allowance running | Pause timer | Daily allowance paused | Warning first. Unsaved work is lost. |
| Daily allowance running, one-time grant saved | Pause timer | Daily allowance paused, one-time grant saved | The one-time grant saved is untouched. |
| Daily allowance running, one-time grant waiting | Pause timer | Daily allowance paused, one-time grant saved | The one-time grant is saved, then the child is signed out. |
| Daily allowance paused, one-time grant running | Pause timer at the station | Daily allowance paused, one-time grant saved | Saves what is left of the one-time grant. |
| Daily allowance paused, one-time grant running | Pause timer in the overlay | Daily allowance paused, one-time grant saved | Warns, saves what is left of the grant and signs the child out. |
| Daily allowance used up, one-time grant running | Pause timer | Daily allowance used up, one-time grant saved | Lock, then save and clear the one-time grant. GNOME then refuses to unlock. |
| Rest of the day | Pause timer | Rest of the day | Explanation only. |
| **Other buttons** | | | |
| Daily allowance paused | SIGN IN NOW | Daily allowance running | As soon as the child is back at the desktop or its lock screen. |
| Daily allowance paused, one-time grant saved | SIGN IN NOW | Daily allowance paused, one-time grant running | At the station. The one-time grant clock starts at the click. Entering the desktop then moves the card to Daily allowance running, one-time grant waiting. |
| Daily allowance used up, one-time grant saved | Use saved time | Daily allowance used up, one-time grant running | At the station. Takes effect at once, also for a locked-out child. |
| Nothing left | Request more time | Nothing left | Switches to the Request time tab. |
| **The child enters the desktop** | | | |
| Daily allowance paused | Enters | Daily allowance running | |
| Daily allowance paused, one-time grant saved | Enters | Daily allowance running, one-time grant waiting | The one-time grant saved starts on entry. With 1 h of daily allowance and a 30 m one-time grant saved the child has 1 h 30 m without a break, then GNOME locks. |
| Daily allowance running, one-time grant saved | Unlocks | Daily allowance running, one-time grant waiting | Typing the password is a key press, so GNOME is already counting when the password is accepted. An unlock from Daily allowance paused, one-time grant saved passes through this state. |
| Daily allowance paused, one-time grant running | Enters | Daily allowance running, one-time grant waiting | The time away has come off the one-time grant. |
| Daily allowance used up, one-time grant saved | Tries to sign in or unlock | Same state | Refused. The child starts the one-time grant saved at the station. |
| **The child leaves without Pause timer** | | | |
| Daily allowance running | Leaves | Daily allowance paused | |
| Daily allowance running, one-time grant saved | Leaves | Daily allowance paused, one-time grant saved | |
| Daily allowance running, one-time grant waiting | Leaves | Daily allowance paused, one-time grant running | The one-time grant now runs down on the clock. Nothing is saved. |
| **A key press on the lock screen, without unlocking** | | | |
| Daily allowance paused, one-time grant saved | Key press | Daily allowance running, one-time grant saved | GNOME counts daily allowance for the idle delay. The one-time grant saved is not started. |
| Daily allowance paused; Daily allowance paused, one-time grant running | Key press | The state to its right in the grid | GNOME counts. |
| **Time runs out** | | | |
| Daily allowance running | Daily allowance runs out | Nothing left | GNOME locks the screen and refuses to unlock. |
| Daily allowance running, one-time grant saved | Daily allowance runs out | Daily allowance used up, one-time grant saved | GNOME locks. The child starts the one-time grant saved at the station. |
| Daily allowance running, one-time grant waiting | Daily allowance runs out | Daily allowance used up, one-time grant running | Play continues: the lock-out time is the one-time grant end time. |
| Daily allowance running, one-time grant waiting | The one-time grant stops adding time | Daily allowance running | Play continues. During unbroken play the one-time grant part does not shrink, so this happens at midnight, or is already the case when the child comes back. |
| Daily allowance paused, one-time grant running | The one-time grant stops adding time while the child is away | Daily allowance paused | Nobody is playing, so nothing is interrupted. Daily allowance is untouched. |
| Daily allowance used up, one-time grant running | The one-time grant end time passes | Nothing left | GNOME locks at the one-time grant end time. |
| Rest of the day | Midnight | Daily allowance running or Daily allowance paused | The new day's allowance starts in full. If soft-app time ends at midnight, the desktop locks under the [soft-app end rule](Applications.md#soft-app-end). |
| **A parent acts, or the day changes** | | | |
| Any except Rest of the day | Request & use now approved | One-time grant running or waiting, same column | Starts at once, wherever the child is. |
| Daily allowance paused; Daily allowance paused, one-time grant saved | Request & Use Later approved | Daily allowance paused, one-time grant saved | Adds the minutes to the one-time grant saved. |
| Nothing left; Daily allowance used up, one-time grant saved | Request & Use Later approved | Daily allowance used up, one-time grant saved | Adds the minutes to the one-time grant saved. |
| Any with Timer running, except Rest of the day | Request & Use Later clicked | Same state | Explains to pause first. No request is sent. |
| Any except Rest of the day | Rest of the day approved | Rest of the day | Replaces any running one-time grant or one-time grant saved. |
| Rest of the day | Request & use now or Request & Use Later clicked | Same state | Explanation only, except for the next row. |
| Rest of the day | Rest of the day with soft-blocked apps approved while their time ends before midnight | Rest of the day | The end stays midnight. Soft-blocked apps are allowed until midnight. |
| Any | Midnight | Daily allowance renews | The used-up column moves to paused or running. A running one-time grant keeps its end time and adds only what reaches beyond the new allowance. |
| Any, one-time grant running | A parent changes the daily limit | Same state | The one-time grant end time moves by the same amount, so the one-time grant part stays what it was. |

## Worked examples

Riley has 1 h of daily allowance and a 30 m one-time grant saved.

**Unbroken play.** Riley signs in at 10:00. The one-time grant starts and ends
at 11:30. The card counts daily allowance down until 11:00, then the one-time
grant until 11:30, and then GNOME locks.

**Pause timer.** Riley signs in at 10:00 and presses Pause timer at 10:20.
GNOME has charged the 20 minutes to daily allowance, so 40 m of daily allowance
is left. The lock-out time is 11:30, 70 minutes away, so the one-time grant
part is 70 − 40 = 30 m. The 30 m is saved and Riley still has 70 minutes in
total.

**Leaving without Pause timer.** Riley signs in at 10:00 and shuts down at
10:20. The one-time grant end time stays at 11:30 and daily allowance waits at
40 m.

| Riley returns at | Daily allowance left | One-time grant left |
| --- | --- | --- |
| 10:40 | 40m | 10m |
| 10:50 or later | 40m | 0m |

From 10:50 the card shows **Daily allowance paused** at the station, or
**Daily allowance running** in the desktop, with 40m + 0m.

**Approved at the station, then in and out of the desktop.** Riley instead has
15 m of daily allowance and no one-time grant. A parent approves 30 m with
**Request & use now** at the station. The one-time grant ends 45 minutes later.

| Minutes since approval | What Riley did since the row above | Total | Daily allowance left | One-time grant left | Part that ticked |
| --- | --- | --- | --- | --- | --- |
| 0 | Approval at the station | 45m | 15m | 30m | |
| 5 | Stayed signed out | 40m | 15m | 25m | One-time grant |
| 10 | Played | 35m | 10m | 25m | Daily allowance |
| 15 | Locked the screen and left | 30m | 10m | 20m | One-time grant |
| 35 | Stayed away | 10m | 10m | 0m | One-time grant |

After that nothing ticks until Riley comes back. Riley was away for 30 minutes
in total, which used up the one-time grant part, and has 15 minutes of play
altogether. Playing straight through would have given 45 minutes.

## Verification scope

The GNOME and Malcontent behaviour was verified on Fedora 44 and Fedora 45,
which are treated as one class with Ubuntu. Allowed hours combined with a
one-time grant, a second session of the same child, a power cut during use, and
clock or time-zone changes during a session were not verified.

**Known limitation.** With GNOME's automatic screen lock turned off, a suspend
does not mark the session idle. GNOME records the stretch before the suspend,
and logind still reports that stretch as open, so the product can count that use
twice and show too little daily allowance. Until the next lock, idle period or
sign-out, an approval can then add too little time, and Pause timer can save too
much of a running one-time grant.
