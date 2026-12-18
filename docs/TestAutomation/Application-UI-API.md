# Application UI API and inventory

The running product exposes stable-ID operations on its real controls. A setter
changes the widget and uses the same selection, validation, change and activation
handlers as customer input. Automatic saves, request validation, feedback draft
updates and broker authorization remain in those ordinary paths.

Implementation: [GTK service](../../common/oh_no_parent_control_ui/application_ui.py),
[Python client](../../common/oh_no_parent_control_ui/application_ui_client.py),
[panel transport](../../child/applicationUi.js),
[shared panel controls](../../child/panelApplicationUiAdapter.js),
[GNOME adapter](../../child/gnomeApplicationUiAdapter.js),
[Plasma adapter](../../child/plasmaPanel.js), and
[rich editor adapter](../../common/oh_no_parent_control_ui/rich_editor/application_ui.js).
The [frontend design](../SystemDesign/Frontends.md#application-ui-api) owns the
component boundaries; the [UI mandate](../Mandates/UI-Automation-Mandate.MD#application-ui-api)
owns automation route selection.

## Calling the API

The Python facade supplies element references with `value` and `text` properties,
plus `getValue`, `setValue`, `getText`, `setText`, `getChoices` and `activate`.
The same operations are available to any language through session D-Bus.

```python
from common.oh_no_parent_control_ui.application_ui_client import UIClient

ui = UIClient("parent", surface_id="parent-window")
ui.setValue("parent-child-selector", "1001")  # Known eligible account UID.
# Wait for the selected child's public controls to become available.
ui.setValue("parent-screen-limit-toggle", True)
ui.setValue("parent-daily-limit-selector", "15m")
assert ui.getValue("parent-daily-limit-selector") == "15m"
```

This example demonstrates input and widget readback. Completion of a setter
acknowledges input, not a completed policy save or installed customer journey.
Wait for the relevant public result before a dependent action. A loading or
busy control refuses input; setters do not silently wait and execute later.

Logical frontend names `parent`, `kiosk`, `child-request` and `child-panel`
select the endpoint and default surface inside the shared client. Product tests
import this facade and use the same IDs/operations everywhere; they do not
import adapters, detect the desktop or choose desktop-specific transports.

`getElementById` rejects missing and ambiguous IDs. Element references retain
identity and surface scope, not a widget pointer: each operation resolves the
current control. A client pins the application's unique D-Bus owner and PID;
restart requires deliberate client reconstruction. Logical frontend names supply
the default main surface from the table below; bind an explicitly discovered
dialog with `getSurfaceById` or `surface_id`. Automatic scope discovery only
succeeds for a unique match. Shared operations own this binding under the
[support guide](../../tests/support/README.md); cases do not implement another
surface-discovery or transport path.

## Transport and application inventory

All implementations export `com.puffyslippers.OhNoParentControl.ApplicationUI1`.
No system-bus method, privileged helper or new background service is required.

| Surface provider | Session-bus name | Object path | Main surface ID |
| --- | --- | --- | --- |
| Parent | `com.puffyslippers.OhNoParentControl.Parent` | `/com/puffyslippers/OhNoParentControl/Parent` | `parent-window` |
| Kiosk request station | `com.puffyslippers.OhNoParentControl` | `/com/puffyslippers/OhNoParentControl` | `kiosk-request-window` |
| Child request overlay | `com.puffyslippers.OhNoParentControl.ChildRequest` | `/com/puffyslippers/OhNoParentControl/ChildRequest` | `kiosk-request-window` |
| Child panel on GNOME or Plasma | `com.puffyslippers.OhNoParentControl.ChildUI` | `/com/puffyslippers/OhNoParentControl/ApplicationUI` | `child-screen-time-indicator` |

`ListSurfaces() -> s` returns JSON surface metadata: `id`, `application_id`,
`type`, `visible`, `enabled`, `modal` and `parent_id`. Dialogs such as
`language-dialog`, `whats-new-dialog`, `about-dialog`, `feedback-dialog`, `parent-revoke-dialog`,
`parent-save-refused-dialog` and `parent-match-rule-dialog` have their own surface scopes. Discover actual
surfaces instead of assuming a dialog already exists. Non-unique error-report
processes use `UIClient("child-request", owner=unique_owner,
object_path=exported_path)` with the actual launch-owned bus identity/path;
the consuming shared launch adapter must supply those details. Ordinary cases keep the same
facade and never infer a process from a window title or translated text.
The owned `child-time-notification` surface also includes `delivery_id`, the
same opaque UUID as its current-delivery value. This read-only metadata remains
available during fullscreen suppression, so observers can compare the original
delivery and logical visibility without reading or operating hidden controls.

`Call(s surface_id, s element_id, s operation, s arguments_json) -> s` accepts
a JSON object and returns a JSON value. Operation names and keys are case-sensitive.

| Operation | Arguments | Result |
| --- | --- | --- |
| `getElementById` | `{}` | Snapshot including ID, owning surface/application, logical parent ID, type/role, translated name/description, visibility, sensitivity, supported operations, and supported text/value/choices |
| `getValue` | `{}` | Canonical current value |
| `setValue` | `{"value": value}` | `null` after UI input |
| `getText` | `{}` | Current text displayed by the control |
| `setText` | `{"text": "text"}` | `null` after UI input |
| `activate` | `{}` | `null` after the ordinary activation handler |
| `exportLogs` | `{"path": "/absolute/local/file.zip"}` | `null` after starting the export. Read the logs row and file independently. |
| `addAttachments` | `{"paths": ["/absolute/local/file.txt"]}` | `null` after handing the selection to the attachment loader. Read the resulting rows/status independently. |
| `close` | `{}` | `null` after the surface's ordinary close request; normal close restrictions remain |
| `getChoices` | `{}` | Finite canonical choices for a composite selector |
| `inventory` | Empty element ID; optional `offset`, `limit`, `revision` | `{"elements": [...], "next_offset": null or integer, "revision": "..."}` |

Inventory defaults to offset 0 and at most 128 elements; the maximum page size
is 256. Further pages must supply the returned revision. Changed metadata
refuses continuation, preventing an incomplete or mixed inventory from appearing
complete. `ui.getSurfaceById(...).inventory()` collects the bounded read-only
pages and rejects a changing inventory; it never replays mutations.

Runtime inventory is authoritative for constructed controls, including dynamic
app/account rows, dialogs and API aliases. The tables below inventory the stable
families and their meanings. Read a control's snapshot for its exact current
capabilities; structural containers and decorative IDs have no input methods.
Hidden controls may be inventoried but reject input. The editor's document
capabilities are refined by its element snapshot after the document is ready.

## Canonical values and portability

IDs never contain translated captions, list positions or screen coordinates.
Account choices use decimal UID strings; language choices use catalogue codes;
boolean controls use JSON booleans; policy choices use the fixed keys below.
Duration tokens use ASCII digits, `.` and `m`/`h`, independent of `LANG`,
`LC_NUMERIC` and the selected product language. `getText` returns localized
presentation; `getValue` and `getChoices` supply language-independent semantics.
Raw text entry remains literal so invalid-input validation can be exercised.

The GTK implementation uses public GTK/GObject and session D-Bus interfaces,
independently of desktop, AT-SPI, coordinates or focus. Composite selectors use
logical choices without opening popups. Clipping, covering windows and scrolling
do not change identity; inactive pages, disabled forms, modal dialogs and hidden
controls still restrict input.
Collapsed revealer content is hidden logical state; transition progress does
not gate input. The GTK adapter uses the public
[revealer state](https://docs.gtk.org/gtk4/method.Revealer.get_reveal_child.html).

The transport consumes an adapter contract: enumerate surfaces, resolve scoped
elements, describe capabilities and dispatch finite operations. `GtkUIAdapter`
implements the GTK side without GNOME Shell imports. Panel transport consumes
`listSurfaces()`, `elements(surfaceId)` and `close()`; its GNOME adapter alone
interprets Shell session state and actors. The Plasma controller checks the
attached applet and the active, unlocked session. Its adapter routes actions
to that applet through the same `child-panel` endpoint and ID/value contract.
Applications retain toolkit/library dependencies such as GTK and GLib; these
do not require running the GNOME desktop. The normal test facade has no desktop
detection or adapter imports, and a language with its own D-Bus library can use
the wire protocol directly.

External Polkit/sign-in prompts keep their provider APIs and own credential input.

## Parent controls

| ID or family | Values and operations |
| --- | --- |
| `parent-child-selector` | Get/set eligible UID string; choices are current eligible UIDs |
| `parent-child-account-info` | Activate to toggle the account eligibility bubble; boolean get/set opens or dismisses it, including when there are no eligible accounts |
| `parent-child-account-info-popover`, `parent-child-account-info-text` | Bubble availability and translated explanation text; shown while the info toggle is open |
| `parent-child-choice-<uid>` | Actual choice buttons; use the selector setter for a closed popup |
| `parent-child-selected-<uid>` | Selected-child identity; `getText` reads the actual account-name label, excluding decorative avatar initials |
| `parent-pages` | Get/set `screen-limits` or `app-limits` |
| `parent-page-screen-limits`, `parent-page-app-limits` | Actual page toggles |
| `parent-screen-limit-toggle` | Boolean get/set; normal policy save |
| `parent-screen-limit-gnome-only-notice` | `getText` reads the admitted desktop and the requirement to use the sign-in screen. The ID stays the same for GNOME and KDE Plasma. |
| `parent-daily-limit-selector`, alias `parent-daily-limit` | Get/set offered duration such as `15m`, `60m`, or `custom`; `setText` also accepts exact offered `m`/`h` tokens; choices enumerate presets |
| `parent-custom-daily-limit` | Text/value get/set and Enter activation; both setters normalize explicit whole-minute duration tokens to digits (`15m` to `15`); ordinary 0–1439 validation remains |
| `parent-time-status` | Boolean expansion value. The row subtitle describes the read failure, saved-time availability or time left today. |
| `parent-time-remaining`, `parent-time-explanation` | Today's total and the expanded calculation group. The group's `getText` returns the translated captions, any status below its caption, durations, and the `+` and `=` signs in reading order. |
| `parent-app-limit-status-label` | `getText` reads the **App limit status:** label. The bar is visible on either tab with a readable balance. |
| `parent-time-soft-blocks-status` | `getText` reads the translated countdown or blocked status. `getValue` reports soft-app seconds, including zero when blocked. Saved seconds hold steady. |
| `parent-access-status-toggle` | Info button. `activate` toggles the popover and boolean `getValue`/`setValue` read or set its open state. |
| `parent-access-status-popover`, `parent-access-status-content` | Popover and explanation for the selected child. `getText` reads the full popover, including its title and subtitle, or just the explanation. |
| `parent-access-status-close` | `activate` dismisses the popover and resets the toggle. |
| `parent-time-retry` | Retry the time status read from the time row when available |
| `parent-revoke-button` | Open ordinary revocation confirmation |
| `parent-revoke-dialog`, `parent-revoke-warning`, `parent-revoke-cancel`, `parent-revoke-confirm` | Confirmation surface, explanation and native response actions |
| `parent-revoke-saved-warning` | Confirmation text explaining that revocation clears saved time |
| `parent-revoke-apps-heading`, `parent-revoke-apps` | Running soft-app explanation and canonical catalogue-ID list; present only for a nonempty list |
| `parent-revoke-app-KEY`, `parent-revoke-app-KEY-bullet`, `parent-revoke-app-KEY-icon` | Catalogue name, bullet and canonical icon source; `KEY` uses the app-row desktop-ID hash |
| `parent-save-refused-dialog`, `parent-save-refused-message`, `parent-save-refused-dismiss` | Modal, translated explanation and dismissal action for an App Limits or screen-time save [refused during soft-app time](../Specification.md#application-access). The message names the selected child. |
| `parent-app-KEY-icon` | App Limits icon, using the same renderer/source as revoke confirmation |
| `parent-app-search` | Literal search text |
| `parent-apps-loading-progress` | Read-only percentage text while the catalogue rows are being built; hidden during discovery |
| `parent-header-panel`, `parent-actions-panel`, `parent-navigation-panel`, `parent-account-panel`, `parent-screen-panel` | Read-only `blank` or `content` readiness value; unfinished content remains hidden |
| `parent-filter-match-rule`, `parent-filter-access-rule` | Get/set list of canonical category keys; choices from live selector; empty list selects none |
| `parent-filter-<kind>-<key>` | Actual filter checkbox; selector setter also works with popup closed |
| `parent-app-rows`, `parent-app-<hash>` | App collection and row metadata; row `getValue` returns the launcher ID; hash is its first 16 hex digits of SHA-256 |
| `parent-app-<hash>-access` | Get/set `allowed`, `conditional`, or `permanent` (Always Allowed, Soft Blocked, Hard Blocked) |
| `parent-app-<hash>-access-<key>` | Actual rule toggle; same autosave path |
| `parent-app-<hash>-match-rule` | `getValue` returns the current rule path/pattern communicated by the UI; activation opens the ordinary match editor |
| `parent-app-<hash>-match-pattern`, `parent-app-<hash>-match-precise` | Read the displayed match-type glyph; these are labels, with no input operations |
| `parent-match-rule-entry` | Literal editable rule text in `parent-match-rule-dialog` |
| `parent-match-rule-cancel`, `parent-match-rule-reset`, `parent-match-rule-save` | Ordinary dialog actions, including validation and save |
| `parent-legend-toggle`, `parent-time-calculation-collapse` | Ordinary disclosure actions |
| `parent-legend-popover`, `parent-legend-content`, `parent-legend-close` | Full legend popover, its explanations, and its close action. The toggle retains boolean get/set and activation. |
| `parent-menu-button` | `getChoices`; `setValue` runs `preferences`, `help`, `whats-new` (only with current Parent notes), or `about` without a popup; `activate` opens the menu normally |
| `parent-menu-<key>`, `parent-feedback-button` | Native menu or feedback actions |
| `parent-language-loading`, `parent-language-ready`, `parent-no-users-message`, `parent-policy-warning` | Public readiness and result text/availability |
| `parent-access-denied-window`, `parent-access-denied-message`, `parent-access-denied-close` | Access-denial surface and action |

## Shared request form and language chooser

The same request IDs work in kiosk and child overlay. The fixed child selector
in an overlay remains unavailable for changing identity. Busy requests, disabled
screen-time control and absent accounts retain their existing restrictions.

| ID or family | Values and operations |
| --- | --- |
| `kiosk-request-tabs` | Get/set `request` or `approved` once the form opens. Both forms open on `approved` when the opening balance is positive and `request` when it is empty or unavailable. Switching pages keeps the current child and request choices. |
| `kiosk-tab-request`, `kiosk-tab-approved` | Select by activation, with boolean selected state. Both tabs are insensitive while a time operation is pending or the broker is busy. |
| `kiosk-child-selector`, `kiosk-approver-selector` | Get/set eligible UID string; choices are current eligible UIDs |
| `kiosk-<role>-choice-<uid>`, `kiosk-<role>-selected-<uid>` | Actual account choice and selected identity |
| `kiosk-duration-choices`, alias `kiosk-duration` | Get/set seconds string from choices, `0` for rest of day, or `custom` |
| `kiosk-duration-<seconds>`, `kiosk-duration-custom` | Actual duration radio toggle; selecting it uses the click handler, including custom-field visibility |
| `kiosk-custom-duration` | Literal text in the selected unit; normal request validation |
| `kiosk-custom-duration-units` | Inline radio selector: get/set canonical `minutes` (default) or `hours`; choices retain those same values |
| `kiosk-custom-duration-unit-minutes`, `kiosk-custom-duration-unit-hours` | Actual grouped unit radios; boolean get/set and ordinary activation use the same unit-change handler |
| `kiosk-soft-apps-toggle` | Boolean get/set |
| `kiosk-request-submit`, `kiosk-request-cancel` | Request & use now and ordinary form cancellation. Authentication remains external. |
| `kiosk-request-status`, `kiosk-screen-limit-notice` | Current estimate, progress or validation text. The fixed-request estimate combines daily time, existing fixed credit and requested time for both actions. It stays in the footer when the menu opens. While Rest of the day runs, the footer shows **Approved until midnight** for every duration. |
| `kiosk-request-retry` | Reread time status from the request page when it is busy or unavailable |
| `kiosk-request-menu` | Open by activation or get/set boolean open state. Closing the split menu leaves the form open. |
| `kiosk-request-use-later` | **Request & Use Later**, the sole action in the open menu. With time status available, it remains enabled for Rest of the day and while a timer runs, and opens an explanation without sending a request. A fixed request is disabled if the requested minutes plus saved time exceed the credit limit. |
| `kiosk-approved-page`, `kiosk-approved-status` | Approved time page and canonical `ready`, `empty`, `loading`, `unavailable`, `busy`, `recovery`, `pending` or `disabled` state. Displayed messages are translated. |
| `kiosk-approved-feedback` | Translated error from the last action, visible only while Approved time is open, alongside refreshed balances when available. On Request time, `kiosk-request-status` shows the same message. |
| `kiosk-approved-remaining-title`, `kiosk-approved-remaining` | Localized heading and formatted total remaining time from the broker. The amount exposes canonical seconds and counts down between reads. While daily allowance is left the visible page reads the status again every five seconds. An unavailable snapshot has no seconds value. Read the grant status and action availability as well. |
| `kiosk-approved-daily`, `kiosk-approved-grant`, `kiosk-approved-plus`, `kiosk-approved-daily-label`, `kiosk-approved-grant-label` | Formatted daily allowance and one-time grant contributions, plus sign and localized captions. Each amount exposes canonical seconds and follows the displayed total. |
| `kiosk-approved-running-status`, `kiosk-approved-deadline`, `kiosk-approved-pause-hint`, `kiosk-approved-saved-hint` | Translated timer caption in the main panel, and deadline detail and action hints in the shared footer. The capsule beside the heading shows **Timer running** when either timer runs and **Timer paused** when both are paused and time remains. An unavailable read appears in `kiosk-approved-status`. The start hint accompanies **Timer paused** on both forms. With daily allowance left it says that signing in starts the timer automatically. Otherwise it explains how to start saved time. The pause hint accompanies **Timer running** with **Pause timer** and says that pausing saves the rest. Under a deadline it shows only while soft-app time is left, as the lock sentence alone. While soft-app time is left, running or saved, both hints include the lock sentence. While the broker reports a game still open that entering would close, the start hint shows with any timer caption and says so instead, and the pause hint is hidden. |
| `kiosk-approved-soft-blocks-status` | Translated capsule centered below the breakdown, shown with the timer caption. **Soft blocked apps allowed for 24m** while the running or saved one-time grant has soft-app time left, otherwise **Soft blocked apps not allowed**. It exposes canonical soft-app seconds, which count down while the grant runs and hold while it is saved. An unavailable snapshot has no seconds value. |
| `kiosk-approved-pause`, `kiosk-approved-use-saved`, `kiosk-approved-use-allowance`, `kiosk-approved-retry`, `kiosk-approved-request-more` | Approved time footer actions, one visible according to the balance and timer state. **SIGN IN NOW** starts the station's countdown back to the sign-in screen, starting any saved grant first. When only saved time remains, the caption is **Use saved time**. Request more time switches tabs. Pause timer opens the deadline explanation for a deadline grant. |
| `kiosk-deadline-explanation`, `kiosk-deadline-title`, `kiosk-deadline-body`, `kiosk-deadline-dismiss` | Informational modal on both surfaces, owned by `kiosk-request-window`. It explains why the running deadline cannot be extended or saved. Bind dismissal to the modal. Got it, close and Escape return to the tab that opened it with the grant and session intact. |
| `kiosk-request-explanation-window`, `kiosk-request-explanation-title`, `kiosk-request-explanation-body`, `kiosk-request-explanation-dismiss` | Shared informational modal for the pause-first and cannot-be-saved explanations, owned by `kiosk-request-window`. The cannot-be-saved message is in the title alone. Bind dismissal to the modal. Got it, close and Escape return to Request time, except that Got it on the pause-first explanation selects Approved time and flashes `kiosk-approved-pause`. |
| `kiosk-lock-confirmation`, `kiosk-lock-title`, `kiosk-lock-body` | Overlay-only **Pause timer** confirmation owned by `kiosk-request-window`. Close cancels, and activation uses the dialog's default action, Cancel. |
| `kiosk-lock-cancel`, `kiosk-lock-confirm` | Dismiss the dialog or continue **Pause timer**. Bind to `kiosk-lock-confirmation`. |
| `kiosk-allowance-logout-confirmation`, `kiosk-allowance-logout-title`, `kiosk-allowance-logout-body`, `kiosk-allowance-logout-cancel`, `kiosk-allowance-logout-confirm` | Shared allowance-only sign-out warning. Bind the two actions to this modal. Cancel is the default. |
| `kiosk-menu-button` | `setValue` commands `preferences`/`about`, `whats-new` with current Child notes, plus `help` in overlay; preview additionally offers `change-screens`; `getChoices` reflects actual availability |
| `kiosk-menu-item-<key>` | Actual menu item action |
| `kiosk-result-title`, `kiosk-result-detail`, `kiosk-result-child-<uid>`, `kiosk-result-action` | Result readback and dismissal action |
| `kiosk-report-toggle` | Boolean error-report choice |
| `kiosk-mute-button` | Currently hidden/disabled by product policy; input refuses |
| `kiosk-language-loading`, `kiosk-language-ready`, `kiosk-language-load-error` | Public language readiness |
| `language-search` | Literal language search text in either frontend's `language-dialog` |
| `language-list` | Get/set canonical catalogue language code; choices enumerate catalogue codes; filtered-out choices refuse until search is cleared |
| `language-choice-<lowercase-code>` | Actual language radio; selection relabels the chooser |
| `language-continue`, `language-cancel`, `language-error` | Main preferences Save, Cancel and ordinary save error readback; Save commits preset/reminder drafts, Cancel discards them |
| `preferences-tab-language`, `preferences-tab-reminders`, `preferences-tab-presets`, `preferences-close` | Request-screen preference tabs and ordinary draft cancellation |
| `preferences-tabs` | Get/set canonical active page `language`, `reminders` or `presets`; `getChoices` enumerates current pages; setter uses the normal tab handler |
| `preset-list` | Sorted editable draft seconds via `getValue`; canonical seconds strings followed by `0`, `custom` via `getChoices` |
| `preset-add`, `preset-retry`, `preset-<seconds>-edit`, `preset-<seconds>-delete` | Normal preset CRUD/read-retry handlers; fixed choices have no edit/delete actions |
| `preset-<seconds>-text`, `preset-0-text`, `preset-custom-text`, `preset-status` | Translated duration captions and loading/error status |
| `preset-editor-dialog`, `preset-editor-title` | Modal owned by `language-dialog`; context-specific Add/Edit title |
| `preset-value`, `preset-unit` | Get/set numeric text and canonical unit `minute` or `hour`; entered extra decimal places round to one before backend-bound validation; an untouched backend value retains exact seconds |
| `preset-value-increase`, `preset-value-decrease` | Shared duration-control step buttons with preset bounds |
| `preset-editor-error`, `preset-editor-save`, `preset-editor-cancel`, `preset-editor-close` | Validation result; Save to the draft or discard the edit |
| `reminder-list` | Sorted draft records via `getValue`; stable stored reminder IDs via `getChoices` |
| `reminder-show-in-fullscreen` | Get/set the selected child's account-wide boolean fullscreen preference in the reminder draft |
| `reminder-fullscreen-row` | Toggle the fullscreen reminder draft preference through its clickable row; shares the switch's disabled state |
| `reminder-add`, `reminder-retry`, `reminder-<id>-edit`, `reminder-<id>-delete` | Normal reminder CRUD/read-retry handlers; backend remains authoritative |
| `reminder-status` | Public loading/error text while the reminder list is unavailable |
| `reminder-<id>-text`, `reminder-<id>-trigger` | Literal/default body and independently translated fixed trigger description |
| `reminder-editor-dialog` | Modal owned by the request preferences `language-dialog` |
| `reminder-text`, `reminder-value`, `reminder-unit` | Literal editor text/time; canonical unit `minute` or `second` |
| `reminder-text-count`, `reminder-duplicate-warning`, `reminder-editor-error` | Character count and normal refusal messages; invalid or duplicate seconds disable Save |
| `reminder-value-increase`, `reminder-value-decrease` | Normal bounded time increment/decrement handlers |
| `reminder-editor-save`, `reminder-editor-cancel`, `reminder-editor-close` | Save to the preferences draft or discard the current edit |
| `reminder-editor-preview` | Show current editor text or translated duration using the real reminder banner renderer with Critical urgency, without saving; editor dismissal closes the preview |

The shared view exposes the approved-time controls and their current
availability. Read the current status and balances after a timer action.
The approving-parent selector and duration fields belong to the request page.
Both pages share the selected child and the form's Cancel action. Escape
dismisses the split menu or active dialog before it can close the form.
Tests that open a station with saved time must read the current page or select
the required page explicitly. Use `kiosk-result-title` and the destination
surface to verify redemption, and read Approved time again to verify the
balance after a pause or deferred approval.

On the shared child/kiosk Preferences surface, `language-dialog.getValue()`
returns an opaque 32-character lowercase hexadecimal lifetime token. It stays
constant while that dialog exists and changes when it is recreated, including
after selecting another child and returning. Reminder operations bind this
token alongside the current selected child's public identity and draft; stable
surface paths alone do not distinguish dialog lifetimes.

Bind preferences controls to `language-dialog` and editor controls to
`reminder-editor-dialog` or `preset-editor-dialog`. Both editors share decimal
syntax (including `6.`) and the red invalid-number message; backend-specific
limits and reminder whole-value requirements still apply. Both footer submit
buttons read Save, including during edits. Editor Save changes only
the corresponding draft returned by `reminder-list` or `preset-list`; use main
`language-continue` to persist it. Preset row IDs use canonical whole seconds;
their captions may be translated, and both fixed rows remain read-only. Dynamic reminder row IDs use
the stored IDs returned by `reminder-list.getChoices()`, including newly added
draft records. The fullscreen switch refuses input while loading, saving or
when the list is empty, preserving its existing value. An open editor blocks
input to the underlying preferences surface; inactive tabs retain the API's
logical visibility guards.

The dedicated kiosk notification provider exports the same UI protocol at
`com.puffyslippers.OhNoParentControl.KioskNotifications`, using its derived
GApplication object path. Its `kiosk-system-notification` surface exposes
`kiosk-system-notification-message` (plain body text and canonical urgency value)
and `kiosk-system-notification-close` (normal dismissal), plus
`kiosk-system-notification-preferences` (shared preferences action) and
`kiosk-system-notification-countdown` (displayed countdown text, including
short persistent banners). The provider runs only
with the dedicated kiosk session. The child overlay calls the extension's
reminder-preview service, which shares the countdown's banner renderer. Its
`child-reminder-preview` surface at the existing ChildUI endpoint exposes
`child-reminder-preview-message` (literal body and canonical `critical` urgency)
and `child-reminder-preview-close` (normal dismissal), plus
`child-reminder-preview-preferences` and `child-reminder-preview-countdown`
(canonical countdown seconds, hidden for legacy untimed previews). This repository-owned
banner uses the Application UI API, not external-provider selectors.

## Shared information and feedback

These IDs are scoped to the currently open dialog in the originating GTK app.
Kiosk restrictions continue to remove unavailable external actions.

| ID or family | Values and operations |
| --- | --- |
| `about-product-name`, `about-version`, `about-<detail>-value`, `about-integration-notice`, `about-copyright` | Read displayed information; link values expose ordinary activation when available |
| `whats-new-title`, `whats-new-content`, `whats-new-block-<index>`, `whats-new-menu-hint` | Release-note title and displayed translated text on Parent and both request surfaces; block IDs are scoped to the current document |
| `whats-new-subtitle` | Translated child-audience explanation below the title on both request surfaces |
| `whats-new-close`, `whats-new-dismiss`, `whats-new-see-more` | Ordinary Close (Continue on request surfaces), top close and optional See More actions; kiosk omits external actions; `whats-new-dialog` also exposes normal surface close |
| `feedback-reply-email` | Literal reply address text |
| `feedback-editor-input`, `feedback-webview` | Get/set plain editor text through Quill's user-edit path; draft and displayed document update together |
| `feedback-editor-selection` | Get/set `{"index": 0, "length": 5}` using Quill UTF-16 offsets; retained selection is independent of focus |
| `feedback-editor-document` | Read-only `getValue` returns the public Quill document delta: `{"ops": [{"insert": "text", "attributes": {}}]}`; attributes are present only when applicable. Use it for independent text, inline/block format and synthetic-link assertions |
| `feedback-editor-insert` | `setText` replaces the retained selection through Quill's ordinary user edit, preserving surrounding formatting and edit history |
| `feedback-undo`, `feedback-redo` | `activate` invokes the public Quill history action; independently read the resulting document |
| `feedback-format-style` | Get/set `normal`, `heading-1`, `heading-2`; `getChoices`; activate native picker |
| `feedback-format-normal`, `feedback-format-heading-1`, `feedback-format-heading-2` | Activate logical style alternative; boolean selection readback |
| `feedback-format-bold`, `feedback-format-italic`, `feedback-format-underline`, `feedback-format-strike`, `feedback-format-ordered`, `feedback-format-bulleted`, `feedback-format-quote`, `feedback-format-code` | Boolean current-selection formatting, boolean setter or native toolbar activation |
| `feedback-format-link`, `feedback-format-clear`, `feedback-format-attachment` | Native link/clear/attachment toolbar actions; attachment action only where offered |
| `feedback-link-target`, `feedback-link-save`, `feedback-link-remove` | Literal link input and native editing actions while the link editor is available |
| `feedback-link-editor`, `feedback-link-preview`, `feedback-format-toolbar` | Read-only document metadata/text |
| `feedback-toggle-logs`, `feedback-retry-logs`, `feedback-download-logs`, `feedback-add-files` | Normal diagnostics toggle, retry, download and chooser entry where present |
| `feedback-attachment-<key>`, `feedback-preview-availability-<key>`, `feedback-remove-attachment-<key>` | Current attachment metadata, public preview availability and removal |
| `feedback-collection-status`, `feedback-status` | Collection and submission status text |
| `feedback-privacy-link`, `feedback-privacy-text` | Open/read the in-app privacy disclosure |
| `feedback-send`, `feedback-send-without-logs`, `feedback-close` | Actual submit/close handlers; input can submit externally when deliberately invoked |
| `feedback-success-dialog`, `feedback-success-text` | Submission confirmation |
| `feedback-anonymous-dialog`, `feedback-anonymous-text` | Parent-only anonymous submission warning |
| `feedback-send-anonymously`, `feedback-add-email` | Confirm this anonymous send or return to the optional email field (default) |

`feedback-download-logs` exposes `exportLogs` on an available `feedback-dialog`.
It saves the currently attached diagnostic snapshot using the same writer as
interactive Download. `feedback-add-files` exposes `addAttachments`. It reads
the selected files through the ordinary loader, including existing size, count
and filename checks. An empty list leaves the draft unchanged. Both operations
accept local absolute paths and use the signed-in user's filesystem permissions.
They are unavailable in the dedicated request station.
| `update-required-dialog`, `update-required-message`, `update-required-status`, `startup-error-window`, `startup-error-message`, `error-report-unavailable-dialog` | Shared startup/update/error surfaces and text; discover available response controls in inventory |

The editor bridge accepts only the fixed IDs/operations above and JSON values.
It executes packaged code; consumers cannot evaluate JavaScript, query arbitrary
DOM selectors, supply HTML or bypass attachment/submission validation. It uses
[Quill's public editing API](https://quilljs.com/docs/api) and the existing
[WebKit JavaScript bridge](https://api.pygobject.gnome.org/WebKit-6.0/class-WebView.html).

## Child panel

| ID | Values and operations |
| --- | --- |
| `child-screen-time-indicator` | Panel surface metadata |
| `child-request-button` | Open the ordinary child request overlay; translated action text |
| `child-remaining-time` | Canonical seconds and localized text for the displayed [time until lock](../SystemDesign/Screen-Time.md#time-until-lock): soft-app time while any is left on the running grant, with or without a game open, never more than usable time; zero while that time holds at its end until the lock; otherwise usable time, without saved time |
| `child-request-tooltip` | Localized tooltip text, which names game time while the countdown is soft-app time |
| `child-countdown-menu` | Open the ordinary context menu |
| `child-countdown-animation-toggle` | Boolean get/set or toggle; same preference handler updates the actual menu control even without opening its popup |

The Plasma widget also sets `child-request-button`, `child-countdown-menu`,
`child-countdown-animation-toggle` and, on its reminder card,
`child-time-notification` as Qt object names. Qt accessibility publishes each
one as the last part of the control's accessible ID, so native observers can
find the actual control when Qt accessibility was on at sign-in.

Panel input refuses while locked, on the greeter, logically hidden within the
product's own indicator, detached, or while a request is active. Shell hiding
the surrounding panel during fullscreen play does not change logical availability.
Setting the animation option changes no policy or time grant.

The `child-time-notification` surface exists while the panel owns
a current system notification. IDs are stable across language and reminder
configuration changes:

| ID | Values and operations |
| --- | --- |
| `child-time-notification` | `getText`: actual notification title; `getValue`: opaque current-delivery UUID, stable while that owned notification lives; retired delivery reads refuse |
| `child-time-notification-message` | `getText`: actual plain notification body; `getValue`: current verified seconds until lock, refreshed with the countdown |
| `child-time-notification-urgency` | `getValue`: `critical` or `high` |
| `child-time-notification-close` | `activate`: dismiss the current banner |
| `child-time-notification-preferences` | `activate`: dismiss the banner and open the shared overlay preferences on Reminders |
| `child-time-notification-countdown` | `getValue`: remaining countdown segments; timed long reminders count down to auto-close, short persistent reminders follow verified remaining seconds |

These observations expose the product-owned Shell banner, including current
text after preference/language refresh. Logical visibility follows the unlocked
desktop and fullscreen urgency. Actions invoke the banner's ordinary handlers;
no alternate product input route is provided.
The shared UI facade binds every `child-time-notification-*` control to this
surface at the `child-panel` endpoint, independently of panel visibility. Both
live reminders and previews refuse input during lock and greeter transitions.

The `getReminderState` operation on `child-screen-time-indicator` returns the
panel's displayed seconds until lock, a guest monotonic timestamp in microseconds, the
notification controller generation, the current delivery and the most recent
delivery in one read. The current delivery
is null after closure. The most recent delivery retains its presentation
timestamp and increasing sequence for the life of the endpoint so an observer
can verify a brief warning after it closes. Both identify the delivery by UUID
and report its visibility, monitor fullscreen state, seconds and `soft_app`,
true while the counted time is soft-app time and the default text names game
time. Body, urgency and countdown are null for hidden banners. The endpoint
keeps one record in memory.

Natural delivery, content, live balance, urgency, current-delivery identity and
lock-removal observation are qualified on Ubuntu 26.04 through
`check_e2e_natural_reminder_observation`; `check_e2e_fullscreen_reminder_visibility`
qualifies enabled fullscreen delivery and same-warning suppression after entering
fullscreen with the saved preference disabled on Ubuntu 26.04. The reminder
preferences dialog publishes its own guarded public IDs and normal handlers;
these read-only observations provide no settings input or backend-edit bypass.

## Reliability and lifecycle

Services verify the caller's Unix UID through D-Bus and resolve controls within
their owning application/surface. Missing, duplicate, detached and unavailable
targets refuse. Every input rechecks effective sensitivity and logical visibility;
modal child dialogs block their underlying forms. Requests, payloads, widget
walks, asynchronous callbacks and timeouts are bounded. There is no automatic
mutation retry or alternate input route after an uncertain result.

An error after input or a lost connection may leave the change applied. Observe
the public result and make a new explicit decision; do not blindly replay.
API errors contain fixed categories, not drafts, account names, addresses or
other UI contents. Calls themselves are not logged as diagnostic payloads.

Clients check ownership before every call and send it to the pinned unique bus
owner. A valid mutation acknowledgement remains successful if its handler exits
the application before the reply is decoded; it acknowledges input, not the
independently observed result. Reads also check ownership after the exchange.
Later calls refuse an exited or replaced owner, and transport failures or invalid
mutation replies remain uncertain without automatic replay.

GTK service registration follows application registration/unregistration. Shell
export follows extension enable/disable; queued authorization work is cancelled
on teardown. Editor operations wait for the existing document readiness signal
and use the normal draft bridge. New GTK processes load these APIs; packaged
child code follows the existing `session-renewal` activation classification.
No saved-data migration is needed. Finite editor API edits have explicit history
boundaries, so separate calls do not merge into one undo step based on timing.

Host UI and installed E2E tests share the
[test facade](../../tests/support/application_ui.py) and the same product client,
stable IDs and canonical operations. Their existing shared readers and worker
composites retain scenario values and independent result checks. External
authentication and supporting desktop tools retain their scoped provider adapters.
The [shared support guide](../../tests/support/README.md)
owns implementation reuse; the API inventory and a package build alone do not
establish installed or cross-desktop acceptance.
