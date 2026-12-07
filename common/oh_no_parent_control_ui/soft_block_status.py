"""Soft-app time capsule shared by Parent and the request form."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk, Pango

from . import messages as m
from .accessibility import set_automation_id
from .application_ui import bind_ui
from .duration import format_duration
from .translation_widgets import set_text


_CLOSED_LOCK = ('<rect x="5" y="11" width="14" height="10" rx="2"/>'
                '<path d="M8 11V7a4 4 0 0 1 8 0v4M12 15v2"/>')
_OPEN_LOCK = ('<rect x="2" y="11" width="14" height="10" rx="2"/>'
              '<path d="M13 11V7a4 4 0 0 1 8 0v1M9 15v2"/>')


def decorative_svg_image(artwork, *, view_size, pixel_size):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{view_size}" height="{view_size}" '
           f'viewBox="0 0 {view_size} {view_size}">{artwork}</svg>')
    icon = Gio.BytesIcon.new(GLib.Bytes.new(svg.encode("utf-8")))
    return Gtk.Image(gicon=icon, pixel_size=pixel_size, valign=Gtk.Align.CENTER,
                     accessible_role=Gtk.AccessibleRole.PRESENTATION)


def status_outline_icon(paths, color):
    artwork = (f'<g fill="none" stroke="{color}" stroke-width="1.8" '
               f'stroke-linecap="round" stroke-linejoin="round">{paths}</g>')
    return decorative_svg_image(artwork, view_size=24, pixel_size=18)


def soft_blocks_caption(seconds, *, highlight_color=None):
    if not seconds:
        return m.SOFT_BLOCKED_APPS_NOT_ALLOWED
    duration = format_duration(seconds)
    if highlight_color:
        duration = f'<span foreground="{highlight_color}" weight="bold">' + duration + '</span>'
    return m.SOFT_BLOCKED_APPS_ALLOWED_FOR % {"time": duration}


class SoftBlockStatus(Gtk.CenterBox):
    def __init__(self, identity, *, icon=None, lock_colors=None):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        content = Gtk.Box(spacing=8)
        self.set_center_widget(content)
        self.seconds = None
        self._highlight_color = None
        self._locks = None
        if lock_colors is not None:
            allowed_color, blocked_color = lock_colors
            self._highlight_color = allowed_color
            self._locks = (
                status_outline_icon(_OPEN_LOCK, allowed_color),
                status_outline_icon(_CLOSED_LOCK, blocked_color),
            )
            for lock in self._locks:
                content.append(lock)
        if icon is not None:
            content.append(icon)
        self._label = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                natural_wrap_mode=Gtk.NaturalWrapMode.NONE,
                                justify=Gtk.Justification.CENTER,
                                use_markup=self._highlight_color is not None)
        set_automation_id(self._label, identity)
        bind_ui(self._label, get_value=lambda: self.seconds)
        content.append(self._label)
        self.set_seconds(None)

    def set_seconds(self, seconds):
        self.seconds = seconds
        allowed = bool(seconds)
        if self._locks is not None:
            open_lock, closed_lock = self._locks
            open_lock.set_visible(allowed)
            closed_lock.set_visible(not allowed)
        for state, active in (("soft-blocks-off", allowed), ("soft-blocks-on", not allowed)):
            (self.add_css_class if active else self.remove_css_class)(state)
        set_text(self._label, "label", soft_blocks_caption(seconds, highlight_color=self._highlight_color))
