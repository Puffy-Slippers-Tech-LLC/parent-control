"""Session-file sync in private directories; no system data directory is touched."""

import pytest

import session_gate_sync as sync
from oh_no_parent_control import desktops, sddm_gate

GATE = "/usr/libexec/oh-no-parent-control-session-gate"
KIOSK_EXAMPLES = {
    "gnome-kiosk-script-wayland":
        "[Desktop Entry]\nExec=gnome-session --session gnome-kiosk-script\nNoDisplay=false\n",
    "org.gnome.Kiosk.SearchApp.Session":
        "[Desktop Entry]\nExec=gnome-session --session org.gnome.Kiosk.SearchApp\n",
}


def session(directory, identifier, text):
    path = directory / "wayland-sessions" / f"{identifier}.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def dirs(tmp_path, monkeypatch, capture_syslog):
    flatpak, local, system = (tmp_path / name for name in ("flatpak", "local", "usr"))
    for directory in (flatpak, local, system):
        directory.mkdir()
    monkeypatch.setattr(sync, "OVERRIDE_ROOT", local)
    monkeypatch.setattr(sync, "GDM_STATION", system / "gdm/greeter/wayland-sessions/oh-no-parent-control.desktop")
    monkeypatch.setattr(sddm_gate, "STATE", tmp_path / "state.conf")
    monkeypatch.setattr(sddm_gate, "VENDOR_WAYLAND_SESSIONS", system / "wayland-sessions")
    monkeypatch.setattr(desktops, "DISPLAY_MANAGER_UNIT", tmp_path / "display-manager.service")
    return flatpak, local, system


@pytest.fixture
def capture_syslog(monkeypatch):
    messages = []
    monkeypatch.setattr(sync.syslog, "syslog", lambda _level, message: messages.append(message))
    return messages


def override(local, identifier):
    return local / "wayland-sessions" / f"{identifier}.desktop"


def test_every_desktop_outside_the_allowlist_starts_through_the_gate(dirs):
    _flatpak, local, system = dirs
    session(system, "plasma", "[Desktop Entry]\nName=Plasma\nExec=/usr/lib/plasma-dbus-run-session-if-needed "
            "/usr/bin/startplasma-wayland\nTryExec=/usr/bin/startplasma-wayland\n"
            "DesktopNames=KDE\n")
    for identifier in ("gnome", "ubuntu", "gnome-classic", "oh-no-parent-control"):
        session(system, identifier, f"[Desktop Entry]\nName={identifier}\nExec=/usr/bin/gnome-session\n")
    sync.sync([local, system])
    assert override(local, "plasma").read_text() == (
        "[Desktop Entry]\nName=Plasma\n"
        f"Exec={GATE} /usr/lib/plasma-dbus-run-session-if-needed /usr/bin/startplasma-wayland\n"
        "TryExec=/usr/bin/startplasma-wayland\nDesktopNames=KDE\n"
        f"{sync.MARKER}\n")
    assert sorted(p.name for p in (local / "wayland-sessions").iterdir()) == ["plasma.desktop"]


@pytest.mark.parametrize("manager", [desktops.SDDM, desktops.PLASMA_LOGIN])
def test_only_gdm_publishes_a_local_station_entry(dirs, manager):
    _, local, system = dirs
    source = session(system / "gdm/greeter", desktops.KIOSK_DESKTOP, f"[Desktop Entry]\nExec={GATE}\n")
    copy = override(local, desktops.KIOSK_DESKTOP)
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.GDM.unit)
    sync.sync([local, system])
    assert copy.read_text() == source.read_text() + f"{sync.MARKER}\n"
    desktops.DISPLAY_MANAGER_UNIT.unlink()
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(manager.unit)
    sync.sync([local, system])
    assert not copy.exists()
    assert source.read_text() == f"[Desktop Entry]\nExec={GATE}\n"


def test_manager_switches_wrap_gnome_and_only_sddm_hides_kiosk_examples(dirs):
    _, local, system = dirs
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.SDDM.unit)
    for identifier, text in KIOSK_EXAMPLES.items():
        session(system, identifier, text)
    gnome = session(system, "gnome", "[Desktop Entry]\nName=GNOME\nExec=gnome-session\n")
    session(system, "plasma", "[Desktop Entry]\nName=Plasma\nExec=startplasma-wayland\n")
    session(system, "oh-no-parent-control", "[Desktop Entry]\nExec=session-gate\n")
    session(system, "sway", "[Desktop Entry]\nExec=sway\n")

    sync.sync([local, system])
    for identifier, original in KIOSK_EXAMPLES.items():
        assert override(system, identifier).read_text() == original
        entry = override(local, identifier).read_text()
        command = original.split("Exec=")[1].splitlines()[0]
        assert f"Exec={GATE} {command}\n" in entry
        assert entry.count("NoDisplay=") == 1 and "NoDisplay=true\n" in entry
    visible = sorted(path.stem for path in (local / sync.SESSIONS).glob("*.desktop")
                     if "NoDisplay=true" not in path.read_text())
    assert visible == ["gnome", "plasma", "sway"]
    assert not override(local, "oh-no-parent-control").exists()

    desktops.DISPLAY_MANAGER_UNIT.unlink()
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.PLASMA_LOGIN.unit)
    sync.sync([local, system])
    assert f"Exec={GATE} gnome-session\n" in override(local, "gnome").read_text()
    assert "NoDisplay=false\n" in override(local, "gnome-kiosk-script-wayland").read_text()
    assert "NoDisplay=" not in override(local, "org.gnome.Kiosk.SearchApp.Session").read_text()
    assert not override(local, "oh-no-parent-control").exists()

    desktops.DISPLAY_MANAGER_UNIT.unlink()
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.GDM.unit)
    sync.sync([local, system])
    assert not override(local, "gnome").exists()
    assert gnome.read_text() == "[Desktop Entry]\nName=GNOME\nExec=gnome-session\n"
    assert f"Exec={GATE} startplasma-wayland\n" in override(local, "plasma").read_text()


def test_marker_closes_the_main_group_before_actions(dirs):
    _flatpak, local, system = dirs
    session(system, "sway", "[Desktop Entry]\nName=Sway\nExec=sway\n\n[Desktop Action x]\nExec=other\n")
    sync.sync([local, system])
    assert override(local, "sway").read_text() == (
        f"[Desktop Entry]\nName=Sway\nExec={GATE} sway\n\n{sync.MARKER}\n[Desktop Action x]\nExec=other\n")


def test_resync_is_stable_and_follows_the_original(dirs):
    _flatpak, local, system = dirs
    original = session(system, "sway", "[Desktop Entry]\nName=Sway\nExec=sway\n")
    sync.sync([local, system])
    first = override(local, "sway").stat()
    sync.sync([local, system])
    assert override(local, "sway").stat().st_mtime_ns == first.st_mtime_ns
    original.write_text("[Desktop Entry]\nName=Sway\nExec=sway --unsupported-gpu\n")
    sync.sync([local, system])
    assert f"Exec={GATE} sway --unsupported-gpu\n" in override(local, "sway").read_text()


def test_stale_marked_overrides_are_removed_and_unmarked_files_kept(dirs, capture_syslog):
    _flatpak, local, system = dirs
    session(local, "gone", f"[Desktop Entry]\nExec={GATE} gone\n{sync.MARKER}\n")
    gated_gnome = session(local, "gnome", f"[Desktop Entry]\nExec={GATE} gnome-session\n{sync.MARKER}\n")
    administrator = session(local, "custom", "[Desktop Entry]\nName=Custom\nExec=custom\n")
    gnome = session(system, "gnome", "[Desktop Entry]\nExec=gnome-session\n")
    sddm_gate.STATE.write_text(f"[Last]\nSession={gated_gnome}\n")
    sync.sync([local, system])
    assert not override(local, "gone").exists() and not override(local, "gnome").exists()
    assert administrator.read_text() == "[Desktop Entry]\nName=Custom\nExec=custom\n"
    assert sddm_gate.STATE.read_text() == f"[Last]\nSession={gnome}\n"
    assert capture_syslog == ["onpc.session-gate sync outcome=not-gated session=custom"]


def test_sessions_ahead_of_the_override_directory_are_reported(dirs, capture_syslog):
    flatpak, local, system = dirs
    session(flatpak, "flatdesk", "[Desktop Entry]\nExec=flatdesk\n")
    session(system, "flatdesk", "[Desktop Entry]\nExec=flatdesk\n")
    sync.sync([flatpak, local, system])
    assert not override(local, "flatdesk").exists()
    assert capture_syslog == ["onpc.session-gate sync outcome=not-gated session=flatdesk"]


def test_hidden_or_commandless_sessions_need_no_gate(dirs):
    _flatpak, local, system = dirs
    session(system, "hidden", "[Desktop Entry]\nExec=x\nHidden=true\n")
    session(system, "empty", "[Desktop Entry]\nName=Empty\n")
    sync.sync([local, system])
    assert not (local / "wayland-sessions").exists()


def test_removal_deletes_only_marked_overrides(dirs, monkeypatch):
    _flatpak, local, system = dirs
    session(system, "plasma", "[Desktop Entry]\nExec=startplasma-wayland\n")
    sync.sync([local, system])
    gated_plasma = override(local, "plasma")
    administrator = session(local, "custom", "[Desktop Entry]\nExec=custom\n")
    linked = override(local, "linked")
    linked.symlink_to(gated_plasma)
    directory = override(local, "directory")
    directory.mkdir()
    read = sync.read
    gated_reads = 0

    def fail_rechecking_marker(path):
        nonlocal gated_reads
        if path == gated_plasma:
            gated_reads += 1
            if gated_reads == 2:
                raise OSError("injected marker read failure")
        return read(path)

    with monkeypatch.context() as patch:
        patch.setattr(sync, "read", fail_rechecking_marker)
        with pytest.raises(OSError, match="injected marker read failure"):
            sync.sync([local, system], remove=True)
    assert gated_plasma.is_file()

    sync.sync([local, system], remove=True)
    assert not gated_plasma.exists() and administrator.exists()
    assert linked.is_symlink() and directory.is_dir()
    administrator.unlink()
    linked.unlink()
    directory.rmdir()
    sync.sync([local, system], remove=True)
    assert not (local / "wayland-sessions").exists()


def test_removal_points_sddm_back_to_the_original_session(dirs, monkeypatch):
    flatpak, local, system = dirs
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.SDDM.unit)
    original = session(system, "plasma", "[Desktop Entry]\nExec=startplasma-wayland\n")
    for identifier, text in KIOSK_EXAMPLES.items():
        session(system, identifier, text)
    sync.sync([local, system])
    gated_plasma = override(local, "plasma")
    assert gated_plasma.is_file()
    remembered = ("[Last]\n# Name of the last logged-in user\nUser=child\n"
                  f"Session={gated_plasma}\n\n[Other]\nSession={gated_plasma}\n")
    sddm_gate.STATE.write_text(remembered)
    sddm_gate.STATE.chmod(0o600)
    desktops.DISPLAY_MANAGER_UNIT.unlink()
    desktops.DISPLAY_MANAGER_UNIT.symlink_to(desktops.GDM.unit)
    foreign_text = "[Desktop Entry]\nExec=other-plasma\n"
    foreign_copy = session(flatpak, "plasma", foreign_text)
    directories = [flatpak, local, system]

    def fail_state_write(path, *_args, **_kwargs):
        assert path == sddm_gate.STATE
        raise OSError("injected SDDM state write failure")

    with monkeypatch.context() as patch:
        patch.setattr(sync, "write", fail_state_write)
        with pytest.raises(OSError, match="injected SDDM state write failure"):
            sync.sync(directories, remove=True)
    assert sddm_gate.STATE.read_text() == remembered
    assert gated_plasma.is_file()
    for identifier in KIOSK_EXAMPLES:
        assert "NoDisplay=true\n" in override(local, identifier).read_text()

    sync.sync(directories, remove=True)

    restored = remembered.replace(f"Session={gated_plasma}\n\n", f"Session={original}\n\n")
    assert sddm_gate.STATE.read_text() == restored
    assert sddm_gate.STATE.stat().st_mode & 0o777 == 0o600
    assert not gated_plasma.exists()
    for identifier, text in KIOSK_EXAMPLES.items():
        assert not override(local, identifier).exists()
        assert override(system, identifier).read_text() == text

    sync.sync(directories, remove=True)
    assert sddm_gate.STATE.read_text() == restored

    foreign_choice = f"[Last]\nSession={foreign_copy}\n"
    sddm_gate.STATE.write_text(foreign_choice)
    sync.sync([local, system])
    sync.sync(directories, remove=True)
    assert sddm_gate.STATE.read_text() == foreign_choice
    assert foreign_copy.read_text() == foreign_text


def test_search_order_follows_xdg_data_dirs(monkeypatch):
    monkeypatch.setenv("XDG_DATA_DIRS", "/var/lib/flatpak/exports/share:/usr/local/share/:/usr/share/:relative")
    assert [str(p) for p in sync.data_dirs()] == [
        "/var/lib/flatpak/exports/share", "/usr/local/share", "/usr/share"]
    monkeypatch.delenv("XDG_DATA_DIRS")
    assert [str(p) for p in sync.data_dirs()] == ["/usr/local/share", "/usr/share"]


def test_an_unreadable_session_never_stops_the_others(dirs, capture_syslog, monkeypatch):
    _flatpak, local, system = dirs
    (system / "wayland-sessions").mkdir()
    (system / "wayland-sessions" / "broken.desktop").symlink_to(system / "missing")
    session(system, "sway", "[Desktop Entry]\nExec=sway\n")
    local_text = f"[Desktop Entry]\nExec={GATE} local\n{sync.MARKER}\n"
    unreadable_local = session(local, "unreadable-local", local_text)
    read = sync.read

    def fail_local_marker_read(path):
        if path == unreadable_local:
            raise OSError("injected local marker read failure")
        return read(path)

    monkeypatch.setattr(sync, "read", fail_local_marker_read)
    sync.sync([local, system])
    assert override(local, "sway").exists() and not override(local, "broken").exists()
    assert f"Exec={GATE} sway\n" in override(local, "sway").read_text()
    assert unreadable_local.read_text() == local_text
    assert capture_syslog == [
        "onpc.session-gate sync outcome=not-gated session=unreadable-local",
        "onpc.session-gate sync outcome=unreadable session=broken",
    ]


def test_the_copy_keeps_the_original_bytes(dirs):
    _flatpak, local, system = dirs
    original = "[Desktop Entry]\nName=Plasma\nName[pl]=Pulpit ą \nExec=startplasma\n".encode()
    path = system / "wayland-sessions" / "plasma.desktop"
    path.parent.mkdir()
    path.write_bytes(original + b"Comment=\xff\n")
    sync.sync([local, system])
    assert override(local, "plasma").read_bytes() == (
        original.replace(b"Exec=startplasma", f"Exec={GATE} startplasma".encode())
        + b"Comment=\xff\n" + sync.MARKER.encode() + b"\n")
