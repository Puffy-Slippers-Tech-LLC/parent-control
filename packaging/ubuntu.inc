# @pre_helpers@
preflight_package() { :; }

prepare_package_notice() {
    # A new APT hook is too late for the APT process already running. dpkg
    # reads its own hooks again when APT starts the configuration pass.
    # Generate this owned configuration before unpack, rather than shipping
    # a conffile which would only become available during configuration.
    notice_path=/etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice
    notice_hook='post-invoke=if [ -x /usr/libexec/oh-no-parent-control-package-notice ]; then /usr/libexec/oh-no-parent-control-package-notice --after-dpkg; fi'
    if [ -L /etc/dpkg ] || [ -L /etc/dpkg/dpkg.cfg.d ] ||
       [ -L "$notice_path" ]; then
        echo 'oh-no-parent-control: refusing substituted package notice configuration' >&2
        exit 1
    fi
    if [ -e "$notice_path" ]; then
        if [ ! -f "$notice_path" ] || [ "$(cat "$notice_path")" != "$notice_hook" ]; then
            echo 'oh-no-parent-control: preserving modified package notice configuration' >&2
            exit 1
        fi
    else
        install -d -o root -g root -m 0755 /etc/dpkg/dpkg.cfg.d
        printf '%s\n' "$notice_hook" > "$notice_path"
        chmod 0644 "$notice_path"
    fi
    rm -f /run/oh-no-parent-control-package-configuration-complete
}

# @broker_policy@
    broker_policy_status=0
    broker_policy_helper="${DPKG_ROOT:-}/usr/sbin/policy-rc.d"
    if [ -x "$broker_policy_helper" ]; then
        "$broker_policy_helper" oh-no-parent-control-broker.service "$1" || broker_policy_status=$?
    fi
    case "$broker_policy_status" in
        0|104) ;;
        101)
            echo 'oh-no-parent-control: broker activation deferred by policy-rc.d' >&2
            return
            ;;
        *)
            echo "oh-no-parent-control: broker activation policy failed (status $broker_policy_status)" >&2
            return 1
            ;;
    esac

# @create_account@
        useradd --create-home --user-group --comment "Oh No! Parent Control" \
            --home-dir "/home/$kiosk_user" --shell /usr/sbin/nologin \
            --password '!' --expiredate -1 "$kiosk_user"

# @station_password@
        selected_manager=$(readlink /etc/systemd/system/display-manager.service || true)
        case "${selected_manager##*/}" in
            sddm.service) usermod --password '!' "$kiosk_user" ;;
            *) passwd --delete "$kiosk_user" ;;
        esac

# @desktop_configure@
    # Plasma caches compiled widget code by file time alone. Packaged times
    # follow the changelog date, so a rebuild could keep the old widget.
    touch -cm /usr/share/plasma/plasmoids/com.puffyslippers.ohnoParentControl/contents/ui/*
    /usr/libexec/oh-no-parent-control-distro-pam --distribution ubuntu activate-desktop

# @desktop_check_remove@
    /usr/libexec/oh-no-parent-control-distro-pam --distribution ubuntu verify-desktop-removal

# @desktop_remove@
    /usr/libexec/oh-no-parent-control-distro-pam --distribution ubuntu remove-desktop

# @desktop_stop_expiry@
    if [ -d /run/systemd/system ] && [ -f /usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service ]; then
        systemctl stop oh-no-parent-control-plasma-expiry.service >/dev/null
    fi

# @trust_label@
    child_trust_backend=$(/usr/libexec/oh-no-parent-control-package-activation prepare-child-trust-backend)
    case "$child_trust_backend" in
        none|changed) ;;
        *) echo 'oh-no-parent-control: invalid child trust backend result' >&2; exit 1 ;;
    esac

# @reboot_install@
                echo 'oh-no-parent-control: reboot required; notifying Ubuntu update-notifier' >&2
                # Use Ubuntu's package notification hook. Avoid duplicate
                # package entries when configuration is retried before reboot.
                if [ ! -e /run/reboot-required ] || \
                        ! grep -Fxq 'oh-no-parent-control' /run/reboot-required.pkgs 2>/dev/null; then
                    DPKG_MAINTSCRIPT_PACKAGE=oh-no-parent-control \
                        /usr/share/update-notifier/notify-reboot-required
                fi
                # The Ubuntu helper can defer its marker for Livepatch. Our
                # PAM/display-manager changes still require a reboot, so ensure
                # the shared markers exist without clearing other requests.
                if [ ! -e /run/reboot-required ]; then
                    printf '%s\n' '*** System restart required ***' > /run/reboot-required
                fi
                touch /run/reboot-required.pkgs
                if ! grep -Fxq 'oh-no-parent-control' /run/reboot-required.pkgs; then
                    printf '%s\n' 'oh-no-parent-control' >> /run/reboot-required.pkgs
                fi
                chmod 0644 /run/reboot-required /run/reboot-required.pkgs

# @configuration_notice@
    /usr/libexec/oh-no-parent-control-package-notice --configured

# @readiness_start@
    :

# @trust_complete@
        /usr/libexec/oh-no-parent-control-package-activation complete-child-trust-backend

# @readiness_remove@

# @readiness_preflight@

# @readiness_install@

# @readiness_check_remove@

# @readiness_remove_rule@

# @notice_cleanup@
case "$1" in
    remove|purge|abort-install)
        notice_path=/etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice
        notice_hook='post-invoke=if [ -x /usr/libexec/oh-no-parent-control-package-notice ]; then /usr/libexec/oh-no-parent-control-package-notice --after-dpkg; fi'
        # Never remove an administrator's replacement. The guard in an
        # unchanged hook also makes a removed executable harmless.
        if [ ! -L /etc/dpkg ] && [ ! -L /etc/dpkg/dpkg.cfg.d ] &&
           [ ! -L "$notice_path" ] && [ -f "$notice_path" ] &&
           [ "$(cat "$notice_path")" = "$notice_hook" ]; then
            rm -f "$notice_path"
        fi
        rm -f /run/oh-no-parent-control-package-configuration-complete
        ;;
esac

# @reboot_remove@
    # postrm cannot depend on update-notifier still being installed. Use its
    # public hook when available, and always retain the shared Ubuntu markers.
    if [ -x /usr/share/update-notifier/notify-reboot-required ] &&
       { [ ! -e /run/reboot-required ] ||
         ! grep -Fxq oh-no-parent-control /run/reboot-required.pkgs 2>/dev/null; }; then
        if ! DPKG_MAINTSCRIPT_PACKAGE=oh-no-parent-control \
                /usr/share/update-notifier/notify-reboot-required; then
            echo 'oh-no-parent-control: reboot notifier unavailable; recording reboot request directly' >&2
        fi
    fi
    if [ ! -e /run/reboot-required ]; then
        printf '%s\n' '*** System restart required ***' > /run/reboot-required
    fi
    touch /run/reboot-required.pkgs
    if ! grep -Fxq oh-no-parent-control /run/reboot-required.pkgs; then
        printf '%s\n' oh-no-parent-control >> /run/reboot-required.pkgs
    fi
    chmod 0644 /run/reboot-required /run/reboot-required.pkgs
    # The packaged APT Post-Invoke hook prints the terminal reminder after
    # triggers finish. Direct dpkg removal retains Ubuntu's reboot markers.

# @gdm_presession_dir@
/etc/gdm3/PreSession

# @service_command@
deb-systemd-invoke

# @delete_account@
deluser "$kiosk_user"

# @admin_group@
sudo

# @distribution_cleanup@
    # tmpfiles recreates it at startup only while the DEB is installed.
    # Leave unexpected entries untouched.
    if [ ! -L /run/oh-no-parent-control-plasma ] && [ -d /run/oh-no-parent-control-plasma ]; then
        rmdir /run/oh-no-parent-control-plasma 2>/dev/null || true
    fi
