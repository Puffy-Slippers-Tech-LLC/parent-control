"""Shared GTK request form used by the kiosk session and child overlay."""

from __future__ import annotations

from common.oh_no_parent_control_ui import messages as m
from common.oh_no_parent_control_ui.translation_widgets import (
    localized, set_text, accessible_text, context_for, fixed_direction,
)

import json
import math
import re
import time
from pathlib import Path
from typing import NamedTuple

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from common.oh_no_parent_control_ui.accessibility import describe_control, set_automation_id
from common.oh_no_parent_control_ui.application_ui import bind_ui
from common.oh_no_parent_control_ui.grant_client import GrantStatus
from common.oh_no_parent_control_ui.user_icon import apply_gtk_user_icon, parse_listed_user
from .chrome import (
    POINTER, SHIELD, ArmoredBox, ArmoredButton,
    MetalBoard, MetalPanel, PixelIcon, PlateTab, RequestFlyout, TimerHourglass,
    apply_request_font, timer_status_icon,
)
from broker.oh_no_parent_control.grant_store import fixed_credit_fits
from broker.oh_no_parent_control.preferences import (
    DEFAULT_TIME_GRANT_PRESETS, MIN_CUSTOM_MINUTES, MAX_CUSTOM_MINUTES,
    time_grant_choices,
)
from common.oh_no_parent_control_ui.duration import format_duration
from .duration_controls import duration_range_message


def _load_options():
    adjacent = Path(__file__).with_name("request-options.json")
    path = adjacent if adjacent.exists() else Path(__file__).parents[2] / "child" / "request-options.json"
    options = json.loads(
        path.read_text(encoding="utf-8")
    )
    if not options.get("durations"):
        raise ValueError("request-options.json has no durations")
    return options


OPTIONS = _load_options()
def _duration_label(seconds):
    if seconds is None:
        return m.CUSTOM_VALUE
    if seconds == 0:
        return m.REST_OF_DAY
    if seconds % 3600 == 0:
        return m.hour_count(seconds // 3600)
    if seconds % 60 == 0:
        return m.minute_count(seconds // 60)
    return format_duration(seconds)


DURATIONS = tuple((_duration_label(None if value == 'custom' else int(value)),
                   None if value == 'custom' else int(value))
                  for value in time_grant_choices(list(DEFAULT_TIME_GRANT_PRESETS)))
DEFAULT_DURATION_SECONDS = OPTIONS["default_duration_seconds"]
NUMBER_RE = re.compile(r"^(?:\d+(?:\.\d+)?|\.\d+)$")
# Keep only two rows visible and page with matching chevrons when more exist.
VISIBLE_ACCOUNT_CHOICES = 2
# Pause timer flashes three times: lit and unlit halves of 500 ms each.
PAUSE_FLASH_STEP_US = 500_000
PAUSE_FLASH_STEPS = 5


class ApprovedCard(NamedTuple):
    """What Approved time shows and offers for one balance."""

    timer: str | None  # "running", "paused", or None with no time left.
    action: str  # Name of the footer button.
    pause: str | None = None  # "explain", "sign-out", "lock" or "save".


def approved_card(status, *, overlay):
    """Return the row of the design's "Every state" table for this balance."""
    daily = status.daily_remaining_seconds
    if status.running_mode == "deadline":
        return ApprovedCard("running", "pause", "explain")
    grant_running = status.running_beyond_daily_seconds > 0
    # The overlay's child is at the desktop, so daily allowance left there is
    # paused by signing out even if GNOME has not counted the latest input.
    if status.allowance_ticking or (grant_running and overlay and daily):
        return ApprovedCard("running", "pause", "sign-out")
    if grant_running:
        return ApprovedCard("running", "pause", "lock" if overlay else "save")
    if status.saved_seconds:
        return ApprovedCard("paused", "use-saved")
    if daily:
        return ApprovedCard("paused", "use-allowance")
    return ApprovedCard(None, "request-more")


def approved_hint(card, *, daily, overlay, game_time, game_open):
    """Return the footer hint, or None.

    A game still open behind the lock takes the place of the other hints,
    because signing in would close it. While game time is left, running or
    saved, each hint says that the screen will lock when it ends.
    """
    if card is None:
        return None
    if game_open:
        return m.GAME_STILL_OPEN_HINT
    lock_hint = m.SCREEN_LOCKS_WHEN_GAME_TIME_ENDS if game_time else None
    if card.pause == "explain":  # Approved until a time: only the lock sentence.
        return lock_hint
    if card.timer == "running":
        hint = m.KIOSK_PAUSE_TIMER_HINT
        return lock_hint + " " + hint if lock_hint else hint
    if card.timer != "paused":
        return None
    if daily:
        hint = m.KIOSK_DAILY_ALLOWANCE_HINT
    elif overlay:
        hint = m.ADD_SAVED_TIME_TO_TIMER
    else:
        hint = m.KIOSK_START_TIMER_HINT
    return hint + " " + lock_hint if lock_hint else hint


def soft_blocks_caption(soft_app_seconds):
    """Soft blocked apps are allowed for the one-time grant's soft-app time left, running or saved."""
    if soft_app_seconds:
        # Markup: the countdown shares the big balance's bold green.
        return m.SOFT_BLOCKED_APPS_ALLOWED_FOR % {
            "time": f'<span foreground="#a8f78f" weight="bold">{format_duration(soft_app_seconds)}</span>'}
    return m.SOFT_BLOCKED_APPS_NOT_ALLOWED


def _show_status_artwork(box, icons, state):
    """Show the state's icon and tint; a state names both its icon and its CSS class."""
    for name, icon in icons.items():
        icon.set_visible(name == state)
        (box.add_css_class if name == state else box.remove_css_class)(name)


def _deadline_end(view):
    if view is not None and view.running_mode == "deadline":
        return GLib.DateTime.new_from_unix_local(view.running_end_epoch_seconds)
    return None


def _is_midnight(end):
    return end is not None and end.format("%H:%M:%S") == "00:00:00"


GRANT_STATUS_TEXT = {
    "loading": m.LOADING_TIME_STATUS,
    "unavailable": m.TIME_STATUS_UNAVAILABLE,
    "busy": m.TIME_CONTROLS_BUSY,
    "recovery": m.LOADING_TIME_STATUS,
    "disabled": m.SCREEN_LIMIT_IS_NOT_ENABLED_IN_PARENT_APP,
    "empty": m.NO_APPROVED_TIME,
}


class FooterMenu(Gtk.Button):
    """A split-button chevron whose options float along the whole split.

    Like GatewayDropDown, the options live on the form's overlay so the gateway
    yaw applies to them; a popover surface would stay flat.
    """

    def __init__(self, identity, *, overlay, anchor, frame):
        super().__init__(icon_name="pan-up-symbolic")
        self._overlay = overlay
        self._anchor = anchor
        self._frame = frame
        self.add_css_class("oh-no-parent-control-request-menu")
        describe_control(self, m.MORE_REQUEST_OPTIONS, m.MORE_REQUEST_OPTIONS,
                         automation_id=identity)
        self.panel = RequestFlyout(self)
        set_automation_id(self.panel, f"{identity}-popover")
        self.panel.set_visible(False)
        overlay.add_overlay(self.panel)
        overlay.connect("get-child-position", self._position_panel)
        self.connect("clicked", lambda _button: self.popdown() or self.popup())
        self.connect("unmap", lambda _button: self.popdown())
        bind_ui(self, get_value=self.is_open, set_value=self._set_open)

    def _position_panel(self, overlay, child, allocation):
        if child is not self.panel:
            return False
        anchor_valid, anchor = self._anchor.compute_bounds(overlay.get_child())
        frame_valid, frame = self._frame.compute_bounds(overlay.get_child())
        chevron_valid, chevron = self.compute_bounds(overlay.get_child())
        if not (anchor_valid and frame_valid and chevron_valid):
            return False
        # Span from the primary action's left edge to the chevron's right edge.
        allocation.x = int(anchor.get_x())
        allocation.width = int(chevron.get_x() + chevron.get_width()) - allocation.x
        allocation.height = child.measure(Gtk.Orientation.VERTICAL, allocation.width)[1]
        allocation.y = int(frame.get_y()) - 4 - allocation.height
        return True

    def is_open(self):
        return self.panel.get_visible()

    def _set_open(self, opened):
        if type(opened) is not bool:
            raise ValueError("request menu state requires a boolean")
        self.popup() if opened else self.popdown()

    def popup(self):
        if self.is_sensitive() and self.get_mapped():
            self.panel.set_visible(True)
            self._overlay.queue_allocate()

    def popdown(self):
        """Close the options; return whether they were open."""
        if not self.panel.get_visible():
            return False
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        self.panel.set_visible(False)
        if focus is not None and focus.is_ancestor(self.panel):
            self.grab_focus()
        return True

    def dismiss_unless_target(self, target):
        if target is not None and any(
            target is widget or target.is_ancestor(widget) for widget in (self, self.panel)
        ):
            return
        self.popdown()


class GatewayDropDown(Gtk.Box):
    """An in-form account selector that remains on the gateway plane.

    GTK's stock drop-down presents its choices in a popover surface.  That surface is
    outside the request form's snapshot, so it cannot inherit the form's 3D
    gateway transform. Overlay the choices on the form in that same snapshot.
    """

    def __init__(self, automation_namespace, automation_label, on_selected=None, *,
                 overlay, before_open):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        if (type(automation_namespace) is not str
                or not re.fullmatch(r"[a-z][a-z0-9-]*", automation_namespace)):
            raise ValueError("invalid account selector automation namespace")
        if not isinstance(automation_label, str) or not automation_label:
            raise ValueError("account selector accessibility label is required")
        self._automation_namespace = automation_namespace
        self._automation_label = automation_label
        self._on_selected = on_selected
        self._before_open = before_open
        self._selected = Gtk.INVALID_LIST_POSITION
        self._items = ()
        self._item_identities = ()
        self._choice_buttons = []
        self._scroll_offset = 0

        self._trigger = localized(Gtk.Button, )
        self._describe_trigger()
        self._trigger.add_css_class("oh-no-parent-control-account-selector")
        trigger_content = Gtk.Box(spacing=8)
        self.account_icon = Gtk.Image()
        apply_gtk_user_icon(self.account_icon, "", pixel_size=52)
        self._selected_icon = Gtk.Image()
        self._selected_icon.add_css_class("oh-no-parent-control-account-avatar")
        apply_gtk_user_icon(self._selected_icon, "")
        trigger_content.append(self._selected_icon)
        self._selected_label = localized(Gtk.Label, 
            xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
            max_width_chars=22,
        )
        set_automation_id(self._selected_label, self._automation_id("selected-none"))
        trigger_content.append(self._selected_label)
        self._trigger_arrow = Gtk.Image.new_from_icon_name("pan-down-symbolic")
        trigger_content.append(self._trigger_arrow)
        self._trigger.set_child(trigger_content)
        self._trigger.connect("clicked", self._toggle_choices)
        bind_ui(self._trigger, get_value=self._ui_value, set_value=self._ui_select,
                choices=lambda: [str(identity) for identity in self._item_identities])
        self.append(self._trigger)

        self._choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        set_automation_id(self._choices, self._automation_id("choices"))
        self._choices.add_css_class("oh-no-parent-control-account-choices")
        self._choices.set_visible(False)
        self._scroll_up = self._scroll_button("pan-up-symbolic", -1)
        self._choice_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._scroll_down = self._scroll_button("pan-down-symbolic", 1)
        self._choices.append(self._scroll_up)
        self._choices.append(self._choice_list)
        self._choices.append(self._scroll_down)
        overlay.add_overlay(self._choices)
        overlay.connect("get-child-position", self._position_choices)
        self.connect("unmap", lambda _selector: self.collapse())
        wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self._wheel_scroll)
        self._choices.add_controller(wheel)

    def _position_choices(self, overlay, child, allocation):
        if child is not self._choices:
            return False
        valid, bounds = self._trigger.compute_bounds(overlay.get_child())
        if not valid:
            return False
        allocation.x = int(bounds.get_x())
        allocation.y = int(bounds.get_y() + bounds.get_height()) + 4
        allocation.width = int(bounds.get_width())
        allocation.height = child.measure(Gtk.Orientation.VERTICAL, allocation.width)[1]
        return True

    def _scroll_button(self, icon_name, delta):
        button = localized(Gtk.Button, halign=Gtk.Align.FILL)
        direction = "up" if delta < 0 else "down"
        describe_control(
            button, m.MORE_ACCOUNT_CHOICES,
            m.MORE_ACCOUNT_CHOICES_DESCRIPTION,
            automation_id=self._automation_id(f"scroll-{direction}"),
        )
        button.add_css_class("oh-no-parent-control-account-choice")
        button.add_css_class("oh-no-parent-control-account-scroll")
        button.set_child(Gtk.Image.new_from_icon_name(icon_name))
        button.connect("clicked", self._nudge_scroll, delta)
        return button

    def _ui_value(self):
        return (str(self._item_identities[self._selected])
                if self._selected < len(self._item_identities) else "")

    def _ui_select(self, value):
        for index, identity in enumerate(self._item_identities):
            if value == str(identity):
                self._choice_buttons[index].emit("clicked")
                return
        raise ValueError("unknown account UID")

    def set_items(self, items, *, identities):
        self._items = tuple(items)
        self._item_identities = tuple(identities)
        if (len(self._item_identities) != len(self._items)
                or len(set(self._item_identities)) != len(self._item_identities)):
            raise ValueError("selector requires one unique identity per account")
        self.collapse()
        self._selected = Gtk.INVALID_LIST_POSITION
        self._scroll_offset = 0
        set_text(self._selected_label, 'label', "")
        set_automation_id(self._selected_label, self._automation_id("selected-none"))
        self._describe_trigger()
        apply_gtk_user_icon(self._selected_icon, "")
        apply_gtk_user_icon(self.account_icon, "", pixel_size=self.account_icon.get_pixel_size())
        self._choice_buttons = []
        while child := self._choice_list.get_first_child():
            self._choice_list.remove(child)
        for index, (label, icon_file) in enumerate(self._items):
            choice = localized(Gtk.Button, halign=Gtk.Align.FILL)
            describe_control(
                choice, m.ABOUT_DETAIL_LABEL % {'label': self._automation_label, 'value': label},
                m.SELECT_ACCOUNT_NAME % {'name': label},
                automation_id=self._automation_id(
                    f"choice-{self._item_identities[index]}"
                ),
            )
            choice.add_css_class("oh-no-parent-control-account-choice")
            content = Gtk.Box(spacing=8)
            icon = Gtk.Image()
            icon.add_css_class("oh-no-parent-control-account-avatar")
            apply_gtk_user_icon(icon, icon_file)
            content.append(icon)
            content.append(localized(Gtk.Label, 
                label=label, xalign=0, hexpand=True,
                ellipsize=Pango.EllipsizeMode.END, max_width_chars=22,
            ))
            choice.set_child(content)
            choice.connect("clicked", self._choose, index)
            self._choice_list.append(choice)
            self._choice_buttons.append(choice)
        self._set_expanded(False)

    def _automation_id(self, suffix):
        return f"kiosk-{self._automation_namespace}-{suffix}"

    def _describe_trigger(self, selected_label=None):
        description = (
            m.SELECTED_ACCOUNT % {'name': selected_label}
            if selected_label else m.CHOOSE_ACCOUNT
        )
        describe_control(
            self._trigger, self._automation_label, description,
            automation_id=self._automation_id("selector"),
        )

    def set_selected(self, index):
        if index >= len(self._items):
            raise ValueError("selector index is out of range")
        if index == self._selected:
            return
        self._selected = index
        label, icon_file = self._items[index]
        set_text(self._selected_label, 'label', label)
        set_automation_id(self._selected_label, self._automation_id(
            f"selected-{self._item_identities[index]}"))
        self._describe_trigger(label)
        apply_gtk_user_icon(self._selected_icon, icon_file)
        apply_gtk_user_icon(self.account_icon, icon_file, pixel_size=self.account_icon.get_pixel_size())
        if self._on_selected is not None:
            self._on_selected()

    def get_selected(self):
        return self._selected

    def set_interaction_enabled(self, enabled):
        """Keep the selector and its exposed trigger accessibility state aligned."""
        self.set_sensitive(enabled)
        self._trigger.set_sensitive(enabled)

    def _toggle_choices(self, *_args):
        if not self._trigger.is_sensitive() or not self._choice_buttons:
            return
        if not self.collapse():
            self._before_open()
            self._set_expanded(True)

    def collapse(self):
        if not self._choices.get_visible():
            return False
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        self._set_expanded(False)
        if focus is not None and focus.is_ancestor(self._choices):
            self._trigger.grab_focus()
        return True

    def dismiss_unless_target(self, target):
        if not self._choices.get_visible():
            return
        if target is not None and any(
            target is widget or target.is_ancestor(widget) for widget in (self, self._choices)
        ):
            return
        self.collapse()

    def _choose(self, _button, index):
        self.collapse()
        self.set_selected(index)

    def _set_expanded(self, expanded):
        self._choices.set_visible(expanded)
        self._trigger_arrow.set_from_icon_name(
            "pan-up-symbolic" if expanded else "pan-down-symbolic",
        )
        if expanded:
            self._reveal_selected()
        self._refresh_choice_window()
        # Give keyboard users an entry point while keeping pointer opens from
        # scrolling the viewport to the selected option.
        if expanded and self._trigger.has_visible_focus():
            focus_index = (
                self._scroll_offset if self._selected == Gtk.INVALID_LIST_POSITION
                else self._selected
            )
            self._choice_buttons[focus_index].grab_focus()

    def _max_scroll_offset(self):
        return max(0, len(self._choice_buttons) - VISIBLE_ACCOUNT_CHOICES)

    def _reveal_selected(self):
        if self._selected == Gtk.INVALID_LIST_POSITION:
            return
        if self._selected < self._scroll_offset:
            self._scroll_offset = self._selected
        elif self._selected >= self._scroll_offset + VISIBLE_ACCOUNT_CHOICES:
            self._scroll_offset = self._selected - VISIBLE_ACCOUNT_CHOICES + 1

    def _nudge_scroll(self, _button, delta):
        self._scroll_offset += delta
        self._refresh_choice_window()

    def _wheel_scroll(self, _controller, _dx, dy):
        if dy > 0:
            self._scroll_offset += 1
        elif dy < 0:
            self._scroll_offset -= 1
        else:
            return False
        self._refresh_choice_window()
        return True

    def _refresh_choice_window(self):
        overflow = len(self._choice_buttons) > VISIBLE_ACCOUNT_CHOICES
        self._scroll_offset = min(
            max(0, self._scroll_offset), self._max_scroll_offset(),
        )
        for index, button in enumerate(self._choice_buttons):
            button.set_visible(
                self._scroll_offset <= index < self._scroll_offset + VISIBLE_ACCOUNT_CHOICES
            )
        self._scroll_up.set_visible(overflow)
        self._scroll_down.set_visible(overflow)
        self._scroll_up.set_sensitive(self._scroll_offset > 0)
        self._scroll_down.set_sensitive(self._scroll_offset < self._max_scroll_offset())


class RequestContent(MetalBoard):
    """Reusable request-time form used as the kiosk's primary content."""

    def __init__(self, on_request, on_cancel, on_account_selected=None, *,
                 lock_child_selector=False, on_values_changed=None, selection_store=None):
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
        )
        self.add_css_class("oh-no-parent-control-content")
        self.add_css_class("oh-no-parent-control-dialog")
        set_automation_id(self, "kiosk-request-form")
        self._duration_buttons = []
        self._account_details = []
        self._account_icon_width = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self._account_caption_width = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self._narrow_layout = None
        self._account_uids = []
        self._account_labels = []
        self._account_icons = []
        self._approver_uids = []
        self._approver_labels = []
        self._approver_icons = []
        self._accounts_loaded = False
        self._approvers_loaded = False
        self._ready = False
        self._controls_enabled = True
        self._screen_time_limit_enabled = None
        self._time_estimate = None
        self._validation_error = None
        self._grant_state = "unavailable"
        self._grant_view = None
        self._grant_pending_message = m.UPDATING_APPROVED_TIME
        self._approved_state = "loading"
        self._approved_remaining_seconds = None
        self._approved_daily_seconds = None
        self._approved_grant_seconds = None
        self._approved_soft_app_seconds = None
        self._grant_feedback = None
        self._grant_actions = {}
        self._grant_dialog = None
        self._pause_flash_start_us = None
        self._tabs = {}
        self._lock_child_selector = lock_child_selector
        self._selection_store = selection_store
        self._on_account_selected = on_account_selected
        self._on_values_changed = on_values_changed
        self._suppress_values_changed = False
        self._pending_approver_uid = 0
        self._kiosk_muted = True
        self._child_muted = True

        # Keep floating choices in this same snapshot so the gateway applies
        # its yaw to both the form and menu. Overlay children never size the form.
        self._form_overlay = Gtk.Overlay()
        set_automation_id(self._form_overlay, "kiosk-request-form-overlay")
        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._form_overlay.set_child(self._body)
        self.append(self._form_overlay)
        self._body.append(self._build_tab_bar())
        self._status = self._footer_label("kiosk-request-status", m.LOADING_REQUEST_DETAILS)

        self._accounts = GatewayDropDown(
            "child", m.CHILD_ACCOUNT, self._account_changed,
            overlay=self._form_overlay, before_open=self.dismiss_account_choices,
        )
        self._accounts.set_hexpand(True)
        child_selector = self._account_row(m.CHILD, self._accounts, identity="child")
        self._body.append(child_selector)
        self._pages = Gtk.Stack(visible=False, vhomogeneous=False, vexpand=True)
        self._body.append(self._pages)

        self._request_form = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=5,
        )
        set_automation_id(self._request_form, "kiosk-request-options")
        self._approvers = GatewayDropDown(
            "approver", m.APPROVING_PARENT, self._approver_changed,
            overlay=self._form_overlay, before_open=self.dismiss_account_choices,
        )
        outside_click = Gtk.GestureClick(
            button=Gdk.BUTTON_PRIMARY, propagation_phase=Gtk.PropagationPhase.CAPTURE,
        )
        outside_click.connect("pressed", self._dismiss_floating_on_click)
        self._form_overlay.add_controller(outside_click)
        self._approvers.set_hexpand(True)
        approver_selector = self._account_row(
            m.APPROVER, self._approvers, identity="approver",
        )
        self._request_form.append(approver_selector)

        self._choices = MetalPanel(
            orientation=Gtk.Orientation.VERTICAL, spacing=0, panel_kind="well",
            hexpand=True,
        )
        set_automation_id(self._choices, "kiosk-duration-panel")
        self._choices.add_css_class("oh-no-parent-control-choices")
        self._choices.set_margin_start(10)
        self._choices.set_margin_end(10)
        self._duration_box = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
            min_children_per_line=1, max_children_per_line=2,
            column_spacing=4, row_spacing=2, hexpand=True,
        )
        set_automation_id(self._duration_box, "kiosk-duration-choices")
        self._duration_box.add_css_class("oh-no-parent-control-choices-inner")
        # MetalPanel chrome has no layout cost, so CSS padding on the well does
        # not keep rows off the painted rim. Child margins are measured: 4px
        # sides match the well bevel and corner notches so selected/hover bars
        # fill the inner tray without covering the frame.
        self._duration_box.set_margin_top(4)
        self._duration_box.set_margin_bottom(6)
        self._duration_box.set_margin_start(4)
        self._duration_box.set_margin_end(4)
        self._choices.append(self._duration_box)
        self._request_form.append(self._choices)
        self._build_duration_choices()
        bind_ui(self._duration_box, get_value=self._ui_duration_value,
                set_value=self._ui_select_duration,
                choices=lambda: ["custom" if b.duration_seconds is None else str(b.duration_seconds)
                                 for b in self._duration_buttons],
                aliases=("kiosk-duration",))

        self._custom_row = Gtk.Box(spacing=8, halign=Gtk.Align.FILL)
        self._custom_row.set_margin_start(
            self._choices.get_margin_start() + self._duration_box.get_margin_start())
        self._custom_row.set_margin_end(
            self._choices.get_margin_end() + self._duration_box.get_margin_end())
        set_automation_id(self._custom_row, "kiosk-custom-duration-row")
        self._custom_row.add_css_class("oh-no-parent-control-custom-row")
        self._custom_entry = localized(Gtk.Entry, 
            text=str(MIN_CUSTOM_MINUTES),
            input_purpose=Gtk.InputPurpose.NUMBER,
            width_chars=4,
            hexpand=True,
            halign=Gtk.Align.FILL,
        )
        describe_control(
            self._custom_entry, m.CUSTOM_VALUE,
            m.ENTER_A_REQUESTED_DURATION_FROM_0_1_THROUGH_1440_MINUTES,
            automation_id="kiosk-custom-duration",
        )
        self._custom_entry.add_css_class("oh-no-parent-control-custom-entry")
        self._custom_row.append(self._custom_entry)
        self._custom_unit = "minutes"
        # Reserve the radios' measured caption/indicator widths at the right
        # edge of the duration buttons; the entry receives all remaining width.
        self._unit_selector = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER,
                                      hexpand=False, halign=Gtk.Align.END)
        describe_control(self._unit_selector, m.CUSTOM_VALUE, m.CUSTOM_VALUE,
                         automation_id="kiosk-custom-duration-units")
        self._unit_buttons = {}
        for unit, caption in (("minutes", m.MINUTES), ("hours", m.HOURS)):
            choice = Gtk.CheckButton()
            # Keep unit captions whole; _layout_custom_row stacks controls
            # when their measured widths do not fit, including translations.
            choice.set_child(localized(Gtk.Label, label=caption, xalign=0))
            if self._unit_buttons:
                choice.set_group(self._unit_buttons["minutes"])
            describe_control(choice, caption, caption,
                             automation_id=f"kiosk-custom-duration-unit-{unit}")
            choice.connect("toggled", self._custom_unit_toggled, unit)
            self._unit_buttons[unit] = choice
            self._unit_selector.append(choice)
        self._unit_buttons["minutes"].set_active(True)
        bind_ui(self._unit_selector, get_value=lambda: self._custom_unit,
                set_value=self._select_custom_unit,
                get_text=lambda: self._unit_buttons[self._custom_unit].get_child().get_text(),
                choices=lambda: ["minutes", "hours"])
        self._custom_row.append(self._unit_selector)
        self._custom_row.set_visible(False)
        self._request_form.append(self._custom_row)

        filter_row = localized(Gtk.Button, hexpand=True)
        describe_control(
            filter_row, m.ALLOW_SOFT_BLOCKED_APPS,
            m.CHOOSE_WHETHER_THIS_REQUEST_TEMPORARILY_ALLOWS_SOFT_BLOCKED_APPS,
            automation_id="kiosk-soft-apps-row",
        )
        filter_row.add_css_class("oh-no-parent-control-app-filter-toggle")
        filter_row.set_margin_start(10)
        filter_row.set_margin_end(10)
        filter_inner = Gtk.Box(spacing=6)
        set_automation_id(filter_inner, "kiosk-soft-apps-content")
        filter_icon = PixelIcon(
            SHIELD, display_size=20, label="",
        )
        set_automation_id(filter_icon, "kiosk-soft-apps-icon")
        filter_icon.add_css_class("oh-no-parent-control-filter-icon")
        filter_inner.append(filter_icon)
        filter_label = localized(Gtk.Label, 
            label=m.ALLOW_SOFT_BLOCKED_APPS, xalign=0, hexpand=True,
            valign=Gtk.Align.CENTER, wrap=True, max_width_chars=24,
        )
        set_automation_id(filter_label, "kiosk-soft-apps-label")
        filter_label.add_css_class("oh-no-parent-control-app-filter-label")
        filter_inner.append(filter_label)
        self._allow_soft = Gtk.Switch(valign=Gtk.Align.CENTER)
        describe_control(
            self._allow_soft, m.ALLOW_SOFT_BLOCKED_APPS,
            m.CHOOSE_WHETHER_THIS_REQUEST_TEMPORARILY_ALLOWS_SOFT_BLOCKED_APPS,
            automation_id="kiosk-soft-apps-toggle",
        )
        self._allow_soft.set_can_target(False)
        self._allow_soft.connect("notify::active", self._emit_values_changed)
        filter_label.set_mnemonic_widget(self._allow_soft)
        filter_inner.append(self._allow_soft)
        filter_row.set_child(filter_inner)
        filter_row.connect("clicked", self._toggle_allow_soft)
        self._filter_row = filter_row
        self._request_form.append(filter_row)

        actions = Gtk.Box(spacing=6, margin_start=10, margin_end=10)
        fixed_direction(actions, Gtk.TextDirection.LTR)
        set_automation_id(actions, "kiosk-request-actions")
        actions.add_css_class("oh-no-parent-control-actions")
        self._request = localized(
            Gtk.Button, hexpand=True,
            child=localized(Gtk.Label, label=m.REQUEST_USE_NOW, wrap=True,
                            wrap_mode=Pango.WrapMode.WORD_CHAR, justify=Gtk.Justification.CENTER),
        )
        describe_control(
            self._request, m.REQUEST_USE_NOW,
            m.SUBMIT_THE_SELECTED_DURATION_AND_APP_ACCESS_CHOICE_FOR_APPROVAL,
            automation_id="kiosk-request-submit",
        )
        self._request.add_css_class("oh-no-parent-control-request-button")
        self._request.set_sensitive(False)
        self._request.connect("clicked", self._request_use_now_clicked, on_request)
        self._request_actions = Gtk.Stack(hexpand=True)
        self._actions_frame = ArmoredBox(hexpand=True, armor_kind="cancel")
        self._request_actions.add_named(self._build_request_split(self._actions_frame), "request")
        self._request_actions.add_named(self._build_approved_actions(), "approved")
        self._actions_frame.add_css_class("oh-no-parent-control-request-split")
        self._actions_frame.append(self._request_actions)

        self._screen_limit_overlay = Gtk.Overlay()
        set_automation_id(self._screen_limit_overlay, "kiosk-screen-limit-overlay")
        self._screen_limit_overlay.set_child(self._request_form)
        self._screen_limit_notice = localized(Gtk.Label, 
            label=m.SCREEN_LIMIT_IS_NOT_ENABLED_IN_PARENT_APP,
            wrap=True,
            justify=Gtk.Justification.CENTER,
            halign=Gtk.Align.FILL,
            valign=Gtk.Align.FILL,
        )
        set_automation_id(self._screen_limit_notice, "kiosk-screen-limit-notice")
        self._screen_limit_notice.add_css_class("oh-no-parent-control-screen-limit-notice")
        self._screen_limit_overlay.add_overlay(self._screen_limit_notice)
        self._pages.add_named(self._screen_limit_overlay, "request")
        self._pages.add_named(self._build_approved_page(), "approved")

        self._cancel = localized(ArmoredButton, 
            label=m.CANCEL_2,
            css_classes=["oh-no-parent-control-cancel-button"],
        )
        describe_control(
            self._cancel, m.CANCEL_REQUEST,
            m.CLOSE_THIS_REQUEST_SCREEN_WITHOUT_REQUESTING_ADDITIONAL_TIME,
            automation_id="kiosk-request-cancel",
        )
        self._cancel.connect("clicked", on_cancel)
        actions.append(self._cancel)
        actions.append(self._actions_frame)
        self._body.append(actions)
        status_row = MetalPanel(
            orientation=Gtk.Orientation.VERTICAL,
            hexpand=True,
            panel_kind="footer",
        )
        set_automation_id(status_row, "kiosk-request-status-panel")
        status_row.add_css_class("oh-no-parent-control-status-row")
        status_row.set_overflow(Gtk.Overflow.VISIBLE)
        status_inner = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        set_automation_id(status_inner, "kiosk-request-status-content")
        status_inner.set_overflow(Gtk.Overflow.VISIBLE)
        status_inner.append(self._status)
        self._request_retry = self._action_button(m.TRY_AGAIN, "kiosk-request-retry",
                                                   lambda *_: self._run_grant_action("retry"))
        self._request_retry.set_halign(Gtk.Align.START)
        status_inner.append(self._request_retry)
        # Both tabs share one footer plate; only its content switches.
        self._status_pages = Gtk.Stack(valign=Gtk.Align.CENTER, vhomogeneous=False)
        self._status_pages.add_css_class("oh-no-parent-control-status-inner")
        self._status_pages.set_overflow(Gtk.Overflow.VISIBLE)
        self._status_pages.add_named(status_inner, "request")
        self._status_pages.add_named(self._build_approved_footer(), "approved")
        status_row.append(self._status_pages)
        self._body.append(status_row)
        self._sync_tabs()
        self._update_controls()
        self._custom_entry.connect("changed", self._emit_values_changed)
        self._custom_entry.connect("activate", self._submit_custom_duration)

    def _submit_custom_duration(self, _entry):
        if self._request.is_sensitive():
            self._request.emit("clicked")

    def _build_tab_bar(self):
        self._tab_bar = Gtk.Box(homogeneous=True, css_classes=["plate-tabs", "request-tabs"],
                                accessible_role=Gtk.AccessibleRole.TAB_LIST)
        set_automation_id(self._tab_bar, "kiosk-request-tabs")
        bind_ui(self._tab_bar, get_value=self._active_tab,
                set_value=self.select_tab, choices=lambda: list(self._tabs))
        for name, caption in (("request", m.REQUEST_TIME), ("approved", m.APPROVED_TIME)):
            button = PlateTab(hexpand=True, accessible_role=Gtk.AccessibleRole.TAB)
            button.set_child(localized(Gtk.Label, label=caption, wrap=True,
                                       justify=Gtk.Justification.CENTER,
                                       margin_start=12, margin_end=12,
                                       margin_top=7, margin_bottom=7))
            describe_control(button, caption, caption, automation_id=f"kiosk-tab-{name}")
            if name == "approved":
                button.set_group(self._tabs["request"])
            button.connect("toggled", self._tab_toggled, name)
            button.connect("clicked", self._tab_toggled, name)
            self._tabs[name] = button
            self._tab_bar.append(button)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._tab_key_pressed)
        self._tab_bar.add_controller(keys)
        return self._tab_bar

    def _tab_toggled(self, button, name):
        if button.get_active():
            self.select_tab(name)

    def _active_tab(self):
        return self._pages.get_visible_child_name() if self._pages.get_visible() else None

    def select_tab(self, name):
        if not isinstance(name, str) or name not in self._tabs:
            raise ValueError("unknown request tab")
        if name == self._active_tab():
            return
        self.dismiss_request_menu()
        self.dismiss_account_choices()
        self._body.set_size_request(-1, -1)
        self._pages.set_visible_child_name(name)
        self._pages.set_visible(True)
        self._sync_tabs()
        self._render_approved()
        self._update_status()

    def _select_opening_tab(self, name="request"):
        if self._active_tab() is None:
            self.select_tab(name)

    def _sync_tabs(self):
        active = self._active_tab()
        if active is not None:
            self._tabs[active].set_active(True)
        for name, button in self._tabs.items():
            button.update_state([Gtk.AccessibleState.SELECTED], [name == active])
        self._actions_frame.set_visible(active is not None)
        self._request_actions.set_visible_child_name(active or "request")
        self._status_pages.set_visible_child_name(active or "request")

    def _tab_key_pressed(self, _controller, keyval, _keycode, modifiers):
        if modifiers & Gtk.accelerator_get_default_mod_mask():
            return False
        names = list(self._tabs)
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            name = "approved" if self._active_tab() == "request" else "request"
        elif keyval in (Gdk.KEY_Home, Gdk.KEY_End):
            name = names[0 if keyval == Gdk.KEY_Home else -1]
        else:
            return False
        self.select_tab(name)
        self._tabs[name].grab_focus()
        return True

    @staticmethod
    def _action_button(caption, identity, clicked, *, primary=True, wrap=True):
        button = ArmoredButton(armor_kind="request" if primary else "cancel")
        button.set_child(localized(Gtk.Label, label=caption, wrap=wrap,
                                   wrap_mode=Pango.WrapMode.WORD_CHAR,
                                   justify=Gtk.Justification.CENTER))
        button.add_css_class("oh-no-parent-control-request-button" if primary
                             else "oh-no-parent-control-cancel-button")
        set_automation_id(button, identity)
        button.connect("clicked", clicked)
        return button

    @staticmethod
    def _footer_label(identity, message=""):
        label = localized(Gtk.Label, label=message, wrap=True, hexpand=True,
                          xalign=0, yalign=0.5, valign=Gtk.Align.CENTER)
        set_automation_id(label, identity)
        # Bound wrap at measure time so the footer grows with the caption
        # instead of clipping a second line against min-height.
        label.set_natural_wrap_mode(Gtk.NaturalWrapMode.WORD)
        label.set_max_width_chars(26)
        label.set_overflow(Gtk.Overflow.VISIBLE)
        label.add_css_class("oh-no-parent-control-status")
        return label

    def _build_approved_footer(self):
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                         css_classes=["oh-no-parent-control-approved-footer"])
        self._deadline_hint = self._footer_label("kiosk-approved-deadline")
        self._pause_hint = self._footer_label("kiosk-approved-pause-hint")
        self._start_hint = self._footer_label("kiosk-approved-saved-hint")
        for label in (self._deadline_hint, self._pause_hint, self._start_hint):
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            label.set_max_width_chars(38)
            footer.append(label)
        return footer

    @staticmethod
    def _approved_label(identity, message="", *, xalign=0.5):
        label = localized(Gtk.Label, label=message, wrap=True, xalign=xalign,
                          wrap_mode=Pango.WrapMode.WORD_CHAR,
                          justify=Gtk.Justification.CENTER if xalign == 0.5 else Gtk.Justification.LEFT)
        set_automation_id(label, identity)
        return label

    def _build_request_split(self, frame):
        split = Gtk.Box(spacing=3)
        split.append(self._request)
        self._request_menu = FooterMenu(
            "kiosk-request-menu", overlay=self._form_overlay, anchor=self._request, frame=frame)
        split.append(self._request_menu)
        self._request_use_later = self._split_button(
            m.REQUEST_USE_LATER, "kiosk-request-use-later", self._request_use_later_clicked)
        self._request_menu.panel.append(self._request_use_later)
        return split

    def _build_approved_actions(self):
        self._approved_primary = Gtk.Stack(hexpand=True)
        self._request_more = self._footer_button(
            m.REQUEST_MORE_TIME, "request-more", self._return_to_request)
        self._pause = self._footer_button(m.PAUSE_TIMER, "pause", self._pause_requested)
        self._use_saved = self._footer_button(
            m.USE_SAVED_TIME, "use-saved", lambda *_: self._run_grant_action("use_saved"))
        self._use_allowance = self._footer_button(
            m.SIGN_IN_NOW, "use-allowance", lambda *_: self._run_grant_action("use_allowance"))
        self._retry = self._footer_button(
            m.TRY_AGAIN, "retry", lambda *_: self._run_grant_action("retry"))

        return self._approved_primary

    def _footer_button(self, caption, name, clicked):
        button = self._split_button(caption, f"kiosk-approved-{name}", clicked)
        self._approved_primary.add_named(button, name)
        return button

    @staticmethod
    def _split_button(caption, identity, clicked):
        """A plain request button; its iron split frame carries the clamps."""
        button = localized(
            Gtk.Button, hexpand=True,
            child=localized(Gtk.Label, label=caption, wrap=True,
                            wrap_mode=Pango.WrapMode.WORD_CHAR, justify=Gtk.Justification.CENTER),
        )
        set_automation_id(button, identity)
        button.add_css_class("oh-no-parent-control-request-button")
        button.connect("clicked", clicked)
        return button

    def dismiss_request_menu(self):
        return self._request_menu.popdown()

    def dismiss_account_choices(self):
        return self._accounts.collapse() or self._approvers.collapse()

    def _dismiss_floating_on_click(self, _gesture, _press_count, x, y):
        target = self._form_overlay.pick(x, y, Gtk.PickFlags.DEFAULT)
        for control in (self._accounts, self._approvers, self._request_menu):
            control.dismiss_unless_target(target)

    def _build_approved_page(self):
        page = MetalPanel(orientation=Gtk.Orientation.VERTICAL,
                          panel_kind="well", vexpand=False)
        set_automation_id(page, "kiosk-approved-page")
        page.set_margin_start(10)
        page.set_margin_end(10)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       vexpand=True, valign=Gtk.Align.CENTER,
                       margin_start=24, margin_end=24, margin_top=16, margin_bottom=16,
                       css_classes=["oh-no-parent-control-approved-content"])
        page.append(body)
        self._approved_status = self._approved_label("kiosk-approved-status")
        bind_ui(self._approved_status, get_value=lambda: self._approved_state)
        self._approved_status.set_margin_top(4)
        body.append(self._approved_status)
        self._approved_feedback = self._approved_label("kiosk-approved-feedback")
        self._approved_feedback.add_css_class("oh-no-parent-control-error")
        body.append(self._approved_feedback)

        self._remaining_row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        heading = Gtk.Box(spacing=12)
        heading.append(self._approved_heading_rule())
        title = self._approved_label("kiosk-approved-remaining-title", m.REMAINING_TIME)
        title.add_css_class("oh-no-parent-control-approved-title")
        heading.append(title)
        self._timer_capsule, self._timer_icons, self._timer_status = self._approved_capsule(
            heading, "kiosk-approved-running-status", ("running", "paused"))
        heading.append(self._approved_heading_rule())
        self._remaining_row.append(heading)

        self._balance_row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER,
                                    css_classes=["oh-no-parent-control-approved-total"])
        self._hourglasses = {state: TimerHourglass(state) for state in ("running", "paused")}
        for hourglass in self._hourglasses.values():
            self._balance_row.append(hourglass)
        self._remaining_balance = self._approved_label("kiosk-approved-remaining")
        self._remaining_balance.add_css_class("oh-no-parent-control-approved-balance")
        bind_ui(self._remaining_balance, get_value=lambda: self._approved_remaining_seconds)
        self._balance_row.append(self._remaining_balance)
        self._remaining_row.append(self._balance_row)
        self._remaining_row.append(self._build_approved_breakdown())
        body.append(self._remaining_row)

        self._soft_block_capsule, self._soft_block_icons, self._soft_block_status = self._approved_capsule(
            body, "kiosk-approved-soft-blocks-status", ("soft-blocks-on", "soft-blocks-off"))
        self._soft_block_capsule.set_halign(Gtk.Align.CENTER)
        bind_ui(self._soft_block_status, get_value=lambda: self._approved_soft_app_seconds)
        return page

    def _approved_capsule(self, row, identity, states):
        capsule = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER,
                          css_classes=["oh-no-parent-control-approved-state"])
        icons = {state: timer_status_icon(state) for state in states}
        for icon in icons.values():
            capsule.append(icon)
        label = self._approved_label(identity)
        # Stay on one line while the row has room; wrap only when it must.
        label.set_natural_wrap_mode(Gtk.NaturalWrapMode.NONE)
        label.set_use_markup(True)
        capsule.append(label)
        row.append(capsule)
        return capsule, icons, label

    def animate(self, time_us):
        """Advance the decorative animations driven by the window's redraw loop."""
        self._hourglasses["running"].advance(time_us)
        lit = False
        if self._pause_flash_start_us is not None:
            step = (time_us - self._pause_flash_start_us) // PAUSE_FLASH_STEP_US
            if step < PAUSE_FLASH_STEPS:
                lit = step % 2 == 0
            else:
                self._pause_flash_start_us = None
        if lit != self._pause.has_css_class("pause-flash"):
            (self._pause.add_css_class if lit else self._pause.remove_css_class)("pause-flash")

    def _build_approved_breakdown(self):
        row = Gtk.CenterBox(css_classes=["oh-no-parent-control-approved-breakdown"])
        daily, self._daily_balance = self._approved_balance_term("daily", m.DAILY_ALLOWANCE_LEFT)
        grant, self._grant_balance = self._approved_balance_term("grant", m.ONE_TIME_GRANT_LEFT)
        bind_ui(self._daily_balance, get_value=lambda: self._approved_daily_seconds)
        bind_ui(self._grant_balance, get_value=lambda: self._approved_grant_seconds)
        plus = self._approved_label("kiosk-approved-plus", "+")
        plus.add_css_class("oh-no-parent-control-approved-plus")
        row.set_start_widget(daily)
        row.set_center_widget(plus)
        row.set_end_widget(grant)
        return row

    def _approved_balance_term(self, name, message):
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.START)
        amount = self._approved_label(f"kiosk-approved-{name}")
        amount.add_css_class("oh-no-parent-control-approved-amount")
        caption = self._approved_label(f"kiosk-approved-{name}-label", message)
        caption.add_css_class("oh-no-parent-control-approved-caption")
        column.append(amount)
        column.append(caption)
        return column, amount

    @staticmethod
    def _approved_heading_rule():
        return Gtk.Box(hexpand=True, valign=Gtk.Align.CENTER,
                       accessible_role=Gtk.AccessibleRole.PRESENTATION,
                       css_classes=["oh-no-parent-control-approved-rule"])

    def _return_to_request(self, _button):
        self.select_tab("request")
        self._tabs["request"].grab_focus()

    def set_grant_actions(self, *, request_use_later, pause, use_saved, retry,
                          pause_allowance=None, use_allowance=None):
        """Attach the window's action handlers to this view."""
        self._grant_actions = dict(request_use_later=request_use_later, pause=pause,
                                   use_saved=use_saved, retry=retry,
                                   pause_allowance=pause_allowance, use_allowance=use_allowance)
        self._update_controls()

    def set_grant_status(self, state, status=None, *, pending_message=m.UPDATING_APPROVED_TIME):
        """Render a status update already bound to the current account by the caller."""
        if state == "ready":
            if not isinstance(status, GrantStatus):
                raise ValueError("ready time status requires a snapshot")
        elif state not in {"loading", "unavailable", "busy", "recovery", "pending"} or status is not None:
            raise ValueError("invalid time status")
        if self._active_tab() == "approved":
            if state == "pending":
                # Give the centered status the space previously occupied by the balance card.
                self._body.set_size_request(-1, self._body.get_height())
            elif state != "recovery" and (status is None or self._approved_card(status).timer != "paused"):
                self._body.set_size_request(-1, -1)
        self._grant_state = state
        self._grant_view = status
        self._grant_pending_message = pending_message
        self._update_controls()
        self._update_status()
        if state in {"ready", "busy", "unavailable"}:
            self._select_opening_tab("approved" if self._approved_remaining_seconds else "request")

    def _approved_display_state(self, view):
        if self._screen_time_limit_enabled is False:
            return "disabled"
        if not self._controls_enabled:
            return "pending"
        if self._screen_time_limit_enabled is None:
            return "unavailable" if self._accounts_loaded and not self._account_uids else "loading"
        if view is not None and not view.total_seconds:
            return "empty"
        return self._grant_state

    def _displayed_grant(self):
        if (self._controls_enabled and self._screen_time_limit_enabled is True
                and self._grant_state == "ready"):
            return self._grant_view.at(int(time.time()))
        return None

    def grant_revision(self):
        return self._grant_view.revision if self._displayed_grant() is not None else None

    def tick_approved_time(self):
        """Advance the visible card and keep refreshing its active balance and hints."""
        if self._active_tab() != "approved":
            if (self._grant_view is not None and self._grant_view.running_mode == "deadline"
                    and self._grant_view.running_end_epoch_seconds <= time.time()):
                self._update_status()
            return False
        self._render_approved()
        return self._grant_state == "ready" and self._grant_view.total_seconds > 0

    def set_grant_feedback(self, message):
        self._grant_feedback = message
        set_text(self._approved_feedback, "label", message or "")
        self._render_approved()
        self._update_status()

    def _approved_card(self, view):
        return approved_card(view, overlay=self._lock_child_selector)

    def _render_approved(self):
        view = self._displayed_grant()
        state = self._approved_state = self._approved_display_state(view)
        card = None if view is None else self._approved_card(view)
        if state == "pending":
            message = (self._grant_pending_message if self._grant_state == "pending"
                       else m.UPDATING_APPROVED_TIME)
        else:
            message = GRANT_STATUS_TEXT.get(state, "")
        set_text(self._approved_status, "label", message)
        self._approved_status.set_visible(bool(message))
        self._approved_feedback.set_visible(bool(self._grant_feedback)
                                            and state not in {"loading", "recovery"})
        self._approved_remaining_seconds, self._approved_daily_seconds, self._approved_grant_seconds = (
            (None,) * 3 if view is None else
            (view.total_seconds, view.daily_remaining_seconds, view.grant_remaining_seconds))
        self._remaining_row.set_visible(view is not None)
        for label, seconds in ((self._remaining_balance, self._approved_remaining_seconds),
                               (self._daily_balance, self._approved_daily_seconds),
                               (self._grant_balance, self._approved_grant_seconds)):
            set_text(label, "label", format_duration(seconds) if seconds is not None else "")

        timer = card and card.timer
        self._soft_block_capsule.set_visible(bool(timer))
        set_text(self._timer_status, "label",
                 {"running": m.TIMER_RUNNING, "paused": m.TIMER_PAUSED}.get(timer, ""))
        self._timer_capsule.set_visible(bool(timer))
        _show_status_artwork(self._timer_capsule, self._timer_icons, timer)
        _show_status_artwork(self._balance_row, self._hourglasses, timer)
        self._approved_soft_app_seconds = None if view is None else view.soft_app_seconds
        soft_blocks = "soft-blocks-off" if self._approved_soft_app_seconds else "soft-blocks-on"
        set_text(self._soft_block_status, "label", soft_blocks_caption(self._approved_soft_app_seconds))
        _show_status_artwork(self._soft_block_capsule, self._soft_block_icons, soft_blocks)
        end = _deadline_end(view)
        self._deadline_hint.set_visible(end is not None)
        if end is not None:
            set_text(self._deadline_hint, "label", m.APPROVED_UNTIL % {"time": end.format("%H:%M")})
        game_open = bool(view and view.total_seconds and view.soft_app_open)
        self._render_approved_actions(state, card, game_open=game_open)

    def _render_approved_actions(self, state, card, *, game_open=False):
        retry = state in {"busy", "unavailable"}
        loading = state in {"loading", "recovery"}
        can_retry = bool(retry and self._grant_actions.get("retry") and self._account_uids)
        self._retry.set_sensitive(can_retry)
        self._request_retry.set_sensitive(can_retry)
        self._request_retry.set_visible(retry)
        if retry or loading:
            set_text(self._retry.get_child(), "label", m.LOADING if loading else m.TRY_AGAIN)

        offered = card.action if card is not None else None
        if offered == "use-saved":
            caption = m.SIGN_IN_NOW if self._approved_daily_seconds else m.USE_SAVED_TIME
            set_text(self._use_saved.get_child(), "label", caption)
        pause_action = "pause_allowance" if card is not None and card.pause == "sign-out" else "pause"
        for name, button, action in (("use-saved", self._use_saved, "use_saved"),
                                     ("use-allowance", self._use_allowance, "use_allowance"),
                                     ("pause", self._pause, pause_action)):
            button.set_sensitive(bool(offered == name and self._grant_actions.get(action)))
        hint = approved_hint(card, daily=self._approved_daily_seconds, overlay=self._lock_child_selector,
                             game_time=self._approved_soft_app_seconds, game_open=game_open)
        # A running timer's hint needs Pause timer offered, except under a deadline.
        running = card is not None and card.timer == "running" and not game_open
        self._pause_hint.set_visible(bool(hint) and running
                                     and (card.pause == "explain" or self._pause.get_sensitive()))
        self._start_hint.set_visible(bool(hint) and not running)
        set_text(self._pause_hint if running else self._start_hint, "label", hint or "")
        if state != "pending":
            self._approved_primary.set_visible_child_name(
                offered or ("retry" if retry or loading else "request-more"))

    def _run_grant_action(self, name):
        action = self._grant_actions.get(name)
        if action is not None:
            action()

    def _request_use_now_clicked(self, button, on_request):
        self.dismiss_request_menu()
        if not self._show_deadline_explanation(self._displayed_grant(), request_now=True):
            on_request(button)

    def _request_use_later_clicked(self, _button):
        self.dismiss_request_menu()
        view = self._displayed_grant()
        if view is None or self._show_deadline_explanation(view):
            return
        if self._ui_duration_value() == "0":
            self._show_request_explanation(m.REST_OF_DAY_CANNOT_BE_SAVED)
        elif self._approved_card(view).timer == "running":
            self._show_request_explanation(m.PAUSE_TIMER_FIRST, m.PAUSE_TIMER_FIRST_BODY,
                                           dismissed=self._point_to_pause)
        else:
            self._run_grant_action("request_use_later")

    def _show_request_explanation(self, title, body=None, *, dismissed=None):
        self._show_grant_dialog("kiosk-request-explanation", "kiosk-request-explanation-window",
                                title, body, m.GOT_IT, dismissed=dismissed)

    def _point_to_pause(self):
        """Show Pause timer on Approved time and flash it three times."""
        self.select_tab("approved")
        self._pause.grab_focus()
        # The redraw loop runs the flash, so the static-backdrop flag also stops it.
        self._pause_flash_start_us = GLib.get_monotonic_time()

    def _show_deadline_explanation(self, view, *, request_now=False):
        end = _deadline_end(view)
        if end is None:
            return False
        if _is_midnight(end):
            # Only Rest of the day with soft apps changes anything, and only
            # while soft-app time ends before midnight. Both come from one read.
            read = self._grant_view
            if (request_now and self._ui_duration_value() == "0" and self._allow_soft.get_active()
                    and read.soft_app_seconds < read.running_end_epoch_seconds - read.evaluated_at_epoch_seconds):
                return False
            title, body = m.PLAY_UNTIL_MIDNIGHT, m.DEADLINE_PAUSE_MIDNIGHT
        elif request_now:
            return False
        else:
            operands = {"time": end.format("%H:%M")}
            title = m.PLAY_UNTIL_TIME % operands
            body = m.DEADLINE_PAUSE_TIME % operands
        self._show_grant_dialog("kiosk-deadline", "kiosk-deadline-explanation",
                                title, body, m.GOT_IT)
        return True

    def _pause_requested(self, _button):
        self.dismiss_request_menu()
        view = self._displayed_grant()
        if view is None or self._show_deadline_explanation(view):
            return
        pause = self._approved_card(view).pause
        if pause == "sign-out":
            confirm = self._confirmed("pause_allowance", self._pause, lambda current: (
                self._approved_card(current).pause == "sign-out"))
            self._show_grant_dialog(
                "kiosk-allowance-logout", "kiosk-allowance-logout-confirmation",
                m.PAUSE_TIMER, m.PAUSE_ALLOWANCE_CONFIRMATION, m.CANCEL_2,
                confirm=(m.SIGN_OUT_AND_PAUSE, confirm),
            )
        elif pause == "lock":
            self._confirm_lock(view.running_beyond_daily_seconds, view.revision)
        elif pause == "save":
            self._run_grant_action("pause")

    def _confirmed(self, action, source, still_offered):
        """Run a confirmed action only if the same child's card still offers it."""
        account = self.selected_child_account()

        def confirm():
            view = self._displayed_grant()
            if view is None:
                return
            if (source.is_sensitive() and account == self.selected_child_account()
                    and still_offered(view)):
                self._run_grant_action(action)
            else:
                self.set_grant_feedback(m.TIME_STATUS_CHANGED)

        return confirm

    def _confirm_lock(self, seconds, revision):
        confirm = self._confirmed("pause", self._pause, lambda view: (
            view.revision == revision and self._approved_card(view).pause == "lock"))
        self._show_grant_dialog(
            "kiosk-lock", "kiosk-lock-confirmation", m.PAUSE_AND_LOCK_QUESTION,
            m.LOCK_CONFIRMATION_BODY % {"duration": format_duration(seconds)},
            m.CANCEL_2, confirm=(m.PAUSE_AND_LOCK, confirm),
        )

    def _show_grant_dialog(self, prefix, identity, title, body, dismiss_text, *,
                           confirm=None, dismissed=None):
        if self._grant_dialog is not None:
            return
        dialog = Gtk.Window(transient_for=self.get_root(), modal=True,
                            decorated=False, destroy_with_parent=True)
        self._grant_dialog = dialog
        set_automation_id(dialog, identity)
        set_text(dialog, "title", title)
        dialog.add_css_class("oh-no-parent-control-language-dialog")
        apply_request_font(dialog, context_for(dialog).language)
        dialog.set_default_size(400, -1)
        board = MetalBoard(orientation=Gtk.Orientation.VERTICAL)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                          margin_start=18, margin_end=18, margin_top=18, margin_bottom=18)
        heading = self._approved_label(f"{prefix}-title", title)
        heading.set_max_width_chars(38)
        heading.add_css_class("oh-no-parent-control-page-title")
        content.append(heading)
        if body:
            detail = self._approved_label(f"{prefix}-body", body, xalign=0)
            detail.set_max_width_chars(38)
            content.append(detail)

        def close(*_args):
            self._grant_dialog = None
            dialog.destroy()
            return True

        def dismiss_clicked(_button):
            close()
            if dismissed is not None:
                dismissed()

        # Unwrapped captions make the dialog at least as wide as its buttons.
        actions = Gtk.Box(spacing=6, homogeneous=True)
        dismiss = self._action_button(dismiss_text, f"{prefix}-{'cancel' if confirm else 'dismiss'}",
                                      dismiss_clicked, primary=confirm is None, wrap=False)
        actions.append(dismiss)
        if confirm is not None:
            caption, callback = confirm

            def confirmed(_button):
                close()
                callback()

            actions.append(self._action_button(caption, f"{prefix}-confirm", confirmed, wrap=False))
        content.append(actions)
        board.append(content)
        dialog.set_child(board)
        dialog.set_default_widget(dismiss)
        dialog.set_focus(dismiss)
        bind_ui(dialog, activate=lambda: dialog.emit("activate-default"))
        dialog.connect("close-request", close)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _keys, keyval, *_: close() if keyval == Gdk.KEY_Escape else False)
        dialog.add_controller(keys)
        dialog.present()

    def _account_row(self, caption, dropdown, *, identity):
        row = MetalPanel(spacing=0, panel_kind="metal", hexpand=True)
        set_automation_id(row, f"kiosk-{identity}-account-row")
        row.add_css_class("oh-no-parent-control-account-row")
        row.set_margin_start(10)
        row.set_margin_end(10)
        # MetalPanel chrome has no layout cost, so CSS padding on the plate
        # shrinks the painted face. Child margins keep labels off the bevel.
        inner = Gtk.Box(spacing=8, hexpand=True)
        set_automation_id(inner, f"kiosk-{identity}-account-content")
        inner.add_css_class("oh-no-parent-control-account-row-inner")
        inner.set_margin_top(4)
        inner.set_margin_end(12)
        inner.set_margin_bottom(4)
        inner.set_margin_start(10)
        icon = dropdown.account_icon
        set_automation_id(icon, f"kiosk-{identity}-account-icon")
        icon.add_css_class("oh-no-parent-control-role-icon")
        icon.set_valign(Gtk.Align.CENTER)
        apply_gtk_user_icon(icon, "", pixel_size=24)
        self._account_icon_width.add_widget(icon)
        inner.append(icon)
        detail = Gtk.Box(
            spacing=12, hexpand=True,
        )
        set_automation_id(detail, f"kiosk-{identity}-account-detail")
        detail.set_valign(Gtk.Align.CENTER)
        label = localized(Gtk.Label, label=caption, xalign=0)
        set_automation_id(label, f"kiosk-{identity}-account-caption")
        label.add_css_class("oh-no-parent-control-account-caption")
        label.set_valign(Gtk.Align.CENTER)
        label.set_vexpand(False)
        self._account_caption_width.add_widget(label)
        detail.append(label)
        dropdown.set_valign(Gtk.Align.CENTER)
        detail.append(dropdown)
        self._account_details.append(detail)
        inner.append(detail)
        row.append(inner)
        return row

    def set_layout_width(self, width):
        """Stack account captions on narrow displays to keep names readable."""
        self._layout_custom_row(width)
        columns = 2 if width >= 300 else 1
        self._duration_box.set_min_children_per_line(columns)
        self._duration_box.set_max_children_per_line(columns)
        narrow = width < 300
        for dropdown in (self._accounts, self._approvers):
            dropdown.account_icon.set_visible(not narrow)
            # Keep one avatar when the row is compact, preserving name space.
            dropdown._selected_icon.set_visible(narrow or width >= 400)
        if narrow == self._narrow_layout:
            return
        self._narrow_layout = narrow
        for detail in self._account_details:
            detail.set_orientation(
                Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL,
            )
            detail.set_spacing(2 if narrow else 6)

    def _layout_custom_row(self, width):
        # Measure the current translations with GTK's actual font, indicator
        # and spacing. Character counts cannot predict shaped label widths.
        style = self.get_style_context()
        padding, border = style.get_padding(), style.get_border()
        available = max(1, width - padding.left - padding.right
                        - border.left - border.right
                        - self._custom_row.get_margin_start()
                        - self._custom_row.get_margin_end())
        unit_width = sum(button.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                         for button in self._unit_buttons.values())
        unit_width += self._unit_selector.get_spacing()
        entry_width = self._custom_entry.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self._custom_row.set_orientation(
            Gtk.Orientation.HORIZONTAL
            if entry_width + self._custom_row.get_spacing() + unit_width <= available
            else Gtk.Orientation.VERTICAL)
        self._unit_selector.set_orientation(
            Gtk.Orientation.HORIZONTAL if unit_width <= available
            else Gtk.Orientation.VERTICAL)

    def _build_duration_choices(self, durations=DURATIONS):
        group = None
        for label, seconds in durations:
            identity = "custom" if seconds is None else str(seconds)
            button = localized(Gtk.ToggleButton, hexpand=True)
            button.duration_seconds = seconds
            describe_control(
                button, m.REQUEST_LABEL_S % {'label': label},
                m.SELECT_LABEL_S_AS_THE_REQUESTED_EXTRA_SCREEN_TIME_DURATION % {'label': label},
                automation_id=f"kiosk-duration-{identity}",
            )
            button.add_css_class("oh-no-parent-control-choice")
            overlay = Gtk.Overlay()
            # The selected pointer reaches the longest caption. A display-only
            # space gives Custom value a small gap without moving other rows or
            # changing the label used by accessibility and request state.
            display_label = " " + label if seconds is None else label
            option_label = localized(Gtk.Label, 
                label=display_label, hexpand=True, wrap=True, max_width_chars=12,
                justify=Gtk.Justification.CENTER,
            )
            set_automation_id(option_label, f"kiosk-duration-label-{identity}")
            overlay.set_child(option_label)
            set_automation_id(overlay, f"kiosk-duration-option-{identity}")
            pointer = PixelIcon(POINTER, display_size=14, label="")
            set_automation_id(pointer, f"kiosk-duration-pointer-{identity}")
            pointer.add_css_class("oh-no-parent-control-choice-pointer")
            pointer.set_halign(Gtk.Align.START)
            pointer.set_valign(Gtk.Align.CENTER)
            pointer.set_can_target(False)
            overlay.add_overlay(pointer)
            button.set_child(overlay)
            if group is None:
                group = button
            else:
                button.set_group(group)
            button.connect("clicked", self._duration_clicked)
            bind_ui(button, set_value=lambda value, button=button: self._ui_set_duration_button(
                button, value))
            self._duration_box.append(button)
            self._duration_buttons.append(button)
            if seconds == DEFAULT_DURATION_SECONDS:
                button.set_active(True)

    def set_loading(self):
        self._accounts_loaded = False
        self._approvers_loaded = False
        self._ready = False
        self._screen_time_limit_enabled = None
        self._grant_state = "unavailable"
        self._grant_view = None
        self._update_controls()
        self._validation_error = None
        self._time_estimate = None
        self._update_status()

    def set_accounts(self, users):
        """Replace the selector with the broker's current eligible accounts."""
        parsed = [parse_listed_user(user) for user in users]
        self._accounts_loaded = False
        self._account_uids = [uid for uid, _label, _icon in parsed]
        self._account_labels = [label for _uid, label, _icon in parsed]
        self._account_icons = [icon for _uid, _label, icon in parsed]
        self._accounts.set_items(list(zip(self._account_labels, self._account_icons)),
                                 identities=self._account_uids)
        if parsed:
            remembered = self._selection_store.preferred("child_uid") if self._selection_store else 0
            self._accounts.set_selected(
                self._account_uids.index(remembered) if remembered in self._account_uids else 0,
            )
        self._accounts_loaded = True
        if parsed:
            self._account_changed(opening=True)
        else:
            self._select_opening_tab()
            self._update_ready()

    def set_approvers(self, users):
        """Replace the selector with current local interactive administrators."""
        parsed = [parse_listed_user(user) for user in users]
        self._approver_uids = [uid for uid, _label, _icon in parsed]
        self._approver_labels = [label for _uid, label, _icon in parsed]
        self._approver_icons = [icon for _uid, _label, icon in parsed]
        self._approvers.set_items(list(zip(self._approver_labels, self._approver_icons)),
                                  identities=self._approver_uids)
        self._approvers_loaded = True
        self._restore_approver()
        self._update_ready()

    def _update_ready(self):
        self._ready = (
            self._accounts_loaded and self._approvers_loaded and
            bool(self._account_uids) and bool(self._approver_uids)
        )
        self._update_status()
        self._update_controls()

    def _update_status(self):
        if not self._accounts_loaded or not self._approvers_loaded:
            message = m.LOADING_ACCOUNTS
        elif not self._account_uids:
            message = m.NO_LOCAL_STANDARD_ACCOUNTS_ARE_AVAILABLE_CREATE_ONE_THEN_REOPEN
        elif not self._approver_uids:
            message = m.NO_LOCAL_INTERACTIVE_ADMINISTRATOR_ACCOUNTS_ARE_AVAILABLE
        elif self._screen_time_limit_enabled is None:
            message = m.LOADING_REQUEST_DETAILS
        elif self._screen_time_limit_enabled is False:
            message = m.SCREEN_LIMIT_IS_NOT_ENABLED_IN_PARENT_APP
        elif self._grant_state == "pending":
            message = self._grant_pending_message
        elif not self._controls_enabled:
            message = m.WAITING_FOR_APPROVAL
        elif self._grant_state in {"busy", "recovery"}:
            message = GRANT_STATUS_TEXT[self._grant_state]
        elif self._active_tab() is None:
            message = m.LOADING_TIME_STATUS
        elif self._validation_error:
            message = self._validation_error
        elif self._grant_feedback:
            message = self._grant_feedback
        elif _is_midnight(_deadline_end(self._displayed_grant())):
            message = m.APPROVED_UNTIL_MIDNIGHT
        else:
            try:
                self.selected()
            except ValueError as error:
                message = error.args[0]
            else:
                message = self._time_estimate
                if message is None and self._grant_state == "loading":
                    message = m.LOADING_TIME_STATUS
        if message is None:
            message = m.ESTIMATED_REMAINING_TIME_FORMAT_DURATION_SECONDS_S % {
                'format_duration_seconds': '',
            }
        set_text(self._status, 'label', message)
        if self._validation_error and message == self._validation_error:
            self._status.add_css_class("oh-no-parent-control-error")
        else:
            self._status.remove_css_class("oh-no-parent-control-error")

    def time_estimate_selection(self):
        """Return a valid, enabled request's identity and duration, or None."""
        if self._screen_time_limit_enabled is not True:
            return None
        try:
            uid, _label, _approver, seconds, _soft = self.selected()
        except ValueError:
            return None
        return uid, seconds

    def grant_status_selection(self):
        if self._screen_time_limit_enabled is not True:
            return None
        account = self.selected_child_account()
        if account is None:
            return None
        estimate = self.time_estimate_selection()
        return account[0], estimate[1] if estimate is not None else 0

    def set_time_estimate(self, message):
        self._time_estimate = message
        self._update_status()

    def _account_changed(self, *, opening=False):
        index = self._accounts.get_selected()
        if self._accounts_loaded and index < len(self._account_uids):
            if self._selection_store:
                self._selection_store.remember("child_uid", self._account_uids[index])
            self._screen_time_limit_enabled = None
            self._validation_error = None
            self._time_estimate = None
            self._grant_state = "unavailable"
            self._grant_view = None
            if not opening:
                self._select_opening_tab()
            self.set_grant_feedback(None)
            self._update_ready()
            if self._on_account_selected is not None:
                self._on_account_selected(self._account_uids[index])

    def _toggle_allow_soft(self, _button):
        if not self._allow_soft.get_sensitive():
            return
        self._allow_soft.set_active(not self._allow_soft.get_active())

    def _approver_changed(self, *_args):
        if not self._suppress_values_changed and self._selection_store:
            uid = self.selected_approver_uid()
            if uid:
                self._selection_store.remember("approver_uid", uid)
        self._emit_values_changed()

    def _emit_values_changed(self, *_args):
        if self._suppress_values_changed:
            return
        self._validation_error = None
        if self._grant_feedback:
            self.set_grant_feedback(None)
        self._update_request_use_later_control()
        self._update_status()
        if self._on_values_changed is not None:
            self._on_values_changed()

    def muted_for_surface(self, surface):
        return self._child_muted if surface == "child" else self._kiosk_muted

    def selected_approver_uid(self):
        index = self._approvers.get_selected()
        if index >= len(self._approver_uids):
            return 0
        return self._approver_uids[index]

    def selected_child_account(self):
        index = self._accounts.get_selected()
        if index >= len(self._account_uids):
            return None
        return (self._account_uids[index], self._account_labels[index],
                self._account_icons[index])

    def _restore_approver(self):
        if not self._approvers_loaded or not self._approver_uids:
            return
        self._suppress_values_changed = True
        try:
            preferred = (self._selection_store.preferred("approver_uid")
                         if self._selection_store else self._pending_approver_uid)
            if preferred in self._approver_uids:
                self._approvers.set_selected(
                    self._approver_uids.index(preferred),
                )
            elif self._approvers.get_selected() == Gtk.INVALID_LIST_POSITION:
                self._approvers.set_selected(0)
        finally:
            self._suppress_values_changed = False

    def set_preferences(self, preferences):
        self._suppress_values_changed = True
        try:
            self._screen_time_limit_enabled = (
                preferences.get("parent_control_enabled") is True
            )
            request = preferences.get("request", {})
            self._select_custom_unit(request.get("last_custom_unit", "minutes"))
            selected_value = request.get("last_selected_duration", str(DEFAULT_DURATION_SECONDS))
            self.set_time_grant_presets(preferences.get('personal', {}).get(
                'time_grant_presets', list(DEFAULT_TIME_GRANT_PRESETS)), selected_value=selected_value)
            selected_seconds = None if selected_value == "custom" else int(selected_value)
            selected = next(
                (button for button in self._duration_buttons
                 if button.duration_seconds == selected_seconds), None,
            )
            if selected is None:
                selected = next(button for button in self._duration_buttons
                                if button.duration_seconds is None)
            selected.set_active(True)
            self._custom_row.set_visible(selected.duration_seconds is None)
            custom = (selected_seconds / 60 if selected_seconds not in (None, 0)
                      and selected.duration_seconds is None else
                      request.get("last_custom_minutes", MIN_CUSTOM_MINUTES))
            if self._custom_unit == "hours":
                custom /= 60
            if isinstance(custom, float) and custom.is_integer():
                custom = int(custom)
            set_text(self._custom_entry, 'text', str(custom))
            self._allow_soft.set_active(bool(request.get("allow_soft_blocked_apps", False)))
            self._pending_approver_uid = request.get("last_selected_approver_uid", 0)
            self._kiosk_muted = bool(request.get("kiosk_muted", True))
            self._child_muted = bool(request.get("child_muted", True))
            self._restore_approver()
            if not self._screen_time_limit_enabled:
                self._select_opening_tab()
            self._update_ready()
        finally:
            self._suppress_values_changed = False

    def set_time_grant_presets(self, presets, *, selected_value=None):
        """Rebuild from backend choices, retaining an unsaved request exactly."""
        selected_value = selected_value or self._ui_duration_value()
        values = time_grant_choices(presets)
        # A deleted remembered preset remains a valid request. Represent it in
        # Custom value rather than silently changing the requested duration.
        missing = selected_value is not None and selected_value not in values
        suppressed = self._suppress_values_changed
        self._suppress_values_changed = True
        try:
            for button in self._duration_buttons:
                self._duration_box.remove(button.get_parent())
            self._duration_buttons.clear()
            self._build_duration_choices(tuple(
                (_duration_label(None if value == 'custom' else int(value)),
                 None if value == 'custom' else int(value)) for value in values))
            selected = 'custom' if missing else selected_value
            if selected is None:
                selected = str(DEFAULT_DURATION_SECONDS) if str(DEFAULT_DURATION_SECONDS) in values else 'custom'
            next(button for button in self._duration_buttons
                 if ('custom' if button.duration_seconds is None else str(button.duration_seconds))
                 == selected).set_active(True)
            if missing:
                divisor = 3600 if self._custom_unit == "hours" else 60
                self._custom_entry.set_text(str(int(selected_value) / divisor))
            self._custom_row.set_visible(selected == 'custom')
            self._update_controls()
        finally:
            self._suppress_values_changed = suppressed

    def is_selected_account(self, target_uid):
        """Whether an asynchronous response still belongs to the selected child."""
        index = self._accounts.get_selected()
        return (
            index < len(self._account_uids) and
            self._account_uids[index] == target_uid
        )

    def _duration_clicked(self, button):
        if not button.get_active():
            button.set_active(True)
            return
        custom = button.duration_seconds is None
        self._custom_row.set_visible(custom)
        if custom:
            self._custom_entry.grab_focus()
            self._custom_entry.select_region(0, -1)
        self._emit_values_changed()

    def _ui_duration_value(self):
        for button in self._duration_buttons:
            if button.get_active():
                return "custom" if button.duration_seconds is None else str(button.duration_seconds)
        return ""

    def _ui_select_duration(self, value):
        for button in self._duration_buttons:
            identity = "custom" if button.duration_seconds is None else str(button.duration_seconds)
            if value == identity:
                if not button.is_sensitive():
                    raise ValueError("request duration is unavailable")
                if not button.get_active():
                    button.emit("clicked")
                return
        raise ValueError("unknown request duration")

    @staticmethod
    def _ui_set_duration_button(button, value):
        if type(value) is not bool:
            raise ValueError("duration choice requires a boolean")
        if value != button.get_active():
            if not value:
                raise ValueError("select another duration instead of clearing the active choice")
            button.emit("clicked")

    def custom_unit(self):
        return self._custom_unit

    def _custom_unit_toggled(self, button, unit):
        if button.get_active() and self._custom_unit != unit:
            self._custom_unit = unit
            self._emit_values_changed()

    def _select_custom_unit(self, unit):
        if unit not in {"minutes", "hours"}:
            raise ValueError("unknown custom duration unit")
        self._unit_buttons[unit].set_active(True)

    def selected(self):
        account_index = self._accounts.get_selected()
        if not self._ready or account_index >= len(self._account_uids):
            raise ValueError(m.SELECT_ACCOUNT)
        approver_index = self._approvers.get_selected()
        if approver_index >= len(self._approver_uids):
            raise ValueError(m.SELECT_ADMINISTRATOR)
        selected = next(
            (button for button in self._duration_buttons if button.get_active()), None
        )
        if selected is None:
            raise ValueError(m.SELECT_DURATION)
        seconds = selected.duration_seconds
        if seconds is None:
            text = self._custom_entry.get_text().strip()
            minutes = float(text) if NUMBER_RE.fullmatch(text) else math.nan
            if self._custom_unit == "hours":
                minutes *= 60
            if not math.isfinite(minutes) or not MIN_CUSTOM_MINUTES <= minutes <= MAX_CUSTOM_MINUTES:
                raise ValueError(
                    duration_range_message(MIN_CUSTOM_MINUTES * 60, MAX_CUSTOM_MINUTES * 60,
                                           self._custom_unit) if self._custom_unit == 'hours' else
                    m.INVALID_REQUEST_MINUTES % {'minimum': MIN_CUSTOM_MINUTES, 'maximum': MAX_CUSTOM_MINUTES}
                )
            seconds = round(minutes * 60)
        return (
            self._account_uids[account_index], self._account_labels[account_index],
            self._approver_uids[approver_index], seconds,
            self._allow_soft.get_active(),
        )

    def selected_preferences(self):
        selected = next(
            (button for button in self._duration_buttons if button.get_active()), None
        )
        if selected is None:
            raise ValueError(m.SELECT_DURATION)
        selected_value = "custom" if selected.duration_seconds is None else str(
            selected.duration_seconds
        )
        text = self._custom_entry.get_text().strip()
        custom = float(text) if NUMBER_RE.fullmatch(text) else MIN_CUSTOM_MINUTES
        if self._custom_unit == "hours" and NUMBER_RE.fullmatch(text):
            custom *= 60
        return selected_value, custom, self._allow_soft.get_active()

    def show_validation_error(self, message):
        self._validation_error = message
        self._update_status()

    def clear_validation_error(self):
        """Restore the normal request-form status after a silent cancellation."""
        self._validation_error = None
        self._update_ready()

    def set_controls_sensitive(self, enabled):
        self._controls_enabled = enabled
        self._update_controls()
        self._update_status()

    def can_cancel(self):
        return self._cancel.is_sensitive()

    def _update_request_use_later_control(self):
        choice = self.time_estimate_selection()
        view = self._grant_view
        available = (
            self._request.get_sensitive() and self._grant_state == "ready"
            and self._grant_actions.get("request_use_later")
            and (choice is None or fixed_credit_fits(view.saved_seconds, choice[1]))
        )
        self._request_use_later.set_sensitive(bool(available))

    def _update_controls(self):
        """Apply request availability while always preserving the exit path."""
        navigation = self._controls_enabled and self._grant_state not in {"busy", "pending"}
        request_available = (
            self._controls_enabled and self._ready and
            self._screen_time_limit_enabled is True and
            self._grant_state not in {"busy", "pending", "recovery"}
        )
        self._request.set_sensitive(request_available)
        self._request_menu.set_sensitive(request_available)
        self._request_more.set_sensitive(navigation and self._screen_time_limit_enabled is True)
        if not request_available:
            self._request_menu.popdown()
        self._cancel.set_sensitive(self._controls_enabled and self._grant_state != "pending")
        self._tab_bar.set_sensitive(navigation)
        for button in self._tabs.values():
            button.set_sensitive(navigation)
        accounts_enabled = navigation and not self._lock_child_selector
        self._accounts.set_interaction_enabled(accounts_enabled)
        # Expose the effective locked state on the actionable descendant too.
        # AT-SPI reports a widget's own state rather than inferring sensitivity
        # from a disabled ancestor, so disabling only the selector container
        # made the child-overlay trigger appear interactive to assistive tools.
        if not accounts_enabled:
            self._accounts.collapse()
        self._custom_entry.set_sensitive(request_available)
        self._unit_selector.set_sensitive(request_available)
        self._allow_soft.set_sensitive(request_available)
        self._filter_row.set_sensitive(request_available)
        self._approvers.set_sensitive(request_available)
        if not request_available:
            self._approvers.collapse()
        for button in self._duration_buttons:
            button.set_sensitive(request_available)
        self._screen_limit_notice.set_visible(
            self._screen_time_limit_enabled is False
        )
        self._update_request_use_later_control()
        self._render_approved()
