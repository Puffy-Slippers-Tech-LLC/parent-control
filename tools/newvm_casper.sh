#!/bin/sh
# Runs inside the disposable Kubuntu or Mint live boot. The host checks its VM
# checkout, sole virtio disk and blank QCOW2 before arming this boot.
set -eu
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 022
seed=/run/onpc-install
. "$seed/settings"

work=$(mktemp -d /run/onpc-target.XXXXXX)
source=$work/source
target=$work/target
mkdir "$source" "$target"

cleanup() {
    if mountpoint -q "$target"; then
        umount -R "$target" || return
    fi
    if mountpoint -q "$source"; then
        umount "$source"
    fi
}
trap cleanup EXIT

disk=/dev/vda
test -b "$disk"
signatures=$(wipefs --noheadings "$disk")
test -z "$signatures"
test ! -d /sys/firmware/efi
mount -o loop,ro /cdrom/casper/filesystem.squashfs "$source"
grep -Fxq "VERSION_ID=\"$version\"" "$source/etc/os-release"
grep -Fxq "ID=$distribution" "$source/etc/os-release"
case "$distribution" in
    ubuntu) test -f "$source/usr/share/wayland-sessions/plasma.desktop" ;;
    linuxmint)
        grep -Fxq 'EDITION="Cinnamon"' "$source/etc/linuxmint/info"
        test -f "$source/usr/share/xsessions/cinnamon.desktop"
        test -f "$source/usr/share/wayland-sessions/cinnamon-wayland.desktop"
        ;;
    *) exit 1 ;;
esac

echo "Provisioning $distribution from the desktop image"
sfdisk "$disk" <<'PARTITIONS'
label: gpt
size=2MiB, type=21686148-6449-6E6F-744E-656564454649
type=linux
PARTITIONS
udevadm settle
root=${disk}2
mkfs.ext4 -q "$root"
mount "$root" "$target"
rsync -aHAX --numeric-ids "$source/" "$target/"

uuid=$(blkid -s UUID -o value "$root")
printf 'UUID=%s / ext4 defaults 0 1\n' "$uuid" > "$target/etc/fstab"
# Match an Ubuntu-family install, which adds a swap file the desktop image lacks.
fallocate -l 4G "$target/swap.img"
chmod 0600 "$target/swap.img"
mkswap "$target/swap.img" > /dev/null
printf '/swap.img none swap sw 0 0\n' >> "$target/etc/fstab"
printf '%s\n' "$hostname" > "$target/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 %s\n::1 localhost ip6-localhost ip6-loopback\n' \
    "$hostname" > "$target/etc/hosts"
ln -sfn "/usr/share/zoneinfo/$timezone" "$target/etc/localtime"
printf '%s\n' "$timezone" > "$target/etc/timezone"
: > "$target/etc/machine-id"

install -d "$target/etc/default/grub.d"
printf 'GRUB_CMDLINE_LINUX="console=tty0 console=ttyS0,115200n8"\n' \
    > "$target/etc/default/grub.d/99-onpc-serial.cfg"

# Mint already supplies its signed Mint and Ubuntu archives in Deb822 format.
if [ "$distribution" = ubuntu ]; then
    codename=$(sed -n 's/^VERSION_CODENAME=\([a-z][a-z]*\)$/\1/p' "$target/etc/os-release")
    test -n "$codename"
    rm -f "$target/etc/apt/sources.list" "$target/etc/apt/sources.list.d/cdrom.sources"
    cat > "$target/etc/apt/sources.list.d/ubuntu.sources" <<SOURCES
Types: deb
URIs: https://archive.ubuntu.com/ubuntu/
Suites: $codename $codename-updates $codename-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
SOURCES
fi

# Bind the live virtual filesystems only for package and bootloader tools.
for path in dev proc sys; do
    mount --rbind "/$path" "$target/$path"
    mount --make-rslave "$target/$path"
done
in_target() {
    chroot "$target" "$@"
}
in_target useradd -m -s /bin/bash -c "$real_name" -G adm,cdrom,dip,lpadmin,plugdev,sudo "$username"
printf '%s:%s\n' "$username" "$password_hash" | in_target chpasswd -e
in_target locale-gen en_US.UTF-8
in_target update-locale LANG=en_US.UTF-8
in_target systemctl set-default graphical.target

echo 'Removing live packages and configuring disk boot'
policy=$target/usr/sbin/policy-rc.d
test ! -e "$policy" && test ! -L "$policy" || exit 1
printf '#!/bin/sh\nexit 101\n' > "$policy"
chmod 0755 "$policy"
if [ "$distribution" = linuxmint ]; then
    # Use the same removal list as Mint's graphical installer.
    xargs -r chroot "$target" apt-get -y purge < /cdrom/casper/filesystem.manifest-remove
else
    in_target apt-get -y purge casper calamares calamares-data calamares-settings-kubuntu \
        calamares-settings-ubuntu-common calamares-settings-ubuntu-common-data kubuntu-installer-prompt \
        '?and(?installed,?name(^libreoffice))' okular okular-extra-backends \
        elisa haruna \
        ark kde-spectacle kdeconnect neochat partitionmanager skanpage usb-creator-kde \
        kmahjongg kmines kpat ksudoku
fi
rm "$policy"
# The copied initramfs still contains Casper even after its package is removed.
in_target update-initramfs -u -k all
printf 'grub-pc grub-pc/install_devices multiselect %s\n' "$disk" | in_target debconf-set-selections
in_target grub-install --target=i386-pc "$disk"
in_target update-grub
in_target /bin/sh < "$seed/first-boot.sh"

cleanup
trap - EXIT
printf '\nONPC-NEWVM-INSTALLED %s\n' "$identifier" > /dev/ttyS0
