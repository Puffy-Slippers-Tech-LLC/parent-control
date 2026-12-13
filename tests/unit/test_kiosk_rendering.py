import ast
import inspect
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


from tests.support.paths import ROOT
from tests.support.objects import bind_methods
from common.oh_no_parent_control_ui import messages as m
KIOSK_MAIN = ROOT / "kiosk/oh_no_parent_control_kiosk/main.py"
KIOSK_CONTENT = ROOT / "kiosk/oh_no_parent_control_kiosk/request_content.py"


def test_software_renderer_respects_devices_and_explicit_choice():
    import os
    from common.oh_no_parent_control_ui.rendering import configure_renderer

    with patch.object(os, "environ", {}), patch.object(
            Path, "glob", return_value=[Path("/dev/dri/renderD128")]):
        configure_renderer()
        assert "GSK_RENDERER" not in os.environ
        os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
        configure_renderer()
        assert os.environ["GSK_RENDERER"] == "cairo"
    with patch.object(os, "environ", {}), patch.object(Path, "glob", return_value=[]):
        configure_renderer()
        assert os.environ["GSK_RENDERER"] == "cairo"
        os.environ["GSK_RENDERER"] = "gl"
        configure_renderer()
        assert os.environ["GSK_RENDERER"] == "gl"


def test_packaged_lava_cache_preserves_native_artwork_pixels(tmp_path, monkeypatch):
    import gi
    gi.require_version('Gdk', '4.0')
    from gi.repository import Gdk, Gio
    from oh_no_parent_control_kiosk import lava_artwork

    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    source = KIOSK_MAIN.with_name('kiosk-background-still.png')
    width, height, pixels = lava_artwork.read_png(source.read_bytes())
    original = Gdk.Texture.new_from_file(Gio.File.new_for_path(str(source)))
    downloader = Gdk.TextureDownloader.new(original)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    native, stride = downloader.download_bytes()
    native = native.get_data()
    assert (width, height) == (original.get_width(), original.get_height())
    assert pixels == b''.join(native[y * stride:y * stride + width * 4]
                              for y in range(height))
    expected = lava_artwork.treatments(width, height, native, stride)
    cache = tmp_path / 'lava-heat.bin'
    lava_artwork.build(source, cache)
    assert lava_artwork.load(cache, source, width, height) == expected
    # Both alpha masks and all unselected transparent pixels are unchanged.
    cool, hot, selected = expected
    assert cool[3::4] == hot[3::4]
    assert selected == sum(value != 0 for value in cool[3::4])
    assert len(cache.read_bytes()) < len(cool) // 4


def test_lava_cache_rejects_stale_and_overlong_payloads(tmp_path):
    import hashlib
    import pytest
    import zlib
    from oh_no_parent_control_kiosk import lava_artwork as art

    source = tmp_path / 'source.png'
    source.write_bytes(b'artwork')
    width, height = 4, 4
    left, top, right, bottom = art.crop(width, height)
    size = (right - left) * (bottom - top) * 8
    header = art.HEADER.pack(art.MAGIC, hashlib.sha256(b'artwork').digest(),
                             width, height, 1)
    cache = tmp_path / 'lava-heat.bin'
    for payload in (b'x' * (size - 1), b'x' * (size + 1)):
        cache.write_bytes(header + zlib.compress(payload))
        with pytest.raises(ValueError):
            art.load(cache, source, width, height)
    cache.write_bytes(header + zlib.compress(b'x' * size) + b'trailing')
    with pytest.raises(ValueError):
        art.load(cache, source, width, height)
    cache.write_bytes(header + zlib.compress(b'x' * size))
    source.write_bytes(b'changed')
    with pytest.raises(ValueError):
        art.load(cache, source, width, height)


def test_lava_build_refuses_unsupported_png_transparency_and_color():
    import struct
    import zlib
    import pytest
    from oh_no_parent_control_kiosk import lava_artwork as art

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
    for kind, data in ((b'tRNS', b'\x00' * 6), (b'cICP', b'\x01\x0d\x00\x01')):
        with pytest.raises(ValueError, match='unsupported artwork color profile'):
            art.read_png(header + chunk(kind, data) + chunk(b'IEND', b''))


def test_lava_treatments_keep_rounding_transparency_and_padded_stride():
    from oh_no_parent_control_kiosk import lava_artwork as art
    pixels = bytearray(4 * 20)
    pixels[4:8] = bytes((200, 140, 10, 128))
    cool, hot, selected = art.treatments(4, 4, pixels, 20)
    assert selected == 1
    assert cool == bytes((170, 77, 5, 115)) + bytes(len(cool) - 4)
    assert hot == bytes((228, 224, 13, 115)) + bytes(len(hot) - 4)


def test_startup_timing_requires_settled_unblocked_request_and_actual_presentation():
    from unittest.mock import Mock
    from oh_no_parent_control_kiosk import main

    clock = Mock()
    clock.get_frame_counter.return_value = 123
    content = SimpleNamespace(_accounts_loaded=True, _approvers_loaded=True,
                              _screen_time_limit_enabled=False)
    window = SimpleNamespace(
        _startup_frame=None, _startup_clock=clock, _startup_clock_handler=42,
        _startup=Mock(),
        _language_ready=True, _language_dialog=None,
        _whats_new=SimpleNamespace(_modal_blocked=lambda: False),
        _request_content=content, _estimate_debounce_id=0, _estimate_in_flight=False,
        _stack=SimpleNamespace(get_visible_child_name=lambda: 'request',
                               get_transition_running=lambda: False),
    )
    with patch.object(main, '_log_timing') as timing:
        window._whats_new._modal_blocked = lambda: True
        main.RequestWindow._startup_painted(window, clock)
        assert window._startup_frame is None
        window._whats_new._modal_blocked = lambda: False
        window._stack.get_visible_child_name = lambda: 'result'
        main.RequestWindow._startup_painted(window, clock)
        assert window._startup_frame is None
        window._stack.get_visible_child_name = lambda: 'request'
        window._startup.get_child_revealed.return_value = False
        main.RequestWindow._startup_painted(window, clock)
        assert window._startup_frame is None
        window._startup.get_child_revealed.return_value = True
        main.RequestWindow._startup_painted(window, clock)
        assert window._startup_frame[0] == 123
        timing.assert_called_once_with('form-painted')
    clock.get_timings.return_value.get_complete.return_value = True
    clock.get_timings.return_value.get_presentation_time.return_value = 1_123_000
    with patch.object(main, 'LOG') as logger, patch.object(main, 'PROCESS_STARTED_NS', 1_000_000_000):
        main.RequestWindow._startup_painted(window, clock)
        logger.info.assert_called_once_with('kiosk.timing', stage='form-presented', elapsed_ms=123)
    clock.disconnect.assert_called_once_with(42)
    assert window._startup_clock_handler == 0
    assert window._startup_presented_ns == 1_123_000_000


def test_startup_witness_returns_only_current_single_window_and_refuses_other_methods():
    from unittest.mock import Mock
    from oh_no_parent_control_kiosk import main

    class Window:
        _startup_frame = (123, 2_000_000_000)
        _startup_presented_ns = 2_010_000_000

    application = SimpleNamespace(get_windows=lambda: [Window()])
    invocation = Mock()
    with patch.object(main, 'RequestWindow', Window), patch.object(main, 'PROCESS_STARTED_NS', 1_000_000_000):
        main.Application._startup_timing_reply(application, invocation)
        assert invocation.return_value.call_args.args[0].unpack() == (
            1_000_000_000, 2_000_000_000, 2_010_000_000)
        application.get_windows = lambda: [Window(), Window()]
        main.Application._startup_timing_reply(application, invocation)
        assert invocation.return_value.call_args.args[0].unpack() == (1_000_000_000, 0, 0)
        invocation.reset_mock()
        main.Application._startup_timing_call(application, None, None, None, None,
                                              'SetStartupTimings', None, invocation)
        invocation.return_value.assert_not_called()
        invocation.return_dbus_error.assert_called_once()


def test_startup_witness_waits_for_same_user_and_bounds_pending_credentials():
    from unittest.mock import Mock
    from oh_no_parent_control_kiosk import main

    authorized = []
    application = SimpleNamespace(_timing_registration=1, _timing_pending={},
        _application_ui=SimpleNamespace(_authorize=lambda _bus, _sender, _cancel, done:
                                         authorized.append(done)),
        _startup_timing_reply=Mock())
    invocation = Mock()
    main.Application._startup_timing_call(application, None, ':1.1', None, None,
                                          'GetStartupTimings', None, invocation)
    application._startup_timing_reply.assert_not_called()
    authorized.pop()(ValueError())
    invocation.return_dbus_error.assert_called_once()
    assert not application._timing_pending
    main.Application._startup_timing_call(application, None, ':1.1', None, None,
                                          'GetStartupTimings', None, invocation)
    application._timing_pending.clear()  # Teardown consumes tokens before cancellation.
    authorized.pop()(None)
    application._startup_timing_reply.assert_not_called()
    main.Application._startup_timing_call(application, None, ':1.1', None, None,
                                          'GetStartupTimings', None, invocation)
    authorized.pop()(None)
    application._startup_timing_reply.assert_called_once_with(invocation)
    application._timing_pending = {number: invocation for number in range(32)}
    main.Application._startup_timing_call(application, None, ':1.1', None, None,
                                          'GetStartupTimings', None, invocation)
    assert not authorized


def test_approved_hint_gives_each_card_state_its_wording_with_and_without_game_time():
    from oh_no_parent_control_kiosk.request_content import ApprovedCard, approved_hint

    running, paused = ApprovedCard("running", "pause", "save"), ApprovedCard("paused", "use-saved")
    deadline = ApprovedCard("running", "pause", "explain")
    lock = str(m.SCREEN_LOCKS_WHEN_GAME_TIME_ENDS)
    pause_hint = m.KIOSK_PAUSE_TIMER_HINT
    daily_hint = m.KIOSK_DAILY_ALLOWANCE_HINT
    start_hint = m.KIOSK_START_TIMER_HINT
    # (card, daily allowance left, overlay, hint, hint while game time is left)
    rows = (
        (running, 0, False, pause_hint, f"{lock} {pause_hint}"),
        (ApprovedCard("running", "pause", "sign-out"), 60, True,
         pause_hint, f"{lock} {pause_hint}"),
        (paused, 60, False, daily_hint, f"{daily_hint} {lock}"),
        (paused, 60, True, daily_hint, f"{daily_hint} {lock}"),
        (paused, 0, False, start_hint, f"{start_hint} {lock}"),
        (paused, 0, True, m.ADD_SAVED_TIME_TO_TIMER, f"{m.ADD_SAVED_TIME_TO_TIMER} {lock}"),
        (deadline, 60, False, None, m.SCREEN_LOCKS_WHEN_GAME_TIME_ENDS),
        (deadline, 0, True, None, m.SCREEN_LOCKS_WHEN_GAME_TIME_ENDS),
        (ApprovedCard(None, "request-more"), 0, False, None, None),
    )
    for card, daily, overlay, *hints in rows:
        for game_time, hint in zip((0, 300), hints):
            assert approved_hint(card, daily=daily, overlay=overlay, game_time=game_time,
                                 game_open=False) == hint, (card, daily, overlay, game_time)
        # A game still open behind the lock comes only after game time ends.
        assert approved_hint(card, daily=daily, overlay=overlay, game_time=0,
                             game_open=True) is m.GAME_STILL_OPEN_HINT
    assert approved_hint(None, daily=60, overlay=False, game_time=300, game_open=False) is None


class KioskRenderingTests(unittest.TestCase):
    def test_reminder_preferences_activation_is_explicit_and_consumed_once(self):
        from oh_no_parent_control_kiosk import main

        class Window:
            def __init__(self):
                self.tabs = []

            def present(self):
                pass

            def _show_preferences(self, *, tab):
                self.tabs.append(tab)

        for overlay in (False, True):
            with self.subTest(overlay=overlay):
                window = Window()
                application = SimpleNamespace(
                    _report_error=None, _preferences_requested=False,
                    _preview=False, _child_overlay=overlay, _css_provider=object(),
                    get_windows=lambda: [window],
                )
                bind_methods(application, main.Application, (
                    'do_activate', 'do_command_line', '_preferences_activated'))

                def emit(signal):
                    self.assertEqual(signal, "activate")
                    application.do_activate()

                application.emit = emit
                with patch.object(main, 'RequestWindow', Window):
                    ordinary = SimpleNamespace(get_arguments=lambda: ['request'])
                    application.do_command_line(ordinary)
                    self.assertEqual(window.tabs, [])

                    preferences = SimpleNamespace(
                        get_arguments=lambda: ['request', '--preferences'])
                    application.do_command_line(preferences)
                    self.assertEqual(window.tabs, ['reminders'])
                    application.do_command_line(ordinary)
                    self.assertEqual(window.tabs, ['reminders'])

                    application._preferences_activated()
                    self.assertEqual(window.tabs, ['reminders', 'reminders'])
                    application.do_activate()
                    self.assertEqual(window.tabs, ['reminders', 'reminders'])

    def test_language_startup_read_does_not_repeat_after_setup(self):
        from oh_no_parent_control_kiosk import main

        for overlay in (False, True):
            for saved in ('', 'en'):
                with self.subTest(overlay=overlay, saved=saved):
                    callbacks, dialogs, applied, ready = [], [], [], []
                    window = SimpleNamespace(
                        _child_overlay=overlay, _preview=False,
                        _language_target_uid=1001, _language_revision=0,
                        _language_loading=False, _language_requested=False,
                        _estimate_closed=False, _own_language=None,
                        _language_load_failed=False,
                        _startup=Mock(get_reveal_child=Mock(return_value=True)),
                        _stack=SimpleNamespace(set_sensitive=lambda *_: None),
                        _language_readiness=object(),
                        _whats_new=SimpleNamespace(try_auto=lambda: None),
                        _warm_authentication=lambda: None,
                        _apply_language=lambda language: applied.append(language) or True,
                        _open_language_dialog=lambda: dialogs.append(True),
                        _bus_call=lambda *args: callbacks.append(args[-1]),
                    )
                    bind_methods(window, main.RequestWindow, (
                        '_load_language', '_language_done', '_language_loaded',
                        '_language_saved', '_language_cancelled'))
                    with patch.object(main, 'set_automation_id',
                                      side_effect=lambda _, value: ready.append(value)), \
                         patch.object(main.GLib, 'idle_add', return_value=1):
                        # Account discovery can finish before the constructor's
                        # queued startup read. Deliver its first language reply.
                        window._load_language()
                        values = (saved,) if overlay else (saved, 'en_US.UTF-8')
                        reply = SimpleNamespace(unpack=lambda: values)
                        callbacks.pop()(SimpleNamespace(call_finish=lambda _: reply), None)
                        self.assertEqual(len(dialogs), 0 if saved else 1)

                        # The queued read must not capture an unset preference
                        # and deliver it after the chooser saves a language.
                        window._load_language()
                        if not saved:
                            window._language_saved('de')
                        while callbacks:
                            callbacks.pop()(SimpleNamespace(call_finish=lambda _: reply), None)
                        window._load_language()
                        self.assertEqual(callbacks, [])
                        self.assertEqual(len(dialogs), 0 if saved else 1)
                        self.assertEqual(window._own_language, saved or 'de')
                        self.assertEqual(ready[-1], 'kiosk-language-ready')

                        # A deliberate Preferences action still refreshes it.
                        window._language_requested = True
                        window._load_language()
                        self.assertEqual(len(callbacks), 1)

    def test_request_viewports_are_scoped_to_their_surface(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn('f"kiosk-{automation_namespace}-viewport"', source)
        self.assertIn('self._request_content, "request"', source)
        self.assertIn('self._result_view, "result"', source)

    def test_snowflake_field_uses_120_percent_of_its_previous_count(self):
        from oh_no_parent_control_kiosk.snowflakes import (
            COUNT_MULTIPLIER,
            SnowflakeField,
        )

        width, height = 1920, 1080
        artwork = (0, 0, width, height)
        field = SnowflakeField()
        field.configure(width, height, artwork)

        self.assertEqual(COUNT_MULTIPLIER, 1.2)
        self.assertEqual(len(field._flakes), 59)

    def test_custom_duration_caption_has_display_only_pointer_spacing(self):
        source = KIOSK_CONTENT.read_text(encoding="utf-8")

        self.assertIn(
            'display_label = " " + label if seconds is None else label',
            source,
        )
        self.assertIn('label=display_label, hexpand=True', source)
        self.assertIn("button, m.REQUEST_LABEL_S % {'label': label}", source)
        self.assertEqual(m.REQUEST_LABEL_S % {'label': 'Custom value'}, 'Request Custom value')

    def test_request_surfaces_only_connect_flash_triggered_audio(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

        self.assertNotIn("BackgroundMusic", source)
        self.assertNotIn("soundtrack", source)
        self.assertNotIn("Gearbox_Waltz", makefile)
        self.assertFalse((ROOT / "data/Gearbox_Waltz.mp3").exists())
        self.assertIn("self._thunder = LightningAudio()", source)
        self.assertIn("self._background.set_lightning_audio(self._thunder.play)", source)
        self.assertIn("self._apply_mute(True)", source)
        self.assertIn("self._thunder.close()", source)
        self.assertIn("self._thunder.fade_out(SUCCESS_LOGOUT_DELAY_MS)", source)
        self.assertIn("self._thunder.cancel_fade()", source)

    def test_kiosk_has_a_sound_and_lightning_toggle_left_of_the_menu(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn("self._mute_icon = PixelIcon(SPEAKER, display_size=28, label=\"\")", source)
        self.assertIn("menu_icon = PixelIcon(MENU, display_size=31, label=\"\")", source)
        self.assertIn(
            'armor_kind="hud", tooltip_text=m.MUTE_SOUND_AND_LIGHTNING', source,
        )
        self.assertIn('self._mute_button.connect("clicked", self._toggle_mute)', source)
        self.assertIn('self._thunder.set_muted(muted)', source)
        self.assertIn('self._background.set_lightning_enabled(not muted)', source)
        self.assertIn('def set_lightning_enabled(self, enabled):', source)
        self.assertIn('if not self._lightning_enabled:', source)
        self.assertIn('self._lightning_bolts.clear()', source)
        self.assertIn("SPEAKER_MUTED if muted else SPEAKER", source)
        self.assertNotIn("audio-volume-high-symbolic", source)
        self.assertNotIn("audio-volume-muted-symbolic", source)
        self.assertLess(
            source.index("top_controls.append(self._mute_button)"),
            source.index("top_controls.append(menu_button)"),
        )

    def test_muted_gateway_clears_and_suppresses_lightning(self):
        from oh_no_parent_control_kiosk.main import GatewayBackground

        redraws = []
        background = SimpleNamespace(
            _lightning_enabled=True,
            _lightning_bolts=[{"starts_at": 0.0}],
            _next_lightning_burst_at=42.0,
            queue_draw=lambda: redraws.append(True),
        )

        GatewayBackground.set_lightning_enabled(background, False)

        self.assertFalse(background._lightning_enabled)
        self.assertEqual(background._lightning_bolts, [])
        self.assertEqual(background._next_lightning_burst_at, 0.0)
        self.assertEqual(redraws, [True])
        # The muted path returns before it asks GTK for a drawing context.
        GatewayBackground._append_gateway_energy(background, None, 800, 600, 1.0)

    def test_child_overlay_reuses_the_fullscreen_kiosk_gui(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")
        content = KIOSK_CONTENT.read_text(encoding="utf-8")
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )

        self.assertNotIn("OVERLAY_SCALE", source)
        self.assertNotIn("class OverlayViewport", source)
        self.assertIn('parser.add_argument(\n        "--child-overlay"', source)
        self.assertIn("lock_child_selector=self._child_overlay", source)
        self.assertIn(
            '"com.puffyslippers.OhNoParentControl.ChildRequest"', source,
        )
        self.assertIn('self._bus_call("GetOwnAccount"', source)
        self.assertIn('"RequestOwnAccess"', source)
        self.assertIn('CHILD_SUCCESS_COPY = m.TIME_GRANTED_CLOSE', source)
        self.assertIn('CHILD_SUCCESS_TITLE = m.TIME_GRANTED', source)
        self.assertEqual(m.TIME_GRANTED_CLOSE.source, 'Time granted, Close')
        self.assertEqual(m.TIME_GRANTED.source, 'Time granted')
        self.assertIn("self._show_child_success()", source)
        self.assertIn("SUCCESS_LOGOUT_DELAY_MS = 3_000", source)
        self.assertIn("SUCCESS_COUNTDOWN_SECONDS = SUCCESS_LOGOUT_DELAY_MS // 1_000", source)
        self.assertIn("m.COUNTDOWN_ACTION % {'action': self._success_action_label, 'count': remaining}", source)
        self.assertEqual(m.COUNTDOWN_ACTION % {'action': m.TIME_GRANTED_CLOSE, 'count': 3},
                         'Time granted, Close (3)')
        self.assertIn("self._tick_success_countdown", source)
        self.assertIn("self._schedule_success_logout()", source)
        self.assertIn('LOG.info("kiosk.011")', source)
        self.assertNotIn('close_click.connect("released", self._close_overlay)', source)
        self.assertIn('self._result_action.connect("clicked", self._result_dismissed)', source)
        self.assertIn("self.close()", source)
        self.assertIn("application.quit()", source)
        self.assertIn("muted_for_surface", content)
        self.assertIn('self.add_css_class("oh-no-parent-control-window")', source)
        self.assertIn("window.oh-no-parent-control-window", css)
        self.assertIn("preview-child-overlay:", makefile)
        self.assertIn("oh_no_parent_control_kiosk.preview --child-overlay", makefile)
        self.assertIn(
            "if self._child_overlay:\n            help_item = self._hud_menu_item(m.HELP_2, HELP, identity=\"help\")",
            source,
        )
        self.assertIn('self._hud_menu_item(m.ABOUT_2, ABOUT, identity="about")', source)
        self.assertLess(
            source.index('self._hud_menu_item(m.HELP_2, HELP, identity="help")'),
            source.index('self._hud_menu_item(m.ABOUT_2, ABOUT, identity="about")'),
        )
        self.assertIn('always_show_arrow=False', source)
        self.assertIn("oh-no-parent-control-hud-button", source)
        self.assertIn("oh-no-parent-control-hud-menu", source)
        self.assertIn("popover_content.append(HudMenuStem())", source)
        self.assertIn("menu_board.append(menu_actions)", source)
        self.assertIn("menu_button.connect(\"notify::active\", self._menu_state_changed)", source)
        self.assertIn('LOG.info("kiosk.007", expanded=menu_button.get_active(), overlay=self._child_overlay)', source)
        self.assertNotIn("open-menu-symbolic", source)

    def test_result_action_matches_request_and_cancel_button_width(self):
        # Keep the runner's existing selector. The developer approved the
        # current button decoration and requires public IDs, not geometry.
        for path, widget, identity, callback in (
            (KIOSK_MAIN, "self._result_action", "kiosk-result-action",
             "self._result_dismissed"),
            (KIOSK_CONTENT, "self._request", "kiosk-request-submit",
             "self._request_use_now_clicked"),
            (KIOSK_CONTENT, "self._cancel", "kiosk-request-cancel", "on_cancel"),
        ):
            with self.subTest(identity=identity):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                calls = [node for node in ast.walk(tree)
                         if isinstance(node, ast.Call)]
                identified_widgets = [
                    ast.unparse(call.args[0])
                    for call in calls
                    if isinstance(call.func, ast.Name)
                    and call.func.id == "describe_control"
                    and call.args
                    and any(
                        keyword.arg == "automation_id"
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value == identity
                        for keyword in call.keywords
                    )
                ]
                self.assertEqual(identified_widgets, [widget])
                click_callbacks = [
                    ast.unparse(call.args[1])
                    for call in calls
                    if isinstance(call.func, ast.Attribute)
                    and call.func.attr == "connect"
                    and ast.unparse(call.func.value) == widget
                    and len(call.args) >= 2
                    and isinstance(call.args[0], ast.Constant)
                    and call.args[0].value == "clicked"
                ]
                self.assertEqual(click_callbacks, [callback])

    def test_result_title_reserves_space_for_pixel_font_ink(self):
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )

        title_rule = css.split(".oh-no-parent-control-page-title {", 1)[1]
        title_rule = title_rule.split("}", 1)[0]
        self.assertIn("min-height: 24px;", title_rule)
        self.assertIn("margin-top: 8px;", title_rule)
        self.assertIn("padding: 12px 0 3px;", title_rule)

    def test_kiosk_success_omits_redundant_child_detail(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn('self._show_result(m.REQUEST_APPROVED, "")', source)
        self.assertEqual(m.REQUEST_APPROVED.source, 'Request approved')
        self.assertNotIn("The requested access is ready for", source)
        self.assertNotIn("self._requested_label", source)

    def test_results_without_detail_use_compact_board_height(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )

        self.assertIn("if detail:", source)
        self.assertIn(
            'self._result_view.remove_css_class(\n'
            '                "oh-no-parent-control-compact-result",',
            source,
        )
        self.assertIn(
            'self._result_view.add_css_class(\n'
            '                "oh-no-parent-control-compact-result",',
            source,
        )
        compact_rule = css.split(
            ".oh-no-parent-control-secondary-page."
            "oh-no-parent-control-compact-result {",
            1,
        )[1].split("}", 1)[0]
        self.assertIn("min-height: 144px;", compact_rule)

    def test_escape_matches_the_cancel_action_when_no_auth_prompt_is_open(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn("self._cancel = self._close_overlay if self._child_overlay else self._logout", source)
        self.assertIn("escape.connect(\"key-pressed\", self._escape_pressed)", source)
        self.assertIn("Gdk.KEY_Escape", source)
        escape_source = source.split("    def _escape_pressed(", 1)[1].split("    def ", 1)[0]
        self.assertLess(escape_source.index("if self._state.in_flight"),
                        escape_source.index("self._result_dismissed()"))
        self.assertIn("def _escape_pressed(self, _controller, keyval, _keycode, _state):", source)
        self.assertIn("if self._state.in_flight:\n            return False", source)
        self.assertIn("self._cancel()\n        return True", source)

    def test_escape_dismisses_request_popups_before_it_can_cancel_the_form(self):
        from oh_no_parent_control_kiosk.main import Gdk, RequestWindow

        content = SimpleNamespace(dismiss_request_menu=Mock(side_effect=[True, False, False]),
                                  dismiss_account_choices=Mock(side_effect=[True, False]),
                                  can_cancel=lambda: True)
        window = SimpleNamespace(_request_content=content, _cancel=Mock(),
                                 _state=SimpleNamespace(in_flight=False),
                                 _child_overlay=False,
                                 _stack=SimpleNamespace(get_visible_child_name=lambda: "request"))
        assert RequestWindow._escape_pressed(window, None, Gdk.KEY_Escape, 0, 0)
        window._cancel.assert_not_called()
        assert RequestWindow._escape_pressed(window, None, Gdk.KEY_Escape, 0, 0)
        window._cancel.assert_not_called()
        assert RequestWindow._escape_pressed(window, None, Gdk.KEY_Escape, 0, 0)
        window._cancel.assert_called_once_with()

    def test_tab_keyboard_navigation_uses_the_same_tab_change_and_focus_target(self):
        from oh_no_parent_control_kiosk.request_content import Gdk, RequestContent

        tabs = {name: Mock() for name in ("request", "approved")}
        content = SimpleNamespace(_tabs=tabs, select_tab=Mock(), _active_tab=lambda: "request")
        assert RequestContent._tab_key_pressed(content, None, Gdk.KEY_Right, 0, 0)
        content.select_tab.assert_called_once_with("approved")
        tabs["approved"].grab_focus.assert_called_once_with()
        assert not RequestContent._tab_key_pressed(content, None, Gdk.KEY_Tab, 0, 0)
        assert content.select_tab.call_count == 1

    def test_screen_time_disabled_never_enables_request_submission(self):
        content = KIOSK_CONTENT.read_text(encoding="utf-8")

        self.assertIn(
            "self._controls_enabled and self._ready and\n"
            "            self._screen_time_limit_enabled is True",
            content,
        )

    def test_clean_scenery_plate_matches_source_coordinates_and_ships(self):
        import cairo
        from oh_no_parent_control_kiosk.floating_islands import SOURCE_WIDTH, SOURCE_HEIGHT

        asset = ROOT / "kiosk/oh_no_parent_control_kiosk/kiosk-background-scenery-clear.png"
        texture = cairo.ImageSurface.create_from_png(str(asset))
        self.assertEqual((texture.get_width(), texture.get_height()),
                         (SOURCE_WIDTH, SOURCE_HEIGHT))
        self.assertIn(asset.relative_to(ROOT).as_posix(),
                      (ROOT / "Makefile").read_text(encoding="utf-8"))

    def test_gateway_texture_uses_gtk_snapshot_api(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn("class GatewayBackground(Gtk.Widget):", source)
        self.assertIn("_gateway_scene_regions(width, height)", source)
        self.assertIn("snapshot.append_texture(self._texture, image_bounds)", source)
        self.assertNotIn("Gdk.cairo_set_source_texture", source)

    def test_request_form_matches_the_gateway_perspective(self):
        from oh_no_parent_control_kiosk.main import GatewayAlignedRequest, Gtk

        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertTrue(issubclass(GatewayAlignedRequest, Gtk.Widget))
        self.assertIn("GATEWAY_FORM_YAW_DEGREES = 10.0", source)
        self.assertIn("GATEWAY_FORM_PERSPECTIVE_DEPTH = 1_200.0", source)
        self.assertIn("corners = _gateway_inner_corners(width, height)", source)
        self.assertIn(".perspective(GATEWAY_FORM_PERSPECTIVE_DEPTH)", source)
        self.assertIn(".rotate_3d(", source)
        self.assertIn("self._viewport.allocate(child_width, child_height, baseline, transform)", source)
        self.assertIn("self.snapshot_child(self._viewport, snapshot)", source)
        self.assertIn("self._request_content, \"request\"", source)
        self.assertIn('self._stack.add_named(self._request_surface, "request")', source)
        self.assertIn('GatewayAlignedRequest(self._result_view, "result")', source)
        self.assertIn('self._stack.add_named(self._result_surface, "result")', source)
        self.assertNotIn('self._stack.add_named(self._result_view, "result")', source)
        self.assertNotIn(".skew(", source)

    def test_scene_preserves_both_sides_and_reserves_desktop_space(self):
        from oh_no_parent_control_kiosk.main import (
            _gateway_artwork_geometry, _gateway_scene_regions, _gateway_scene_point,
        )
        from oh_no_parent_control_kiosk.floating_islands import ISLANDS, SOURCE_WIDTH, SOURCE_HEIGHT
        from oh_no_parent_control_kiosk.snowflakes import GATEWAY_OUTER_BOUNDS

        for width, height in ((480, 800), (1366, 768), (1536, 960), (1920, 1080),
                              (3440, 1440), (3840, 1080), (3840, 1600), (3840, 2160)):
            with self.subTest(size=(width, height)):
                regions = _gateway_scene_regions(width, height)
                edge = 0
                for (x, y, clip_width, clip_height), artwork in regions:
                    self.assertAlmostEqual(x, edge)
                    self.assertEqual((y, clip_height), (0, height))
                    self.assertGreater(clip_width, 0)
                    edge = x + clip_width
                self.assertAlmostEqual(edge, width)
                self.assertAlmostEqual(_gateway_scene_point(width, height, 0, 0)[0], 0)
                self.assertAlmostEqual(_gateway_scene_point(width, height, 1, 1)[0], width)
                for island in ISLANDS:
                    for source_x, source_y in island.outline:
                        x, y = _gateway_scene_point(
                            width, height, source_x / SOURCE_WIDTH, source_y / SOURCE_HEIGHT,
                        )
                        self.assertTrue(0 < x < width and 0 < y < height)
                if width >= 1536:
                    artwork_width = _gateway_artwork_geometry(width, height)[2]
                    outer_width = artwork_width * (GATEWAY_OUTER_BOUNDS[2] - GATEWAY_OUTER_BOUNDS[0])
                    self.assertLessEqual(outer_width, width * 0.40 + 1e-6)

    def test_tall_desktops_preserve_the_laptop_gateway_proportions(self):
        from oh_no_parent_control_kiosk.main import _gateway_inner_corners

        def opening(width, height):
            corners = _gateway_inner_corners(width, height)
            return (corners[1][0] - corners[0][0],
                    min(point[1] for point in corners[2:])
                    - max(point[1] for point in corners[:2]))

        laptop_width, laptop_height = opening(1920, 1200)
        for width, height in ((3440, 1440), (3840, 1600), (3840, 2160)):
            with self.subTest(size=(width, height)):
                opening_width, opening_height = opening(width, height)
                self.assertGreater(opening_width, laptop_width)
                self.assertAlmostEqual(opening_width / opening_height,
                                       laptop_width / laptop_height)

        # More horizontal space alone must not stretch the frame, and the
        # existing laptop allocations at 100% and 125% remain unchanged.
        for ultrawide, laptop in zip(opening(3840, 1080), opening(1920, 1080)):
            self.assertAlmostEqual(ultrawide, laptop)
        for width, height, expected in ((1920, 1200, 640), (1536, 960, 614.4)):
            with self.subTest(laptop=(width, height)):
                self.assertAlmostEqual(opening(width, height)[0], expected * 902 / 1416)

    def test_scenery_keeps_source_proportions_at_every_screen_shape(self):
        from oh_no_parent_control_kiosk.main import _gateway_scene_regions
        from oh_no_parent_control_kiosk.floating_islands import (
            SCENERY, SOURCE_WIDTH, SOURCE_HEIGHT, scenery_artwork_geometry,
        )

        for width, height in ((480, 800), (1366, 768), (1536, 960), (1920, 1200),
                              (2560, 1440), (3840, 1600), (3840, 1080), (3840, 2160)):
            with self.subTest(size=(width, height)):
                regions = _gateway_scene_regions(width, height)
                for item in SCENERY:
                    index = 0 if item.outline[0][0] < SOURCE_WIDTH / 2 else 2
                    clip, backdrop = regions[index]
                    x, y, artwork_width, artwork_height = scenery_artwork_geometry(backdrop, item)
                    self.assertAlmostEqual(artwork_width / SOURCE_WIDTH,
                                           artwork_height / SOURCE_HEIGHT)
                    for source_x, source_y in item.outline:
                        rendered_x = x + source_x * artwork_width / SOURCE_WIDTH
                        rendered_y = y + source_y * artwork_height / SOURCE_HEIGHT
                        self.assertGreaterEqual(rendered_x + 1e-6, clip[0])
                        self.assertLessEqual(rendered_x, clip[0] + clip[2] + 1e-6)
                        self.assertGreaterEqual(rendered_y, 0)
                        self.assertLessEqual(rendered_y, height + 1e-6)

    def test_request_form_uses_the_minecraft_board_chrome(self):
        content = KIOSK_CONTENT.read_text(encoding="utf-8")
        chrome = (ROOT / "kiosk/oh_no_parent_control_kiosk/chrome.py").read_text(
            encoding="utf-8",
        )
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

        self.assertIn("class RequestContent(MetalBoard):", content)
        self.assertIn("icon = dropdown.account_icon", content)
        self.assertIn("apply_gtk_user_icon", content)
        self.assertIn("SHIELD", content)
        self.assertNotIn("PixelIcon(LOCK", content)
        self.assertIn("PixelIcon(POINTER", content)
        self.assertIn('label=m.REQUEST_USE_NOW', content)
        self.assertIn('label=m.CANCEL_2', content)
        self.assertEqual(m.REQUEST_USE_NOW.source, 'Request & use now')
        self.assertEqual(m.CANCEL_2.source, 'CANCEL')
        self.assertIn("class MetalBoard(Gtk.Box):", chrome)
        self.assertIn("class MetalPanel(Gtk.Box):", chrome)
        self.assertIn("class ArmoredButton(Gtk.Button):", chrome)
        self.assertIn("class ArmoredMenuButton(Gtk.MenuButton):", chrome)
        self.assertIn("class HudIconFrame(Gtk.Overlay):", chrome)
        self.assertIn("class HudMenuStem(Gtk.Widget):", chrome)
        self.assertIn("class HudMenuBoard(Gtk.Box):", chrome)
        self.assertIn("SPEAKER = _parse_sprite(", chrome)
        self.assertIn("SPEAKER_MUTED = _parse_sprite(", chrome)
        self.assertIn("MENU = _parse_sprite(", chrome)
        self.assertIn("def set_pixels(self, pixels):", chrome)
        self.assertIn('kind == "hud"', chrome)
        self.assertIn("def paint_board_frame(", chrome)
        self.assertIn("def paint_button_hardware(", chrome)
        self.assertIn("button.oh-no-parent-control-hud-button", css)
        self.assertIn("menubutton.oh-no-parent-control-hud-button > button", css)
        self.assertIn("popover.oh-no-parent-control-hud-menu", css)
        self.assertIn("button.oh-no-parent-control-hud-menu-item", css)
        self.assertIn("oh-no-parent-control-hud-menu-icon", css)
        self.assertIn("oh-no-parent-control-hud-menu-actions", css)
        from oh_no_parent_control_kiosk.chrome import (
            ABOUT, HELP, MENU, SPEAKER, SPEAKER_MUTED, ArmoredButton,
        )

        for sprite in (HELP, ABOUT, SPEAKER, SPEAKER_MUTED, MENU):
            self.assertTrue(sprite)
            self.assertTrue(sprite[0])
            self.assertTrue(all(len(row) == len(sprite[0]) for row in sprite))
        self.assertIn('panel_kind="well"', content)
        self.assertIn('panel_kind="footer"', content)

        # Both actions intentionally share Request chrome. Check the effective
        # kind, allowing either an explicit argument or the constructor default.
        form_class = next(
            node for node in ast.parse(content).body
            if isinstance(node, ast.ClassDef) and node.name == "RequestContent"
        )
        constructor = next(
            node for node in form_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        default_kind = inspect.signature(ArmoredButton.__init__).parameters[
            "armor_kind"
        ].default
        calls = [node for node in ast.walk(constructor) if isinstance(node, ast.Call)]
        for attribute, label, accessible_label, description, identity, *callback in (
            ("_request", "m.REQUEST_USE_NOW", "m.REQUEST_USE_NOW",
             "m.SUBMIT_THE_SELECTED_DURATION_AND_APP_ACCESS_CHOICE_FOR_APPROVAL",
             "kiosk-request-submit", "self._request_use_now_clicked", "on_request"),
            ("_cancel", "m.CANCEL_2", "m.CANCEL_REQUEST",
             "m.CLOSE_THIS_REQUEST_SCREEN_WITHOUT_REQUESTING_ADDITIONAL_TIME",
             "kiosk-request-cancel", "on_cancel"),
        ):
            with self.subTest(action=attribute):
                target = f"self.{attribute}"
                assignments = [
                    node.value for node in ast.walk(constructor)
                    if isinstance(node, ast.Assign)
                    and any(ast.unparse(item) == target for item in node.targets)
                ]
                self.assertEqual(len(assignments), 1)
                button = assignments[0]
                self.assertIsInstance(button, ast.Call)
                self.assertEqual(ast.unparse(button.func), "localized")
                keywords = {item.arg: item.value for item in button.keywords}
                text_widget = keywords.get("child", button)
                captions = [ast.unparse(item.value) for item in text_widget.keywords
                            if item.arg == "label"]
                self.assertEqual(captions, [label])
                if attribute == "_request":
                    # The split container carries one frame around both halves.
                    self.assertEqual([ast.unparse(arg) for arg in button.args], ["Gtk.Button"])
                    self.assertIn('ArmoredBox(hexpand=True, armor_kind="cancel")',
                                  content)
                else:
                    self.assertEqual([ast.unparse(arg) for arg in button.args],
                                     ["ArmoredButton"])
                    kind = (ast.literal_eval(keywords["armor_kind"])
                            if "armor_kind" in keywords else default_kind)
                    self.assertEqual(kind, "request")

                metadata = [call for call in calls
                            if ast.unparse(call.func) == "describe_control"
                            and call.args and ast.unparse(call.args[0]) == target]
                self.assertEqual(len(metadata), 1)
                self.assertEqual([ast.unparse(arg) for arg in metadata[0].args],
                                 [target, accessible_label, description])
                identities = [ast.literal_eval(item.value) for item in metadata[0].keywords
                              if item.arg == "automation_id"]
                self.assertEqual(identities, [identity])
                handlers = [call for call in calls
                            if ast.unparse(call.func) == f"{target}.connect"]
                self.assertEqual(
                    [[ast.unparse(arg) for arg in call.args] for call in handlers],
                    [["'clicked'", *callback]],
                )

        self.assertIn('set_automation_id(self, "kiosk-request-form")', content)
        self.assertIn('set_automation_id(actions, "kiosk-request-actions")', content)
        from oh_no_parent_control_kiosk.request_content import RequestContent

        self.assertIn('self._status = self._footer_label("kiosk-request-status",', content)
        self.assertIn("set_automation_id(label, identity)", inspect.getsource(RequestContent._footer_label))
        self.assertIn("def _paint_block_texture(", chrome)
        self.assertIn("oh-no-parent-control-account-row-inner", content)
        self.assertIn("oh-no-parent-control-choices-inner", content)
        self.assertIn("oh-no-parent-control-status-inner", content)
        self.assertIn("set_natural_wrap_mode(Gtk.NaturalWrapMode.WORD)", content)
        self.assertIn("set_overflow(Gtk.Overflow.VISIBLE)", content)
        self.assertIn('FORM_FONT_FAMILY = "Monocraft"', chrome)
        self.assertIn("add_font_file", chrome)
        self.assertIn('font-family: "Monocraft"', css)
        self.assertIn("kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf", makefile)
        self.assertTrue(
            (ROOT / "kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf").is_file(),
        )
        self.assertTrue(
            (ROOT / "kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt").is_file(),
        )
        from oh_no_parent_control_kiosk.chrome import (
            FORM_FONT_FAMILY, register_form_font,
        )

        self.assertEqual(FORM_FONT_FAMILY, "Monocraft")
        self.assertTrue(register_form_font())

    def test_request_font_switches_faces_and_keeps_the_readable_fallback(self):
        from oh_no_parent_control_kiosk.chrome import PangoCairo, apply_request_font

        classes = {"onpc-readable-script"}
        window = SimpleNamespace(add_css_class=classes.add, remove_css_class=classes.discard)
        for language in ("zh-Hans", "zh-Hant", "ja", "ko"):
            apply_request_font(window, language)
            self.assertEqual(classes, {"onpc-readable-script", f"onpc-pixel-{language.lower()}"})
            families = {family.get_name() for family in PangoCairo.FontMap.get_default().list_families()}
            self.assertIn(f"Fusion Pixel 10px Prop {language}", families)

        with patch("oh_no_parent_control_kiosk.chrome._register_font", return_value=False):
            apply_request_font(window, "ja")
        self.assertEqual(classes, {"onpc-readable-script"})

        apply_request_font(window, "ja")
        apply_request_font(window, "ar")
        self.assertEqual(classes, {"onpc-readable-script"})

    def test_account_selectors_stay_in_the_transformed_form(self):
        source = KIOSK_CONTENT.read_text(encoding="utf-8")
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )

        self.assertIn("class GatewayDropDown(Gtk.Box):", source)
        self.assertIn("outside the request form's snapshot", source)
        self.assertIn('"child", m.CHILD_ACCOUNT, self._account_changed,', source)
        self.assertIn('"approver", m.APPROVING_PARENT, self._approver_changed,', source)
        self.assertEqual(m.CHILD_ACCOUNT.source, 'Child account')
        self.assertEqual(m.APPROVING_PARENT.source, 'Approving parent')
        self.assertIn("apply_gtk_user_icon", source)
        self.assertIn("parse_listed_user", source)
        self.assertNotIn("Gtk.DropDown", source)
        self.assertIn("VISIBLE_ACCOUNT_CHOICES = 2", source)
        self.assertIn("len(self._choice_buttons) - VISIBLE_ACCOUNT_CHOICES", source)
        self.assertIn("self._scroll_offset <= index < self._scroll_offset + VISIBLE_ACCOUNT_CHOICES", source)
        self.assertIn('self._scroll_button("pan-up-symbolic", -1)', source)
        self.assertIn('self._scroll_button("pan-down-symbolic", 1)', source)
        self.assertIn("oh-no-parent-control-account-scroll", source)
        self.assertIn("Gtk.EventControllerScrollFlags.VERTICAL", source)
        self.assertIn("button.oh-no-parent-control-account-scroll", css)

    def test_form_controls_match_request_and_cancel_button_width(self):
        source = KIOSK_CONTENT.read_text(encoding="utf-8")
        css = (ROOT / "kiosk/oh_no_parent_control_kiosk/style.css").read_text(
            encoding="utf-8",
        )

        self.assertIn(
            'row = MetalPanel(spacing=0, panel_kind="metal", hexpand=True)',
            source,
        )
        self.assertIn("row.set_margin_start(10)", source)
        self.assertIn("row.set_margin_end(10)", source)
        self.assertIn("oh-no-parent-control-account-row-inner", source)
        self.assertIn("inner.set_margin_start(10)", source)
        self.assertIn("inner.set_margin_end(12)", source)
        self.assertIn("self._choices.set_margin_start(10)", source)
        self.assertIn("self._choices.set_margin_end(10)", source)
        self.assertIn("filter_row = localized(Gtk.Button, hexpand=True)", source)
        self.assertIn("filter_row.set_margin_start(10)", source)
        self.assertIn("filter_row.set_margin_end(10)", source)
        self.assertIn('self._allow_soft, m.ALLOW_SOFT_BLOCKED_APPS,', source)
        self.assertEqual(m.ALLOW_SOFT_BLOCKED_APPS.source, 'Allow soft blocked apps')
        self.assertIn("self._allow_soft = Gtk.Switch(valign=Gtk.Align.CENTER)", source)
        self.assertIn("self._allow_soft.set_can_target(False)", source)
        self.assertIn('filter_row.connect("clicked", self._toggle_allow_soft)', source)
        self.assertIn("def _toggle_allow_soft(self, _button):", source)
        self.assertIn(
            "button.oh-no-parent-control-app-filter-toggle:hover",
            css,
        )
        self.assertIn(".oh-no-parent-control-account-row {\n  min-width: 0;", css)
        self.assertIn(
            ".oh-no-parent-control-account-row {\n  min-width: 0;\n"
            "  margin-left: 0;\n  margin-right: 0;\n"
            "  padding: 0;\n  border: none;",
            css,
        )
        self.assertIn(
            ".oh-no-parent-control-account-row-inner {\n"
            "  /* The child widget owns these insets; adding CSS margins doubles them. */\n"
            "  margin: 0;",
            css,
        )
        self.assertIn(".oh-no-parent-control-choices {\n  min-width: 0;", css)
        self.assertIn(
            ".oh-no-parent-control-choices {\n  min-width: 0;\n"
            "  margin-left: 0;\n  margin-right: 0;",
            css,
        )
        self.assertIn(
            "button.oh-no-parent-control-app-filter-toggle {\n  min-width: 0;\n"
            "  min-height: 28px;\n  padding: 3px 6px;\n  margin-left: 0;\n"
            "  margin-right: 0;",
            css,
        )
        self.assertNotIn("min-width: 348px;", css)
        self.assertNotIn("min-width: 336px;", css)

    def test_screen_limit_off_disables_the_request_form_without_a_footer_error(self):
        source = KIOSK_CONTENT.read_text(encoding="utf-8")

        self.assertNotIn("self._duration_menu = Gtk.Overlay()", source)
        self.assertIn("self._screen_limit_overlay = Gtk.Overlay()", source)
        self.assertIn(
            'label=m.SCREEN_LIMIT_IS_NOT_ENABLED_IN_PARENT_APP', source,
        )
        self.assertIn(
            "self._screen_limit_overlay.add_overlay(self._screen_limit_notice)", source,
        )
        self.assertLess(
            source.index("self._body.append(child_selector)"),
            source.index("self._body.append(self._pages)"),
        )
        self.assertLess(
            source.index('self._pages.add_named(self._screen_limit_overlay, "request")'),
            source.index("self._body.append(actions)"),
        )
        self.assertIn("self._screen_time_limit_enabled is True", source)
        self.assertIn(
            "self._custom_entry.set_sensitive(request_available)",
            source,
        )
        self.assertIn("self._allow_soft.set_sensitive(request_available)", source)
        self.assertIn("self._filter_row.set_sensitive(request_available)", source)
        self.assertIn("self._approvers.set_sensitive(request_available)", source)
        self.assertIn('self._cancel.set_sensitive(self._controls_enabled and self._grant_state != "pending")',
                      source)
        self.assertIn("self._status.remove_css_class(\"oh-no-parent-control-error\")", source)

    def test_four_block_chains_connect_gateway_corners_to_form_rail_lugs(self):
        source = KIOSK_MAIN.read_text(encoding="utf-8")

        self.assertIn("GATEWAY_ARTWORK_WIDTH = 3_840", source)
        self.assertIn("GATEWAY_ARTWORK_HEIGHT = 2_160", source)
        self.assertIn("GATEWAY_INNER_CORNERS = (", source)
        corners_start = source.index("GATEWAY_INNER_CORNERS = (")
        corners_end = source.index("# Project the complete form", corners_start)
        corner_constants = source[corners_start:corners_end]
        self.assertEqual(corner_constants.count("/ GATEWAY_ARTWORK_WIDTH,"), 4)
        self.assertEqual(corner_constants.count("/ GATEWAY_ARTWORK_HEIGHT),"), 4)
        for source_corner in (
            "(1_374 / GATEWAY_ARTWORK_WIDTH, 347 / GATEWAY_ARTWORK_HEIGHT)",
            "(2_276 / GATEWAY_ARTWORK_WIDTH, 405 / GATEWAY_ARTWORK_HEIGHT)",
            "(2_276 / GATEWAY_ARTWORK_WIDTH, 1_780 / GATEWAY_ARTWORK_HEIGHT)",
            "(1_374 / GATEWAY_ARTWORK_WIDTH, 1_837 / GATEWAY_ARTWORK_HEIGHT)",
        ):
            self.assertIn(source_corner, corner_constants)
        self.assertIn("def _gateway_artwork_geometry(width, height):", source)
        self.assertGreaterEqual(
            source.count("_gateway_artwork_geometry(width, height)"), 3,
        )
        self.assertIn("transform.transform_point(Graphene.Point().init(x, y))", source)
        self.assertIn("side = BOARD_CHAIN_ANCHOR_SIDE_INSET", source)
        self.assertIn("end = BOARD_CHAIN_ANCHOR_END_INSET", source)
        self.assertIn("(side, end)", source)
        self.assertIn("(child_width - side, child_height - end)", source)
        self.assertIn("for gateway_corner, form_corner in zip(", source)
        self.assertIn("gateway_inset =", source)
        self.assertIn("start[0] + start_extend[0] * gateway_inset", source)
        self.assertIn("form_overlap =", source)
        self.assertIn("end[0] + end_extend[0] * form_overlap", source)
        self.assertIn("start_extend=_unit_vector(opening_center, gateway_corner)", source)
        self.assertIn("end_extend=_unit_vector(form_corner, form_center)", source)
        self.assertIn("gateway_corners = _gateway_inner_corners(width, height)", source)
        self.assertIn("_convex_hull((*gateway_corners, *self._form_corners))", source)
        self.assertIn("def _convex_hull(points):", source)
        opening_clip = source.index("context.clip()")
        chain_draw = source.index("self._draw_minecraft_chain(")
        self.assertLess(opening_clip, chain_draw)
        self.assertLess(
            source.index("_convex_hull((*gateway_corners, *self._form_corners))"),
            opening_clip,
        )

        chain_snapshot = source.index("self._append_gateway_chains(snapshot)")
        form_snapshot = source.index("self.snapshot_child(self._viewport, snapshot)")
        self.assertLess(chain_snapshot, form_snapshot)

        self.assertIn("def _draw_minecraft_chain", source)
        self.assertIn("for link_index in range(link_count):", source)
        self.assertIn("edge_on = link_index % 2 == 1", source)
        self.assertIn("if link_index == link_count - 1:", source)
        self.assertIn("edge_on = False", source)
        self.assertIn("sag = min(link_length * 1.25, distance * 0.13)", source)
        self.assertIn("def _chain_curve_samples", source)
        self.assertIn("control_y = (start[1] + end[1]) / 2 + sag * 2", source)
        self.assertIn("def _chain_curve_position", source)
        self.assertIn("def _append_angular_link_path", source)
        self.assertIn("context.set_fill_rule(cairo.FillRule.EVEN_ODD)", source)

    def test_chain_clip_includes_form_corners_outside_the_gateway(self):
        from oh_no_parent_control_kiosk.main import _convex_hull, _unit_vector

        gateway = (
            (100.0, 100.0),
            (300.0, 110.0),
            (300.0, 400.0),
            (100.0, 410.0),
        )
        form = (
            (140.0, 20.0),
            (260.0, 20.0),
            (260.0, 500.0),
            (140.0, 500.0),
        )
        hull = set(_convex_hull((*gateway, *form)))
        for corner in form:
            self.assertIn(corner, hull)
        self.assertIn((100.0, 100.0), hull)
        self.assertIn((300.0, 110.0), hull)
        self.assertIn((100.0, 410.0), hull)
        self.assertIn((300.0, 400.0), hull)
        self.assertLess(_unit_vector((200.0, 255.0), (100.0, 100.0))[0], 0)
        self.assertLess(_unit_vector((200.0, 260.0), (140.0, 20.0))[1], 0)

if __name__ == "__main__":
    unittest.main()
