"""Session-file sync in private directories; no system data directory is touched."""

import pytest

import session_gate_sync as sync
from oh_no_parent_control import desktops

GATE = "/usr/libexec/oh-no-parent-control-session-gate"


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
    monkeypatch.setattr(sync, "SDDM_STATE", tmp_path / "state.conf")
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


def test_sddm_fallback_skips_kiosk_examples_after_plasma_moves_to_local(dirs, monkeypatch):
    _, local, system = dirs
    monkeypatch.setattr(sync, "default_login_manager", lambda: desktops.SDDM)
    examples = {
        "gnome-kiosk-script-wayland":
            "[Desktop Entry]\nExec=gnome-session --session gnome-kiosk-script\nNoDisplay=false\n",
        "org.gnome.Kiosk.SearchApp.Session":
            "[Desktop Entry]\nExec=gnome-session --session org.gnome.Kiosk.SearchApp\n",
    }
    for identifier, text in examples.items():
        session(system, identifier, text)
    session(system, "plasma", "[Desktop Entry]\nName=Plasma\nExec=startplasma-wayland\n")
    session(system, "oh-no-parent-control", "[Desktop Entry]\nExec=kiosk-entry\n")
    session(system, "sway", "[Desktop Entry]\nExec=sway\n")

    sync.sync([local, system])
    for identifier, original in examples.items():
        assert override(system, identifier).read_text() == original
        entry = override(local, identifier).read_text()
        command = original.split("Exec=")[1].splitlines()[0]
        assert f"Exec={GATE} {command}\n" in entry
        assert entry.count("NoDisplay=") == 1 and "NoDisplay=true\n" in entry
    visible = sorted(path.stem for path in (local / sync.SESSIONS).glob("*.desktop")
                     if "NoDisplay=true" not in path.read_text())
    assert visible == ["plasma", "sway"]
    assert not override(local, "oh-no-parent-control").exists()

    monkeypatch.setattr(sync, "default_login_manager", lambda: desktops.GDM)
    sync.sync([local, system])
    assert "NoDisplay=false\n" in override(local, "gnome-kiosk-script-wayland").read_text()
    assert "NoDisplay=" not in override(local, "org.gnome.Kiosk.SearchApp.Session").read_text()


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
    session(local, "gnome", f"[Desktop Entry]\nExec={GATE} gnome-session\n{sync.MARKER}\n")
    administrator = session(local, "custom", "[Desktop Entry]\nName=Custom\nExec=custom\n")
    session(system, "gnome", "[Desktop Entry]\nExec=gnome-session\n")
    sync.sync([local, system])
    assert not override(local, "gone").exists() and not override(local, "gnome").exists()
    assert administrator.read_text() == "[Desktop Entry]\nName=Custom\nExec=custom\n"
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


def test_removal_deletes_only_marked_overrides(dirs):
    _flatpak, local, system = dirs
    session(system, "plasma", "[Desktop Entry]\nExec=startplasma-wayland\n")
    sync.sync([local, system])
    administrator = session(local, "custom", "[Desktop Entry]\nExec=custom\n")
    sync.sync([local, system], remove=True)
    assert not override(local, "plasma").exists() and administrator.exists()
    administrator.unlink()
    sync.sync([local, system], remove=True)
    assert not (local / "wayland-sessions").exists()


def test_removal_points_sddm_back_to_the_original_session(dirs):
    _flatpak, local, system = dirs
    original = session(system, "plasma", "[Desktop Entry]\nExec=startplasma-wayland\n")
    sync.sync([local, system])
    remembered = (f"[Last]\n# Name of the last logged-in user\nUser=child\n"
                  f"Session={override(local, 'plasma')}\n\n[Other]\nSession={override(local, 'plasma')}\n")
    sync.SDDM_STATE.write_text(remembered)
    sync.SDDM_STATE.chmod(0o600)
    sync.sync([local, system], remove=True)
    assert sync.SDDM_STATE.read_text() == remembered.replace(
        f"Session={override(local, 'plasma')}\n\n", f"Session={original}\n\n")
    assert sync.SDDM_STATE.stat().st_mode & 0o777 == 0o600
    # Any other remembered session stays as it is.
    sync.sync([local, system])
    sync.sync([local, system], remove=True)
    assert sync.SDDM_STATE.read_text() == remembered.replace(
        f"Session={override(local, 'plasma')}\n\n", f"Session={original}\n\n")


def test_search_order_follows_xdg_data_dirs(monkeypatch):
    monkeypatch.setenv("XDG_DATA_DIRS", "/var/lib/flatpak/exports/share:/usr/local/share/:/usr/share/:relative")
    assert [str(p) for p in sync.data_dirs()] == [
        "/var/lib/flatpak/exports/share", "/usr/local/share", "/usr/share"]
    monkeypatch.delenv("XDG_DATA_DIRS")
    assert [str(p) for p in sync.data_dirs()] == ["/usr/local/share", "/usr/share"]


def test_an_unreadable_session_never_stops_the_others(dirs, capture_syslog):
    _flatpak, local, system = dirs
    (system / "wayland-sessions").mkdir()
    (system / "wayland-sessions" / "broken.desktop").symlink_to(system / "missing")
    session(system, "sway", "[Desktop Entry]\nExec=sway\n")
    sync.sync([local, system])
    assert override(local, "sway").exists() and not override(local, "broken").exists()
    assert capture_syslog == ["onpc.session-gate sync outcome=unreadable session=broken"]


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
