import json
import os
import struct
from types import SimpleNamespace

import pytest
from gi.repository import Gio, GLib

from oh_no_parent_control.display_config import MAX_MONITORS_CONFIG_BYTES, read_monitors_config
from oh_no_parent_control_kiosk import display_config
from oh_no_parent_control_kiosk.display_config import plan, primary_monitor

SPEC = ('DP-1', 'GSM', 'LG', '0x01')
SAVED = """<monitors version="2">
  <configuration>
    <logicalmonitor><x>0</x><y>0</y><scale>1</scale><primary>yes</primary>
      <monitor><monitorspec><connector>HDMI-1</connector><vendor>X</vendor>
        <product>Y</product><serial>Z</serial></monitorspec>
        <mode><width>800</width><height>600</height><rate>60.000</rate></mode></monitor>
    </logicalmonitor>
  </configuration>
  <configuration>
    <layoutmode>logical</layoutmode>
    <logicalmonitor><x>0</x><y>0</y><scale>1.25</scale><primary>yes</primary>
      <monitor><monitorspec><connector>DP-1</connector><vendor>GSM</vendor>
        <product>LG</product><serial>0x01</serial></monitorspec>
        <mode><width>2560</width><height>1440</height><rate>59.951</rate></mode></monitor>
    </logicalmonitor>
  </configuration>
</monitors>"""


def state(mode_id, scale, layout_mode=1):
    modes = [('1920x1080@60', 1920, 1080, 60.0, 1.0, [1.0, 1.25], {'is-current': mode_id == '1920x1080@60'}),
             ('2560x1440@59.951', 2560, 1440, 59.95100021, 1.0, [1.0, 1.25],
              {'is-current': mode_id == '2560x1440@59.951'})]
    return (7, [(SPEC, modes, {})], [(0, 0, scale, 0, True, [SPEC], {})],
            {'layout-mode': layout_mode, 'supports-changing-layout-mode': True})


def test_matching_screen_is_left_alone_and_different_screen_gets_saved_mode_and_scale():
    assert plan(SAVED, state('2560x1440@59.951', 1.25)) == ('unchanged', None)
    outcome, arguments = plan(SAVED, state('1920x1080@60', 1.0))
    assert outcome == 'applied'
    assert arguments.unpack() == (7, 2, [(0, 0, 1.25, 0, True, [('DP-1', '2560x1440@59.951', {})])], {'layout-mode': 1})
    outcome, arguments = plan(SAVED, state('2560x1440@59.951', 1.25, layout_mode=2))
    assert outcome == 'applied' and arguments.unpack()[3] == {'layout-mode': 1}


def test_saved_copy_in_the_current_layout_mode_is_preferred():
    logical = SAVED.split('<configuration>')[2].split('</configuration>')[0]
    physical = logical.replace('logical</layoutmode>', 'physical</layoutmode>')
    for first, second in ((logical, physical), (physical, logical)):
        text = (f'<monitors version="2"><configuration>{first}</configuration>'
                f'<configuration>{second}</configuration></monitors>')
        for layout_mode in (1, 2):
            assert plan(text, state('2560x1440@59.951', 1.25, layout_mode)) == ('unchanged', None)


def test_layout_for_other_monitors_or_unavailable_mode_is_not_applied():
    other = (7, [(('eDP-1', 'A', 'B', 'C'), [], {})], [], {})
    assert plan(SAVED, other) == ('unmatched', None)
    assert plan(SAVED.replace('59.951', '144.000'), state('1920x1080@60', 1.0)) == ('unmatched', None)
    assert plan('<monitors version="1"/>', state('1920x1080@60', 1.0)) == ('unmatched', None)


VIRTUAL = ('Virtual-1', '', '', '')
INTERNAL = ('eDP-1', 'LGD', 'Internal panel', '')
KWIN = json.dumps([
    {'name': 'outputs', 'data': [
        {'connectorName': 'DP-1', 'edidIdentifier': 'GSM 123 456 1 2025 0',
         'edidHash': '900150983cd24fb0d6963f7d28e17f72', 'scale': 1.25, 'transform': 'Rotated90',
         'mode': {'width': 2560, 'height': 1440, 'refreshRate': 59951, 'flags': 1}},
        {'connectorName': 'Virtual-1', 'scale': 1,
         'mode': {'width': 1280, 'height': 800, 'refreshRate': 60000}},
        {'connectorName': 'eDP-1'},
    ]},
    {'name': 'setups', 'data': [
        {'lidClosed': False, 'outputs': [
            {'outputIndex': 0, 'enabled': True, 'position': {'x': 1280, 'y': 0}, 'priority': 0},
            {'outputIndex': 1, 'enabled': True, 'position': {'x': 0, 'y': 0}, 'priority': 1},
            {'outputIndex': 2, 'enabled': False, 'position': {'x': 0, 'y': 0}, 'priority': 2},
        ]},
    ]},
])


def plasma_state(mode_id, scale, *, matches):
    serial, monitors, current, properties = state(mode_id, scale)
    monitors.extend([(VIRTUAL, [('1280x800@60', 1280, 800, 60.0, 1.0, [1.0], {'is-current': True})], {}),
                     (INTERNAL, [('1366x768@60', 1366, 768, 60.0, 1.0, [1.0], {'is-current': not matches})], {})])
    if matches:
        current = [(0, 0, 1.0, 0, False, [VIRTUAL], {}), (1280, 0, scale, 1, True, [SPEC], {})]
    else:
        current.extend([(1920, 0, 1.0, 0, False, [VIRTUAL], {}), (3200, 0, 1.0, 0, False, [INTERNAL], {})])
    return serial, monitors, current, properties


def resources(edid=b'abc', serial=7):
    return (serial, [], [(0, 0, 0, [], 'DP-1', [], [], {'edid': edid}),
                         (1, 0, -1, [], 'eDP-1', [], [], {})], [], 0, 0)


def test_plasma_layout_maps_mode_scale_position_priority_and_disabled_output():
    outcome, arguments = plan(KWIN, plasma_state('1920x1080@60', 1.0, matches=False), resources())
    assert outcome == 'applied'
    assert arguments.unpack() == (7, 2, [(0, 0, 1.0, 0, False, [('Virtual-1', '1280x800@60', {})]),
                                          (1280, 0, 1.25, 1, True, [('DP-1', '2560x1440@59.951', {})])],
                                  {'layout-mode': 1})
    assert plan(KWIN, plasma_state('2560x1440@59.951', 1.25, matches=True), resources()) == ('unchanged', None)


# KWin 6.8 saves the kernel's timings, here 2560x1440 with reduced blanking.
TIMINGS = {'clock': 241500, 'hdisplay': 2560, 'hsyncStart': 2608, 'hsyncEnd': 2640, 'htotal': 2720, 'hskew': 0,
           'vdisplay': 1440, 'vsyncStart': 1443, 'vsyncEnd': 1448, 'vtotal': 1481, 'vscan': 0, 'flags': 9}


def kwin_with_mode(**mode):
    output_section, setup_section = json.loads(KWIN)
    output_section['data'][0]['mode'] = {'flags': 1, **mode}
    return json.dumps([output_section, setup_section])


def test_plasma_layout_reads_timings_and_basic_modes_like_the_flat_form():
    current = plasma_state('1920x1080@60', 1.0, matches=False)
    _, flat = plan(KWIN, current, resources())
    for mode in ({'cvt': TIMINGS}, {'basic': {'width': 2560, 'height': 1440, 'refreshRate': 59951}}):
        outcome, arguments = plan(kwin_with_mode(**mode), current, resources())
        assert outcome == 'applied' and arguments.unpack() == flat.unpack()


def test_plasma_timings_select_the_mode_with_the_rate_mutter_calculates():
    current = plasma_state('1920x1080@60', 1.0, matches=False)
    for clock, htotal, vtotal, vscan, label in ((148352, 2200, 1125, 0, '59.940'), (217140, 2592, 1117, 0, '74.998'),
                                                (148352, 2200, 1125, 2, '29.970')):
        # Mutter divides in double precision and reports the result as float32.
        rate, = struct.unpack('f', struct.pack('f', clock * 1000 / (htotal * vtotal * max(vscan, 1))))
        assert f'{rate:.3f}' == label
        current[1][0][1].append((f'1920x1080@{label}', 1920, 1080, rate, 1.0, [1.0, 1.25], {}))
        timings = {**TIMINGS, 'hdisplay': 1920, 'vdisplay': 1080, 'clock': clock, 'htotal': htotal,
                   'vtotal': vtotal, 'vscan': vscan}
        outcome, arguments = plan(kwin_with_mode(cvt=timings), current, resources())
        assert outcome == 'applied'
        assert arguments.unpack()[2][1][5] == [('DP-1', f'1920x1080@{label}', {})]


def test_plasma_layout_rejects_wrong_edid_changed_outputs_and_invalid_setup():
    current = plasma_state('1920x1080@60', 1.0, matches=False)
    assert plan(KWIN, current, resources(edid=b'other monitor')) == ('unmatched', None)
    assert plan(KWIN, current, resources(serial=6)) == ('unmatched', None)
    assert plan(KWIN.replace('59951', '144000'), current, resources()) == ('unmatched', None)
    assert plan(KWIN.replace('"scale": 1.25', '"scale": 1.5'), current, resources()) == ('unmatched', None)
    assert plan(KWIN.replace('"outputIndex": 1', '"outputIndex": -1'), current, resources()) == ('unmatched', None)
    assert plan('[invalid JSON]', current, resources()) == ('unmatched', None)
    # A zero total has no rate. Mutter's releases disagree on interlaced and double-scan rates.
    for change in ({'vtotal': 0}, {'flags': 9 | 0x10}, {'flags': 9 | 0x20}):
        unusable = kwin_with_mode(cvt={**TIMINGS, **change})
        assert plan(unusable, current, resources()) == ('unmatched', None)


def test_plasma_closed_lid_layout_cannot_override_matching_open_lid_mirror():
    output_section, setup_section = json.loads(KWIN)
    external, _, panel = output_section['data']
    external['uuid'] = '12345678-1234-5678-1234-567812345678'
    panel['mode'] = {'width': 1366, 'height': 768, 'refreshRate': 60000}
    output_section['data'] = [external, panel]
    external_entry = {'outputIndex': 0, 'enabled': True, 'position': {'x': 0, 'y': 0}, 'priority': 0}
    panel_entry = {'outputIndex': 1, 'enabled': False, 'position': {'x': 0, 'y': 0}, 'priority': 1}
    closed = {'lidClosed': True, 'outputs': [external_entry, panel_entry]}
    opened = {'lidClosed': False, 'outputs': [
        external_entry, {**panel_entry, 'enabled': True, 'replicationSource': external['uuid']},
    ]}
    serial, monitors, current, properties = plasma_state('1920x1080@60', 1.0, matches=False)
    laptop = (serial, [monitors[0], monitors[2]], [current[0], current[2]], properties)
    setup_section['data'] = [{'lidClosed': False, 'outputs': [external_entry]}, closed,
                             {**closed, 'lidClosed': False}]
    assert plan(json.dumps([output_section, setup_section]), laptop, resources())[0] == 'applied'
    setup_section['data'][-1] = opened
    assert plan(json.dumps([output_section, setup_section]), laptop, resources()) == ('unmatched', None)


def test_primary_monitor_is_the_gtk_monitor_of_gnomes_primary_display(monkeypatch):
    laptop, external = (SimpleNamespace(get_connector=lambda name=name: name) for name in ('eDP-1', 'DP-1'))
    display = SimpleNamespace(get_monitors=lambda: [laptop, external])
    current = (7, [], [(0, 0, 2.0, 0, False, [('eDP-1', 'A', 'B', 'C')], {}),
                       (1728, 0, 1.0, 0, True, [SPEC], {})], {})
    bus = SimpleNamespace(call_sync=lambda *_args: SimpleNamespace(unpack=lambda: current))
    monkeypatch.setattr(display_config.Gio, 'bus_get_sync', lambda *_args: bus)
    assert primary_monitor(display) is external

    def unavailable(*_args):
        raise GLib.Error('DisplayConfig unavailable')
    monkeypatch.setattr(display_config.Gio, 'bus_get_sync', unavailable)
    assert primary_monitor(display) is None


def test_overlay_lets_compositor_place_fullscreen_without_mutter(monkeypatch):
    from unittest.mock import Mock

    from oh_no_parent_control_kiosk.main import RequestWindow

    def missing_mutter(*_args):
        raise GLib.Error.new_literal(Gio.dbus_error_quark(), 'No Mutter DisplayConfig service',
                                     Gio.DBusError.NAME_HAS_NO_OWNER)

    bus = SimpleNamespace(call_sync=missing_mutter)
    monkeypatch.setattr(display_config.Gio, 'bus_get_sync', lambda *_args: bus)
    window = Mock(_child_overlay=True)
    # A Wayland desktop such as Plasma has no Mutter service. GTK asks the
    # compositor to choose the fullscreen output even with multiple monitors.
    window.get_display.return_value.get_monitors.return_value = [Mock(), Mock()]
    RequestWindow._fullscreen(window)
    window.fullscreen.assert_called_once_with()
    window.fullscreen_on_monitor.assert_not_called()


def make_home(tmp_path):
    (tmp_path / '.config').mkdir()
    return SimpleNamespace(pw_dir=str(tmp_path))


def test_reader_returns_owned_child_file_and_empty_when_absent(tmp_path):
    account = make_home(tmp_path)
    lookup = lambda _uid: account
    uid = os.getuid()
    assert read_monitors_config(uid, lookup) == ''
    (tmp_path / '.config/monitors.xml').write_text(SAVED, encoding='utf-8')
    assert read_monitors_config(uid, lookup) == SAVED
    assert read_monitors_config(uid, lookup, plasma=True) == ''
    (tmp_path / '.config/kwinoutputconfig.json').write_text(KWIN, encoding='utf-8')
    assert read_monitors_config(uid, lookup, plasma=True) == KWIN
    assert read_monitors_config(uid, lookup) == SAVED
    with pytest.raises(PermissionError):
        read_monitors_config(uid + 1, lookup)


def test_reader_refuses_links_and_oversized_files(tmp_path):
    account = make_home(tmp_path)
    lookup = lambda _uid: account
    secret = tmp_path / 'secret'
    secret.write_text('private', encoding='utf-8')
    (tmp_path / '.config/monitors.xml').symlink_to(secret)
    with pytest.raises(OSError):
        read_monitors_config(os.getuid(), lookup)
    (tmp_path / '.config/monitors.xml').unlink()
    (tmp_path / '.config/kwinoutputconfig.json').write_bytes(b' ' * (MAX_MONITORS_CONFIG_BYTES + 1))
    with pytest.raises(ValueError):
        read_monitors_config(os.getuid(), lookup, plasma=True)
    (tmp_path / '.config/kwinoutputconfig.json').unlink()
    (tmp_path / '.config').rmdir()
    (tmp_path / '.config').symlink_to(tmp_path)
    with pytest.raises(OSError):
        read_monitors_config(os.getuid(), lookup)
