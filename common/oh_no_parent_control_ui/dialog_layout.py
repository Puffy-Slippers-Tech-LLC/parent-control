"""Fit GTK dialog content in the available monitor space."""

import math

import gi

gi.require_version('Graphene', '1.0')
gi.require_version('Gsk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Graphene, Gsk, Gtk


def surface_scale(widget):
    native = widget.get_native()
    surface = native.get_surface() if native else None
    return surface.get_scale() if surface else float(widget.get_scale_factor())


def preferred_content_scale(logical_height):
    return max(1.0, logical_height / 1200)


def _owner_monitor(widget):
    window = widget.get_root()
    if window is None:
        return None, None
    owner = window.get_transient_for() or window
    surface = owner.get_surface()
    monitor = window.get_display().get_monitor_at_surface(surface) if surface else None
    return owner, monitor.get_geometry() if monitor else None


def _preferred_scale(widget, bounds):
    # A dialog opened from a fitted dialog keeps that dialog's scale. A window
    # may also scale its dialogs with its own content, as the request screens
    # do with the form.
    root = widget.get_root()
    owner = root.get_transient_for() if root is not None else None
    content = owner.get_child() if owner is not None else None
    if isinstance(content, FittedDialogContent) and content.content_scale:
        return content.content_scale
    shared = getattr(owner, 'dialog_content_scale', None)
    scale = shared() if shared is not None else None
    if scale:
        return scale
    return preferred_content_scale(bounds.height) if bounds else 1.0


class _DialogLayout(Gtk.LayoutManager):
    def __init__(self, width, height, height_limit):
        super().__init__()
        self._width = width
        self._height = height
        self._height_limit = height_limit

    def _preferred_size(self, child):
        width = max(self._width, child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        preferred_height = self._height(width) if callable(self._height) else self._height
        height = max(preferred_height, child.measure(Gtk.Orientation.VERTICAL, width)[1])
        return width, height

    def do_measure(self, widget, orientation, _for_size):
        child = widget.get_first_child()
        width, height = self._preferred_size(child)
        owner, bounds = _owner_monitor(widget)
        preferred_scale = _preferred_scale(widget, bounds)
        if bounds is None:
            available_width, available_height = width, height
        else:
            # Leave space for desktop chrome and the native title bar, if any.
            titlebar = widget.get_root().get_titlebar()
            title_height = titlebar.measure(Gtk.Orientation.VERTICAL, -1)[1] if titlebar else 0
            available_width = max(1, bounds.width - 48)
            available_height = max(1, bounds.height - title_height - 32)
        if self._height_limit is not None and owner is not None:
            available_height = min(available_height, self._height_limit())
        floor = 1.0 / surface_scale(owner or widget)
        scale = max(floor, min(preferred_scale, available_width / width, available_height / height))
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum = child.measure(orientation, -1)[0]
            natural = min(available_width, math.ceil(width * scale))
        else:
            minimum = child.measure(orientation, width)[0]
            natural = min(available_height, math.ceil(height * scale))
        return min(natural, math.ceil(minimum * floor)), natural, -1, -1

    def do_allocate(self, widget, width, height, _baseline):
        if width <= 0 or height <= 0:
            return
        child = widget.get_first_child()
        preferred_width, preferred_height = self._preferred_size(child)
        floor = 1.0 / surface_scale(widget)
        _, bounds = _owner_monitor(widget)
        scale = max(floor, min(_preferred_scale(widget, bounds), width / preferred_width, height / preferred_height))
        # Scrollable panels can give up height at the readability limit. Keep
        # the fixed controls inside the window even at smaller allocations.
        min_width = child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        scale = min(scale, width / max(1, min_width))
        min_height = child.measure(Gtk.Orientation.VERTICAL, round(width / scale))[0]
        scale = min(scale, height / max(1, min_height))
        widget.content_scale = scale
        transform = Gsk.Transform.new().scale(scale, scale)
        child.allocate(round(width / scale), round(height / scale), -1, transform)


class FittedDialogContent(Gtk.Box):
    """Own a single dialog layout while keeping its normal GTK input and focus."""

    content_scale = None

    def __init__(self, child, width, height=0, *, height_limit=None):
        super().__init__()
        self.set_layout_manager(_DialogLayout(width, height, height_limit))
        self.append(child)

    def do_realize(self):
        Gtk.Box.do_realize(self)
        surface = self.get_native().get_surface()
        self._scale_handler = surface.connect('notify::scale', lambda *_: self.queue_resize())

    def do_unrealize(self):
        self.get_native().get_surface().disconnect(self._scale_handler)
        Gtk.Box.do_unrealize(self)
