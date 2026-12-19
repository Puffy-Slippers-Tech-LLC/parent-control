#!/usr/bin/env bash
set -euo pipefail

# Host package module. Package-only setup uses sudo for the package manager.
readonly script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly apt_lock_timeout_seconds=300
readonly mode="${1-}"
if (( $# > 1 )) || { (( EUID != 0 )) && [[ $mode != --package ]]; }; then
    echo 'setup-dependencies: use ./setup.sh with installed setup authorization' >&2
    exit 2
fi
case "$mode" in
    ''|--headless|--package|--vm-host-only) ;;
    *) echo 'setup-dependencies: use ./setup.sh' >&2; exit 2 ;;
esac
source "$script_dir/tools/setup_platform.sh"
package_admin=()
if [[ $mode == --package ]]; then
    package_admin=(/usr/bin/sudo --)
fi
if [[ $mode == --headless ]]; then
    require_headless_platform
fi

if [[ $setup_platform == fedora ]]; then
    # Keep this inventory aligned with rpm/oh-no-parent-control.spec.in.
    # Development RPM builds stay native; clean publishing checks use Podman.
    # Full setup also adds the Ubuntu DEB builder.
    rpm_packages=(rpm-build gcc clang libbpf-devel gettext make pam-devel glib2 nodejs python3
                  redhat-rpm-config systemd-rpm-macros tar xz)
    podman_packages=(podman shadow-utils-subid passt slirp4netns fuse-overlayfs)
    if [[ $mode == --package ]]; then
        "${package_admin[@]}" /usr/bin/dnf -y install "${rpm_packages[@]}" "${podman_packages[@]}" git
        exit 0
    fi
    if [[ $mode == --vm-host-only ]]; then
        dnf -y install libvirt-daemon-kvm libvirt-client qemu-kvm qemu-img \
            guestfs-tools python3-libvirt python3-libguestfs os-autoinst \
            perl-Feature-Compat-Try util-linux iproute ffmpeg-free xorriso openssl
        exit 0
    fi
    # Dogtail's input layer needs GTK 3 and Fedora's separate Ponytail client,
    # including when the application under test uses GTK 4.
    dnf -y install "${rpm_packages[@]}" \
        7zip strace at-spi2-core dbus-daemon dbus-tools dbus-x11 \
        flatpak squashfs-tools snapd dejavu-sans-fonts xkeyboard-config \
        glibc glibc-langpack-en git gnupg2 gnome-ponytail-daemon python3-gnome-ponytail-daemon \
        libadwaita gtk3 gtk4 vte291-gtk4 webkitgtk6.0 gtk-update-icon-cache \
        gnome-shell gjs mutter mutter-devkit inotify-tools openssh-clients openssl \
        pipewire wireplumber pipewire-gstreamer gstreamer1-plugin-gtk4 gstreamer1-plugins-base \
        python3-dbusmock python3-gobject python3-cairo python3-hypothesis python3-pillow \
        python3-pytest python3-pytest-cov python3-requests python3-rich python3-pyyaml \
        python3-pip curl ripgrep ShellCheck polkit util-linux iproute ffmpeg-free \
        bubblewrap socat \
        debhelper dpkg-dev perl-Feature-Compat-Try "${podman_packages[@]}"
    exit 0
fi

export DEBIAN_FRONTEND=noninteractive
apt_get=("${package_admin[@]}" /usr/bin/apt-get -o "DPkg::Lock::Timeout=$apt_lock_timeout_seconds")
if [[ $mode == --headless ]]; then
    # Retain GUI test libraries without pulling in a desktop through recommends.
    apt_get+=(--no-install-recommends)
fi

install_ppa_build_tools() {
    "${apt_get[@]}" install -y --no-install-recommends sbuild mmdebstrap uidmap ubuntu-keyring
}

install_rpm_build_tools() {
    "${apt_get[@]}" install -y --no-install-recommends rpm podman uidmap passt slirp4netns fuse-overlayfs
}

enable_universe() {
    if ! command -v add-apt-repository >/dev/null 2>&1; then
        "${apt_get[@]}" install -y software-properties-common
    fi
    "${package_admin[@]}" /usr/bin/add-apt-repository -y universe
    "${apt_get[@]}" update
}

"${apt_get[@]}" update
if [[ $mode == --package ]]; then
    if [[ $ID == ubuntu ]]; then
        enable_universe
    fi
    "${apt_get[@]}" install -y --no-install-recommends build-essential dpkg-dev git make python3
    "${apt_get[@]}" build-dep -y --no-install-recommends "$script_dir"
    install_rpm_build_tools
    exit 0
fi
if [[ $mode == --headless ]]; then
    echo 'setup: [stage:remote-access]'
    "${apt_get[@]}" install -y openssh-server
    # Keep existing authentication policy and host keys. Validate before enabling
    # the service; sshd's configuration check requires its runtime directory.
    install -d -m 0755 '/run/sshd'
    # A VM batch opens one connection per VM at once; OpenSSH's default starts
    # dropping new connections while 10 are still authenticating. A bare number
    # raises only the final limit and keeps that early drop, so set all three.
    printf '%s\n' '# Managed by ./setup.sh --server' 'MaxStartups 200:30:200' \
        > '/etc/ssh/sshd_config.d/10-onpc-maxstartups.conf'
    chmod 0644 '/etc/ssh/sshd_config.d/10-onpc-maxstartups.conf'
    /usr/sbin/sshd -t
    ssh_configuration=$(/usr/sbin/sshd -T)
    # Do not enable a firewall or change unrelated rules. Honor custom SSH ports
    # instead of assuming that the OpenSSH UFW profile still matches sshd.
    if command -v ufw >/dev/null 2>&1; then
        firewall_status=$(LC_ALL=C ufw status)
        if [[ $firewall_status == 'Status: active'* ]]; then
            while read -r setting value; do
                if [[ $setting == port ]]; then
                    ufw allow "$value/tcp" comment 'ONPC headless SSH'
                fi
            done <<< "$ssh_configuration"
        fi
    fi
    systemctl enable --now 'ssh.service'
    systemctl reload 'ssh.service'
    systemctl is-active --quiet 'ssh.service'
    # A desktop laptop used as a server must stay available after idle/lid sleep
    # requests. These persistent masks also apply before anyone logs in.
    systemctl mask 'sleep.target' 'suspend.target' 'hibernate.target' \
        'hybrid-sleep.target' 'suspend-then-hibernate.target'
    echo 'setup: SSH enabled; automatic suspend/hibernation disabled for server use'
    echo 'setup: SSH ports and server host-key fingerprints (verify from the client):'
    while read -r setting value; do
        if [[ $setting == port ]]; then
            printf '  SSH port: %s\n' "$value"
        fi
    done <<< "$ssh_configuration"
    for host_key in /etc/ssh/ssh_host_*_key.pub; do
        ssh-keygen -lf "$host_key"
    done
fi
if [[ $mode == --vm-host-only ]]; then
    "${apt_get[@]}" install -y --no-install-recommends \
        apparmor libvirt-daemon-system libvirt-clients qemu-system-x86 \
        qemu-system-modules-opengl qemu-utils libguestfs-tools \
        python3-libvirt python3-guestfs os-autoinst libfeature-compat-try-perl \
        util-linux iproute2 ffmpeg xorriso openssl
    exit 0
fi
enable_universe
# Use repository candidates: exact distro revisions can disappear as updates
# supersede them, and related packages must be resolved together by APT.
"${apt_get[@]}" install -y \
    7zip \
    strace \
    build-essential \
    bubblewrap \
    at-spi2-core \
    dbus-daemon \
    dbus-user-session \
    debhelper \
    devscripts \
    dpkg-dev \
    dh-python \
    dput \
    flatpak \
    squashfs-tools \
    snapd \
    fonts-dejavu-core \
    ffmpeg \
    xkb-data \
    git \
    gnome-ponytail-daemon \
    gnupg \
    gir1.2-adw-1 \
    gir1.2-glib-2.0 \
    gir1.2-gst-plugins-base-1.0 \
    gir1.2-gtk-3.0 \
    gir1.2-gtk-4.0 \
    gir1.2-vte-3.91 \
    gir1.2-webkit-6.0 \
    gnome-shell \
    inotify-tools \
    gjs \
    libpam0g-dev \
    libglib2.0-bin \
    libc-bin \
    lintian \
    make \
    mutter \
    mutter-dev-bin \
    nodejs \
    openssh-client \
    openssl \
    pipewire \
    wireplumber \
    gstreamer1.0-pipewire \
    gstreamer1.0-gtk4 \
    gstreamer1.0-plugins-base \
    python3 \
    python3-dbusmock \
    python3-gi \
    python3-gi-cairo \
    python3-hypothesis \
    python3-pil \
    python3-pytest \
    python3-pytest-cov \
    python3-requests \
    python3-rich \
    python3-yaml \
    python3-venv \
    curl \
    ripgrep \
    shellcheck \
    socat \
    polkitd \
    pkexec

"${apt_get[@]}" install -y --no-install-recommends \
    util-linux \
    iproute2

"${apt_get[@]}" build-dep -y "$script_dir"
install_ppa_build_tools
install_rpm_build_tools
