"""Third-party apps for tagged test VMs, and their idempotent guest installer.

tools/installapps and tools/prepare-vm --installapps stage this standard-library
file in the powered-off guest. A boot-time service runs it as root, then powers
the guest off. Per-user apps go to every child account. An app whose final
install step is present, for every child, is skipped, so reruns only add
missing apps. Removing an app here never uninstalls it. Minecraft's final step
is its first start for each child: it downloads the launcher, then opens.
Lunar Client's final step is each child's recorded guest choice.
FIX05 (tests/e2e/lunar_profile_guest.py) verifies the installed launchers.
General VMs get the Plasma (Wayland), GNOME (Wayland) and Xfce (X11) desktops
from the distribution, without recommends or weak dependencies; each is present
when its session file exists, and its installation fails if it changes the
display manager. Sway, and the Plasma login manager a GNOME guest lacks (SDDM on
Ubuntu, Plasma Login Manager on Fedora), are only downloaded, with every
dependency the guest lacks, into their folder under APPS_ROOT; the manifest,
written last, marks a download present while every listed file matches. The
sign-in cases install them from these files without network.
"""

import configparser
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

# VM tag -> apps, in installation order. The downloads come last, so they
# resolve against the finished guest.
APPS = {'heavy': ('minecraft', 'lunar-client'),
        'general': ('plasma', 'gnome', 'xfce', 'sway-download', 'sddm-download', 'plasmalogin-download')}
# Desktop -> its session file, which marks it installed, and its packages. Xfce adds
# the Xorg server that display managers start X11 sessions with. Ubuntu GNOME
# and Fedora already have GNOME; Kubuntu gets Ubuntu's GNOME session.
DESKTOPS = {
    'plasma': ({'ubuntu': '/usr/share/wayland-sessions/plasma.desktop',
                'fedora': '/usr/share/wayland-sessions/plasma.desktop'},
               {'ubuntu': ('plasma-workspace', 'kwin-wayland'), 'fedora': ('plasma-workspace', 'kwin')}),
    'gnome': ({'ubuntu': '/usr/share/wayland-sessions/ubuntu.desktop',
               'fedora': '/usr/share/wayland-sessions/gnome.desktop'},
              {'ubuntu': ('ubuntu-session', 'gnome-shell'), 'fedora': ('gnome-session-wayland-session',)}),
    'xfce': ({'ubuntu': '/usr/share/xsessions/xfce.desktop', 'fedora': '/usr/share/xsessions/xfce.desktop'},
             {'ubuntu': ('xfce4-session', 'xfwm4', 'xfce4-panel', 'xfdesktop4', 'xserver-xorg'),
              'fedora': ('xfce4-session', 'xfwm4', 'xfce4-panel', 'xfdesktop', 'xorg-x11-server-Xorg')}),
}
# Ubuntu 26.04 ships Plasma's Wayland session file in this package; later releases
# ship it in plasma-workspace.
PLASMA_SESSION_PACKAGE = 'plasma-session-wayland'
APPS_ROOT = Path('/var/lib/onpc-apps')
# Download -> its folder and packages by OS. Fedora's sway needs one of several
# sway-config providers; name the upstream one. `dnf download` also takes the
# 32-bit build of a package that has one, so name the architecture.
DOWNLOADS = {
    'sway-download': (APPS_ROOT / 'sway', {'ubuntu': ('sway',), 'fedora': ('sway', 'sway-config-upstream')}),
    'sddm-download': (APPS_ROOT / 'sddm', {'ubuntu': ('sddm', 'sddm-theme-breeze')}),
    'plasmalogin-download': (APPS_ROOT / 'plasmalogin', {'fedora': ('plasma-login-manager.x86_64',)}),
}
# Kubuntu and Fedora KDE already have their Plasma login manager and need no download.
LOGIN_MANAGERS = {'sddm-download': Path('/usr/bin/sddm'),
                  'plasmalogin-download': Path('/usr/lib/systemd/system/plasmalogin.service')}
FLATPAKS = {'minecraft': 'com.mojang.Minecraft', 'lunar-client': 'com.lunarclient.LunarClient'}
FLATHUB = 'https://dl.flathub.org/repo/flathub.flatpakrepo'
# FIX05 requires exactly this AppImageLauncher build (release v3.0.0-beta-3).
APPIMAGELAUNCHER = ('https://github.com/TheAssassin/AppImageLauncher/releases/download/'
                    'v3.0.0-beta-3/appimagelauncher_3.0.0-beta-2-gha287.96cb937_amd64.deb')
APPIMAGELAUNCHER_VERSION = '3.0.0-beta-2-gha287~96cb937'
# Redirects to the latest original AppImage, such as "Lunar Client-3.8.6-ow.AppImage".
LUNAR_DOWNLOAD = 'https://api.lunarclientprod.com/site/download?os=linux'
LUNAR_ALIAS = '.local/share/applications/lunarclient.desktop'
# Lunar's launcher opens its sign-in screen until "Continue as Guest" sets this
# key in its settings/cache.json; the Flatpak keeps .lunarclient under its app data.
LUNAR_GUEST = 'guestViewed'
# The Flatpak runs Mojang's bootstrap with this work directory. On its first start
# the bootstrap downloads the launcher core there, then runs it; the core logs
# this line once its main window has opened.
MINECRAFT_LOG = '.var/app/com.mojang.Minecraft/.minecraft/launcher_log.txt'
MINECRAFT_OPENED = 'Main window has been opened'
MINECRAFT_OPEN_SECONDS = 1800  # Failure bound for the download and opening.
XVFB = {'ubuntu': ('xvfb', 'xauth'), 'fedora': ('xorg-x11-server-Xvfb',)}
STAGE = Path(__file__).parent


def for_tags(tags):
    return tuple(dict.fromkeys(app for tag in sorted(tags) for app in APPS.get(tag, ())))


def run(*command):
    print('installapps: ' + ' '.join(command), flush=True)
    subprocess.run(command, check=True, stdin=subprocess.DEVNULL, timeout=3600,
                   env={**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'a'})


def apt_install(*packages):
    lock = ('-o', 'DPkg::Lock::Timeout=600')
    run('apt-get', *lock, 'update')
    run('apt-get', *lock, '-y', '--allow-downgrades', 'install', *packages)


def download(url, path):
    """Save url to path; return the final file name after redirects."""
    with urllib.request.urlopen(url, timeout=600) as response, open(path, 'wb') as output:
        shutil.copyfileobj(response, output)
        return urllib.parse.unquote(Path(urllib.parse.urlsplit(response.geturl()).path).name)


def flatpak_present(app):
    return shutil.which('flatpak') is not None and subprocess.run(
        ['flatpak', 'info', '--system', FLATPAKS[app]], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def minecraft_opened(child):
    log = Path(child.pw_dir) / MINECRAFT_LOG
    return log.is_file() and MINECRAFT_OPENED in log.read_text(errors='replace')


def lunar_cache(child, os_id):
    data = '.lunarclient' if os_id == 'ubuntu' else '.var/app/' + FLATPAKS['lunar-client'] + '/.lunarclient'
    return Path(child.pw_dir) / data / 'settings/cache.json'


def lunar_settings(child, os_id):
    """The child's Lunar cache settings; Lunar itself discards an unreadable file."""
    try:
        settings = json.loads(lunar_cache(child, os_id).read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def lunar_appimage_present(child):
    return (Path(child.pw_dir) / LUNAR_ALIAS).exists()


def sha256(path):
    with open(path, 'rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def downloaded(folder):
    """True when the manifest lists package files that all still match it."""
    try:
        files = json.loads((folder / 'manifest.json').read_text())['files']
        return bool(files) and all(sha256(folder / entry['name']) == entry['sha256'] for entry in files)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def present(app, os_id, children):
    if app in DESKTOPS:
        return Path(DESKTOPS[app][0][os_id]).exists()
    if app in DOWNLOADS:
        folder, packages = DOWNLOADS[app]
        # Not applicable: no packages for this OS, or the login manager is already installed.
        return (downloaded(folder) or os_id not in packages
                or (app in LOGIN_MANAGERS and LOGIN_MANAGERS[app].exists()))
    if app == 'lunar-client':
        return (all(lunar_settings(child, os_id).get(LUNAR_GUEST) is True for child in children)
                and (all(map(lunar_appimage_present, children)) if os_id == 'ubuntu'
                     else flatpak_present(app)))
    return flatpak_present(app) and (app != 'minecraft' or all(map(minecraft_opened, children)))


def install(app, os_id, children, autostart):
    if app in DESKTOPS:
        install_desktop(app, os_id)
        return
    if app in DOWNLOADS:
        download_packages(app, os_id)
        return
    if app == 'lunar-client':
        if os_id == 'ubuntu':
            missing = [child for child in children if not lunar_appimage_present(child)]
            if missing:
                install_lunar_appimage(missing, autostart)
        else:
            install_flatpak(app)
        for child in children:  # The choice "Continue as Guest" makes on the sign-in screen.
            settings = lunar_settings(child, os_id)
            if settings.get(LUNAR_GUEST) is not True:
                child_file(child, lunar_cache(child, os_id).relative_to(child.pw_dir),
                           json.dumps({**settings, LUNAR_GUEST: True}, indent=2))
        return
    install_flatpak(app)
    if app == 'minecraft':
        children = [child for child in children if not minecraft_opened(child)]
        if children and shutil.which('xvfb-run') is None:
            if os_id == 'fedora':
                run('dnf', '-y', 'install', *XVFB[os_id])
            else:
                apt_install(*XVFB[os_id])
        for child in children:
            open_minecraft(child)


def install_flatpak(app):
    if not flatpak_present(app):
        if shutil.which('flatpak') is None:
            apt_install('flatpak')  # Fedora Workstation includes Flatpak.
        run('flatpak', 'remote-add', '--system', '--if-not-exists', 'flathub', FLATHUB)
        # Fedora keeps Flathub disabled until third-party repositories are enabled.
        run('flatpak', 'remote-modify', '--system', '--enable', 'flathub')
        run('flatpak', 'install', '--system', '--noninteractive', '-y', 'flathub', FLATPAKS[app])


def install_desktop(app, os_id):
    """The desktop's packages; fail unless its session file exists and the display manager is unchanged."""
    sessions, packages = DESKTOPS[app]
    session = sessions[os_id]
    before = display_manager(os_id)
    if os_id == 'fedora':
        run('dnf', '-y', 'install', '--setopt=install_weak_deps=False', *packages[os_id])
    else:
        apt_install('--no-install-recommends', *packages[os_id])
        if app == 'plasma' and not Path(session).exists():
            apt_install('--no-install-recommends', PLASMA_SESSION_PACKAGE)
    if not Path(session).exists():
        raise RuntimeError(f'installapps: {app} has no session file {session}')
    manager = display_manager(os_id)
    if manager != before:
        raise RuntimeError(f'installapps: installing {app} changed the display manager '
                           f'from {before!r} to {manager!r}')


def display_manager(os_id):
    try:
        if os_id == 'fedora':
            return Path(os.readlink('/etc/systemd/system/display-manager.service')).name
        return Path('/etc/X11/default-display-manager').read_text().strip()
    except OSError:
        return None


def download_packages(app, os_id):
    """The packages and every dependency the guest lacks, downloaded into the app's folder without installing.

    A reinstall starts from an empty folder. The manifest is written last, atomically.
    """
    folder, packages = DOWNLOADS[app]
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    if os_id == 'fedora':
        run('dnf', 'download', '--resolve', '--setopt=install_weak_deps=False', '--destdir=' + str(folder),
            *packages[os_id])
    else:
        (folder / 'partial').mkdir()  # APT needs it in an archive folder of its own.
        apt_install('--download-only', '--no-install-recommends', '-o', f'Dir::Cache::archives={folder}/',
                    *packages[os_id])
        shutil.rmtree(folder / 'partial')
        (folder / 'lock').unlink(missing_ok=True)
    kind = 'rpm' if os_id == 'fedora' else 'deb'
    files = [{'name': path.name, 'sha256': sha256(path)} for path in sorted(folder.glob('*.' + kind))]
    if not files:
        raise RuntimeError(f'installapps: no {app} packages were downloaded; are they already installed?')
    partial = folder / '.manifest.json.partial'
    partial.write_text(json.dumps({'format': kind, 'files': files}, indent=2))
    os.replace(partial, folder / 'manifest.json')


def open_minecraft(child):
    """Start the child's launcher on a private virtual display until its log reports the window.

    The transient unit owns the display, the launcher and its runtime directory;
    stopping it ends them all and removes their temporary files.
    """
    print(f'installapps: opening Minecraft for {child.pw_name}', flush=True)
    log = Path(child.pw_dir) / MINECRAFT_LOG
    log.unlink(missing_ok=True)  # Only this start's log counts.
    unit = f'onpc-installapps-minecraft-{child.pw_uid}'
    run('systemd-run', '--unit=' + unit, '--quiet', '--collect', '--service-type=exec',
        '--uid=' + child.pw_name, '--property=WorkingDirectory=~', '--property=PrivateTmp=yes',
        '--property=RuntimeDirectory=' + unit, '--setenv=XDG_RUNTIME_DIR=/run/' + unit,
        '--', 'xvfb-run', '--auto-servernum', '--server-args=-screen 0 1280x800x24',
        'flatpak', 'run', '--branch=stable', '--arch=x86_64', FLATPAKS['minecraft'])
    deadline = time.monotonic() + MINECRAFT_OPEN_SECONDS
    try:
        while not minecraft_opened(child):
            running = subprocess.run(['systemctl', 'is-active', '--quiet', unit]).returncode == 0
            if not running or time.monotonic() > deadline:
                print(log.read_text(errors='replace')[-6000:] if log.is_file() else '', flush=True)
                raise RuntimeError('installapps: Minecraft ' + ('timed out' if running else 'stopped')
                                   + ' before its main window opened')
            time.sleep(1)
    finally:
        subprocess.run(['systemctl', 'stop', unit], stdin=subprocess.DEVNULL)
    print(f'installapps: Minecraft opened for {child.pw_name}', flush=True)


def child_directory(child, relative):
    path = Path(child.pw_dir)
    for part in Path(relative).parts:
        path = path / part
        if not path.is_dir():
            path.mkdir(mode=0o755)
            os.chown(path, child.pw_uid, child.pw_gid)
    return path


def child_file(child, relative, text, mode=0o644):
    path = child_directory(child, Path(relative).parent) / Path(relative).name
    temporary = path.with_name('.' + path.name + '.partial')
    temporary.write_text(text)
    os.chown(temporary, child.pw_uid, child.pw_gid)
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def desktop_entry(path):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.read_string(path.read_text())
    return parser['Desktop Entry']


def install_lunar_appimage(children, autostart):
    """System prerequisites once, then the original AppImage for each given child."""
    installed = subprocess.run(['dpkg-query', '--show', '--showformat=${Version}', 'appimagelauncher'],
                               capture_output=True, text=True).stdout
    packages = ['libfuse2t64']
    if installed != APPIMAGELAUNCHER_VERSION:
        packages.append(str(STAGE / 'appimagelauncher.deb'))
        download(APPIMAGELAUNCHER, packages[-1])
    apt_install(*packages)
    # Lunar Client fails to start under Ubuntu's restricted unprivileged user namespaces.
    Path('/etc/sysctl.d/99-appimage-userns.conf').write_text(
        'kernel.apparmor_restrict_unprivileged_userns = 0\n')
    run('sysctl', '--system')
    original = STAGE / 'lunar-client.AppImage'
    name = download(LUNAR_DOWNLOAD, original)
    # FIX05 selects the vendor file name through "Lunar Client-*.AppImage".
    if not re.fullmatch(r'Lunar Client-[0-9A-Za-z._-]+\.AppImage', name):
        raise ValueError('installapps: unexpected Lunar Client file name ' + repr(name))
    for child in children:
        integrate_lunar(child, original, name, autostart=child.pw_name == autostart)


def integrate_lunar(child, original, name, *, autostart):
    """The child's AppImage copy, AppImageLauncher integration and Lunar's own launchers."""
    partial = child_directory(child, 'Applications') / '.lunar-client.partial'
    shutil.copyfile(original, partial)
    appimage = partial.with_name(name)
    os.chown(partial, child.pw_uid, child.pw_gid)
    os.chmod(partial, 0o755)
    os.replace(partial, appimage)
    # FIX05 supplies the same first-run setting; without it, AppImageLauncher asks first.
    if not (Path(child.pw_dir) / '.config/appimagelauncher.cfg').exists():
        child_file(child, '.config/appimagelauncher.cfg', '[AppImageLauncher]\nask_to_move=false\n', 0o600)
    run('runuser', '-u', child.pw_name, '--', '/usr/bin/ail-cli', 'integrate', str(appimage))
    # The CLI renames the image to "<name>_<digest>.AppImage" and points its launcher there.
    integrated = [entry for entry in map(desktop_entry, Path(child.pw_dir, '.local/share/applications').glob(
                      'appimagekit_*-Lunar_Client.desktop'))
                  if Path(entry.get('TryExec', '')).is_file()]
    if len(integrated) != 1:
        raise ValueError('installapps: AppImageLauncher did not integrate Lunar Client')
    appimage = Path(integrated[0]['TryExec'])
    icon = integrated[0].get('Icon')

    # Lunar writes these launchers itself; FIX05 checks this exact command form.
    def launcher(argument, extra=''):
        return ('[Desktop Entry]\nType=Application\nName=Lunar Client\n'
                f'Exec="{appimage}" --no-sandbox {argument}\nTryExec={appimage}\n'
                + (f'Icon={icon}\n' if icon else '') + 'Terminal=false\n' + extra)

    if autostart:  # Lunar's login setting; FIX05 expects it for its child only.
        child_file(child, '.config/autostart/lunarclient.desktop',
                   launcher('--hidden', 'X-GNOME-Autostart-enabled=true\n'))
    child_file(child, LUNAR_ALIAS, launcher('%U'))  # Last: marks the child's AppImage as installed.


def main(children, autostart, *apps):
    """children: comma-separated child accounts; autostart: the child with Lunar login autostart."""
    os_id = platform.freedesktop_os_release()['ID']
    children = [pwd.getpwnam(name) for name in children.split(',')]
    result = {'installed': [], 'present': []}
    for app in apps:
        if present(app, os_id, children):
            print(f'installapps: {app} is already installed', flush=True)
            result['present'].append(app)
        else:
            print(f'installapps: installing {app}', flush=True)
            install(app, os_id, children, autostart)
            result['installed'].append(app)
    (STAGE / 'result.json').write_text(json.dumps(result))


if __name__ == '__main__':
    main(*sys.argv[1:])
