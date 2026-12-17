"""Libadwaita application for the GNOME Kiosk request station."""

from __future__ import annotations

import time

PROCESS_STARTED_NS = time.monotonic_ns()

from common.oh_no_parent_control_ui import messages as m
from common.oh_no_parent_control_ui.translation_widgets import (
    localized, set_text, accessible_text, context_for,
)

import argparse
import cairo
from concurrent.futures import ThreadPoolExecutor
import logging
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, error_code, operation_scope
from common.oh_no_parent_control_ui.diagnostic_events import record_payload, ConsoleHandler, log_version
import json
import math
import os
import random
import sys
from pathlib import Path
from typing import NamedTuple

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango

from common.oh_no_parent_control_ui.about import AboutDialog, app_name, open_help
from common.oh_no_parent_control_ui.rendering import add_product_icons
from common.oh_no_parent_control_ui.dialog_layout import (
    preferred_content_scale, surface_scale,
)
from common.oh_no_parent_control_ui.accessibility import describe_control, set_automation_id
from common.oh_no_parent_control_ui.application_ui import ApplicationUI, bind_ui
from common.oh_no_parent_control_ui.duration import format_duration
from common.oh_no_parent_control_ui.errors import (
    ErrorHandler, install_exception_hooks, show_startup_error,
    broker_reboot_required, show_update_required,
)
from common.oh_no_parent_control_ui.grant_client import (
    GrantStatus,
    BUS_NAME, OBJECT_PATH, INTERFACE, REQUEST_TIMEOUT_MS, STATUS_TIMEOUT_MS,
    RequestGrantClient, call_broker_async,
)
from broker.oh_no_parent_control.grant_store import fixed_credit_fits

from .model import RequestState, public_error
from .preference_dialog import PreferencesDialog
from .whats_new import WhatsNewPresenter
from .agent_locale import KioskAgentLocale
from common.oh_no_parent_control_ui.languages import selected_language
from .request_content import RequestContent
from .selection_store import SelectionStore
from .display_config import ChildDisplay, primary_monitor
from .snowflakes import GATEWAY_OUTER_BOUNDS, SnowflakeField
from .floating_islands import (
    FloatingIslands, SCENERY, SOURCE_WIDTH, SOURCE_HEIGHT, scenery_artwork_geometry,
)
from .lava import LavaBands
from .lightning import LightningDischarge
from .chrome import (
    ABOUT, BOARD_CHAIN_ANCHOR_END_INSET, BOARD_CHAIN_ANCHOR_SIDE_INSET, HELP,
    MENU, GEAR, SPEAKER, SPEAKER_MUTED, ArmoredButton, ArmoredMenuButton, HudIconFrame,
    HudMenuBoard, HudMenuStem, MetalBoard, PixelIcon,
    apply_request_font, paint_board_frame,
)

# Keep the confirmation visible briefly before returning to GDM or
# closing the child overlay. Fade any remaining thunder over this interval.
SUCCESS_LOGOUT_DELAY_MS = 3_000
SUCCESS_COUNTDOWN_SECONDS = SUCCESS_LOGOUT_DELAY_MS // 1_000
GRANT_STATUS_RETRY_SECONDS = (1, 3, 10)
GRANT_STATUS_REFRESH_SECONDS = 5
PREVIEW_ALLOWANCE_SECONDS = 15 * 60
CHILD_SUCCESS_TITLE = m.TIME_GRANTED
CHILD_SUCCESS_COPY = m.TIME_GRANTED_CLOSE
GATEWAY_EFFECT_FRAME_MS = 33
STATIC_REQUEST_BACKDROP = Path('/etc/onpc-static-request-backdrop')
# Temporarily disable the shared sound/lightning feature; retain its controls
# and saved preferences so it can be restored in a future release.
REQUEST_MEDIA_ENABLED = False
# Keep the gateway separate from the side scenery when fitting the artwork.
# These cuts pass through empty sky beside the rails, outside every island.
GATEWAY_SCENE_CUTS = (0.27, 0.67)
GATEWAY_WIDTH_FRACTION = 0.40
# Native dimensions and measured corners of the gateway opening.  These points
# sit on the innermost purple edge, rather than on the outer cyan frame. Keeping
# them in source-image space lets the anchors follow the central artwork band.
GATEWAY_ARTWORK_WIDTH = 3_840
GATEWAY_ARTWORK_HEIGHT = 2_160
# The six intended formations in the supplied artwork: four on the left and
# two on the right. Each point is the visible tip of a crystal, in source-image
# fractions, so an ejection visibly starts at its crystal rather than in the
# surrounding cluster. Each point follows the fitting of its own scenery band.
CRYSTAL_LIGHTNING_TIPS = (
    (272 / 1672, 90 / 941),  # floating upper-left formation
    (164 / 1672, 314 / 941),  # left pedestal formation
    (298 / 1672, 567 / 941),  # lower-left pedestal formation
    (0.077, 0.873),  # foreground bottom-left formation
    (1320 / 1672, 358 / 941),  # right pedestal formation
    (0.827, 0.644),  # lower-right formation
)
GATEWAY_INNER_CORNERS = (
    (1_374 / GATEWAY_ARTWORK_WIDTH, 347 / GATEWAY_ARTWORK_HEIGHT),
    (2_276 / GATEWAY_ARTWORK_WIDTH, 405 / GATEWAY_ARTWORK_HEIGHT),
    (2_276 / GATEWAY_ARTWORK_WIDTH, 1_780 / GATEWAY_ARTWORK_HEIGHT),
    (1_374 / GATEWAY_ARTWORK_WIDTH, 1_837 / GATEWAY_ARTWORK_HEIGHT),
)
# Project the complete form as the flat surface mounted inside the gateway.
# The gateway's horizon crosses the middle of the form, so its upper edges
# descend to the right while its lower edges rise to the right.
GATEWAY_FORM_YAW_DEGREES = 10.0
GATEWAY_FORM_PERSPECTIVE_DEPTH = 1_200.0
GATEWAY_MIN_BOARD_WIDTH = 384
PREVIEW_DEFAULT_WIDTH = 1918
PREVIEW_DEFAULT_HEIGHT = 1443
LOG = get_logger("kiosk")


def _log_timing(stage, started_ns=PROCESS_STARTED_NS):
    elapsed_ms = max(0, (time.monotonic_ns() - started_ns) // 1_000_000)
    LOG.info('kiosk.timing', stage=stage, elapsed_ms=elapsed_ms)


def _gateway_artwork_geometry(width, height):
    """Map the central artwork without magnifying/cropping the side islands.

    A readable minimum matters on small windows. Above the reference desktop
    height, widen the frame along with its height so it cannot become a narrow
    tower. The side bands fill their own allocations and retain the crystals.
    """
    left, _top, right, _bottom = GATEWAY_OUTER_BOUNDS
    desktop_width = 640 * preferred_content_scale(height)
    gateway_width = min(
        width * 0.88, max(460, min(desktop_width, width * GATEWAY_WIDTH_FRACTION)),
    )
    rendered_width = gateway_width / (right - left)
    return (
        width / 2 - (left + right) / 2 * rendered_width,
        0, rendered_width, height,
    )


def _gateway_scene_regions(width, height):
    """Three seamless background bands; retain both complete scenery areas.

    Each result contains its screen clip and the full texture's affine bounds.
    These bounds position the backdrop and scenery anchors. Individual crystal
    silhouettes use a uniform scale around their anchors, independent of it.
    """
    image_x, image_y, image_width, image_height = _gateway_artwork_geometry(width, height)
    first, second = GATEWAY_SCENE_CUTS
    source_edges = (0, first, second, 1)
    screen_edges = (0, image_x + first * image_width,
                    image_x + second * image_width, width)
    regions = []
    for source_left, source_right, left, right in zip(
            source_edges, source_edges[1:], screen_edges, screen_edges[1:]):
        texture_width = (right - left) / (source_right - source_left)
        regions.append(((left, 0, right - left, height), (
            left - source_left * texture_width, image_y, texture_width, image_height,
        )))
    return tuple(regions)


def _gateway_scene_point(width, height, x, y, *, scenery_index=None, vertical_offset=0.0):
    """Place an effect endpoint using its source band, including side crystals."""
    if x < GATEWAY_SCENE_CUTS[0]:
        band = 0
    elif x > GATEWAY_SCENE_CUTS[1]:
        band = 2
    else:
        band = 1
    _clip, artwork = _gateway_scene_regions(width, height)[band]
    if scenery_index is not None:
        item = next(item for item in SCENERY if item.lightning_tip_index == scenery_index)
        artwork = scenery_artwork_geometry(artwork, item)
    image_x, image_y, image_width, image_height = artwork
    return image_x + x * image_width, image_y + (y + vertical_offset) * image_height


def _gateway_inner_corners(width, height):
    """Map the artwork's four inner gateway corners into widget space."""
    image_x, image_y, rendered_width, rendered_height = (
        _gateway_artwork_geometry(width, height)
    )
    return tuple(
        (
            image_x + normalized_x * rendered_width,
            image_y + normalized_y * rendered_height,
        )
        for normalized_x, normalized_y in GATEWAY_INNER_CORNERS
    )


def _centroid(points):
    count = len(points)
    return (
        sum(point[0] for point in points) / count,
        sum(point[1] for point in points) / count,
    )


def _unit_vector(origin, target):
    vector_x = target[0] - origin[0]
    vector_y = target[1] - origin[1]
    length = math.hypot(vector_x, vector_y)
    if length < 1e-9:
        return (0.0, 0.0)
    return (vector_x / length, vector_y / length)


def _convex_hull(points):
    """Return the counterclockwise convex hull of 2D points."""
    unique = sorted(set(points))
    if len(unique) <= 2:
        return tuple(unique)

    def cross(origin, first, second):
        return (
            (first[0] - origin[0]) * (second[1] - origin[1])
            - (first[1] - origin[1]) * (second[0] - origin[0])
        )

    def half(sequence):
        hull = []
        for point in sequence:
            while len(hull) >= 2 and cross(hull[-2], hull[-1], point) <= 0:
                hull.pop()
            hull.append(point)
        return hull

    lower = half(unique)
    upper = half(reversed(unique))
    return tuple(lower[:-1] + upper[:-1])


class BrokerLogHandler(logging.Handler):
    """Forward front-end records to the broker-owned daily log."""

    def __init__(self, component="kiosk"):
        super().__init__()
        self._component = component
        self._connection = None

    def emit(self, record):
        try:
            if self._connection is None:
                self._connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._connection.call(
                BUS_NAME, OBJECT_PATH, INTERFACE, "LogEvent",
                GLib.Variant("(sss)", (self._component, record.levelname, record_payload(record))),
                GLib.VariantType.new("()"), Gio.DBusCallFlags.NONE, 5_000, None, None,
            )
        except Exception:
            self._connection = None


class GatewayBackground(Gtk.Widget):
    """Gateway artwork with lava heat, floating islands, snow and lightning."""

    def __init__(self, *, static):
        super().__init__(hexpand=True, vexpand=True)
        self._started_at = GLib.get_monotonic_time() / 1_000_000
        self._static = static
        self._texture = None
        self._last_scene_layout = None
        self._random = random.SystemRandom()
        self._lightning_bolts = []
        self._next_lightning_burst_at = 0.0
        self._lightning_enabled = False
        self._lightning_audio = None
        if not static:
            self._snowflakes = SnowflakeField()

    @staticmethod
    def load_background():
        started = time.monotonic_ns()
        texture = GatewayBackground._load_texture()
        _log_timing('background', started)
        return texture

    def set_texture(self, texture):
        self._texture = texture
        self.queue_draw()
        if self._static:
            return
        started = time.monotonic_ns()
        self._lava = LavaBands(self._texture, cached=True)
        _log_timing('lava', started)
        started = time.monotonic_ns()
        self._floating_islands = FloatingIslands(
            self._texture, self._load_texture("kiosk-background-scenery-clear.png"),
        )
        _log_timing('scenery', started)

    @staticmethod
    def _load_texture(name="kiosk-background-still.png"):
        try:
            image_file = Gio.File.new_for_path(
                str(Path(__file__).with_name(name)),
            )
            return Gdk.Texture.new_from_file(image_file)
        except GLib.Error as error:
            LOG.warning("kiosk.001", asset=name, error_type=error_code(error))
            return None

    def set_lightning_audio(self, play_thunder):
        """Connect bolt starts to the window-owned, muteable audio effect."""
        self._lightning_audio = play_thunder

    def set_lightning_enabled(self, enabled):
        """Show lightning only while request-screen media is enabled."""
        self._lightning_enabled = bool(enabled)
        self._lightning_bolts.clear()
        # Enabling begins a fresh burst; disabling removes active and queued
        # bolts immediately so a muted screen cannot retain a fading strike.
        self._next_lightning_burst_at = 0.0
        self.queue_draw()
        LOG.info("kiosk.002", enabled=self._lightning_enabled)

    def do_snapshot(self, snapshot):
        width = self.get_width()
        height = self.get_height()
        bounds = Graphene.Rect().init(0, 0, width, height)
        snapshot.append_color(
            Gdk.RGBA(red=0.03, green=0.04, blue=0.09, alpha=1.0),
            bounds,
        )
        if self._texture is None or width <= 0 or height <= 0:
            return

        now = 0 if self._static else GLib.get_monotonic_time() / 1_000_000 - self._started_at
        regions = _gateway_scene_regions(width, height)
        for index, (clip, region) in enumerate(regions):
            snapshot.push_clip(Graphene.Rect().init(*clip))
            image_bounds = Graphene.Rect().init(*region)
            if self._static or index == 1 or not self._floating_islands.ready:
                snapshot.append_texture(self._texture, image_bounds)
            if not self._static and index != 1:
                self._floating_islands.draw(snapshot, region, now)
            snapshot.pop()
        if self._static:
            self._draw_vignette(snapshot, bounds)
            return
        if self._last_scene_layout != (width, height):
            LOG.debug(
                "kiosk.003",
                viewport=width,
                value1=height,
                scale=min(regions[0][1][2] / SOURCE_WIDTH, height / SOURCE_HEIGHT),
                scale_3=min(regions[2][1][2] / SOURCE_WIDTH, height / SOURCE_HEIGHT),
            )
            self._last_scene_layout = (width, height)
        artwork = _gateway_artwork_geometry(width, height)
        self._lava.draw(snapshot, artwork, now)

        self._draw_vignette(snapshot, bounds)
        self._snowflakes.configure(width, height, artwork)
        self._snowflakes.draw(snapshot.append_cairo(bounds), now)
        self._append_gateway_energy(snapshot, width, height, now)

    @staticmethod
    def _draw_vignette(snapshot, bounds):
        snapshot.append_color(Gdk.RGBA(red=0.02, green=0.03, blue=0.09, alpha=0.24), bounds)

    def _new_lightning_bolt(self, starts_at):
        """Anchor an angular discharge to a crystal and the nearest gate rail."""
        source_index = self._random.randrange(len(CRYSTAL_LIGHTNING_TIPS))
        source_x, source_y = CRYSTAL_LIGHTNING_TIPS[source_index]
        top, bottom = (
            (GATEWAY_INNER_CORNERS[0], GATEWAY_INNER_CORNERS[3])
            if source_x < GATEWAY_INNER_CORNERS[0][0]
            else (GATEWAY_INNER_CORNERS[1], GATEWAY_INNER_CORNERS[2])
        )
        target_y = max(
            top[1] + 0.045,
            min(bottom[1] - 0.045, source_y + self._random.uniform(-0.15, 0.15)),
        )
        channel = LightningDischarge(self._random)
        return {
            "starts_at": starts_at,
            "duration": channel.duration,
            "source_x": source_x,
            "source_y": source_y,
            "source_index": source_index,
            "target_x": top[0],
            "target_y": target_y,
            "channel": channel,
        }

    def _launch_lightning_burst(self, elapsed):
        """Leave irregular quiet intervals between short crystal discharges."""
        ejection_count = self._random.choices((1, 2, 3), weights=(6, 3, 1))[0]
        starts_at = elapsed + self._random.uniform(0.08, 0.3)
        for _ejection in range(ejection_count):
            bolt = self._new_lightning_bolt(starts_at)
            self._lightning_bolts.append(bolt)
            starts_at += bolt["duration"] + self._random.uniform(0.10, 0.32)
        self._next_lightning_burst_at = starts_at + self._random.uniform(0.9, 2.4)
        LOG.debug(
            "kiosk.004",
            strikes=ejection_count,
            next_burst_in_ms=int((self._next_lightning_burst_at - elapsed) * 1_000),
        )

    def _append_gateway_energy(self, snapshot, width, height, elapsed):
        """Flash stable, forked channels in the artwork's coordinate space."""
        if not self._lightning_enabled:
            return

        bounds = Graphene.Rect().init(0, 0, width, height)
        context = snapshot.append_cairo(bounds)

        self._lightning_bolts = [
            bolt for bolt in self._lightning_bolts
            if elapsed < bolt["starts_at"] + bolt["duration"]
        ]
        if elapsed >= self._next_lightning_burst_at:
            self._launch_lightning_burst(elapsed)

        image_x, image_y, image_width, image_height = _gateway_artwork_geometry(
            width, height,
        )

        for bolt in self._lightning_bolts:
            age = elapsed - bolt["starts_at"]
            if age < 0:
                continue
            source_x, source_y = _gateway_scene_point(
                width, height, bolt["source_x"], bolt["source_y"],
                scenery_index=bolt["source_index"] if self._floating_islands.ready else None,
                vertical_offset=self._floating_islands.offset(bolt["source_index"], elapsed),
            )
            channel = bolt["channel"]
            active = channel.active_flash(age)
            if active is not None and bolt.get("audible_flash") != active[0]:
                flash_index, flash = active
                bolt["audible_flash"] = flash_index
                if self._lightning_audio is not None:
                    self._lightning_audio(
                        flash.light(age),
                        max(-0.8, min(0.8, 2 * source_x / width - 1)),
                    )
            target = (
                image_x + bolt["target_x"] * image_width,
                image_y + bolt["target_y"] * image_height,
            )
            channel.draw(
                context, (source_x, source_y), target, image_width / 1672, age,
            )


def _gateway_form_projection(width, height):
    """Apply the gateway perspective in GTK logical coordinates, without zoom."""
    return (
        Gsk.Transform.new()
        .translate(Graphene.Point().init(width / 2, height / 2))
        .perspective(GATEWAY_FORM_PERSPECTIVE_DEPTH)
        .rotate_3d(
            GATEWAY_FORM_YAW_DEGREES,
            Graphene.Vec3().init(0, 1, 0),
        )
        .translate(Graphene.Point().init(-width / 2, -height / 2))
    )


class HudMenuLayout(Gtk.LayoutManager):
    """Size the menu inside its own native popover surface."""

    def __init__(self):
        super().__init__()
        self._fit = (1.0, 0)

    def set_fit(self, scale, width_limit):
        fit = (scale, width_limit)
        if fit != self._fit:
            self._fit = fit
            self.layout_changed()

    def do_measure(self, widget, orientation, _for_size):
        child = widget.get_first_child()
        scale, width_limit = self._fit
        minimum, natural, _, _ = child.measure(Gtk.Orientation.HORIZONTAL, -1)
        # Measure the current labels here. Popup mapping or a language change
        # can update their font and visibility independently of the trigger.
        width = max(minimum, min(natural, width_limit)) if width_limit else natural
        if orientation == Gtk.Orientation.HORIZONTAL:
            size = width
        else:
            size = child.measure(orientation, width)[1]
        scaled_size = math.ceil(size * scale)
        return scaled_size, scaled_size, -1, -1

    def do_allocate(self, widget, width, height, _baseline):
        scale, _ = self._fit
        widget.get_first_child().allocate(
            round(width / scale), round(height / scale), -1,
            Gsk.Transform.new().scale(scale, scale),
        )


class SurfaceScaledWidget(Gtk.Widget):
    """Recalculate the layout even when only the fractional surface scale changes."""

    def do_realize(self):
        Gtk.Widget.do_realize(self)
        surface = self.get_native().get_surface()
        self._surface_scale_handler = surface.connect(
            'notify::scale', lambda *_: self.queue_allocate(),
        )

    def do_unrealize(self):
        self.get_native().get_surface().disconnect(self._surface_scale_handler)
        Gtk.Widget.do_unrealize(self)

    def do_measure(self, orientation, for_size):
        # The fullscreen allocation sets the space available for these overlays.
        return (0, 0, -1, -1)


class ResponsiveHud(SurfaceScaledWidget):
    """Fit the corner controls and native popover at the same visual scale."""

    def __init__(self, child, popover, menu):
        super().__init__(hexpand=True, vexpand=True)
        self._child = child
        child.set_parent(self)
        self._menu = menu
        self._menu_layout = HudMenuLayout()
        content = Gtk.Box()
        content.set_layout_manager(self._menu_layout)
        content.append(menu)
        popover.set_child(content)

    def do_size_allocate(self, width, height, baseline):
        if width <= 0 or height <= 0:
            return
        child_width = self._child.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        child_height = self._child.measure(Gtk.Orientation.VERTICAL, child_width)[1]
        margin = 24
        display_scale = surface_scale(self)
        # Use the same visual size at a given physical height even when the
        # desktop uses a large logical scale. Keep translated captions and the
        # trigger within the available width before choosing the final scale.
        preferred_scale = preferred_content_scale(height * display_scale) / display_scale
        minimum, natural, _, _ = self._menu.measure(Gtk.Orientation.HORIZONTAL, -1)
        menu_width = max(minimum, min(natural, int(width / preferred_scale) - 2 * margin))
        menu_height = self._menu.measure(Gtk.Orientation.VERTICAL, menu_width)[1]
        scale = min(preferred_scale, width / (max(menu_width, child_width) + 2 * margin),
                    height / (child_height + menu_height + 2 * margin))
        self._menu_layout.set_fit(scale, max(1, int(width / scale) - 2 * margin))
        transform = Gsk.Transform.new().translate(Graphene.Point().init(
            width - (child_width + margin) * scale, margin * scale,
        )).scale(scale, scale)
        self._child.allocate(child_width, child_height, baseline, transform)

    def do_snapshot(self, snapshot):
        self.snapshot_child(self._child, snapshot)

    def do_contains(self, x, y):
        # Leave the rest of this full-window overlay available to the form.
        valid, bounds = self._child.compute_bounds(self)
        return valid and bounds.contains_point(Graphene.Point().init(x, y))


class RequestViewport(Gtk.ScrolledWindow):
    """Clip the board content and paint its iron rails and chain lugs on top."""

    def do_snapshot(self, snapshot):
        Gtk.ScrolledWindow.do_snapshot(self, snapshot)
        paint_board_frame(snapshot, self.get_width(), self.get_height())


class GatewayAlignedRequest(SurfaceScaledWidget):
    """Container that mounts the complete request form in the gateway plane."""

    def __init__(self, child, automation_namespace, *, flyout_layer=None):
        super().__init__(hexpand=True, vexpand=True)
        self._child = child
        self._form_corners = ()
        self._chains = self._chains_layout = None
        self._last_layout = None
        self._viewport = RequestViewport(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.NEVER,
            overlay_scrolling=False,
        )
        set_automation_id(
            self._viewport, f"kiosk-{automation_namespace}-viewport",
        )
        self._viewport.add_css_class("oh-no-parent-control-request-viewport")
        if isinstance(child, MetalBoard):
            child.frame_visible = False
        # The viewport supplies the frame and width. Center alignment would
        # leave the rows at their natural width inside a wider, empty board.
        child.set_halign(Gtk.Align.FILL)
        self._viewport.set_child(child)
        if flyout_layer is not None:
            # The flyout paints above the clipped board and uses its transform.
            flyout_layer.set_child(self._viewport)
            self._viewport = flyout_layer
        self._viewport.set_parent(self)

    @staticmethod
    def _opening(width, height):
        """Return the board's room in the gateway opening of a window this size."""
        corners = _gateway_inner_corners(width, height)
        left, right = corners[0][0], corners[1][0]
        opening_top = max(corners[0][1], corners[1][1])
        opening_bottom = min(corners[2][1], corners[3][1])
        # Reserve a visible run of chain above and below the board. Constrain
        # its projected bounds to the opening, not just to the fullscreen window.
        gap = (opening_bottom - opening_top) * 0.07
        top = max(opening_top + gap, 108 if width < 1000 else 0)
        # Leave room for the perspective's wider near edge and board shadow.
        maximum_width = max(1, (right - left - 8) / 1.04)
        available_height = max(1, opening_bottom - gap - top)
        return (left, right, top, maximum_width, available_height,
                opening_bottom - opening_top, gap)

    def _fit(self, width, height):
        """Return the board's natural size and its uniform scale in the opening."""
        maximum_width, available_height = self._opening(width, height)[3:5]
        # Captions and headings set the natural width; prose wraps within it.
        child_width = max(GATEWAY_MIN_BOARD_WIDTH,
                          self._child.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
        child_height = self._child.measure(Gtk.Orientation.VERTICAL, child_width)[1]
        # Use extra room on tall desktops to enlarge the typography and controls
        # together. GTK's monitor scale already enlarges them on HiDPI displays.
        form_scale = min(preferred_content_scale(height), maximum_width / child_width)
        # Use the width-fitted board to bound the perspective enlargement.
        # Reducing the scale further to fit the height also narrows the near edge.
        near_edge = 1 - math.sin(math.radians(GATEWAY_FORM_YAW_DEGREES)) * (
            child_width * form_scale / 2 / GATEWAY_FORM_PERSPECTIVE_DEPTH
        )
        return child_width, child_height, min(
            form_scale, available_height * near_edge / max(1, child_height))

    def content_scale(self, width, height):
        """Return the board's scale in a window this size, for dialogs to share."""
        return self._fit(width, height)[2]

    def do_size_allocate(self, width, height, baseline):
        # Fit the board in GTK logical pixels, which already account for the
        # monitor scale. Every supported screen gives the opening at least the
        # physical room of a 1280x720 display at 100%, so the board keeps its
        # natural one-line layout and scales uniformly instead of reflowing.
        left, right, top, maximum_width, available_height, opening_height, gap = (
            self._opening(width, height))
        # Choose the face from the physical room in the opening. Using the
        # measured text width here would let a font change reverse the choice.
        display_scale = surface_scale(self)
        if min(maximum_width, available_height) * display_scale < GATEWAY_MIN_BOARD_WIDTH:
            self.add_css_class("compact-gateway")
        else:
            self.remove_css_class("compact-gateway")
        child_width, child_height, form_scale = self._fit(width, height)

        projection = _gateway_form_projection(
            child_width * form_scale, child_height * form_scale,
        ).scale(form_scale, form_scale)
        projected_bounds = projection.transform_bounds(
            Graphene.Rect().init(0, 0, child_width, child_height),
        )
        placement = Graphene.Point().init(
            (left + right - projected_bounds.get_width()) / 2
            - projected_bounds.get_x(),
            top + (available_height - projected_bounds.get_height()) / 2
            - projected_bounds.get_y(),
        )
        transform = Gsk.Transform.new().translate(placement).transform(projection)
        # Use the complete allocation transform for the attachment points and
        # terminate each chain at a visible lug on the vertical rail. Attaching
        # to the mathematical outer vertices leaves a hollow ring wrapped
        # around the board and reads as floating instead of mechanically
        # secured.
        side = BOARD_CHAIN_ANCHOR_SIDE_INSET
        end = BOARD_CHAIN_ANCHOR_END_INSET
        self._form_corners = tuple(
            (projected.x, projected.y)
            for projected in (
                transform.transform_point(Graphene.Point().init(x, y))
                for x, y in (
                    (side, end),
                    (child_width - side, end),
                    (child_width - side, child_height - end),
                    (side, child_height - end),
                )
            )
        )
        self._viewport.allocate(child_width, child_height, baseline, transform)
        monitor_scale = self.get_scale_factor()
        layout = (width, height, child_width, child_height, form_scale,
                  monitor_scale, display_scale)
        if layout != self._last_layout:
            LOG.debug(
                "kiosk.005",
                viewport=width,
                value1=height,
                board=child_width,
                value3=child_height,
                scale=monitor_scale,
                scale_5=display_scale,
                scale_6=form_scale,
                width_8=_gateway_artwork_geometry(width, height)[2]
                * (GATEWAY_OUTER_BOUNDS[2] - GATEWAY_OUTER_BOUNDS[0]),
                height=opening_height,
                gap=gap,
            )
            self._last_layout = layout

    def do_snapshot(self, snapshot):
        self._append_gateway_chains(snapshot)
        self.snapshot_child(self._viewport, snapshot)

    def _append_gateway_chains(self, snapshot):
        """Draw four block-built chains behind the gateway-mounted form."""
        width = self.get_width()
        height = self.get_height()
        if width <= 0 or height <= 0 or len(self._form_corners) != 4:
            return
        # The chains hang still, so redraw them only when the layout moves.
        layout = (width, height, self._form_corners)
        if layout != self._chains_layout:
            recorded = Gtk.Snapshot()
            self._paint_gateway_chains(recorded, width, height)
            self._chains, self._chains_layout = recorded.to_node(), layout
        if self._chains is not None:
            snapshot.append_node(self._chains)

    def _paint_gateway_chains(self, snapshot, width, height):
        link_length = max(18.0, min(42.0, min(width, height) * 0.03))
        # Rasterize all four chains on the same coarse, screen-aligned grid.
        # Rotating a full-resolution link smooths away its pixel-art shape;
        # nearest-neighbour enlargement keeps square pixels along every curve.
        pixel_size = max(2, round(link_length / 12))
        pixels = cairo.ImageSurface(
            cairo.FORMAT_ARGB32,
            math.ceil(width / pixel_size), math.ceil(height / pixel_size),
        )
        context = cairo.Context(pixels)
        context.scale(1 / pixel_size, 1 / pixel_size)
        context.set_antialias(cairo.ANTIALIAS_NONE)
        gateway_corners = _gateway_inner_corners(width, height)

        # The gateway artwork is a single background texture, so it cannot
        # naturally occlude overlay content. Clip to the convex hull of the
        # inner opening and the live form lugs: terminal links still disappear
        # beneath the frame, while a board taller than the opening keeps a
        # visible run of chain out to its corners instead of being cropped at
        # the gateway's top and bottom edges.
        clip_polygon = _convex_hull((*gateway_corners, *self._form_corners))
        context.save()
        if len(clip_polygon) >= 3:
            context.move_to(*clip_polygon[0])
            for corner in clip_polygon[1:]:
                context.line_to(*corner)
            context.close_path()
            context.clip()

        opening_center = _centroid(gateway_corners)
        form_center = _centroid(self._form_corners)
        for gateway_corner, form_corner in zip(
            gateway_corners, self._form_corners,
        ):
            self._draw_minecraft_chain(
                context, gateway_corner, form_corner, link_length,
                start_extend=_unit_vector(opening_center, gateway_corner),
                end_extend=_unit_vector(form_corner, form_center),
            )
        context.restore()

        # A texture is uploaded once. GTK would redraw a window-sized Cairo
        # layer on every backdrop frame and starve the turning timer icon.
        pixels.flush()
        texture = Gdk.MemoryTexture.new(
            pixels.get_width(), pixels.get_height(),
            Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
            GLib.Bytes.new(bytes(pixels.get_data())), pixels.get_stride(),
        )
        snapshot.append_scaled_texture(texture, Gsk.ScalingFilter.NEAREST, Graphene.Rect().init(
            0, 0, pixels.get_width() * pixel_size, pixels.get_height() * pixel_size,
        ))

    @classmethod
    def _draw_minecraft_chain(
        cls, context, start, end, link_length, start_extend=None, end_extend=None,
    ):
        """Draw interlocking, angular links between two attachment points."""
        vector_x = end[0] - start[0]
        vector_y = end[1] - start[1]
        distance = math.hypot(vector_x, vector_y)
        if distance < 1:
            return

        # Bury the gateway terminal beneath the inner frame, and seat the form
        # terminal under the board bevel.  Those extensions follow the opening
        # and the board, not the chain direction, so a form that sticks out of
        # the gateway still meets a chain at its lug instead of stretching the
        # inset the wrong way.
        unit_x = vector_x / distance
        unit_y = vector_y / distance
        gateway_inset = max(12.0, min(24.0, link_length * 0.68))
        form_overlap = max(18.0, min(38.0, link_length * 0.90))
        if start_extend is None:
            start_extend = (-unit_x, -unit_y)
        if end_extend is None:
            end_extend = (unit_x, unit_y)
        start = (
            start[0] + start_extend[0] * gateway_inset,
            start[1] + start_extend[1] * gateway_inset,
        )
        end = (
            end[0] + end_extend[0] * form_overlap,
            end[1] + end_extend[1] * form_overlap,
        )
        vector_x = end[0] - start[0]
        vector_y = end[1] - start[1]
        distance = math.hypot(vector_x, vector_y)
        link_length = min(link_length, distance)

        # Gravity pulls the middle of each chain downward while preserving its
        # exact endpoints. Sample the quadratic curve so links remain evenly
        # spaced by travelled distance rather than by its parameter value.
        sag = min(link_length * 1.25, distance * 0.13)
        curve_samples = cls._chain_curve_samples(start, end, sag)
        curve_length = curve_samples[-1][0]
        chain_span = max(0.0, curve_length - link_length)
        preferred_spacing = link_length * 0.58
        link_count = max(1, math.ceil(chain_span / preferred_spacing) + 1)

        for link_index in range(link_count):
            travelled = (
                curve_length / 2 if link_count == 1
                else link_length / 2
                + chain_span * link_index / (link_count - 1)
            )
            center_x, center_y, angle = cls._chain_curve_position(
                curve_samples, travelled,
            )
            # Alternating broad and edge-on rings mimic Minecraft's linked,
            # block-built chain silhouette rather than a dashed cable.
            edge_on = link_index % 2 == 1
            # The terminal ring is the visible attachment hardware.  Keep it
            # broad even when the alternating sequence would make it edge-on,
            # so it meets the form with a continuous, substantial silhouette.
            if link_index == link_count - 1:
                edge_on = False
            cls._draw_angular_chain_link(
                context, center_x, center_y, angle, link_length, edge_on,
            )

    @staticmethod
    def _chain_curve_samples(start, end, sag, sample_count=32):
        """Return cumulative-distance samples of a gravity-sagged chain."""
        control_x = (start[0] + end[0]) / 2
        control_y = (start[1] + end[1]) / 2 + sag * 2
        samples = []
        previous_x = previous_y = None
        travelled = 0.0
        for sample_index in range(sample_count + 1):
            progress = sample_index / sample_count
            inverse = 1 - progress
            point_x = (
                inverse * inverse * start[0]
                + 2 * inverse * progress * control_x
                + progress * progress * end[0]
            )
            point_y = (
                inverse * inverse * start[1]
                + 2 * inverse * progress * control_y
                + progress * progress * end[1]
            )
            tangent_x = (
                2 * inverse * (control_x - start[0])
                + 2 * progress * (end[0] - control_x)
            )
            tangent_y = (
                2 * inverse * (control_y - start[1])
                + 2 * progress * (end[1] - control_y)
            )
            if previous_x is not None:
                travelled += math.hypot(
                    point_x - previous_x, point_y - previous_y,
                )
            samples.append(
                (travelled, point_x, point_y, math.atan2(tangent_y, tangent_x)),
            )
            previous_x, previous_y = point_x, point_y
        return samples

    @staticmethod
    def _chain_curve_position(samples, target_distance):
        """Interpolate a point and tangent angle at an arc distance."""
        for previous, current in zip(samples, samples[1:]):
            if target_distance > current[0]:
                continue
            segment_length = current[0] - previous[0]
            fraction = (
                0.0 if segment_length <= 0
                else (target_distance - previous[0]) / segment_length
            )
            return (
                previous[1] + (current[1] - previous[1]) * fraction,
                previous[2] + (current[2] - previous[2]) * fraction,
                previous[3] + (current[3] - previous[3]) * fraction,
            )
        return samples[-1][1:]

    @classmethod
    def _draw_angular_chain_link(
        cls, context, center_x, center_y, angle, link_length, edge_on,
    ):
        """Paint a chunky iron link with stepped corners and flat light bands."""
        half_length = link_length / 2
        half_width = link_length * (0.18 if edge_on else 0.36)
        metal_width = max(4.0, link_length * 0.22)
        inner_half_length = max(half_length * 0.58, half_length - metal_width * 1.7)
        inner_half_width = max(1.0, half_width - metal_width)

        context.save()
        context.translate(center_x, center_y)
        context.rotate(angle)
        context.set_line_join(cairo.LineJoin.MITER)
        context.set_line_cap(cairo.LineCap.BUTT)

        cls._append_angular_link_path(context, half_length, half_width)
        cls._append_angular_link_path(
            context, inner_half_length, inner_half_width,
        )
        context.set_fill_rule(cairo.FillRule.EVEN_ODD)
        context.set_source_rgb(0.40, 0.43, 0.52)
        context.fill()

        cls._append_angular_link_path(context, half_length, half_width)
        cls._append_angular_link_path(
            context, inner_half_length, inner_half_width,
        )
        context.set_source_rgb(0.07, 0.06, 0.12)
        context.set_line_width(max(1.3, metal_width * 0.22))
        context.stroke()

        # Solid, pixel-wide bands suggest iron catching cyan light above and
        # purple light below; no translucent halo softens the silhouette.
        step = min(half_width * 0.55, half_length * 0.24)
        context.move_to(-half_length + step, -half_width + metal_width * 0.25)
        context.line_to(half_length - step, -half_width + metal_width * 0.25)
        highlight = (0.40, 0.55, 0.62) if edge_on else (0.57, 0.82, 0.85)
        context.set_source_rgb(*highlight)
        context.set_line_width(max(2.0, metal_width * 0.65))
        context.stroke()
        context.move_to(-half_length + step, half_width - metal_width * 0.25)
        context.line_to(half_length - step, half_width - metal_width * 0.25)
        context.set_source_rgb(0.36, 0.23, 0.48)
        context.stroke()
        context.restore()

    @staticmethod
    def _append_angular_link_path(context, half_length, half_width):
        """Append a hollow-ring contour with square, stair-stepped corners."""
        step = min(half_width * 0.55, half_length * 0.24)
        context.move_to(-half_length + step, -half_width)
        context.line_to(half_length - step, -half_width)
        context.line_to(half_length - step, -half_width + step)
        context.line_to(half_length, -half_width + step)
        context.line_to(half_length, half_width - step)
        context.line_to(half_length - step, half_width - step)
        context.line_to(half_length - step, half_width)
        context.line_to(-half_length + step, half_width)
        context.line_to(-half_length + step, half_width - step)
        context.line_to(-half_length, half_width - step)
        context.line_to(-half_length, -half_width + step)
        context.line_to(-half_length + step, -half_width + step)
        context.close_path()

    def do_dispose(self):
        if self._child is not None:
            self._child.unparent()
            self._child = None
        Gtk.Widget.do_dispose(self)


def configure_logging(preview=False, component="kiosk"):
    """Use local logging for preview; production records belong to the broker."""
    handler = ConsoleHandler() if preview else BrokerLogHandler(component)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _time_estimate_label(seconds):
    return m.ESTIMATED_REMAINING_TIME_FORMAT_DURATION_SECONDS_S % {'format_duration_seconds': format_duration(seconds)}


def _grant_error_kind(error):
    name = Gio.DBusError.get_remote_error(error) if isinstance(error, GLib.Error) else error
    prefix = f"{BUS_NAME}.Error."
    return name.removeprefix(prefix) if isinstance(name, str) and name.startswith(prefix) else None


TIME_ACTION_ERRORS = {"Stale": "stale", "Busy": "busy", "DesktopInUse": "desktop-in-use",
                      "RecoveryPending": "recovery-pending"}


def _time_action_outcome(action, reply, error):
    """Name the reply to an Approved time action for diagnostics."""
    if reply is None:
        return "unavailable" if error is None else TIME_ACTION_ERRORS.get(_grant_error_kind(error), "failed")
    if action == "deferred":
        return {"saved": "completed", "denied": "not-approved",
                "cancelled": "not-approved"}.get(reply.result_code, "other")
    return "not-approved" if action == "pause-allowance" and reply != (True,) else "completed"


class PendingApproval(NamedTuple):
    target_uid: int
    approver_uid: int
    duration_seconds: int
    allow_soft: bool
    grant_revision: int | None  # None selects immediate approval.


class RequestWindow(Adw.ApplicationWindow):
    def __init__(self, application, *, preview=False,
                 child_overlay=False, broker_connection=None):
        super().__init__(application=application, title=app_name())
        self.add_css_class("oh-no-parent-control-window")
        set_automation_id(self, "kiosk-request-window")
        if child_overlay:
            self.set_decorated(False)
            self.set_modal(True)
        self.set_default_size(
            PREVIEW_DEFAULT_WIDTH if preview else 800,
            PREVIEW_DEFAULT_HEIGHT if preview else 600,
        )
        self._preview = preview
        # The normal application obtains its connection from the system bus.
        # Tests may inject an API-compatible private connection without
        # changing which production request paths the window executes.
        self._interactive_preview = broker_connection is not None
        self._preview_approval = None
        if preview and not self._interactive_preview and os.environ.get('ONPC_PREVIEW_AUTH') == '1':
            from .preview_auth import PreviewApproval
            self._preview_approval = PreviewApproval()
        self._child_overlay = child_overlay
        self._errors = ErrorHandler(self, "Child App" if child_overlay else "Kiosk App")
        self._error_report = None
        self._applying_preferences = False
        self._own_language = None
        self._desktop_language = ""
        self._startup_language_pending = True
        self._applied_language = None
        context_for(self)
        self._language_dialog = None
        self._language_loading = False
        self._language_requested = False
        self._preferences_tab_requested = None
        self._language_load_failed = False
        self._language_target_uid = None
        self._language_revision = 0
        self._language_ready = False
        self._whats_new = WhatsNewPresenter(self)
        self._child_display = ChildDisplay(self._bus_call, self)
        self._preview_languages = {}
        self._agent_locale = None if child_overlay else KioskAgentLocale()
        self._session_logout = self._session_activity = None
        if not preview and not child_overlay:
            from .session_logout import KioskLogout, SessionActivity
            self._session_logout = KioskLogout(application)
            self._session_logout.prepare()
            self._session_activity = SessionActivity()
        self._startup_frame = None
        self._startup_modal_seen = False
        self._startup_presented_ns = 0
        self._startup_clock = None
        self._startup_clock_handler = 0
        self._state = RequestState()
        self._request_revision = 0
        self._request_stage = None
        self._pending_request = None
        self._preferences_revision = 0
        self._estimate_revision = 0
        self._estimate_in_flight = False
        self._estimate_debounce_id = 0
        self._estimate_refresh_id = 0
        self._estimate_closed = False
        self._grant_retry_step = 0
        self._grant_tick_id = 0
        self._grant_methods_missing = False
        self._status_read_at = 0
        self._status_settled = None
        self._success_logout_source_id = None
        self._success_countdown_remaining = None
        self._success_action_label = None
        self._system_bus = (
            broker_connection if broker_connection is not None else
            (None if preview else Gio.bus_get_sync(Gio.BusType.SYSTEM, None))
        )
        self._grant_client = RequestGrantClient(self._system_bus)
        # Gdk.Texture.new_from_file is thread-safe. Decode the packaged image
        # while GTK constructs the controls, then join before the window can map.
        with ThreadPoolExecutor(max_workers=1) as loader:
            background = loader.submit(GatewayBackground.load_background)
            self._build()
            _log_timing('form-built')
            self._background.set_texture(background.result())
        self._thunder = None
        if REQUEST_MEDIA_ENABLED:
            # Disabled media must not load GStreamer, synthesize the sound
            # bank or construct an audio pipeline before presenting the form.
            from .thunder import LightningAudio
            self._thunder = LightningAudio()
            self._background.set_lightning_audio(self._thunder.play)
        # Start muted before playback so neither production nor either preview
        # surface can emit audio while preferences are loading.
        self._apply_mute(True)
        if not preview and not child_overlay:
            self.connect("close-request", self._station_close_requested)
        self.connect("destroy", self._on_destroy)
        self.connect('map', self._measure_startup_frame)
        self.add_tick_callback(self._reveal_when_ready)
        LOG.info("kiosk.006", overlay=child_overlay)
        if not preview or child_overlay or os.environ.get("ONPC_PREVIEW_SCREEN_FD"):
            self._fullscreen()
            self.connect("map", lambda *_args: self._fullscreen())
        if preview and os.environ.get("ONPC_PREVIEW_SCREEN_FD"):
            from .preview_screen import notify_screen_ready
            self.connect("map", lambda *_: GLib.timeout_add(100, notify_screen_ready, self))
        self._load_users()
        GLib.idle_add(self._load_language)
        self._estimate_refresh_id = GLib.timeout_add_seconds(
            30, self._refresh_time_estimate,
        )
        self._grant_tick_id = GLib.timeout_add(1000, self._tick_approved_time)

    def dialog_content_scale(self):
        """Scale dialogs with the request form so their text matches it."""
        width, height = self.get_width(), self.get_height()
        if width <= 0 or height <= 0:
            return None
        return self._request_surface.content_scale(width, height)

    def _fullscreen(self):
        # Like Shell's banners, the child overlay uses the Primary Display.
        # Naming it is also meant to stop Mutter choosing from its own state,
        # the suspected cause of a misplaced overlay right after an unplug.
        monitor = primary_monitor(self.get_display()) if self._child_overlay else None
        if monitor is None:
            self.fullscreen()
        else:
            self.fullscreen_on_monitor(monitor)

    def _on_destroy(self, *_args):
        self._estimate_closed = True
        if getattr(self, '_preview_approval', None) is not None:
            self._preview_approval.close()
        self._request_revision += 1
        self._request_stage = None
        self._pending_request = None
        if self._startup_clock_handler:
            self._startup_clock.disconnect(self._startup_clock_handler)
            self._startup_clock_handler = 0
        self._whats_new.close()
        if self._agent_locale is not None:
            self._agent_locale.close()
        if self._session_logout is not None:
            self._session_logout.close()
        if self._session_activity is not None:
            self._session_activity.close()
        for source_id in (self._artwork_frame_id, self._estimate_debounce_id,
                          self._estimate_refresh_id, self._grant_tick_id):
            if source_id:
                GLib.source_remove(source_id)
        self._artwork_frame_id = self._estimate_debounce_id = self._estimate_refresh_id = 0
        self._grant_tick_id = 0
        self._cancel_success_dismiss()
        if self._thunder is not None:
            self._thunder.close()
            self._thunder = None

    def _measure_startup_frame(self, *_args):
        if self._startup_clock is None:
            _log_timing('form-mapped')
            self._startup_clock = self.get_frame_clock()
            if self._startup_clock is not None:
                self._startup_clock_handler = self._startup_clock.connect_after(
                    'after-paint', self._startup_painted)

    def _startup_painted(self, clock):
        if self._startup_frame is not None:
            counter, observed_ns = self._startup_frame
            timings = clock.get_timings(counter)
            if timings is not None and timings.get_complete():
                presented = timings.get_presentation_time()
                if presented:
                    self._startup_presented_ns = presented * 1000
                    LOG.info('kiosk.timing', stage='form-presented', elapsed_ms=max(
                        0, (presented * 1000 - PROCESS_STARTED_NS) // 1_000_000))
                self._startup_clock.disconnect(self._startup_clock_handler)
                self._startup_clock_handler = 0
            elif time.monotonic_ns() - observed_ns > 2_000_000_000:
                # Some backends supply no presentation feedback. The painted
                # measurement remains explicitly separate from display timing.
                self._startup_clock.disconnect(self._startup_clock_handler)
                self._startup_clock_handler = 0
            return
        content = self._request_content
        if not self._startup.get_child_revealed():
            return
        if self._language_dialog is not None or self._whats_new._modal_blocked():
            if not self._startup_modal_seen:
                self._startup_modal_seen = True
                _log_timing('form-modal')
            return
        if (self._language_ready
                and self._stack.get_visible_child_name() == 'request'
                and content._accounts_loaded and content._approvers_loaded
                and content._screen_time_limit_enabled is not None
                and not self._estimate_debounce_id and not self._estimate_in_flight
                and not self._stack.get_transition_running()):
            self._startup_frame = (clock.get_frame_counter(), time.monotonic_ns())
            _log_timing('form-painted')

    def _build(self):
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        set_automation_id(self._stack, "kiosk-request-pages")
        static_backdrop = STATIC_REQUEST_BACKDROP.is_file()
        self._background = GatewayBackground(static=static_backdrop)
        set_automation_id(self._background, "kiosk-background")
        self._background.add_css_class("oh-no-parent-control-gateway-background")
        self._background.set_can_target(False)
        layout = Gtk.Overlay()
        set_automation_id(layout, "kiosk-window-layout")
        layout.set_child(self._background)
        self._language_readiness = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        set_automation_id(self._language_readiness, "kiosk-language-loading")
        self._stack.set_vexpand(True)
        self._stack.set_sensitive(False)
        self._language_readiness.append(self._stack)
        layout.add_overlay(self._language_readiness)
        help_popover = Gtk.Popover()
        set_automation_id(help_popover, "kiosk-help-popover")
        help_popover.set_has_arrow(False)
        help_popover.set_position(Gtk.PositionType.BOTTOM)
        help_popover.add_css_class("oh-no-parent-control-hud-menu")
        menu_board = HudMenuBoard(orientation=Gtk.Orientation.VERTICAL)
        set_automation_id(menu_board, "kiosk-help-menu")
        menu_board.add_css_class("oh-no-parent-control-hud-menu-board")
        menu_actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        set_automation_id(menu_actions, "kiosk-help-actions")
        menu_actions.add_css_class("oh-no-parent-control-hud-menu-actions")
        preferences_item = self._hud_menu_item(m.PREFERENCES_2, GEAR, identity="preferences")
        describe_control(preferences_item, m.PREFERENCES, m.PREFERENCES)
        preferences_item.connect("clicked", lambda *_args: self._activate_help_menu(
            help_popover, self._show_preferences,
        ))
        menu_actions.append(preferences_item)
        menu_items = {"preferences": preferences_item}
        if self._child_overlay:
            help_item = self._hud_menu_item(m.HELP_2, HELP, identity="help")
            describe_control(
                help_item, m.HELP,
                m.OPEN_THE_PRODUCT_WEBSITE_IN_THE_BROWSER,
            )
            help_item.connect(
                "clicked",
                lambda *_args: self._activate_help_menu(
                    help_popover, lambda: open_help(self)),
            )
            menu_actions.append(help_item)
            menu_items["help"] = help_item
        whats_new_item = self._hud_menu_item(m.WHATS_NEW, ABOUT, identity="whats-new")
        describe_control(whats_new_item, m.WHATS_NEW, m.WHATS_NEW)
        whats_new_item.set_visible(False)
        whats_new_item.connect('clicked', lambda *_args: self._activate_help_menu(
            help_popover, self._whats_new.show))
        self._whats_new.menu_item = whats_new_item
        menu_actions.append(whats_new_item)
        menu_items['whats-new'] = whats_new_item
        about_item = self._hud_menu_item(m.ABOUT_2, ABOUT, identity="about")
        describe_control(
            about_item, m.ABOUT,
            m.SHOW_PRODUCT_NAME_VERSION_AND_LEGAL_INFORMATION,
        )
        about_item.connect(
            "clicked",
            lambda *_args: self._activate_help_menu(help_popover, self._show_about),
        )
        menu_actions.append(about_item)
        menu_items["about"] = about_item
        if self._preview:
            error_item = self._hud_menu_item(m.SEND_ERROR_REPORT, ABOUT, identity="send-error-report")
            describe_control(error_item, m.SEND_ERROR_REPORT, m.SEND_ERROR_REPORT)
            error_item.connect("clicked", lambda *_: self._activate_help_menu(
                help_popover, lambda: self._errors.handle(RuntimeError()),
            ))
            menu_actions.append(error_item)
            menu_items["send-error-report"] = error_item
            from .preview_screen import show_screen_dialog
            screen_item = self._hud_menu_item("Change Screens", MENU, identity="change-screens")
            describe_control(screen_item, "Change Screens", "Choose the preview screen resolution and display scale.")
            screen_item.connect("clicked", lambda *_: self._activate_help_menu(
                help_popover, lambda: show_screen_dialog(self),
            ))
            menu_actions.append(screen_item)
            menu_items["change-screens"] = screen_item
        menu_board.append(menu_actions)
        self._muted = False
        self._mute_icon = PixelIcon(SPEAKER, display_size=28, label="")
        set_automation_id(self._mute_icon, "kiosk-mute-icon")
        self._mute_icon.set_halign(Gtk.Align.CENTER)
        self._mute_icon.set_valign(Gtk.Align.CENTER)
        self._mute_button = localized(ArmoredButton, 
            armor_kind="hud", tooltip_text=m.MUTE_SOUND_AND_LIGHTNING,
        )
        describe_control(
            self._mute_button, m.MUTE_REQUEST_SCREEN_SOUND,
            m.TURN_LIGHTNING_AND_ITS_THUNDER_SOUND_ON_OR_OFF,
            automation_id="kiosk-mute-button",
        )
        self._mute_button.set_child(self._mute_icon)
        self._mute_button.add_css_class("oh-no-parent-control-hud-button")
        self._mute_button.connect("clicked", self._toggle_mute)
        self._mute_button.set_visible(REQUEST_MEDIA_ENABLED)
        self._mute_button.set_sensitive(REQUEST_MEDIA_ENABLED)
        menu_icon = PixelIcon(MENU, display_size=31, label="")
        set_automation_id(menu_icon, "kiosk-menu-icon")
        menu_icon.set_halign(Gtk.Align.CENTER)
        menu_icon.set_valign(Gtk.Align.CENTER)
        menu_button = localized(ArmoredMenuButton, 
            armor_kind="hud",
            tooltip_text=m.MENU,
            always_show_arrow=False,
            popover=help_popover,
        )
        self._hud_menu_button = menu_button
        describe_control(
            menu_button, m.REQUEST_SCREEN_MENU,
            m.OPEN_PREFERENCES_HELP_AND_PRODUCT_INFORMATION_FOR_THIS_REQUEST_S,
            automation_id="kiosk-menu-button",
        )
        def choose_menu(value):
            if not isinstance(value, str) or value not in menu_items:
                raise ValueError("unknown request menu command")
            item = menu_items[value]
            if not item.get_visible() or not item.is_sensitive():
                raise ValueError("request menu command is unavailable")
            item.emit("clicked")
        bind_ui(menu_button, set_value=choose_menu, choices=lambda: [
            name for name, item in menu_items.items() if item.get_visible()])
        menu_button.set_child(menu_icon)
        menu_button.add_css_class("oh-no-parent-control-hud-button")
        menu_button.add_css_class("oh-no-parent-control-menu-button")
        menu_button.connect("notify::active", self._menu_state_changed)
        popover_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        set_automation_id(popover_content, "kiosk-help-content")
        popover_content.add_css_class("oh-no-parent-control-hud-menu-content")
        popover_content.append(HudMenuStem())
        popover_content.append(menu_board)
        top_controls = Gtk.Box(spacing=18)
        set_automation_id(top_controls, "kiosk-hud-controls")
        top_controls.append(self._mute_button)
        top_controls.append(menu_button)
        layout.add_overlay(ResponsiveHud(top_controls, help_popover, popover_content))
        self._startup = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE)
        self._startup.set_child(layout)
        if self._preview and not self._child_overlay and not os.environ.get("ONPC_PREVIEW_SCREEN_FD"):
            # The production kiosk is fullscreen, but its frameless preview
            # still needs a compositor-supported surface for moving it.
            drag_handle = Gtk.WindowHandle()
            drag_handle.set_child(self._startup)
            self.set_content(drag_handle)
        else:
            self.set_content(self._startup)
        self._cancel = self._close_overlay if self._child_overlay else self._logout
        flyout_layer = Gtk.Overlay(overflow=Gtk.Overflow.VISIBLE)
        self._request_content = RequestContent(
            self._request_access, self._cancel, self._load_preferences,
            lock_child_selector=self._child_overlay,
            flyout_layer=flyout_layer,
            on_values_changed=self._form_values_changed,
            selection_store=(None if self._preview else SelectionStore(
                Path(GLib.get_user_state_dir()) / "oh-no-parent-control" / "request-selections.json",
                child_overlay=self._child_overlay,
            )),
        )
        # The static preview handles both request actions and pausing its
        # running allowance on its own. Time transfers need a broker, which
        # only the interactive preview has.
        broker = not self._preview or self._interactive_preview
        self._preview_counting = True
        self._request_content.set_grant_actions(
            request_use_later=self._request_use_later, retry=self._retry_grant_status,
            pause=self._pause_grant if broker else None,
            use_saved=self._use_saved_time if broker else None,
            pause_allowance=self._pause_allowance if broker else self._pause_preview,
            use_allowance=self._use_allowance,
        )
        self._request_surface = GatewayAlignedRequest(
            self._request_content, "request", flyout_layer=flyout_layer,
        )
        set_automation_id(self._request_surface, "kiosk-request-surface")
        self._stack.add_named(self._request_surface, "request")

        self._result_view = self._page()
        set_automation_id(self._result_view, "kiosk-result-page")
        self._result_title = localized(Gtk.Label, css_classes=["oh-no-parent-control-page-title"])
        set_automation_id(self._result_title, "kiosk-result-title")
        # The detail wraps within the board's width instead of widening it.
        self._result_detail = localized(Gtk.Label, wrap=True, max_width_chars=30,
                                        justify=Gtk.Justification.CENTER)
        set_automation_id(self._result_detail, "kiosk-result-detail")
        self._result_view.append(self._result_title)
        self._result_child = Gtk.Label(visible=False)
        set_automation_id(self._result_child, "kiosk-result-child-none")
        self._result_view.append(self._result_child)
        self._result_view.append(self._result_detail)
        result_action_label = m.CLOSE if self._child_overlay else m.RETURN_TO_SIGN_IN
        self._result_action = localized(ArmoredButton, 
            label=result_action_label, hexpand=True, armor_kind="request",
        )
        describe_control(
            self._result_action, result_action_label,
            m.CLOSE_THE_RESULT_SCREEN_OR_RETURN_TO_THE_SIGN_IN_SCREEN,
            automation_id="kiosk-result-action",
        )
        self._result_action.add_css_class("oh-no-parent-control-request-button")
        self._result_action.set_margin_start(10)
        self._result_action.set_margin_end(10)
        self._result_action.connect("clicked", self._result_dismissed)
        self._result_view.append(self._result_action)
        self._report_row = localized(Gtk.Button, 
            hexpand=True, visible=False, margin_start=10, margin_end=10,
            css_classes=["oh-no-parent-control-app-filter-toggle"],
        )
        report_content = Gtk.Box(spacing=12)
        report_label = localized(Gtk.Label, 
            label=m.REPORT_THIS_ERROR, xalign=0, hexpand=True, wrap=True,
            css_classes=["oh-no-parent-control-app-filter-label"],
        )
        set_automation_id(report_label, "kiosk-report-label")
        self._report_error = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        self._report_error.set_can_target(False)
        report_label.set_mnemonic_widget(self._report_error)
        description = m.REVIEW_ERROR_REPORT_BEFORE_EXIT
        describe_control(
            self._report_row, m.REPORT_THIS_ERROR, description,
            automation_id="kiosk-report-row",
        )
        describe_control(
            self._report_error, m.REPORT_THIS_ERROR, description,
            automation_id="kiosk-report-toggle",
        )
        report_content.append(report_label)
        report_content.append(self._report_error)
        self._report_row.set_child(report_content)
        self._report_row.connect("clicked", lambda *_: self._report_error.set_active(
            not self._report_error.get_active(),
        ))
        self._result_view.append(self._report_row)
        escape = Gtk.EventControllerKey()
        escape.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        escape.connect("key-pressed", self._escape_pressed)
        self.add_controller(escape)
        # Keep every outcome, including the post-authorization confirmation,
        # mounted in the gateway plane.  Adding this box directly to the stack
        # would bypass the yaw and perspective used by the request form.
        self._result_surface = GatewayAlignedRequest(self._result_view, "result")
        set_automation_id(self._result_surface, "kiosk-result-surface")
        self._stack.add_named(self._result_surface, "result")
        self._artwork_frame_id = 0
        if not static_backdrop:
            self._artwork_frame_id = GLib.timeout_add(GATEWAY_EFFECT_FRAME_MS, self._animate_artwork)

    def _animate_artwork(self):
        if not self._startup.get_child_revealed():
            return GLib.SOURCE_CONTINUE
        self._background.queue_draw()
        self._request_content.animate(GLib.get_monotonic_time())
        return GLib.SOURCE_CONTINUE

    def _reveal_when_ready(self, _widget, _clock):
        if self._startup.get_reveal_child():
            return GLib.SOURCE_REMOVE
        if (self._startup_language_pending or self._estimate_debounce_id
                or self._estimate_in_flight or not self._request_content.opening_status_ready()):
            return GLib.SOURCE_CONTINUE
        _log_timing('form-ready')
        self._startup.set_reveal_child(True)
        if not self._language_ready:
            self._open_language_dialog()
        return GLib.SOURCE_REMOVE

    def _result_dismissed(self, *_args):
        if self._error_report is not None and self._report_error.get_active():
            self._errors.present(self._error_report, on_close=self._cancel)
        else:
            self._cancel()

    def _show_about(self, *_args):
        AboutDialog(self, links_enabled=self._child_overlay).present()

    def _load_language(self):
        if self._language_loading or self._estimate_closed:
            return GLib.SOURCE_REMOVE
        # Child selection and the startup idle can both reach this method.
        # Once loaded, only an explicit Preferences action needs a fresh read;
        # a duplicate reply could otherwise reopen setup after its language save.
        if self._own_language is not None and not self._language_requested:
            return GLib.SOURCE_REMOVE
        if not self._child_overlay and self._language_target_uid is None:
            return GLib.SOURCE_REMOVE
        revision = self._language_revision
        self._language_loading = True
        if self._preview and not self._interactive_preview:
            try:
                path = (os.environ.get("OH_NO_PARENT_CONTROL_PREVIEW_LANGUAGE_FILE")
                        if self._child_overlay else None)
                language = ((self._own_language or "") if self._child_overlay else
                            self._preview_languages.get(self._language_target_uid, ""))
                if path:
                    try:
                        language = Path(path).read_text(encoding="utf-8")
                    except FileNotFoundError:
                        language = ""
                self._language_loaded(
                    language, prompt_for_setup=self._applied_language is not None,
                )
            except (OSError, ValueError) as error:
                self._language_failed(error)
        else:
            try:
                method = "GetOwnLanguage" if self._child_overlay else "GetChildLanguageContext"
                parameters = (None if self._child_overlay else
                              GLib.Variant("(u)", (self._language_target_uid,)))
                self._bus_call(method, parameters, "(s)" if self._child_overlay else "(ss)",
                               lambda connection, result: self._language_done(
                                   connection, result, revision))
            except Exception as error:
                self._language_failed(error)
        return GLib.SOURCE_REMOVE

    def _language_done(self, connection, result, revision):
        if revision != self._language_revision or self._estimate_closed:
            return
        try:
            values = connection.call_finish(result).unpack()
            if self._child_overlay:
                language, = values
            else:
                language, self._desktop_language = values
        except Exception as error:
            self._language_failed(error)
        else:
            self._language_loaded(language)

    def _language_loaded(self, language, *, prompt_for_setup=True):
        self._language_loading = False
        if self._estimate_closed:
            return
        self._own_language = language
        if not self._apply_language(language):
            return
        self._startup_language_pending = False
        if getattr(self, '_reboot_required', False):
            self._show_error(None)
            return
        if self._language_load_failed:
            self._language_load_failed = False
            self._stack.set_visible_child_name("request")
            self._refresh_time_estimate()
        if self._language_requested or (not language and prompt_for_setup):
            if self._startup.get_reveal_child():
                self._open_language_dialog()
        else:
            self._language_saved(language)

    def _language_failed(self, error):
        self._language_loading = False
        self._startup_language_pending = False
        if not self._estimate_closed:
            if broker_reboot_required(error) or getattr(self, '_reboot_required', False):
                self._show_error(error)
                return
            self._language_load_failed = True
            self._stack.set_sensitive(True)
            set_automation_id(self._language_readiness, "kiosk-language-load-error")
            self._show_error(error)
            set_text(self._result_detail, 'label', m.YOUR_LANGUAGE_PREFERENCE_COULD_NOT_BE_LOADED_OPEN_PREFERENCES_TO)
            self._result_detail.set_visible(True)

    def _show_preferences(self, *_args, tab='language'):
        if self._estimate_closed or self._state.in_flight:
            return
        self._preferences_tab_requested = tab
        self._language_requested = True
        self._load_language()

    def _open_language_dialog(self):
        if self._language_dialog is None:
            self._language_dialog = PreferencesDialog(
                self, self._applied_language, self._save_language, self._language_saved,
                self._language_cancelled,
                account=self._request_content.selected_child_account(),
                load_notifications=self._load_notifications,
                save_notifications=self._save_notifications,
                load_presets=self._load_presets, save_presets=self._save_presets)
        if self._preferences_tab_requested is not None:
            self._language_dialog._ui_select_tab(self._preferences_tab_requested)
            self._preferences_tab_requested = None
        self._language_dialog.present()

    def _load_presets(self, success, failure):
        self._presets_call(None, success, failure)

    def _save_presets(self, settings, success, failure):
        def saved(presets):
            self._request_content.set_time_grant_presets(presets)
            self._queue_time_estimate()
            success(presets)
        self._presets_call(settings, saved, failure)

    def _presets_call(self, settings, success, failure):
        revision, target_uid = self._language_revision, self._language_target_uid
        if self._preview and not self._interactive_preview:
            from broker.oh_no_parent_control.preferences import DEFAULT_TIME_GRANT_PRESETS, validate_time_grant_presets
            if not hasattr(self, '_preview_presets'):
                self._preview_presets = {}
            if settings is not None:
                self._preview_presets[target_uid] = validate_time_grant_presets(settings)
            success(self._preview_presets.get(target_uid, list(DEFAULT_TIME_GRANT_PRESETS)))
            return

        def finished(connection, result):
            if self._estimate_closed or revision != self._language_revision:
                return
            try:
                encoded, = connection.call_finish(result).unpack()
                presets = json.loads(encoded)
            except Exception as error:
                failure(error)
            else:
                success(presets)

        try:
            method = ('Get' if settings is None else 'Set') + (
                'OwnTimeGrantPresets' if self._child_overlay else 'ChildTimeGrantPresets')
            values = () if self._child_overlay else (target_uid,)
            signature = '' if self._child_overlay else 'u'
            if settings is not None:
                values += (json.dumps(settings),)
                signature += 's'
            self._bus_call(method, GLib.Variant(f'({signature})', values), '(s)', finished)
        except Exception as error:
            failure(error)

    def _load_notifications(self, success, failure):
        self._notifications_call(None, success, failure)

    def _save_notifications(self, settings, success, failure):
        self._notifications_call(settings, success, failure)

    def _notifications_call(self, settings, success, failure):
        revision = self._language_revision
        target_uid = self._language_target_uid
        if self._preview and not self._interactive_preview:
            # Preview data stays local to this window and selected child.
            from broker.oh_no_parent_control.preferences import default_notifications
            if not hasattr(self, '_preview_notifications'):
                self._preview_notifications = {}
            if settings is not None:
                self._preview_notifications[target_uid] = settings
            success(self._preview_notifications.get(target_uid, default_notifications()))
            return

        def finished(connection, result):
            if self._estimate_closed or revision != self._language_revision:
                return
            try:
                encoded, = connection.call_finish(result).unpack()
                saved = json.loads(encoded)
            except Exception as error:
                failure(error)
            else:
                success(saved)

        try:
            method = ('Get' if settings is None else 'Set') + (
                'OwnNotifications' if self._child_overlay else 'ChildNotifications')
            values = () if self._child_overlay else (target_uid,)
            signature = '' if self._child_overlay else 'u'
            if settings is not None:
                values += (json.dumps(settings),)
                signature += 's'
            self._bus_call(method, GLib.Variant(f'({signature})', values), '(s)', finished)
        except Exception as error:
            failure(error)

    def _language_cancelled(self):
        self._language_dialog = None
        self._language_requested = False
        self._stack.set_sensitive(True)
        set_automation_id(self._language_readiness, "kiosk-language-ready")
        self._language_ready = True
        GLib.idle_add(self._warm_authentication)
        GLib.idle_add(self._whats_new.try_auto)

    def _save_language(self, language, success, failure):
        revision = self._language_revision
        target_uid = self._language_target_uid
        if self._preview and not self._interactive_preview:
            try:
                path = (os.environ.get("OH_NO_PARENT_CONTROL_PREVIEW_LANGUAGE_FILE")
                        if self._child_overlay else None)
                if path:
                    Gio.File.new_for_path(path).replace_contents(
                        language.encode("utf-8"), None, False,
                        Gio.FileCreateFlags.PRIVATE, None)
            except Exception as error:
                failure(error)
                return
            if not self._child_overlay:
                self._preview_languages[target_uid] = language
            success(language)
            return

        def finished(connection, result):
            if self._estimate_closed or revision != self._language_revision:
                return
            try:
                saved, = connection.call_finish(result).unpack()
            except Exception as error:
                if not self._estimate_closed:
                    failure(error)
            else:
                if not self._estimate_closed:
                    success(saved)

        try:
            method = "SetOwnLanguage" if self._child_overlay else "SetChildLanguage"
            parameters = (GLib.Variant("(s)", (language,)) if self._child_overlay else
                          GLib.Variant("(us)", (target_uid, language)))
            self._bus_call(method, parameters, "(s)", finished)
        except Exception as error:
            if not self._estimate_closed:
                failure(error)

    def _language_saved(self, language):
        self._own_language = language
        self._language_dialog = None
        self._language_requested = False
        if not self._apply_language(language):
            return
        self._stack.set_sensitive(True)
        set_automation_id(self._language_readiness, "kiosk-language-ready")
        self._language_ready = True
        GLib.idle_add(self._warm_authentication)
        GLib.idle_add(self._whats_new.try_auto)

    def _warm_authentication(self):
        if (not self._preview and not self._child_overlay and not self._estimate_closed
                and not self._state.in_flight):
            self._agent_locale.warm(self._applied_language, self._desktop_language)
        return GLib.SOURCE_REMOVE

    def _apply_language(self, language):
        if not self._child_overlay:
            session = ((self._desktop_language,) if self._desktop_language else
                       GLib.get_language_names())
            language = selected_language(language, session)
        if language == self._applied_language:
            return True
        try:
            context = context_for(self)
            context.apply(language)
        except (OSError, ValueError) as error:
            self._startup_language_pending = False
            self._show_error(error)
            return False
        apply_request_font(self, context.language)
        self._applied_language = language
        return True

    def _menu_state_changed(self, menu_button, _property):
        LOG.info("kiosk.007", expanded=menu_button.get_active(), overlay=self._child_overlay)

    @staticmethod
    def _hud_menu_item(label, icon_pixels, *, identity):
        item = localized(ArmoredButton, hexpand=True, armor_kind="hud-menu-item")
        set_automation_id(item, "kiosk-menu-item-" + identity)
        item.add_css_class("oh-no-parent-control-hud-menu-item")
        # The painted rail overlays the button's content allocation.
        content = Gtk.Box(spacing=12, margin_end=10, valign=Gtk.Align.CENTER)
        set_automation_id(content, "kiosk-menu-item-content-" + identity)
        icon = HudIconFrame(icon_pixels)
        set_automation_id(icon, "kiosk-menu-icon-" + identity)
        content.append(icon)
        # Long translated captions must fit the popup's available width.
        menu_label = localized(
            Gtk.Label, label=label, xalign=0, hexpand=True,
            wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
            natural_wrap_mode=Gtk.NaturalWrapMode.NONE,
        )
        set_automation_id(menu_label, "kiosk-menu-label-" + identity)
        content.append(menu_label)
        item.set_child(content)
        return item

    @staticmethod
    def _activate_help_menu(popover, action):
        popover.popdown()
        action()

    def _mute_surface(self):
        return "child" if self._child_overlay else "kiosk"

    def _apply_mute(self, muted):
        muted = muted or not REQUEST_MEDIA_ENABLED
        self._muted = muted
        if self._thunder is not None:
            self._thunder.set_muted(muted)
        self._background.set_lightning_enabled(not muted)
        self._mute_icon.set_pixels(SPEAKER_MUTED if muted else SPEAKER)
        set_text(self._mute_button, 'tooltip-text', m.UNMUTE_SOUND_AND_LIGHTNING if muted else m.MUTE_SOUND_AND_LIGHTNING
        )
        describe_control(
            self._mute_button,
            m.UNMUTE_REQUEST_SCREEN_SOUND if muted else m.MUTE_REQUEST_SCREEN_SOUND,
            m.TURN_LIGHTNING_AND_ITS_THUNDER_SOUND_ON_OR_OFF,
        )
        if muted:
            self._mute_button.add_css_class("oh-no-parent-control-hud-muted")
        else:
            self._mute_button.remove_css_class("oh-no-parent-control-hud-muted")
        LOG.info("kiosk.008", muted=muted, lightning_enabled=not muted, overlay=self._child_overlay)

    def _toggle_mute(self, *_args):
        if not REQUEST_MEDIA_ENABLED:
            return
        self._apply_mute(not self._muted)
        self._persist_muted(self._muted)

    @staticmethod
    def _page():
        box = MetalBoard(
            orientation=Gtk.Orientation.VERTICAL, spacing=24,
            halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
        )
        box.add_css_class("oh-no-parent-control-dialog")
        box.add_css_class("oh-no-parent-control-secondary-page")
        return box

    def _station_close_requested(self, *_args):
        # Keep the window alive through authentication and the greeter handoff.
        if not self._state.in_flight:
            self._logout()
        return True

    def _logout(self, *_args):
        self._cancel_success_dismiss()
        if self._preview:
            if self._thunder is not None:
                self._thunder.cancel_fade()
            self._stack.set_visible_child_name("request")
            return
        LOG.info("kiosk.009")
        self._stack.set_sensitive(False)
        if self._session_logout is None:
            from .session_logout import KioskLogout
            self._session_logout = KioskLogout(self.get_application())
        self._session_logout.begin(self._session_activity)

    def _close_overlay(self, *_args):
        self._cancel_success_dismiss()
        LOG.info("kiosk.010")
        application = self.get_application()
        self.close()
        if application is not None:
            application.quit()

    def _escape_pressed(self, _controller, keyval, _keycode, _state):
        if keyval != Gdk.KEY_Escape:
            return False
        if (self._request_content.dismiss_request_menu()
                or self._request_content.dismiss_account_choices()):
            return True
        # Escape matches Cancel. While Polkit is prompting, leave the key
        # for the authentication agent instead of closing or logging out.
        if self._state.in_flight:
            return False
        if self._stack.get_visible_child_name() == "result":
            self._result_dismissed()
        elif self._request_content.can_cancel() or not self._startup.get_reveal_child():
            self._cancel()
        return True

    def _dismiss_after_success(self):
        self._success_logout_source_id = None
        if self._child_overlay:
            LOG.info("kiosk.011")
            self._close_overlay()
        else:
            LOG.info("kiosk.012")
            self._logout()
        return GLib.SOURCE_REMOVE

    def _success_countdown_label(self, remaining):
        return m.COUNTDOWN_ACTION % {'action': self._success_action_label, 'count': remaining}

    def _tick_success_countdown(self):
        self._success_countdown_remaining -= 1
        if self._success_countdown_remaining <= 0:
            self._success_logout_source_id = None
            return self._dismiss_after_success()
        set_text(self._result_action, 'label', self._success_countdown_label(self._success_countdown_remaining),
        )
        return GLib.SOURCE_CONTINUE

    def _cancel_success_dismiss(self):
        if self._thunder is not None:
            self._thunder.cancel_fade(restore=False)
        if self._success_action_label is not None:
            set_text(self._result_action, 'label', self._success_action_label)
            self._success_action_label = None
        self._success_countdown_remaining = None
        if self._success_logout_source_id is None:
            return
        GLib.source_remove(self._success_logout_source_id)
        self._success_logout_source_id = None

    def _schedule_success_logout(self, action=None):
        self._cancel_success_dismiss()
        self._success_action_label = action or (CHILD_SUCCESS_COPY if self._child_overlay else m.RETURN_TO_SIGN_IN)
        self._success_countdown_remaining = SUCCESS_COUNTDOWN_SECONDS
        set_text(self._result_action, 'label', self._success_countdown_label(SUCCESS_COUNTDOWN_SECONDS),
        )
        if self._thunder is not None:
            self._thunder.fade_out(SUCCESS_LOGOUT_DELAY_MS)
        self._success_logout_source_id = GLib.timeout_add(
            1_000, self._tick_success_countdown,
        )

    def _bus_call(self, method, parameters, reply_signature, callback, timeout=STATUS_TIMEOUT_MS):
        call_broker_async(
            self._system_bus, method, parameters, reply_signature, callback, timeout,
        )

    def _load_users(self, *_args):
        if self._preview and not self._interactive_preview:
            from .preview_data import INTERACTIVE_PREVIEW_USERS, PREVIEW_APPROVERS, PREVIEW_USERS

            users = INTERACTIVE_PREVIEW_USERS if self._preview_approval is not None else PREVIEW_USERS
            self._request_content.set_loading()
            self._request_content.set_accounts(users[:1] if self._child_overlay else users)
            self._request_content.set_approvers(PREVIEW_APPROVERS)
            self._queue_time_estimate()
            return
        LOG.info("kiosk.013", overlay=self._child_overlay)
        self._request_content.set_loading()
        if self._child_overlay:
            self._bus_call("GetOwnAccount", None, "(uss)", self._own_account_done)
        else:
            self._bus_call("ListKioskUsers", None, "(a(uss))", self._users_done)
        self._bus_call("ListApprovers", None, "(a(uss))", self._approvers_done)

    def _own_account_done(self, connection, result):
        if self._estimate_closed:
            return
        try:
            uid, label, icon_file = connection.call_finish(result).unpack()
            LOG.info("kiosk.014")
            self._request_content.set_accounts(((uid, label, icon_file),))
            if self._language_dialog is not None:
                self._language_dialog.set_account(
                    self._request_content.selected_child_account())
        except Exception as error:
            LOG.warning("kiosk.015", error_type=error_code(error))
            self._show_error(error)

    def _users_done(self, connection, result):
        if self._estimate_closed:
            return
        try:
            users, = connection.call_finish(result).unpack()
            LOG.info("kiosk.016", count=len(users))
            self._request_content.set_accounts(users)
            if not users:
                self._startup_language_pending = False
                if getattr(self, '_reboot_required', False):
                    self._show_error(None)
                else:
                    self._stack.set_sensitive(True)
                    set_automation_id(self._language_readiness, "kiosk-language-ready")
                    self._language_ready = True
        except Exception as error:
            LOG.warning("kiosk.017", error_type=error_code(error))
            self._startup_language_pending = False
            self._show_error(error)

    def _approvers_done(self, connection, result):
        if self._estimate_closed:
            return
        try:
            users, = connection.call_finish(result).unpack()
            LOG.info("kiosk.018", count=len(users))
            self._request_content.set_approvers(users)
            self._queue_time_estimate(settled=True)
        except Exception as error:
            LOG.warning("kiosk.019", error_type=error_code(error))
            self._show_error(error)

    def _load_preferences(self, target_uid):
        if not self._child_overlay:
            self._select_language_child(target_uid)
            if not self._preview:
                self._child_display.select(target_uid)
        self._whats_new.select_child(target_uid)
        self._preferences_revision += 1
        revision = self._preferences_revision
        self._grant_retry_step = 0
        self._queue_time_estimate()
        if self._preview and not self._interactive_preview:
            from .preview_data import preview_preferences

            self._applying_preferences = True
            try:
                self._request_content.set_preferences(preview_preferences(
                    target_uid, interactive=self._preview_approval is not None,
                ))
                if target_uid in getattr(self, '_preview_presets', {}):
                    self._request_content.set_time_grant_presets(self._preview_presets[target_uid])
                if self._child_overlay:
                    self._apply_mute(
                        self._request_content.muted_for_surface(self._mute_surface()),
                    )
            finally:
                self._applying_preferences = False
            self._queue_time_estimate()
            return
        LOG.info("kiosk.020")
        self._bus_call(
            "GetPreferences", GLib.Variant("(u)", (target_uid,)), "(s)",
            lambda connection, result: self._preferences_done(
                target_uid, connection, result, revision,
            ),
        )

    def _select_language_child(self, target_uid):
        self._language_ready = False
        self._language_revision += 1
        self._language_target_uid = target_uid
        self._language_loading = False
        self._language_requested = False
        self._own_language = None
        self._desktop_language = ""
        if self._language_dialog is not None:
            self._language_dialog.destroy()
            self._language_dialog = None
        if self._applied_language is None:
            self._stack.set_sensitive(False)
        set_automation_id(self._language_readiness, "kiosk-language-loading")
        self._load_language()

    def _preferences_done(self, target_uid, connection, result, revision):
        if (self._estimate_closed or revision != self._preferences_revision or
                not self._request_content.is_selected_account(target_uid)):
            return
        try:
            encoded, = connection.call_finish(result).unpack()
            self._applying_preferences = True
            try:
                self._request_content.set_preferences(json.loads(encoded))
                self._apply_mute(
                    self._request_content.muted_for_surface(self._mute_surface()),
                )
            finally:
                self._applying_preferences = False
            if self._request_content.grant_status_selection() is not None:
                self._request_content.set_grant_status("loading")
            self._queue_time_estimate(settled=True)
            LOG.info("kiosk.021")
            self._log_duration_selection("restored")
        except Exception as error:
            LOG.warning("kiosk.022", error_type=error_code(error))
            self._show_error(error)

    def _form_values_changed(self):
        self._queue_time_estimate()
        self._persist_form_values()

    @operation_scope
    def _log_duration_selection(self, stage):
        if self._preview and not self._interactive_preview:
            return
        try:
            _uid, _label, _approver, seconds, _allow_soft = self._request_content.selected()
            selected, _custom, _allow_soft = self._request_content.selected_preferences()
        except ValueError:
            # Invalid custom text is never diagnostic input.
            return
        kind = "custom" if selected == "custom" else (
            "rest-of-day" if seconds == 0 else "preset"
        )
        # Only the validated duration and fixed categories leave the form.
        # A separate operation preserves rapid A -> B -> A edits in storage.
        LOG.info("kiosk.duration-selection", stage=stage, kind=kind,
                 duration_seconds=seconds, overlay=self._child_overlay)

    def _queue_time_estimate(self, *, settled=False):
        # Invalidate replies immediately, including when the form becomes invalid.
        self._estimate_revision += 1
        self._request_content.set_time_estimate(None)
        if self._estimate_debounce_id:
            GLib.source_remove(self._estimate_debounce_id)
        # Loaded choices are already complete. Keep dispatch asynchronous and
        # retain the typing debounce only for interactive changes.
        self._estimate_debounce_id = GLib.timeout_add(
            0 if settled else 250, self._time_estimate_debounced)

    def _time_estimate_debounced(self):
        self._estimate_debounce_id = 0
        self._refresh_time_estimate()
        return GLib.SOURCE_REMOVE

    def _tick_approved_time(self):
        # Counting and running apps can change between broker reads.
        if (self._request_content.tick_approved_time()
                and time.monotonic() - self._status_read_at >= GRANT_STATUS_REFRESH_SECONDS):
            self._refresh_time_estimate()
        # Balances change on whole seconds of the wall clock.
        self._grant_tick_id = GLib.timeout_add(
            1000 - GLib.get_real_time() // 1000 % 1000, self._tick_approved_time)
        return GLib.SOURCE_REMOVE

    def _refresh_time_estimate(self):
        if self._estimate_closed:
            return GLib.SOURCE_REMOVE
        if (self._state.in_flight or
                self._stack.get_visible_child_name() != "request"):
            return GLib.SOURCE_CONTINUE
        estimate = self._request_content.time_estimate_selection()
        if estimate is not None and estimate[1] == 0:
            self._request_content.set_time_estimate(m.IF_APPROVED_ACCESS_UNTIL_MIDNIGHT)
        if self._estimate_in_flight or self._estimate_debounce_id:
            return GLib.SOURCE_CONTINUE
        if self._preview and not self._interactive_preview:
            requested = estimate[1] if estimate is not None else 0
            daily = PREVIEW_ALLOWANCE_SECONDS
            combined = daily + requested if requested else 0
            if combined:
                self._request_content.set_time_estimate(_time_estimate_label(combined))
            started = int(time.time()) - (time.monotonic_ns() - PROCESS_STARTED_NS) // 1_000_000_000
            self._request_content.set_grant_status("ready", GrantStatus(
                0, started, daily, 0, daily, 0, 0, "none", 0, combined, self._preview_counting))
            return GLib.SOURCE_CONTINUE
        selection = self._request_content.grant_status_selection()
        if selection is None:
            return GLib.SOURCE_CONTINUE
        revision = self._estimate_revision
        self._estimate_in_flight = True
        self._status_read_at = time.monotonic()
        if self._grant_methods_missing:
            self._grant_status_done(revision, selection, None, None)
            return GLib.SOURCE_CONTINUE
        try:
            self._grant_client.get_grant_status(
                *selection, lambda reply, error: self._grant_status_done(
                    revision, selection, reply, error),
            )
        except Exception as error:
            self._grant_status_done(revision, selection, None, error)
        return GLib.SOURCE_CONTINUE

    def _status_is_current(self, revision, selection, current_selection):
        if self._estimate_closed or self._state.in_flight:
            return False
        if revision == self._estimate_revision and selection == current_selection:
            return True
        # Coalesce changes made during a broker read into one fresh request.
        if not self._estimate_debounce_id:
            self._refresh_time_estimate()
        return False

    def _grant_status_done(self, revision, selection, status, error):
        self._estimate_in_flight = False
        if self._estimate_closed or not self._status_is_current(
                revision, selection, self._request_content.grant_status_selection()):
            return
        _uid, requested = selection
        if status is not None:
            if self._grant_retry_step:
                self._log_grant_status_retry("settled")
            self._grant_retry_step = 0
            combined = status.estimate_seconds
            fixed_credit = status.saved_seconds + status.running_beyond_daily_seconds
            if requested:
                message = (m.TIME_ESTIMATE_UNAVAILABLE if fixed_credit_fits(fixed_credit, requested)
                           else m.REQUEST_UNAVAILABLE)
                self._request_content.set_time_estimate(_time_estimate_label(combined) if combined else message)
            self._request_content.set_grant_status("ready", status)
            if requested and combined and self._status_settled != (revision, selection):
                self._log_estimate(combined - fixed_credit - requested, fixed_credit, requested, combined)
            self._status_settled = revision, selection
            return
        if error is None:
            self._request_content.set_grant_status("unavailable")
            if requested:
                self._read_legacy_estimate(revision, selection)
            return
        if broker_reboot_required(error):
            self._show_error(error)
            return
        kind = _grant_error_kind(error)
        if (kind == "Busy" and not self._grant_retry_step
                and self._status_settled == (revision, selection)):
            return  # Keep the card through another operation; the next read updates it.
        if (kind in {"Busy", "RecoveryPending"}
                and self._grant_retry_step < len(GRANT_STATUS_RETRY_SECONDS)
                and not self._estimate_debounce_id):
            self._request_content.set_grant_status("recovery")
            delay = GRANT_STATUS_RETRY_SECONDS[self._grant_retry_step]
            self._grant_retry_step += 1
            self._log_grant_status_retry("scheduled-busy" if kind == "Busy" else "scheduled-recovery")
            self._estimate_debounce_id = GLib.timeout_add_seconds(delay, self._time_estimate_debounced)
            return
        state = "busy" if kind == "Busy" else "unavailable"
        if self._grant_retry_step:
            self._log_grant_status_retry("still-busy" if state == "busy" else state)
        self._request_content.set_grant_status(state)
        if state == "unavailable":
            self._show_estimate_failure(error)

    def _log_grant_status_retry(self, outcome):
        LOG.info("kiosk.grant-status-retry", outcome=outcome,
                 attempt=self._grant_retry_step, overlay=self._child_overlay)

    def _retry_grant_status(self):
        self._grant_methods_missing = False
        self._grant_retry_step = 0
        self._request_content.set_grant_status("recovery")
        self._log_grant_status_retry("manual")
        self._queue_time_estimate(settled=True)

    def _read_legacy_estimate(self, revision, selection):
        self._estimate_in_flight = True
        try:
            self._bus_call(
                "GetTimeStatus", GLib.Variant("(uu)", selection), "(uuuu)",
                lambda connection, result: self._time_estimate_done(
                    revision, selection, connection, result,
                ),
            )
        except Exception as error:
            self._finish_time_estimate(revision, selection, error=error)

    def _time_estimate_done(self, revision, selection, connection, result):
        try:
            daily, grant, additional, calculated = connection.call_finish(result).unpack()
        except Exception as error:
            self._finish_time_estimate(revision, selection, error=error)
        else:
            self._finish_time_estimate(revision, selection, seconds=calculated,
                                       operands=(daily, grant, additional))

    def _finish_time_estimate(self, revision, selection, *, seconds=None, error=None,
                              operands=None):
        self._estimate_in_flight = False
        if self._estimate_closed or not self._status_is_current(
                revision, selection, self._request_content.time_estimate_selection()):
            return
        if error is not None:
            self._show_estimate_failure(error)
        else:
            self._request_content.set_time_estimate(_time_estimate_label(seconds))
            if operands is not None:
                self._log_estimate(*operands, seconds)

    def _show_estimate_failure(self, error):
        LOG.warning("kiosk.023", error_type=error_code(error))
        # Estimate failures stay in the form and can recover on the next read.
        if _grant_error_kind(error) != "Busy":
            self._errors.capture(error, m.TIME_ESTIMATE_UNAVAILABLE,
                                 m.THE_ESTIMATED_REMAINING_TIME_COULD_NOT_BE_LOADED)
        self._request_content.set_time_estimate(m.TIME_ESTIMATE_UNAVAILABLE)

    def _log_estimate(self, daily, grant, additional, seconds):
        LOG.debug("kiosk.024", seconds=seconds)
        LOG.info("kiosk.estimate-calculated", daily=daily, grant=grant,
                 additional=additional, calculated=seconds, overlay=self._child_overlay)

    def _persist_form_values(self):
        if (self._preview and not self._interactive_preview) or self._applying_preferences:
            return
        try:
            target_uid, _label, approver_uid, _seconds, _allow_soft = (
                self._request_content.selected()
            )
            selected, custom, allow_soft = self._request_content.selected_preferences()
        except ValueError:
            return
        self._log_duration_selection("edited")
        revision = self._preferences_revision
        try:
            self._bus_call(
                "UpdateRequestPreferencesWithUnit",
                GLib.Variant(
                    "(usdbus)",
                    (target_uid, selected, custom, allow_soft, approver_uid,
                     self._request_content.custom_unit()),
                ),
                "(s)", lambda connection, result: self._preferences_save_done(
                    connection, result, revision),
            )
        except Exception as error:
            LOG.warning("kiosk.025", error_type=error_code(error))
            self._errors.handle(error, m.SETTINGS_COULD_NOT_BE_SAVED,
                                m.YOUR_REQUEST_CHOICES_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LATER)

    def _persist_muted(self, muted):
        if (self._preview and not self._interactive_preview) or self._applying_preferences:
            return
        try:
            target_uid, *_rest = self._request_content.selected()
        except ValueError:
            return
        revision = self._preferences_revision
        try:
            self._bus_call(
                "SetRequestMuted",
                GLib.Variant("(usb)", (target_uid, self._mute_surface(), muted)),
                "(s)", lambda connection, result: self._preferences_save_done(
                    connection, result, revision),
            )
        except Exception as error:
            LOG.warning("kiosk.026", error_type=error_code(error))
            self._errors.handle(error, m.SETTINGS_COULD_NOT_BE_SAVED,
                                m.YOUR_SOUND_PREFERENCE_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LATER)

    def _preferences_save_done(self, connection, result, revision):
        if self._estimate_closed or revision != self._preferences_revision:
            return
        try:
            connection.call_finish(result)
        except Exception as error:
            LOG.warning("kiosk.027", error_type=error_code(error))
            self._errors.handle(error, m.SETTINGS_COULD_NOT_BE_SAVED,
                                m.YOUR_REQUEST_PREFERENCES_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LAT)

    def _request_use_later(self):
        revision = self._request_content.grant_revision()
        if revision is not None:
            self._request_access(grant_revision=revision)

    def _request_access(self, *_args, grant_revision=None):
        if self._estimate_closed:
            return
        if self._preview and not self._interactive_preview:
            if self._preview_approval is not None:
                try:
                    self._preview_approval.request(self)
                except Exception as error:
                    self._show_error(error)
                return
            try:
                self._request_content.selected()
            except ValueError as error:
                self._request_content.show_validation_error(error.args[0])
                return
            if self._child_overlay:
                self._show_child_success()
            else:
                self._show_result(
                    "Preview request",
                    "This is a visual preview; no access was requested.",
                )
            return
        if not self._state.begin():
            return
        try:
            target_uid, _target_label, approver_uid, duration_seconds, allow_soft = \
                self._request_content.selected()
            selected, custom, allow_soft = self._request_content.selected_preferences()
        except ValueError as error:
            self._state.finish()
            self._request_content.show_validation_error(error.args[0])
            return
        if grant_revision is not None and not duration_seconds:
            self._state.finish()
            return
        self._request_revision += 1
        revision = self._request_revision
        self._request_stage = 'preferences'
        self._set_request_controls(False)
        self._request_started_ns = time.monotonic_ns()
        self._log_duration_selection("submitted")
        LOG.info(
            "kiosk.028",
            duration_seconds=duration_seconds,
            allow_soft=allow_soft,
            overlay=self._child_overlay,
        )
        try:
            self._pending_request = PendingApproval(
                target_uid, approver_uid, duration_seconds, allow_soft, grant_revision,
            )
            self._bus_call(
                "UpdateRequestPreferencesWithUnit",
                GLib.Variant(
                    "(usdbus)",
                    (target_uid, selected, custom, allow_soft, approver_uid,
                     self._request_content.custom_unit()),
                ),
                "(s)", lambda connection, result: self._preferences_saved(
                    connection, result, revision),
            )
        except Exception as error:
            self._request_failed(error, revision)

    def _request_is_current(self, revision, stage=None):
        # Broker authorization owns the caller/session lifetime. These guards
        # bind only this window's callbacks to one submitted request and stage.
        return (not self._estimate_closed and self._state.in_flight
                and revision == self._request_revision
                and (stage is None or stage == self._request_stage))

    def _preferences_saved(self, connection, result, revision):
        if not self._request_is_current(revision, 'preferences'):
            return
        try:
            connection.call_finish(result)
            _log_timing('request-preferences', getattr(self, '_request_started_ns', time.monotonic_ns()))
            if self._child_overlay:
                self._dispatch_approval(revision)
            else:
                self._request_stage = 'agent'
                self._agent_locale.prepare(
                    self._applied_language, self._desktop_language,
                    lambda error: self._agent_prepared(error, revision))
        except Exception as error:
            self._request_failed(error, revision)

    def _agent_prepared(self, error, revision):
        if not self._request_is_current(revision, 'agent'):
            return
        if error is not None:
            self._request_failed(error, revision)
            return
        try:
            self._dispatch_approval(revision)
        except Exception as error:
            self._request_failed(error, revision)

    def _dispatch_approval(self, revision):
        target, approver, seconds, soft, grant_revision = self._pending_request
        self._request_stage = 'approval'
        if not self._child_overlay:
            _log_timing('request-dispatch', self._request_started_ns)
        if grant_revision is not None:
            try:
                self._grant_client.request_deferred_access(
                    target, approver, seconds, soft, grant_revision,
                    lambda reply, error: self._grant_mutation_done(
                        "deferred", revision, reply, error),
                )
            except Exception as error:
                self._grant_mutation_done("deferred", revision, None, error)
            return
        if self._child_overlay:
            method, signature, args, reply = "RequestOwnAccess", "(uub)", (approver, seconds, soft), "(ssu)"
        else:
            method, signature, args, reply = "RequestAccess", "(uuub)", (target, approver, seconds, soft), "(ss)"
        self._bus_call(method, GLib.Variant(signature, args), reply,
                       lambda connection, result: self._request_done(connection, result, revision),
                       REQUEST_TIMEOUT_MS)

    def _request_done(self, connection, result, revision):
        if not self._request_is_current(revision, 'approval'):
            return
        self._request_stage = 'result'
        try:
            unpacked = connection.call_finish(result).unpack()
            if self._child_overlay:
                correlation_id, outcome, _granted = unpacked
            else:
                correlation_id, outcome = unpacked
            if outcome not in {"approved", "denied", "cancelled"}:
                raise ValueError("broker returned malformed result")
            LOG.info("kiosk.029", request=correlation_id, outcome=outcome)
            if outcome == "approved":
                self._request_content.set_grant_status("loading")
            self._present_request_outcome(outcome)
        except Exception as error:
            self._request_failed(error, revision)
            self._request_content.set_grant_status("loading")
            self._queue_time_estimate(settled=True)
        finally:
            if self._request_is_current(revision, 'result'):
                self._finish_request()
                self._queue_time_estimate()

    def _present_request_outcome(self, outcome):
        if outcome == "approved":
            if self._child_overlay:
                self._show_child_success()
            else:
                self._show_result(m.REQUEST_APPROVED, "")
                self._schedule_success_logout()
        elif outcome == "cancelled":
            # Dismissal returns to the same form without an extra message.
            self._request_content.clear_validation_error()
            self._stack.set_visible_child_name("request")
        else:
            self._request_content.show_validation_error(m.REQUEST_DENIED)
            self._stack.set_visible_child_name("request")

    def _finish_request(self):
        self._request_stage = None
        self._pending_request = None
        self._state.finish()
        self._set_request_controls(True)

    def _request_failed(self, error, revision):
        if not self._request_is_current(revision):
            return
        LOG.warning("kiosk.030", error_type=error_code(error))
        self._finish_request()
        self._show_error(error)

    def _pause_grant(self):
        self._start_time_action("pause", self._grant_client.pause_grant, m.PAUSING_TIMER)

    def _use_saved_time(self):
        self._start_time_action("use", self._grant_client.use_saved_time, m.STARTING_TIMER)

    def _pause_allowance(self):
        self._start_time_action("pause-allowance", self._grant_client.pause_allowance, m.PAUSING_TIMER)

    def _pause_preview(self):
        self._preview_counting = False
        self._refresh_time_estimate()

    def _use_allowance(self):
        self._log_time_action("use-allowance", "started")
        if self._child_overlay:
            self._close_overlay()
            return
        self._show_result(m.USE_ALLOWANCE, "")
        self._schedule_success_logout()

    @operation_scope
    def _log_time_action(self, action, outcome):
        # A separate operation keeps a repeated attempt from being suppressed as a duplicate.
        LOG.info("kiosk.time-action", action=action, outcome=outcome, overlay=self._child_overlay)

    def _start_time_action(self, action, start, progress_message):
        account = self._request_content.selected_child_account()
        grant_revision = self._request_content.grant_revision()
        if (self._estimate_closed or account is None or grant_revision is None
                or not self._state.begin()):
            return
        self._request_revision += 1
        revision = self._request_revision
        self._request_stage = 'approval'
        self._request_content.set_grant_status("pending", pending_message=progress_message)
        self._set_request_controls(False)
        self._request_content.set_grant_feedback(None)
        self._log_time_action(action, "started")
        try:
            start(account[0], grant_revision, lambda reply, error: self._grant_mutation_done(
                action, revision, reply, error))
        except Exception as error:
            self._grant_mutation_done(action, revision, None, error)

    def _grant_mutation_done(self, action, revision, reply, error):
        if not self._request_is_current(revision, 'approval'):
            return
        self._log_time_action(action, _time_action_outcome(action, reply, error))
        self._finish_request()
        if reply is None:
            if broker_reboot_required(error):
                self._show_error(error)
                return
            if error is None:
                self._grant_methods_missing = True
                self._request_content.set_grant_status("unavailable")
            else:
                self._report_grant_failure(error, pausing=action in {"pause", "pause-allowance"})
                if action != "pause-allowance":
                    self._request_content.set_grant_status("recovery")
        elif action == "deferred":
            outcome = reply.result_code
            if outcome in {"denied", "cancelled"}:
                LOG.info("kiosk.029", request=reply.correlation_id, outcome=outcome)
                self._present_request_outcome(outcome)
            elif outcome == "saved":
                self._request_content.set_grant_feedback(None)
                self._request_content.set_grant_status("loading")
                self._request_content.select_tab("approved")
            else:
                self._request_content.set_grant_status("recovery")
                self._report_grant_failure(ValueError("broker returned malformed result"))
        elif action == "pause-allowance":
            if reply == (True,) and self._child_overlay:
                self._close_overlay()
                return
        elif action == "pause":
            if self._child_overlay:
                self._close_overlay()
                return
            # Keep the footer action disabled until the refreshed balance arrives.
        else:
            self._request_content.set_grant_status("loading")
            self._refresh_child_countdown()
            set_text(self._result_action, 'label', m.CLOSE if self._child_overlay else m.RETURN_TO_SIGN_IN)
            self._show_result(m.TIMER_RUNNING, "")
            self._schedule_success_logout(m.CLOSE if self._child_overlay else m.RETURN_TO_SIGN_IN)
        self._grant_retry_step = 0
        self._queue_time_estimate(settled=True)

    def _report_grant_failure(self, error, *, pausing=False):
        kind = _grant_error_kind(error)
        if kind == "DesktopInUse":
            _uid, child, _icon = self._request_content.selected_child_account()
            message = m.CHILD_IS_USING_DESKTOP % {"name": child}
        elif kind == "Stale":
            message = m.TIME_STATUS_CHANGED
        elif kind == "Busy":
            message = m.TIME_CONTROLS_BUSY
        elif kind == "RecoveryPending":
            message = None
        else:
            message = (m.TIMER_COULD_NOT_BE_PAUSED if pausing and kind is not None else
                       m.THE_OPERATION_COULD_NOT_BE_COMPLETED_PLEASE_TRY_AGAIN_LATER)
            if isinstance(error, Exception):
                LOG.warning("kiosk.030", error_type=error_code(error))
                self._errors.capture(error, m.REQUEST_UNAVAILABLE, message)
        self._request_content.set_grant_feedback(message)

    def _set_request_controls(self, enabled):
        self._hud_menu_button.set_sensitive(enabled)
        self._request_content.set_controls_sensitive(enabled)

    def _show_error(self, error, *, failure_category="operation"):
        if broker_reboot_required(error) or getattr(self, '_reboot_required', False):
            self._reboot_required = True
            if getattr(self, '_startup_language_pending', False):
                return
            if getattr(self, '_language_dialog', None) is not None:
                self._language_dialog.destroy()
                self._language_dialog = None
            self._language_requested = False
            self._stack.set_sensitive(True)
            if self._child_overlay:
                set_text(self._result_action, 'label', m.CLOSE)
            self._show_result(m.RESTART_REQUIRED, m.RESTART_FOR_PROPER_OPERATION)
            show_update_required(self, fullscreen=self._fullscreen if self._child_overlay else None)
            return
        title, detail = public_error(error, child_overlay=self._child_overlay)
        report = self._errors.capture(error, title, detail, failure_category=failure_category)
        if self._child_overlay:
            set_text(self._result_action, 'label', m.CLOSE)
        self._show_result(title, detail)
        self._error_report = report
        self._report_error.set_active(True)
        self._report_row.set_visible(True)

    def _show_child_success(self):
        self._refresh_child_countdown()
        set_text(self._result_action, 'label', CHILD_SUCCESS_COPY)
        self._show_result(CHILD_SUCCESS_TITLE, "")
        self._schedule_success_logout()

    def _refresh_child_countdown(self):
        if self._child_overlay:
            self.get_application().request_countdown_refresh()

    def _show_result(self, title, detail):
        self._error_report = None
        self._report_row.set_visible(False)
        # The result page replaces the form in the public accessibility tree.
        # Retain the selected child as visible context, including restart
        # notices, without requiring automation to inspect hidden form state.
        account = self._request_content.selected_child_account()
        self._result_child.set_label(account[1] if account else "")
        set_automation_id(self._result_child,
                          f"kiosk-result-child-{account[0]}" if account else "kiosk-result-child-none")
        self._result_child.set_visible(title == m.RESTART_REQUIRED and account is not None)
        set_text(self._result_title, 'label', title)
        set_text(self._result_detail, 'label', detail)
        self._result_detail.set_visible(bool(detail))
        if detail:
            self._result_view.remove_css_class(
                "oh-no-parent-control-compact-result",
            )
        else:
            self._result_view.add_css_class(
                "oh-no-parent-control-compact-result",
            )
        self._stack.set_visible_child_name("result")
        if not self._startup.get_reveal_child():
            self._stack.set_sensitive(True)
            self._startup.set_reveal_child(True)


class Application(Adw.Application):
    def __init__(self, *, preview=False, child_overlay=False,
                 window_factory=None, report_error=None, preferences=False):
        super().__init__(
            application_id=(
                "com.puffyslippers.OhNoParentControl.ChildRequest"
                if child_overlay else
                "com.puffyslippers.OhNoParentControl"
            ),
            flags=(Gio.ApplicationFlags.NON_UNIQUE if report_error is not None
                   else Gio.ApplicationFlags.HANDLES_COMMAND_LINE),
        )
        self._report_error = report_error
        self._preferences_requested = preferences
        preferences_action = Gio.SimpleAction.new('preferences', None)
        preferences_action.connect('activate', self._preferences_activated)
        self.add_action(preferences_action)
        self._preview = preview
        self._child_overlay = child_overlay
        self._window_factory = window_factory or RequestWindow
        install_exception_hooks(self, "Child App" if child_overlay else "Kiosk App")
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        self._css_provider = None
        self._preview_monitor = None
        self._preview_reload_source_id = None
        self._preview_changed_paths = set()
        self._application_ui = ApplicationUI(self)
        self._timing_registration = 0
        self._timing_pending = {}

    def request_countdown_refresh(self):
        """Ask the panel to reread usable time after an overlay action."""
        if not self._child_overlay or not self.get_is_registered():
            return
        connection = self.get_dbus_connection()
        if connection is None:
            return
        try:
            connection.emit_signal(
                None, self.get_dbus_object_path(),
                'com.puffyslippers.OhNoParentControl.ChildRequest1',
                'CountdownChanged', None,
            )
        except GLib.Error:
            # Session-bus shutdown can race this best-effort notification.
            pass

    def do_dbus_register(self, connection, object_path):
        if not Adw.Application.do_dbus_register(self, connection, object_path):
            return False
        self._application_ui.register(connection, object_path)
        interface = Gio.DBusNodeInfo.new_for_xml('''<node>
          <interface name="com.puffyslippers.OhNoParentControl.KioskTiming1">
            <method name="GetStartupTimings">
              <arg name="python_started_ns" type="t" direction="out"/>
              <arg name="form_painted_ns" type="t" direction="out"/>
              <arg name="form_presented_ns" type="t" direction="out"/>
            </method>
          </interface></node>''').interfaces[0]
        try:
            self._timing_registration = connection.register_object(
                object_path + '/Timing', interface, self._startup_timing_call, None, None)
        except Exception:
            self._timing_registration = 0
        if not self._timing_registration:
            LOG.warning('kiosk.timing-unavailable')
        return True

    def _startup_timing_call(self, _connection, _sender, _path, _interface,
                             _method, _parameters, invocation):
        # Engineering-only, read-only witness. No UI action, broker call or
        # supplied timestamp is accepted. Pin the live bus owner when reading.
        if _method != 'GetStartupTimings':
            invocation.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod',
                                         'Unknown method')
            return
        if not self._timing_registration or len(self._timing_pending) >= 32:
            invocation.return_dbus_error('com.puffyslippers.OhNoParentControl.KioskTiming1.Unavailable',
                                         'Timing witness unavailable')
            return
        cancellable = Gio.Cancellable()
        self._timing_pending[cancellable] = invocation

        def authorized(error):
            pending = self._timing_pending.pop(cancellable, None)
            if pending is None:
                return
            if error is not None:
                pending.return_dbus_error('com.puffyslippers.OhNoParentControl.KioskTiming1.Denied',
                                          'Timing witness denied')
                return
            self._startup_timing_reply(pending)

        try:
            self._application_ui._authorize(_connection, _sender, cancellable, authorized)
        except Exception:
            authorized(ValueError())

    def _startup_timing_reply(self, invocation):
        windows = [window for window in self.get_windows()
                   if isinstance(window, RequestWindow)]
        painted = presented = 0
        if len(windows) == 1:
            window = windows[0]
            if window._startup_frame is not None:
                painted = window._startup_frame[1]
            presented = window._startup_presented_ns
        invocation.return_value(GLib.Variant('(ttt)', (
            PROCESS_STARTED_NS, painted, presented)))

    def do_dbus_unregister(self, connection, object_path):
        try:
            pending, self._timing_pending = self._timing_pending, {}
            for cancellable, invocation in pending.items():
                cancellable.cancel()
                try:
                    invocation.return_dbus_error(
                        'com.puffyslippers.OhNoParentControl.KioskTiming1.Unavailable',
                        'Timing witness unavailable')
                except Exception:
                    pass  # A disconnected diagnostic reader cannot block teardown.
            try:
                if self._timing_registration:
                    connection.unregister_object(self._timing_registration)
                    self._timing_registration = 0
            finally:
                self._application_ui.unregister(connection)
        finally:
            Adw.Application.do_dbus_unregister(self, connection, object_path)

    @staticmethod
    def _asset_path(name):
        return Path(__file__).with_name(name)

    def _load_stylesheet(self):
        self._css_provider.load_from_path(str(self._asset_path("style.css")))

    def _watch_preview_files(self):
        """Reload preview assets immediately and relaunch safely for Python edits."""
        if self._preview_monitor is not None:
            return
        directory = Gio.File.new_for_path(str(Path(__file__).parent))
        self._preview_monitor = directory.monitor_directory(
            Gio.FileMonitorFlags.WATCH_MOVES, None,
        )
        self._preview_monitor.connect("changed", self._preview_file_changed)

    def _preview_file_changed(self, _monitor, file, other_file, event_type):
        if event_type not in {
            Gio.FileMonitorEvent.CHANGED,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.MOVED_IN,
        }:
            return
        changed = {Path(file.get_path() or "")}
        if other_file is not None:
            changed.add(Path(other_file.get_path() or ""))
        relevant = {
            path for path in changed
            if path.name in {
                "style.css", "kiosk-background-still.png", "kiosk-background-scenery-clear.png",
            } or path.suffix == ".py"
        }
        if not relevant:
            return
        self._preview_changed_paths.update(relevant)
        if self._preview_reload_source_id is None:
            self._preview_reload_source_id = GLib.timeout_add(150, self._reload_preview)

    def _reload_preview(self):
        self._preview_reload_source_id = None
        changed_paths = self._preview_changed_paths
        self._preview_changed_paths = set()
        names = {path.name for path in changed_paths}
        if "style.css" in names:
            self._load_stylesheet()
            LOG.info("kiosk.031")
        # The active application window may be the modal language chooser.
        window = next((window for window in self.get_windows()
                       if isinstance(window, RequestWindow)), None)
        if (
            names & {"kiosk-background-still.png", "kiosk-background-scenery-clear.png"}
            and window is not None
        ):
            window._background.set_texture(GatewayBackground.load_background())
            LOG.info("kiosk.032")
        if any(path.suffix == ".py" for path in changed_paths):
            LOG.info("kiosk.033")
            os.execv(sys.executable, sys.orig_argv)
        return GLib.SOURCE_REMOVE

    def do_activate(self):
        if self._report_error is not None:
            # The Shell or broker recorded the fault before launching this UI.
            show_startup_error(self, "Child App", self._report_error, failure_category=None)
            return
        window = next((window for window in self.get_windows()
                       if isinstance(window, RequestWindow)), None) or self._window_factory(
            self, preview=self._preview,
            child_overlay=self._child_overlay,
        )
        if self._css_provider is None:
            self._css_provider = Gtk.CssProvider()
            self._load_stylesheet()
            Gtk.StyleContext.add_provider_for_display(
                window.get_display(), self._css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            add_product_icons(window.get_display())
        if self._preview:
            self._watch_preview_files()
        window.present()
        if self._preferences_requested:
            self._preferences_requested = False
            window._show_preferences(tab='reminders')

    # GTK has already applied the caller's platform data in both handlers.
    # GApplication.activate() would replace it with this process's startup data.
    def _preferences_activated(self, *_args):
        self._preferences_requested = True
        self.emit('activate')

    def do_command_line(self, command_line):
        self._preferences_requested |= '--preferences' in command_line.get_arguments()
        self.emit('activate')
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    preview_available = Path(__file__).with_name("preview_data.py").is_file()
    parser.add_argument(
        "--preview", action="store_true",
        help=("render the kiosk UI with fixture data and no privileged services"
              if preview_available else argparse.SUPPRESS),
    )
    parser.add_argument(
        "--child-overlay", action="store_true",
        help="present the shared request GUI as a child-session overlay",
    )
    parser.add_argument(
        '--preferences', action='store_true',
        help='open Preferences in the shared request screen',
    )
    parser.add_argument(
        "--error-report-stdin", action="store_true",
        help="review a Child App error received on standard input (requires --child-overlay)",
    )
    args = parser.parse_args(argv)
    if args.preview and not preview_available:
        parser.error("--preview is only available from the development checkout")
    if args.error_report_stdin and not args.child_overlay:
        parser.error("--error-report-stdin requires --child-overlay")
    report_error = RuntimeError() if args.error_report_stdin else None
    configure_logging(
        preview=args.preview,
        component="child" if args.child_overlay else "kiosk",
    )
    LOG.info("kiosk.034", overlay=args.child_overlay)
    log_version()
    return Application(
        preview=args.preview,
        child_overlay=args.child_overlay,
        report_error=report_error,
        preferences=args.preferences,
    ).run([sys.argv[0]] + (['--preferences'] if args.preferences else []))


if __name__ == "__main__":
    from common.oh_no_parent_control_ui.diagnostic_events import run_cli
    raise SystemExit(run_cli(main))
