# Parent, child, and shared request UI

[System design overview](../System-Design.md)

The Parent App manages policy; the child extension presents remaining time and
opens a request overlay; the dedicated kiosk offers requests without desktop
management. Overlay and kiosk share one GTK request form.

Implementation: [Parent](../../parent/oh_no_parent_control_parent/main.py),
[child extension](../../child/extension.js),
[request application](../../kiosk/oh_no_parent_control_kiosk/main.py),
[request content](../../kiosk/oh_no_parent_control_kiosk/request_content.py),
[selector storage](../../kiosk/oh_no_parent_control_kiosk/selection_store.py).

## Main flows

- **Manage:** Parent selects a child, loads preferences, applications and time
  status, and serializes automatic saves in interaction order. Initial selector
  loading and later child changes share one handler, recovering the extension
  for a saved enabled screen-time control before settings become editable.
  Recovery failures report an error and leave management available. App-policy saves
  can close that child's newly blocked applications across retained sessions.
  Background refreshes show a nonmodal status when the broker is unavailable,
  including its guarded package-migration pause; their existing refreshes recover
  without blocking the open window. Initial account discovery, user actions,
  authorization refusals and other errors retain their normal error handling.
  Screen-time changes use `SetParentControl`. Revocation confirms that blocked
  apps will close, lists running soft-blocked apps using catalogue names/icons,
  and stays bound to the reviewed child.
- **Session entry:** Extension startup and unlock call `PrepareOwnSession`
  for an early check after the PAM helper's `EnterDesktop`. The broker
  [retries independently](Applications.md#session-entry-reconciliation) and restores strict
  app policy after the soft-app end time and for an expired or pause-ended
  grant; current grants with soft-app time left or none ever, and zero-duration
  records, are no-ops. The extension neither decides nor requests the
  [soft-app end](Applications.md#soft-app-end) lock.
- **Child request:** The panel opens the shared form fullscreen on GNOME's Primary
  Display, falling back to Mutter's choice when it is unknown. `GetOwnAccount`
  fixes the child selector; submission uses `RequestOwnAccess`. Cancel/Escape
  closes the overlay; successful approval confirms for three seconds then closes.
- **Kiosk request:** The form selects eligible children and approvers and calls
  `RequestAccess`. Every normal exit returns to the system account list.
  GDM restores the list on logout. The [Plasma login managers](Plasma.md#current-sddm-station)
  need an explicit switch before logout only when the seat has another desktop.
  The kiosk GNOME session disables XDG autostart, starts its compositor, station,
  notification provider and authentication agent, and excludes Ubuntu's
  systemd-started Apport units only within that session. GNOME session-manager
  registration happens while idle; sign-out acknowledgement and a 750 ms exit
  deadline bound handoff, with app-unit `OnSuccess` shutdown as fallback.
  An externally cancelled sign-out leaves the idle form open.

Both forms require loaded accounts/preferences, an enabled screen-time toggle
and no pending request. The kiosk broker method has broader permission than
this UI guard; see [transactions](Broker.md#authorization-and-grant-transactions).
Invalid custom text leaves Request enabled but validation rejects submission
before preference saving or authentication.

Submission snapshots child, approver, duration and soft-app choice. Preference
save, authentication-agent preparation and approval callbacks belong to that
request and stage; disposed or completed requests cannot affect a later one.
Agent preparation uses the resolved language after preference saving. Destroying
the form invalidates callbacks; the broker separately owns cancellation and
[effect admission](Broker.md#request-lifetime-and-effect-admission). Language
selection and human password-entry time do not gate request lifetime.

### Approved time on both request surfaces

Both surfaces show the same gray background while loading account details,
preferences, and the first time status. Once the opening page is selected,
the artwork and complete form fade in together. The packaged background
decodes while GTK builds the controls. Both finish before mapping, and
artwork animation waits for the reveal. Initial language setup opens
over the loaded form. During startup, Escape closes the child overlay or
returns the kiosk to sign-in. Approved time opens if the first snapshot shows
a positive balance. Request time opens when the balance is zero, there is no
eligible child, screen-time control is off, or the first read ends with a busy
or unavailable status. An explicit tab choice stays selected.
The request split menu offers **Request & Use Later** as its only option. Both
request actions share the footer estimate, which adds remaining daily time,
running or saved fixed credit, and the requested duration. When **Rest of the
day** is chosen or already running, the footer shows that access ends at
midnight. A request that cannot help opens an informational dialog and sends
nothing. The
[explanations](../Request-and-Use-Later-Design.md#explanations) own when each
dialog appears and its wording. The form binds actions and asynchronous status
to the selected child and the broker revision.
During a mutation it suspends tab and action input. Ordinary grant expiry
returns the remaining daily balance on the first verified read. A status read
that finds the broker busy or recovering retries after 1, 3 and 10 seconds.
When checking a balance after the form opens, Approved time shows **Loading
time status…** and a disabled **Loading…** button. If the broker is still busy
after the retries, or the status is unavailable, the form offers **Try again**.

Approved time uses the same view and timer-state projection in both forms.
The [Approved time states](Approved-Time-States.md) design owns that
projection: the capsule text, the button for each state and every move between
states. The card shows the remaining total above the daily allowance and
one-time grant contributions, using the same labels and duration formatting as
Parent. The timer capsule sits beside the **Remaining time** heading, the
breakdown sits in a rounded, lightly bordered box, and the soft-app capsule is
centered below it. The timer capsule uses static icons and its caption carries
the state for assistive technology. The hourglass beside the remaining time
turns on the backdrop's redraw loop while the timer runs. The paused
hourglass stays still and has a pause badge. Both the hourglass and the total
use green for running and red for paused. The breakdown always shows both
contributions.
Between reads the form advances the total and breakdown together on the
clock's second boundaries. Daily allowance counts down first while the last
`GetGrantStatus` reply says `counting`. A running grant keeps its end time and
adds only what reaches beyond the daily allowance. Saved time stays still. The
soft-app capsule's time counts down with a running grant and stays still with a
saved one. While the reply reports soft-app time left, the [footer
hint](Soft-App-Time.md#the-hint-in-the-footer) says that the screen will lock when
game time ends. When the reply reports a game still open that entering would
close, its message replaces the sign-in and pause hints. The broker calculates
balances and confirms pausable credit at cutover. A deadline shows its end time
in the footer and **Pause timer** opens an informational dialog. **Got it** and
Escape dismiss the dialog without changing the grant or locking the screen.

While the Approved time tab shows time left, the form reads `GetGrantStatus`
every five seconds to track changes in GNOME's counting state and running apps.
The form also refreshes every 30 seconds in other states. A busy reply to one of
these reads keeps the card. Both forms offer **Pause timer** whenever daily
allowance is ticking. The shared warning explains sign-out
and unsaved work, defaults to Cancel, and binds confirmation to the selected child. The broker performs
sign-out through [PauseAllowance](Broker.md#allowance-pause).
For paused allowance, **SIGN IN NOW** closes the overlay back to the child's
desktop or returns the station to sign-in with the usual three-second countdown.
If a saved grant exists, the button starts it first. **Use saved time** is the
caption when only a saved grant remains.

Deferred approval and every pause at the kiosk stay in the form and refresh
the balance. Both forms show **Pausing timer…** and **Starting timer…** while
those actions are pending, centered vertically in the Approved time panel at
the form's previous height. The refreshed paused balance keeps that space.
Deferred approval never locks the child out.
With daily allowance used up, pausing a fixed timer from the overlay asks for
lock confirmation, defaulting to Cancel. The overlay closes after a successful
lock and transfer. A failed deferred approval shows the error and refreshes
status. Using saved time at the station shows **Timer running** and returns to
sign-in. After a change to running time, the overlay requests a refresh through
its registered session-bus name. GNOME verifies the process it launched.
The [Plasma panel](Plasma.md#request-station-and-child-panel) follows the
owner of the registered name across repeat launches. Both refresh the
usable-time deadline on overlay actions and exit. The
[public IDs](../TestAutomation/Application-UI-API.md#shared-request-form-and-language-chooser)
identify the controls.

The hidden, publicly readable desktop entry for application ID
`com.puffyslippers.OhNoParentControl.ChildRequest` supplies the overlay's dock
identity and product icon without adding an app-grid entry.

## Application UI API

Parent, request windows, shared dialogs and the child panel expose the versioned
session-bus `ApplicationUI1` protocol. The
[API reference](../TestAutomation/Application-UI-API.md) owns methods, endpoints,
canonical values and dynamic IDs.

Desktop-neutral clients call GTK, GNOME and Plasma adapters that use existing widgets,
signals and user handlers. Language-independent selector values survive
translation and popup changes. Page visibility, sensitivity, modal ownership,
target uniqueness and broker authorization remain authoritative. Registration
follows application lifetime. Same-user credentials, bounded operations,
owner-pinned clients and single-use mutations prevent stale input or silent
retries. Input completion does not prove a backend save.

External authentication retains its provider boundary. Feedback's explicit-path
file operations reuse the same loader and writer as its interactive file dialogs.
Arbitrary DOM selectors, supplied JavaScript, HTML injection and geometry are
not substitutes for a missing product API operation.

## Public automation identities

Stable semantic IDs also remain available to assistive technology. GTK helpers
set Builder IDs and effective disabled state; Shell helpers publish ATK IDs.
CSS/actor names and translated labels alone are not identities. Product tests
use the [Application UI API](#application-ui-api), with control inventory owned
by its reference.

Compatibility metadata includes identified window-control owners, menu/row
activation actions, mapped-window focus actions and explicit dialog owner
relations. Toolkit-generated title buttons are permitted only below the
identified `*-window-controls` owner. Validation errors appear in accessible
descriptions as well as visually.

Parent's read-only `Accessibility1.GetNativeSurfaceTransform("parent-window")`
returns a fresh GTK native offset only for one mapped, visible, active window.
It synchronizes the display and revalidates ownership before returning; it
exposes neither input nor policy. This geometry metadata is not a product-test
input route.

Dynamic account IDs use UIDs in separate child/approver namespaces. App rows use
launcher hashes with explicit state and match-rule suffixes; match dialogs also
identify their app. Feedback content exposes stable DOM IDs through WebKitGTK's
public attributes; WebKit's transient `AccessibleId` is not the DOM ID.
The finite packaged editor adapter supplies product input/readback.

Missing or incomplete observations do not prove absence. Closure requires a
fresh complete negative observation and a positive surrounding surface.
External providers require scoped ownership, ambiguity, input and result guards
under the [UI automation mandate](../Mandates/UI-Automation-Mandate.MD).

## Personal language selection

Parent/overlay load their caller's language; kiosk loads the selected child's
saved language and AccountsService desktop-language fallback. Empty preferences
open a modal chooser. Parent and request screens have separate chooser UIs,
sharing catalogue order, native names, locale resolution and search across
native/English names and IDs. Unsupported defaults resolve to English.

The chooser remains transient/modal; outside clicks and window-manager close
do not dismiss it. Selection translates the chooser privately in place.
Cancel discards the candidate and continues with the default, leaving an unset
preference to prompt next launch or kiosk child selection. Save persists through
the caller-scoped or kiosk-selected-child API before applying the new context.
Failure retains the candidate for retry. Preferences reopens the chooser.

Development previews start with the session language when no preview language
is saved. Their Preferences menus open the chooser on demand.

Parent paints setup before beginning management loading, and applies saved
language before revealing content. Fatal discovery dismisses setup and shows
the startup error report; late replies cannot reopen destroyed UI.
Kiosk child changes invalidate superseded language replies. Relabeling existing
widgets preserves drafts and avoids rebuilding the form. Request controls wait
for initial setup completion. Shared dialogs inherit their owner's context.

Chooser IDs include `language-dialog`, `language-search`, `language-list`,
`language-choice-<lowercase-id>`, `language-continue` and `language-cancel`;
owning content exposes language-loading/ready state. Resolution and translation
lifecycle belong to [Localization](Localization.md).

## Parent release notes

Parent queries the latest upgrade's notes asynchronously. The
[backend](State.md#whats-new-backend) owns audience, installation eligibility and
acknowledgement. Matching notes remain manually available before About even
after acknowledgement; no match hides the menu item.

Automatic presentation waits for language setup, successful account discovery
and absence of another modal. Each window attempts it once. Fatal startup or
closure invalidates late replies. Closing a successfully mapped note acknowledges
it; failed persistence retains eligibility and reports a nonfatal notice.
Querying or attempting presentation alone never consumes eligibility.

The native Markdown renderer supports headings, paragraphs, lists, quotes,
separators, fenced code, inline emphasis/code and HTTP(S) links. Raw HTML and
images remain literal and load no resources. Notes inherit the Parent context,
with each release translated through its own versioned catalogue before combining
content under version headings. One installed-version acknowledgement covers the
combined dialog. Supplied See More links use the system
URI handler.

### Kiosk and child overlay release notes

Request surfaces use the same child audience and acknowledgement record.
Overlay uses own-account methods; kiosk uses selected-child methods.
Automatic notes wait for language setup, an idle request page and no owned
modal, with at most one attempt per child/window. Child changes dismiss old
dialogs without acknowledgement and invalidate pending reads/writes.

Continue, close or Escape acknowledges only successfully mapped notes.
Optional-note failures leave requests usable and acknowledgement failures retain
eligibility. Both surfaces share the renderer and `whats-new-*` IDs. The overlay
opens HTTP(S) links; kiosk shows labels as text and omits See More.

## Child reminder preferences

The shared preferences window has Language, Reminders and Preset Times tabs,
with persistent Cancel/Save controls. Backend lists are authoritative, including
empty lists; failed loads offer retry rather than invented defaults.
Editor Save changes a dialog draft; editor Cancel discards the edit; main
Cancel discards all unsaved changes.

Preset Times displays sorted editable durations plus locked Rest of the day
and Custom value choices. Backend bounds, uniqueness and list limits apply.
Editors accept decimal minutes/hours, reject nonnumeric, nonfinite or exponent
input, accept a trailing decimal point, and round new values half-up to one
decimal before validation. Existing whole-second values keep their precision
until edited. A removed selected preset becomes its equivalent Custom value;
an empty list retains the two fixed choices. New-duration suggestions start at
30 minutes for an empty list, otherwise the largest duration plus an hour (or
minute when necessary); duplicates cannot save.

Reminder rows sort by trigger seconds and show literal custom text or translated
default text plus trigger duration. Editors require whole minute/second values
and reject equal trigger times across units. New text is limited to 50
characters; longer existing backend text may remain unchanged while its trigger
is edited. The fullscreen switch preserves its saved value while disabled
during loading/saving or for an empty list.

Main Save writes changed presets, reminders, then language. A later failure
retains the draft and tracks earlier successful writes so retry does not repeat
them. Preset updates preserve current request/soft-app choices. Child revisions
and dialog disposal invalidate stale replies. API ownership and limits are in
[State](State.md); dialog lifetime IDs bind automation to the current draft.

Reminder Preview uses the editor's literal text or translated default, duration
and language without saving or altering real thresholds. Invalid timing disables
Preview; failures retain the edit. Previews always use Critical urgency even
when real reminders are configured to wait outside fullscreen.
Closing the editor also dismisses replies
arriving after disposal. The button temporarily indicates “See screen top”.

Ordinary child desktops use the extension's bounded
`ReminderPreview` session-bus service. It validates sender credentials, limits
text/concurrent lookups, rejects locked/greeter sessions and closes on sender
loss/disposal. Legacy preview methods remain compatible; sender-scoped IDs
prevent an old close from dismissing a newer banner. Real reminders and previews
share one slot; a threshold replaces a preview immediately.

The dedicated kiosk instead runs a bounded freedesktop notification provider
with one active banner, packaged artwork and escaped literal text. It does not
log reminder content or start in ordinary desktops. GNOME Kiosk's notification
client tag keeps its monitor-wide transparent top strip above fullscreen apps.

The GNOME and kiosk renderers share a wrapped, scalable card with product logo, discrete
one-second progress segments and Preferences/Dismiss icon actions with translated
accessible names/tooltips. They inherit desktop fonts and language fallbacks.
At delivery, 60 seconds or more uses a five-second/five-segment display; shorter
positive durations use one segment per remaining second and persist after zero
until dismissed, replaced or locked. Legacy previews without duration have no
bar. Live child balances update the bar even with custom text.

Plasma draws the same card in its [own popup](Plasma.md#request-station-and-child-panel).
The GNOME child renderer uses owned Shell top chrome and notification models without
registering with the message tray, whose timeout cannot express this persistence.
Like Shell's banners, it uses the Primary Display: High urgency waits while that
display is fullscreen; Critical appears above it. It repositions on display
changes without stealing focus or restarting its deadline. Visible chrome
holds one balanced Mutter unredirect inhibition; hiding, replacement, lock,
monitor loss, failure and disposal release it. Suppressed banners take no hold.
Timers, signals, actors and tooltips are disposed with their banner.

Preferences dismisses the banner and opens the existing request app's Reminders
tab, or launches the overlay with `--preferences`. Request menu/setup opens
Language. See [notification delivery](Screen-Time.md#remaining-time-notifications)
for threshold scheduling and enforcement independence.

## Localization infrastructure

[Localization](Localization.md) owns gettext contexts, language resolution,
catalogues, formatting, packaging and translation lifecycle. Language changes
preserve frontend models and in-progress work.

## Parent controls and shared information

Parent first shows blank framed sections, then checks broker permission on a
worker and reveals each section as its data becomes ready. Reactivation reuses
the window; closure invalidates late replies.

Only exact `Error.RebootRequired` opens the shared restart modal; generic errors
and global OS reboot markers do not. Parent replaces its blank window; request
forms retain ordinary exit behavior. Kiosk's available read endpoints resolve
the selected child's language before showing the notice, bypassing setup.
Repeated callbacks share one modal. Close exits without reboot; Reboot now
calls logind `Reboot(true)` as the user, preserving OS authorization/inhibitors.
Child App first leaves full screen and waits for the compositor to confirm it.
Ubuntu 26.10's Shell crashed when shutdown ended a session holding the
full-screen overlay; the crash report then interrupted the next sign-in.
Failures restore the overlay's own full screen and choices with a localized
error; repeated activation is disabled while pending. Only exact Parent
`AccessDenied` instead shows Administrator Required without a password challenge. Outages use startup error reporting.

Screen Limits offers 0/15/30/45-minute presets, then half-hours through 1410;
custom whole minutes are 0–1439. The backend also accepts 1440. Editing is
disabled while control is off, retaining the displayed allowance. Custom saves
debounce 350 ms and commit on Enter/focus leave; unchanged values do not save.
Draft/focus/caret survive successful saves, while interacting controls remain
serialized. Invalid edits keep the last saved value; reload clears rejected
drafts.

Keyboard preset input buffers exact `m`/`h` matches or Custom without changing
the committed choice. Enter confirms, Escape/closure/focus leave/reload discards.
An exact match clears buffered text while retaining its pending choice, allowing
another complete choice before confirmation; no rounding selects a preset.
The popup scrolls pending choices into view and keeps Custom visible. Controls
have an identified focus recipient and native popup traversal.

Parent refreshes managed accounts every five seconds, coalesces reads and keeps
selection stable. If the selected account disappears it loads the first remaining
child; empty lists show an explanation and disable the child picker and management
controls. Time status refreshes every 30 seconds and when Parent becomes active.
An invalid-target background status error first checks the current eligible
account list. Confirmed absence triggers account refresh instead of an error
report for the removed child; other errors retain normal reporting.
Revoke is available when idle with a positive displayed total, pending grant
recovery, or running soft-blocked apps, including zero-time locked desktops.
The confirmation explains when it clears saved time. Revocation leaves daily
allowance intact.

App Limits caches each child's loaded catalogue for the window's lifetime and
reuses it when switching children, rebuilding rows with freshly loaded policies.
Rows build in batches and reveal a fully prepared table after a GTK frame. The
loading mask remains fixed to the viewport. Unlike account discovery, catalogues
do not periodically refresh: reopen Parent for added/removed launchers. Changing
Parent's language invalidates all cached catalogues; removed accounts lose their
cached lists. Failed loads are retried on reselection. Broker save-time target
resolution still uses current state. Search combines independent
multi-category match/access filters. Access changes autosave; match editing has
Save, Cancel and immediate Reset to Default.

Isolated rule-generation warnings identify affected apps, explain possible
unrestricted versions and open one error report per changed warning set while
management stays usable. Warnings refresh on selection/save/status polling.
Local app identities do not enter automatic drafts. Transient discovery errors
retry in an already-authorized window; denial and pre-authorization failure
remain closed.

Saved overrides and disappeared-launcher policy survive later visible-row saves.
Failed saves restore confirmed preferences; after irreversible termination
failure the broker may have retained stricter state, loaded on reopen.
Empty/unrelated precise rules reject locally. Basenames expand against a sole
native target directory; wildcard rejection follows broker save/report handling.
Saving the detected default or Reset clears the override.

**Known limitation:** explicit precise overrides have
`user_saved_match_rule=true` with no patterns, but restoration selects
`_default_match_rule`. For apps with suggested wildcards, reselection, reopening
or failed-save recovery displays that wildcard; a later save may persist it.
Custom wildcard overrides round-trip correctly.

Request decimals use `.` and fractional minutes round to seconds.
Denial/cancellation restores editable choices. Help and active About links are
available in Parent/overlay; kiosk remains informational. All roles can report
errors, including startup failures. Error exits initially offer reporting;
success and normal cancellation do not. Kiosk hides external/file actions.
See [feedback](Logging-and-Feedback.md#feedback-and-diagnostic-export).

Pages and About scroll on small/scaled displays. Allowance/filter popovers fit
available space; allowance chooses the roomier side and keeps Custom fixed.
The App Limits legend wraps and scrolls its explanations when space is limited,
keeps its heading and close action available, closes explicitly or on outside
click, and retains its existing boolean API.

## Child panel preference

The primary panel action opens one overlay. Its tooltip explains the
[time until lock](Screen-Time.md#time-until-lock), naming game time while the
countdown is soft-app time, and the primary/context actions. The child-owned
`one-minute-countdown-animation` GSettings boolean defaults false, applies
immediately and survives sign-in/reboot. It controls final-minute flashing and
final-ten-second rotation, with no policy or request-media authority. There is
no separate child settings window.

## Responsive request layout

Both surfaces start with GTK monitor scaling and a 14-pixel logical base font.
When the fitted opening has fewer than 384 physical pixels of usable width or
height, the form uses a 16-pixel logical base and the desktop sans-serif face
for small text. This keeps the counters in letters such as P open under the
gateway's perspective. The large balance keeps its usual face. GTK draws the
live widgets at every size.
The gateway uses up to 40% of desktop width where space permits. Above 1200
logical pixels of desktop height, the gateway and form grow together, including
the form's text and controls. The form keeps one layout on every screen: tab
captions, the **Remaining time** heading with its side rules, the time formula,
the capsules, account rows, both duration columns and action captions stay on
one line. It takes its natural width, at least 384 logical pixels, and its
active page's height, then scales uniformly to fit the gateway opening. It never
reflows or scrolls. Every supported resolution and scale gives the opening at
least the physical room of a 1280x720 display at 100%, the smallest form.
Status, error and result messages wrap within the width the captions set.

The still artwork is 3840x2160. Its source art is soft, so the gateway band
(27–67% of the width, 32-pixel feather) carries an unsharp mask (radius 3 at
4K, 200%, threshold 3) that keeps the portal frame as crisp as the islands.
Regenerating the still repeats that step.
Backdrop bands fit independently; scenery uses uniform scaling and anchored
bases rather than stretching silhouettes. Lightning follows the same transforms.
Chains share a coarse pixel grid with nearest-neighbour enlargement.
Expanded account lists open over the controls below their triggers, keeping the
account icons, labels and form at their collapsed positions.
The downward chevron opens **Request & Use Later** below **Request & Use Now**.
Both buttons have the same height. The flyout can cross the lower rail in the
same gateway perspective without changing the form's size.
The active tab sets the form's height. The shared action row sits directly
below the active page, followed by one footer plate that shows the Request time
status or the Approved time deadline and guidance for the current balance.
Approved time spaces the heading, balance, breakdown and app capsule evenly in
the main panel. Footer text wraps as needed for the language and display width.
An error from the last action appears in the footer on Request time and in the panel
on Approved time, where the form may grow to fit it. Cancel
stays on the left and the right action occupies the same frame on both tabs.
Results share the same fitted container.

The kiosk and child overlay keep GTK's default renderer even on software
graphics so the animated scenery and gateway perspective remain available.
Only Parent and the kiosk notification provider default to Cairo when there
is no DRM render node or `LIBGL_ALWAYS_SOFTWARE=1`. They respect an explicit
`GSK_RENDERER`.

Preferences, What's New and About use the request form's scale, and the
Preferences editors use the scale of Preferences, so their text matches what is
behind them at every resolution and display scale. They shrink further only to
fit the monitor, never below one physical pixel per logical pixel. The Parent
App's dialogs fit the monitor at GTK's display scale and grow on taller
displays. Preferences also respects the gateway's vertical clearance. Lists, release notes
and About details scroll once they run out of room at normal physical text size.
Preferences and What's New keep their actions outside those scrolling panels,
and About keeps its native title bar.

The Parent App, About and What's New use [bundled icons](../../common/oh_no_parent_control_ui/icons)
where desktop icon themes differ in colour or lack one, so they look the same on
every desktop. Title bars keep the desktop's button order and sides without its window icon.

The corner controls and their native popup share a scale based on the screen's
physical height and the space available for the translated menu. Changing the
desktop scale keeps the trigger, menu rows and connector in proportion.

Development previews use real disposable Mutter surfaces/scales on an explicit
private bus, leaving host displays and saved data unchanged. Their viewer/input
support is a manual review aid, not an automation or installed-acceptance route.

[`tools/screenshot`](../../tools/screenshot) exports PNGs of the shared request
layout using a private Wayland session. The PNGs use the selected monitor's
physical pixels at the requested display scale, equivalent to the viewer's
**100% pixels** setting. It works over SSH without display forwarding.
Run `./setup.sh --server` on the SSH host to install the required
development packages, including Pillow and the GStreamer capture components.
Run `tools/screenshot` to capture every view at every supported resolution and
scale combination. Use `tools/screenshot --resolution 1280x720` to capture all
supported scales and views at that resolution. The `--scale` option limits the
scales. Use `--features menu,about` to capture just those views, or omit
`--features` to capture them all. Run `tools/screenshot --help` for the full list
of feature names. The default destination is `output/request-layout-screenshots/`
on the machine running the command. Each run clears prior exports in that
directory before capture, including when filters select only some views. The
command prints the destination before
and after capture and updates one progress line per supported resolution and
scale combination.

Child previews require GNOME Shell 50 and isolated payload/presentation state.
Add `--plasma` to a preview command for the [Kubuntu desktop](Plasma.md#development-previews).
`tools/preview-child` and `tools/preview-kiosk` use the shared VM baseline
parent and child identities in their request forms.
The overlay is fixed to Jordan, who starts with Parent Control enabled. Riley
has Parent Control disabled in the kiosk preview. The host desktop's PolicyKit
agent authenticates the selected fixture parent when it is a host administrator.
Otherwise the preview uses the invoking administrator or the lowest-UID host
administrator. The previews share the broker's localized prompt/duration builder
and the request window's approval, denial, cancellation and confirmation handling.
Previews simulate grants without writing account policy or screen time.
Request previews open with the daily allowance running, and **Pause timer**
switches the card to its paused state.
Without `--plasma`, the dialog appears on the host desktop; its provider styling
follows that desktop, rather than the kiosk's dedicated MATE agent. Automated component
previews retain their explicit private dependencies.
Development setup installs a separate, uncached preview action with no executable
binding. Its owner annotation permits only the checkout owner to supply custom
prompt details; it changes no product authorization. Refresh older development
hosts with `./setup.sh --test-tools-only`.
Production extension changes require package activation and session renewal.

Package staging precomputes fixed lava RGBA treatments with a version/dimension/
source-digest bound cache and exact-length decoding. Missing/damaged/stale caches
fall back to the original calculation, including edited checkout previews.
Missing or unreadable optional clear-scenery artwork retains the original static
background and leaves requests available.

The internal `/etc/onpc-static-request-backdrop` flag uses the still artwork on
both request surfaces and disables the shared redraw loop for the decorative
backdrop effects, the running timer hourglass and the **Pause timer** flash after
the pause-first explanation.
The E2E runner can set the flag in a disposable guest before desktop input. The
flag belongs to the attempt and is retired by the guest's snapshot restoration.

## Lightning audio

Sound/lightning are currently disabled through `REQUEST_MEDIA_ENABLED`; the
mute control is hidden/insensitive and audio import/synthesis/pipeline creation
is skipped. Separate saved per-child/surface mute values remain compatible.

When enabled, generated thunder follows visible flashes, gain and stereo
position through short GStreamer PCM buffers; missed flashes are not replayed.
Mute flushes playback, unmute waits for a fresh flash, successful dismissal fades
tails and destruction releases the pipeline. Missing audio never blocks requests.
Logs contain fixed state/error codes, excluding device names/debug text.

## Remaining-time explanations

The shared duration formatter preserves partial minutes with seconds and uses
compact hours/minutes. Parent reads the balances from `GetGrantStatus`. It shows
**Timer running** on the daily line when GNOME is counting, daily allowance is
left and no one-time grant is running. The explanation displays daily allowance plus one-time grant equals total time,
including zero amounts. Each timer status appears beneath its corresponding row
label. The one-time grant shows **Timer paused** for a saved balance,
**Timer running** for a running fixed timer, or approval until the local end time.
The status follows the timer even when its balance contribution is zero.
An empty grant has no state label.
Between status reads, every 30 seconds, Parent updates the daily balance, grant
contribution and total each second with the same countdown as the request form.
Timer expiry refreshes the status, including the usual running
soft-blocked app check at zero total.
An `UnknownMethod` reply falls back to `GetTimeStatus` with zero additional
seconds. The legacy daily and calculated values supply the daily balance and
total, and their difference supplies the grant contribution without a state.
Parent starts the legacy countdown from the received timer balance.
A changed target, busy read or other status error retries after 1, 2, 4 and 8 seconds.
For the first busy retry, a positive running countdown continues with the
busy subtitle. Changing accounts, saving time settings or revoking clears the
previous countdown. Otherwise the time row shows **Loading…** while retrying
and offers **Try again** if recovery is
exhausted. Its subtitle shows the failure, **The child can start
this time later.** for a saved grant, or **Time left for today**. Pending
recovery shows **Updating approved time…** with Revoke available. **Try again**
becomes available once retries are exhausted. With control off, a zero total imposes no
screen-time restriction. The `parent.013` event records the displayed daily
balance, grant contribution and total, with zero additional seconds.

The request form uses the combined estimate from `GetGrantStatus` with
additional seconds. It falls back to `GetTimeStatus` with an older broker.
Interactive changes debounce 250 ms; completed preference/approver loads queue
immediately. Reads are asynchronous/serialized, discard superseded replies and
refresh every 30 idle seconds. Rest-of-day says until midnight. Higher-priority
validation/loading/approval messages win. Estimate failure never blocks submission;
approval recalculates the real grant. Disposal removes timers and invalidates reads.
Unavailable estimates stay in the footer. The form uses
the broker's fixed-credit limit to enable an eligible deferred request while its
estimate is unavailable and to identify an over-limit request. Other
estimate, preference-save and approval failures retain their ordinary reporting.

## Request-selector state

Non-authoritative selector defaults live in each requesting OS user's
`$XDG_STATE_HOME/oh-no-parent-control/request-selections.json`. Kiosk remembers
child/approver; overlay fixes its own child and remembers approver. Saved UIDs
must remain eligible, otherwise the first current account is selected.
Production local approver choice wins over broker preferences, including late
loads; absent local choice does not restore the broker's saved approver.
Previews have no local store and may read that field without persisting it.

Duration, custom value/unit and soft-app choice belong to the shared per-child
record. Mute values remain separate per surface but inactive while media is off.
Custom Minutes/Hours radio choices reflow with translated labels, retain entered
values across language changes and persist through the existing request-choice
path. The API keeps canonical `minutes`/`hours` values; Escape uses the form's
normal exit action.

## Related design

- [Broker permissions](Broker.md#broker-interface-and-roles) and
  [grant transactions](Broker.md#authorization-and-grant-transactions).
- [Countdown/enforcement](Screen-Time.md#countdown-and-expiry-enforcement),
  [saved state](State.md) and [kiosk confinement](Kiosk-Confinement.md).
- [Feedback](Logging-and-Feedback.md#feedback-and-diagnostic-export) and
  [startup lifecycle](Lifecycle.md#startup-sign-in-and-update-lifecycle).
