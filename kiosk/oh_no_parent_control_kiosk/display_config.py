"""Show the kiosk with the selected child's saved desktop resolution and scale.

The broker returns the selected child's saved Mutter or KWin layout. The
configuration whose monitors match the connected ones is applied persistently.
GNOME Kiosk confirms it at once and Mutter saves it as the station's layout, so
the next station session starts with it. Matching the current screen avoids a
mode set and its visible flicker. Mutter validates every applied value and keeps
the current screen when a saved layout cannot be used.
"""

from __future__ import annotations

import json
import struct
import xml.etree.ElementTree as ElementTree
from hashlib import md5

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk

from common.oh_no_parent_control_ui.diagnostic_events import error_code, get_logger

LOG = get_logger('kiosk')
DISPLAY_NAME = 'org.gnome.Mutter.DisplayConfig'
DISPLAY_PATH = '/org/gnome/Mutter/DisplayConfig'
PERSISTENT_METHOD = 2
LAYOUT_MODES = {'logical': 1, 'physical': 2}
ROTATIONS = {'normal': 0, 'left': 1, 'upside_down': 2, 'right': 3}
KWIN_TRANSFORMS = ('Normal', 'Rotated90', 'Rotated180', 'Rotated270',
                   'Flipped', 'Flipped90', 'Flipped180', 'Flipped270')
# The kernel's interlace and double-scan mode flags, as KWin saves them.
DRM_MODE_FLAG_INTERLACE, DRM_MODE_FLAG_DBLSCAN = 0x10, 0x20
STATE_SIGNATURE = '(ua((ssss)a(siiddada{sv})a{sv})a(iiduba(ssss)a{sv})a{sv})'
RESOURCES_SIGNATURE = '(ua(uxiiiiiuaua{sv})a(uxiausauaua{sv})a(uxuudu)ii)'
TIMEOUT_MS = 10000


def primary_monitor(display):
    """Return GTK's monitor for GNOME's Primary Display, or None if unknown.

    Wayland does not tell clients which display is primary; Mutter's current
    state names its connector, which GTK reports for each monitor.
    """
    try:
        state = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            DISPLAY_NAME, DISPLAY_PATH, DISPLAY_NAME, 'GetCurrentState', None,
            GLib.VariantType(STATE_SIGNATURE), Gio.DBusCallFlags.NO_AUTO_START, 1000, None,
        ).unpack()
    except GLib.Error:
        return None
    connectors = {spec[0] for _x, _y, _scale, _transform, primary, specs, _properties in state[2]
                  if primary for spec in specs}
    return next((monitor for monitor in display.get_monitors()
                 if monitor.get_connector() in connectors), None)


def _text(element, name, default=None, strip=True):
    child = element.find(name)
    if child is None or child.text is None:
        if default is None:
            raise ValueError(f'missing {name}')
        return default
    return child.text.strip() if strip else child.text


def _spec(element):
    # Mutter compares monitor identities exactly.
    return tuple(_text(element, name, '', strip=False)
                 for name in ('connector', 'vendor', 'product', 'serial'))


def _configuration(element):
    layout = element.find('layoutmode')
    layout_mode = None if layout is None else LAYOUT_MODES[(layout.text or '').strip()]
    logical_monitors = []
    specs = [_spec(spec) for spec in element.findall('disabled/monitorspec')]
    for logical in element.findall('logicalmonitor'):
        transform = logical.find('transform')
        rotation = 0 if transform is None else ROTATIONS[_text(transform, 'rotation', 'normal')]
        flipped = transform is not None and _text(transform, 'flipped', 'no') == 'yes'
        monitors = []
        for monitor in logical.findall('monitor'):
            spec, mode = _spec(monitor.find('monitorspec')), monitor.find('mode')
            specs.append(spec)
            monitors.append((spec[0], int(_text(mode, 'width')), int(_text(mode, 'height')),
                             float(_text(mode, 'rate')),
                             _text(mode, 'ratemode', 'fixed') == 'variable',
                             _text(mode, 'flag', '') == 'interlace',
                             _text(monitor, 'underscanning', 'no') == 'yes'))
        if not monitors:
            raise ValueError('empty logical monitor')
        logical_monitors.append((int(_text(logical, 'x')), int(_text(logical, 'y')),
                                 float(_text(logical, 'scale', '1')), rotation + 4 * flipped,
                                 _text(logical, 'primary', 'no') == 'yes', tuple(monitors)))
    if not logical_monitors or len(specs) != len(set(specs)):
        raise ValueError('incomplete configuration')
    return frozenset(specs), layout_mode, tuple(logical_monitors)


def saved_configurations(text):
    """Return each valid saved version-2 configuration; skip unusable ones."""
    root = ElementTree.fromstring(text)
    if root.tag != 'monitors' or root.get('version') != '2':
        return ()
    configurations = []
    for element in root.findall('configuration'):
        try:
            configurations.append(_configuration(element))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return tuple(configurations)


def _kwin_matching_outputs(setup, outputs, specs, edid_hashes):
    matching = {}
    for entry in setup['outputs']:
        index = entry['outputIndex']
        if type(index) is not int or not 0 <= index < len(outputs):
            raise ValueError('invalid KWin output index')
        output = outputs[index]
        connector = output['connectorName']
        spec = specs[connector]
        saved_hash = output.get('edidHash', '')
        if (spec in matching or saved_hash != edid_hashes.get(connector, '') or
                (not saved_hash and output.get('edidIdentifier', ''))):
            raise ValueError('KWin output identity does not match')
        matching[spec] = entry, output
    if len(matching) != len(specs):
        raise ValueError('incomplete KWin setup')
    return matching


def _kwin_mode(mode):
    """Return ``(width, height, rate)`` from any form in which KWin saves a mode.

    KWin 6.8 saves the kernel's timings as ``cvt``, or a ``basic`` mode where
    its backend has none. Earlier releases saved the basic values directly.
    KWin reads the forms in that order.
    """
    def positive(source, *keys):
        values = [source[key] for key in keys]
        if any(type(value) is not int or not 0 < value < 2**31 for value in values):
            raise ValueError('invalid KWin output mode')
        return values

    if not isinstance(mode, dict):
        raise ValueError('invalid KWin output mode')
    timings = mode.get('cvt')
    if not timings:
        # KWin saves integer millihertz.
        width, height, millihertz = positive(mode.get('basic') or mode, 'width', 'height', 'refreshRate')
        return width, height, millihertz / 1000
    width, height, clock, htotal, vtotal = positive(timings, 'hdisplay', 'vdisplay', 'clock', 'htotal', 'vtotal')
    vscan, flags = timings.get('vscan', 0), timings.get('flags', 0)
    if (any(type(value) is not int or not 0 <= value < 2**31 for value in (vscan, flags)) or
            flags & (DRM_MODE_FLAG_INTERLACE | DRM_MODE_FLAG_DBLSCAN)):
        # Mutter's releases calculate different rates for these two kinds.
        raise ValueError('unsupported KWin output timings')
    # Mutter calculates its rate from the same kernel timings; the clock is in kHz.
    return width, height, clock * 1000 / (htotal * vtotal * max(vscan, 1))


def _kwin_configuration(matching):
    enabled = []
    for spec, (entry, output) in matching.items():
        active = entry['enabled']
        if type(active) is not bool:
            raise ValueError('invalid KWin output state')
        if not active:
            continue
        if entry.get('replicationSource') not in (None, ''):
            raise ValueError('KWin output is a replica')
        width, height, rate = _kwin_mode(output['mode'])
        scale = output.get('scale', 1)
        transform = KWIN_TRANSFORMS.index(output.get('transform', 'Normal'))
        x, y = (entry['position'][axis] for axis in ('x', 'y'))
        priority = entry.get('priority', 2**31 - 1)
        if (type(scale) not in (int, float) or not 0 < scale <= 5 or
                any(type(value) is not int or not -(2**31) <= value < 2**31 for value in (x, y)) or
                type(priority) is not int or not 0 <= priority < 2**31):
            raise ValueError('invalid KWin output layout')
        # KWin's own mode flags describe provenance, while the station always
        # requests a fixed, progressive KWin mode.
        member = (spec[0], width, height, rate, False, False, False)
        enabled.append((priority, x, y, scale, transform, (member,)))
    if not enabled:
        raise ValueError('no enabled KWin output')
    # Both compositors use logical positions. Mutter requires a zero origin.
    left = min(item[1] for item in enabled)
    top = min(item[2] for item in enabled)
    primary = min(range(len(enabled)), key=lambda index: enabled[index][0])
    logical = tuple(sorted((x - left, y - top, scale, transform, index == primary, members)
                           for index, (_, x, y, scale, transform, members) in enumerate(enabled)))
    return frozenset(matching), LAYOUT_MODES['logical'], logical


def _kwin_configurations(text, monitors, resources):
    try:
        sections = {section['name']: section['data'] for section in json.loads(text)}
        outputs, setups = sections['outputs'], sections['setups']
        if not isinstance(outputs, list) or not isinstance(setups, list):
            return ()
    except (KeyError, TypeError, ValueError, RecursionError):
        return ()
    specs = {spec[0]: tuple(spec) for spec, _, _ in monitors}
    if len(specs) != len(monitors):
        return ()
    # Mutter exposes the raw EDID on GetResources, and KWin stores its MD5.
    edid_hashes = {output[4]: md5(bytes(edid), usedforsecurity=False).hexdigest()
                   for output in resources[2] if (edid := output[-1].get('edid'))}
    configurations = set()
    for setup in setups:
        try:
            matching = _kwin_matching_outputs(setup, outputs, specs, edid_hashes)
        except (KeyError, TypeError, ValueError):
            continue
        try:
            configurations.add(_kwin_configuration(matching))
        except (KeyError, TypeError, ValueError):
            # A matching setup still matters when it cannot be applied. A
            # different lid state must not replace it just because it can.
            return ()
    # The same outputs can be saved in different lid states. A choice between
    # conflicting layouts requires information the display state does not give.
    return configurations if len(configurations) == 1 else ()


def _matching_mode(modes, width, height, rate, variable, interlaced):
    for mode in modes:
        _mode_id, mode_width, mode_height, mode_rate, _preferred, _scales, properties = mode
        if ((mode_width, mode_height) == (width, height) and abs(mode_rate - rate) < 0.001 and
                (properties.get('refresh-rate-mode') == 'variable') == variable and
                bool(properties.get('is-interlaced', False)) == interlaced):
            return mode
    return None


def plan(text, state, resources=None):
    """Return ``(outcome, arguments)``; arguments are set only for ``applied``.

    ``unchanged`` means the screen already shows the saved layout and must not be
    reconfigured. ``unmatched`` means no saved layout fits the connected monitors.
    """
    serial, monitors, current_logical, properties = state
    modes = {spec[0]: modes for spec, modes, _properties in monitors}
    connected = frozenset(tuple(spec) for spec, _modes, _properties in monitors)
    current_layout = properties.get('layout-mode')
    kwin = text.lstrip().startswith('[')
    if kwin:
        if resources is None or resources[0] != serial:
            return 'unmatched', None
        configurations = _kwin_configurations(text, monitors, resources)
        if current_layout is None:
            current_layout = LAYOUT_MODES['logical']
    else:
        configurations = saved_configurations(text)
    # Mutter may save one copy per layout mode; prefer the screen's current mode.
    saved = min((item for item in configurations if item[0] == connected),
                key=lambda item: item[1] not in (None, current_layout), default=None)
    if saved is None:
        return 'unmatched', None
    _specs, layout_mode, logical_monitors = saved
    layout_changed = layout_mode is not None and layout_mode != current_layout
    apply_properties = {}
    if properties.get('supports-changing-layout-mode', False):
        # Without this property Mutter uses its default mode, not the current one.
        if layout_mode is not None:
            apply_properties['layout-mode'] = GLib.Variant('u', layout_mode)
    elif layout_changed:
        return 'unmatched', None
    current_modes = {
        spec[0]: next((mode[0] for mode in modes_ if mode[6].get('is-current')), None)
        for spec, modes_, _properties in monitors}
    desired, arguments = set(), []
    for x, y, scale, transform, primary, logical_members in logical_monitors:
        members = []
        for connector, width, height, rate, variable, interlaced, underscanning in logical_members:
            mode = _matching_mode(modes[connector], width, height, rate, variable, interlaced)
            if mode is None:
                return 'unmatched', None
            if kwin and not layout_changed:
                # Mutter advertises and validates these scales as float32.
                scale, = struct.unpack('f', struct.pack('f', scale))
                if scale not in mode[5]:
                    return 'unmatched', None
            mode_id = mode[0]
            members.append((connector, mode_id,
                            {'underscanning': GLib.Variant('b', True)} if underscanning else {}))
        arguments.append((x, y, scale, transform, primary, members))
        desired.add((x, y, round(scale, 4), transform, primary,
                     frozenset((connector, mode_id) for connector, mode_id, _ in members)))
    current = {(x, y, round(scale, 4), transform, primary,
                frozenset((spec[0], current_modes.get(spec[0])) for spec in specs))
               for x, y, scale, transform, primary, specs, _properties in current_logical}
    if desired == current and not layout_changed:
        return 'unchanged', None
    return 'applied', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})',
                                   (serial, PERSISTENT_METHOD, arguments, apply_properties))


class ChildDisplay:
    """Apply one selected child's saved layout; newer selections supersede older.

    Mutter can leave a shown window sized for the new screen but placed for the
    old one. The station window is therefore hidden while its layout changes and
    shown again afterwards, so GNOME Kiosk places it as on a fresh start.
    """

    def __init__(self, broker_call, window):
        self._broker_call = broker_call
        self._window = window
        self._revision = 0

    def select(self, target_uid):
        self._revision += 1
        revision = self._revision
        self._broker_call('GetChildMonitorsConfig', GLib.Variant('(u)', (target_uid,)), '(s)',
                          lambda connection, result: self._saved(connection, result, revision))

    def _report(self, outcome, error=None):
        if error is None:
            LOG.info('kiosk.display-config', outcome=outcome, error_type='other')
        else:
            LOG.warning('kiosk.display-config', outcome=outcome, error_type=error_code(error))

    def _saved(self, connection, result, revision):
        if revision != self._revision:
            return
        try:
            text, = connection.call_finish(result).unpack()
            if not text:
                self._report('absent')
                return
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            if text.lstrip().startswith('['):
                bus.call(DISPLAY_NAME, DISPLAY_PATH, DISPLAY_NAME, 'GetResources', None,
                         GLib.VariantType(RESOURCES_SIGNATURE), Gio.DBusCallFlags.NONE, TIMEOUT_MS,
                         None, lambda bus, result: self._resources(bus, result, text, revision))
            else:
                self._get_state(bus, text, revision)
        except Exception as error:
            self._report('failed', error)

    def _resources(self, bus, result, text, revision):
        if revision != self._revision:
            return
        try:
            self._get_state(bus, text, revision, bus.call_finish(result).unpack())
        except Exception as error:
            self._report('failed', error)

    def _get_state(self, bus, text, revision, resources=None):
        bus.call(DISPLAY_NAME, DISPLAY_PATH, DISPLAY_NAME, 'GetCurrentState', None,
                 GLib.VariantType(STATE_SIGNATURE), Gio.DBusCallFlags.NONE, TIMEOUT_MS, None,
                 lambda bus, result: self._state(bus, result, text, revision, resources))

    def _state(self, bus, result, text, revision, resources=None):
        if revision != self._revision:
            return
        try:
            outcome, arguments = plan(text, bus.call_finish(result).unpack(), resources)
            if arguments is None:
                self._report(outcome)
                return
            self._window.set_visible(False)
            bus.call(DISPLAY_NAME, DISPLAY_PATH, DISPLAY_NAME, 'ApplyMonitorsConfig', arguments,
                     None, Gio.DBusCallFlags.NONE, TIMEOUT_MS, None, self._applied)
        except Exception as error:
            self._report('failed', error)

    def _applied(self, bus, result):
        self._window.present()
        # A dialog left open loses its parent while the window is hidden; show it
        # again so it is attached on top of the window.
        for window in Gtk.Window.get_toplevels():
            if window is not self._window and window.get_visible():
                window.set_visible(False)
                window.present()
        try:
            bus.call_finish(result)
        except Exception as error:
            self._report('failed', error)
        else:
            self._report('applied')
