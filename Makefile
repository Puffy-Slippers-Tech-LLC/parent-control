PYTHON ?= /usr/bin/python3
CC ?= cc
PREFIX ?= /usr
SYSCONFDIR ?= /etc
LIBEXECDIR ?= $(PREFIX)/libexec
DATADIR ?= $(PREFIX)/share
SYSTEMD_SYSTEM_DIR ?= $(PREFIX)/lib/systemd/system
SYSTEMD_USER_DIR ?= $(PREFIX)/lib/systemd/user
PRODUCT_LIBDIR ?= $(PREFIX)/lib/oh-no-parent-control
MULTIARCH ?= $(shell $(CC) -print-multiarch)
PAM_MODULE_DIR ?= $(PREFIX)/lib/$(MULTIARCH)/security
PACKAGE_DISTRIBUTION ?= ubuntu
# Both hosts build their native format and the other distribution's container.
PACKAGE_FORMAT ?= both
RPM_RELEASE ?= 0.1.dev
UUID := oh-no-parent-control@tech.puffyslippers.com
# Resolve packaging paths only when used; preparation does not need a compiler.
ACTIVATION_MANIFEST_PATHS = \
	$(LIBEXECDIR)/oh-no-parent-control-broker \
	$(LIBEXECDIR)/oh-no-parent-control-migrate-state \
	$(LIBEXECDIR)/oh-no-parent-control-provision \
	$(LIBEXECDIR)/oh-no-parent-control-login-check \
	$(LIBEXECDIR)/oh-no-parent-control-kiosk-wellbeing \
	$(LIBEXECDIR)/oh-no-parent-control-kiosk-packages \
	$(LIBEXECDIR)/oh-no-parent-control-kiosk-lifecycle \
	$(LIBEXECDIR)/oh-no-parent-control-distro-pam \
	$(DATADIR)/oh-no-parent-control/pam/oh-no-parent-control-plasma-locker \
	$(PRODUCT_LIBDIR)/lifecycle \
	$(SYSTEMD_SYSTEM_DIR)/accounts-daemon.service.d/oh-no-parent-control.conf \
	$(LIBEXECDIR)/oh-no-parent-control-execution-policy-ready \
	$(LIBEXECDIR)/oh-no-parent-control-execution-policy-probe \
	$(LIBEXECDIR)/oh-no-parent-control-execution-probe-gate \
	$(LIBEXECDIR)/oh-no-parent-control-execution-probe-witness \
	$(LIBEXECDIR)/oh-no-parent-control-snap-policy \
	$(PRODUCT_LIBDIR)/snap_policy.bpf.o \
	$(LIBEXECDIR)/oh-no-parent-control-session-limit-check \
	$(LIBEXECDIR)/oh-no-parent-control-session-gate \
	$(LIBEXECDIR)/oh-no-parent-control-session-gate-sync \
	$(PAM_MODULE_DIR)/pam_oh_no_parent_control.so \
	$(PRODUCT_LIBDIR)/broker \
	$(PRODUCT_LIBDIR)/common \
	$(DATADIR)/gnome-shell/extensions/$(UUID) \
	$(PRODUCT_LIBDIR)/kiosk \
	$(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-broker.service \
	$(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-session-gate.service \
	$(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-session-gate.path \
	$(SYSTEMD_SYSTEM_DIR)/fapolicyd.service.d/oh-no-parent-control-recovery.conf \
	$(SYSTEMD_SYSTEM_DIR)/fapolicyd.service.d/oh-no-parent-control-readiness.conf \
	$(SYSTEMD_SYSTEM_DIR)/display-manager.service.d/oh-no-parent-control.conf \
	$(SYSTEMD_SYSTEM_DIR)/systemd-user-sessions.service.d/oh-no-parent-control.conf \
	$(SYSTEMD_SYSTEM_DIR)/onpc-execution-probe-.service.d/oh-no-parent-control-timeout.conf \
	$(SYSTEMD_USER_DIR)/oh-no-parent-control-app.service \
	$(SYSTEMD_USER_DIR)/oh-no-parent-control-polkit-agent.service \
	$(SYSTEMD_USER_DIR)/oh-no-parent-control-notifications.service \
	$(SYSTEMD_USER_DIR)/oh-no-parent-control-wellbeing.service \
	$(SYSTEMD_USER_DIR)/default.target.wants/oh-no-parent-control-wellbeing.service \
	$(DATADIR)/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service \
	$(SYSTEMD_USER_DIR)/gnome-session@oh-no-parent-control.target.d/session.conf \
	$(DATADIR)/dbus-1/system-services/com.puffyslippers.OhNoParentControl1.service \
	$(DATADIR)/dbus-1/interfaces/com.puffyslippers.OhNoParentControl1.xml \
	$(DATADIR)/dbus-1/system.d/com.puffyslippers.OhNoParentControl1.conf \
	$(DATADIR)/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.child.request-own-access.policy \
	$(DATADIR)/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.kiosk.request-access.policy \
	$(DATADIR)/oh-no-parent-control/99-oh-no-parent-control-allow.rules \
	$(DATADIR)/oh-no-parent-control/child-extension.trust \
	$(DATADIR)/gnome-session/sessions/oh-no-parent-control.session \
	$(DATADIR)/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop \
	$(DATADIR)/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop \
	$(DATADIR)/icons/hicolor/512x512/apps/com.puffyslippers.OhNoParentControl.png \
	$(DATADIR)/oh-no-parent-control/app_logo.png \
	$(DATADIR)/oh-no-parent-control/kiosk_account_icon.png \
	$(DATADIR)/oh-no-parent-control/app_logo_titlebar.png \
	$(DATADIR)/oh-no-parent-control/app_logo_gnome_launcher.png \
	$(DATADIR)/oh-no-parent-control/reminder-frame.svg \
	$(DATADIR)/oh-no-parent-control/reminder-preferences.svg \
	$(DATADIR)/oh-no-parent-control/reminder-dismiss.svg \
	$(DATADIR)/polkit-1/rules.d/00-oh-no-parent-control-session.rules
ifeq ($(PACKAGE_DISTRIBUTION),fedora)
ACTIVATION_MANIFEST_PATHS += $(DATADIR)/oh-no-parent-control/pam/managed-stack
ACTIVATION_MANIFEST_PATHS += $(DATADIR)/oh-no-parent-control/pam/onpc-ssh-accounts.cil
ACTIVATION_MANIFEST_PATHS += $(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-execution-policy-ready.service
ACTIVATION_MANIFEST_PATHS += $(DATADIR)/oh-no-parent-control/00-oh-no-parent-control-canary.rules
ACTIVATION_MANIFEST_PATHS += $(LIBEXECDIR)/oh-no-parent-control-fedora-execution-policy
ACTIVATION_MANIFEST_PATHS += $(LIBEXECDIR)/oh-no-parent-control-fedora-pam
endif
CHILD_DIR := child
PLASMA_DIR := $(DATADIR)/plasma/plasmoids/com.puffyslippers.ohnoParentControl
PLASMA_SERVICE := com.puffyslippers.OhNoParentControl.Plasma.service
PLASMA_UI := main.qml Reminder.qml launcher.js request-time-symbolic.svg
PLASMA_PREFERENCES := com.puffyslippers.OhNoParentControl.ChildPreferences.desktop
PLASMA_SOURCES := plasmaPanel.js plasmaNotifications.js plasmaService.js
PLASMA_ENV := data/plasma-env/00-oh-no-parent-control.sh data/plasma-env/zz-oh-no-parent-control.sh
PLASMA_UNITS := oh-no-parent-control-plasma-expiry.service oh-no-parent-control-plasma-locker.socket \
	oh-no-parent-control-plasma-locker@.service
PLASMA_SESSION_DROPIN := plasma-workspace.target.d/oh-no-parent-control.conf
SDDM_THEMES := $(DATADIR)/sddm/themes/.oh-no-parent-control
PLASMA_LOGIN_COMPONENTS := $(DATADIR)/oh-no-parent-control/plasmalogin/org/kde/breeze/components
PLASMA_LOGIN_DROPIN := plasma-login.service.d/oh-no-parent-control.conf
ifeq ($(PACKAGE_DISTRIBUTION),ubuntu)
ACTIVATION_MANIFEST_PATHS += $(SDDM_THEMES)/Login.qml $(SDDM_THEMES)/qmldir \
	$(DATADIR)/pam-configs/oh-no-parent-control-session-limits \
	$(DATADIR)/pam-configs/oh-no-parent-control-kiosk-only \
	$(DATADIR)/pam-configs/oh-no-parent-control-sddm \
	$(DATADIR)/pam-configs/oh-no-parent-control-sddm-fallback \
	$(DATADIR)/pam-configs/oh-no-parent-control-sddm-greeter \
	$(DATADIR)/oh-no-parent-control/90-oh-no-parent-control.conf
else ifeq ($(PACKAGE_DISTRIBUTION),fedora)
ACTIVATION_MANIFEST_PATHS += $(PLASMA_LOGIN_COMPONENTS) $(SYSTEMD_USER_DIR)/$(PLASMA_LOGIN_DROPIN)
endif
ACTIVATION_MANIFEST_PATHS += $(PLASMA_DIR) $(DATADIR)/dbus-1/services/$(PLASMA_SERVICE)
ACTIVATION_MANIFEST_PATHS += $(DATADIR)/applications/$(PLASMA_PREFERENCES)
ACTIVATION_MANIFEST_PATHS += \
	$(LIBEXECDIR)/oh-no-parent-control-plasma-locker-auth \
	$(LIBEXECDIR)/oh-no-parent-control-plasma-locker-check \
	$(DATADIR)/oh-no-parent-control/plasma-env \
	$(DATADIR)/dbus-1/system.d/oh-no-parent-control-plasma.conf \
	$(PREFIX)/lib/tmpfiles.d/oh-no-parent-control-plasma.conf \
	$(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-broker.service.d/plasma.conf \
	$(addprefix $(SYSTEMD_SYSTEM_DIR)/,$(PLASMA_UNITS)) \
	$(SYSTEMD_USER_DIR)/$(PLASMA_SESSION_DROPIN)
EXTENSION_SOURCES := accessibility.js branding.js diagnosticEvents.mjs errorHandler.js indicatorLogic.mjs logger.js remainingTimeIndicator.js sessionPreparationClient.js timeCalculationClient.js timerQuery.js
EXTENSION_SOURCES += gettext.mjs languages.mjs localization.js applicationUi.js gnomeApplicationUiAdapter.js
EXTENSION_SOURCES += notificationLogic.mjs remainingTimeNotifications.js reminderBanner.js reminderPreview.js
EXTENSION_SOURCES += wellbeingLogic.mjs wellbeingSuppression.js wellbeingService.js
EXTENSION_SOURCES += lockedSessionFocus.js
EXTENSION_SOURCES += resumeEstimateRefresh.js
EXTENSION_SOURCES += sessionDiagnostics.js
EXTENSION_SOURCES += sessionUnlock.js
EXTENSION_SOURCES += overlayRefresh.js
EXTENSION_SOURCES += panelApplicationUiAdapter.js notificationSettings.js
# Explicit production modules prevent preview/test helpers from entering the package.
COMMON_SOURCES := __init__.py about.py accessibility.py gtk_automation.py app_policy.py diagnostic_events.py diagnostic_catalog.json diagnostic_bundle.py diagnostic_privacy.py diagnostic_report.py diagnostic_timezones.json diagnostics.py system_info.py duration.py errors.py feedback.py feedback_transport.py rich_text_editor.py user_icon.py languages.py languages.json localization.py
COMMON_SOURCES += message.py messages.py translation_widgets.py reboot.py
COMMON_SOURCES += approval_prompt.py
COMMON_SOURCES += application_ui.py application_ui_client.py
COMMON_SOURCES += whats_new.py release_markdown.py
COMMON_SOURCES += grant_client.py
COMMON_SOURCES += soft_block_status.py
COMMON_SOURCES += build_info.py dialog_layout.py rendering.py
COMMON_SOURCES += platform_support.py
COMMON_ICONS := $(wildcard common/oh_no_parent_control_ui/icons/*.svg)
KIOSK_SOURCES := __init__.py agent_locale.py chrome.py duration_controls.py floating_islands.py preference_dialog.py preset_dialog.py lava.py lava_artwork.py lightning.py main.py model.py request_content.py selection_store.py session_logout.py snowflakes.py thunder.py
KIOSK_SOURCES += notifications.py display_config.py
KIOSK_SOURCES += whats_new.py whats_new_dialog.py
KIOSK_CJK_FONT_ASSETS := $(addprefix kiosk/oh_no_parent_control_kiosk/fonts/fusion-pixel/, \
	fusion-pixel-10px-proportional-zh_hans.otf fusion-pixel-10px-proportional-zh_hant.otf \
	fusion-pixel-10px-proportional-ja.otf fusion-pixel-10px-proportional-ko.otf \
	OFL.txt OFL-Ark-Pixel.txt OFL-Boutique-Bitmap.txt OFL-Galmuri.txt)
PARENT_SOURCES := __init__.py client.py main.py language_dialog.py whats_new_dialog.py release_markdown.py
BROKER_SOURCES := __init__.py adapters.py app_termination.py authorization.py catalog.py config.py core.py data_migration.py desktops.py diagnostics.py execution_policy.py execution_probe.py extension_manager.py extension_monitor.py grant_diagnostics.py grant_store.py logs.py preferences.py probe_channel.py probe_generation.py service.py uninstall.py
BROKER_SOURCES += whats_new.py dependency_diagnostics.py
BROKER_SOURCES += child_bus.py display_config.py execution_refusal_probe.py
BROKER_SOURCES += snap_identity.py snap_policy.py
BROKER_SOURCES += greeter_return.py sddm_gate.py plasma_policy.py plasma_lock.py plasma_expiry.py plasma_panel.py plasma_panel.js
PRODUCT_USER_SERVICES := oh-no-parent-control-app.service oh-no-parent-control-polkit-agent.service
PRODUCT_USER_SERVICES += oh-no-parent-control-notifications.service
PRODUCT_USER_SERVICES += oh-no-parent-control-wellbeing.service
OBSOLETE_EXTENSION_SOURCES := aboutDialog.js appFilterClient.js appPolicyStore.js approverClient.js parentalApproval.js requestAccessClient.js requestDialog.js requestOptions.js requestPreferencesStore.js sessionLimitsClient.js sharedPreferencesClient.js
EXTENSION_SCHEMA := schemas/com.puffyslippers.oh-no-parent-control.child.gschema.xml
# app_logo.png is intentionally limited to 128 pixels for AccountsService;
# app_logo_gnome_launcher.png is the full-resolution GNOME launcher asset.
BRANDING_ASSETS := data/brand.json data/app.json data/app_logo.png data/company_icon_32.png
# Generated from config/environment.json whenever package inputs are selected.
BRANDING_ASSETS += data/platform-support.json
BRANDING_ASSETS += data/whats-new-child.toml docs/VersionHistory.md
BRANDING_ASSETS += data/source-commit
REMINDER_ASSETS := data/reminder-frame.svg data/reminder-preferences.svg data/reminder-dismiss.svg
BRANDING_ASSETS += $(REMINDER_ASSETS)
PARENT_TITLEBAR_ASSET := data/app_logo_titlebar.png
EXTENSION_BRANDING_ASSETS := data/brand.json data/app_logo_gnome_launcher.png
EXTENSION_BRANDING_ASSETS += $(REMINDER_ASSETS)
# gnome-extensions resolves extra sources relative to CHILD_DIR.
EXTENSION_PACK_ASSETS := $(EXTENSION_BRANDING_ASSETS:data/%=../data/%) ../common/oh_no_parent_control_ui/diagnostic_catalog.json ../common/oh_no_parent_control_ui/languages.json ../LICENSE ../COPYRIGHT ../NOTICE
MESSAGE_ASSET := common/oh_no_parent_control_ui/messages.json
EXTENSION_PACK_ASSETS += ../$(MESSAGE_ASSET) ../common/oh_no_parent_control_ui/locale
EXTENSION_PACK_ASSETS += ../kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf ../kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt
EXTENSION_BASE ?= $(HOME)/.local/share
EXTENSION_DIR := $(EXTENSION_BASE)/gnome-shell/extensions/$(UUID)
SYSTEM_EXTENSION_DIR := $(DATADIR)/gnome-shell/extensions/$(UUID)
MANPAGES := oh-no-parent-control.1 oh-no-parent-control-parent.1 oh-no-parent-control-purge.1

# GNU gettext catalogues use canonical locale names (pt_BR, zh_Hans).
# Compilation during package staging writes only into that private DESTDIR.
GETTEXT_DOMAIN := oh-no-parent-control
POFILES := $(wildcard po/*.po)
WHATS_NEW_POFILES := $(wildcard po/whats-new/*/*.po)
LOCALE_OUTPUT ?= common/oh_no_parent_control_ui/locale
MOFILES = $(patsubst po/%.po,$(LOCALE_OUTPUT)/%/LC_MESSAGES/$(GETTEXT_DOMAIN).mo,$(POFILES))
I18N_PYTHON_SOURCES = $(filter %.py,$(addprefix common/oh_no_parent_control_ui/,$(COMMON_SOURCES)) $(addprefix parent/oh_no_parent_control_parent/,$(PARENT_SOURCES)) $(addprefix kiosk/oh_no_parent_control_kiosk/,$(KIOSK_SOURCES)))
I18N_JS_SOURCES = child/extension.js $(addprefix child/,$(EXTENSION_SOURCES))
POTFILE ?= po/$(GETTEXT_DOMAIN).pot

# Source uploads and isolated binary builds share this product/build allowlist.
# Development docs, tests, previews and operator tools are not package inputs.
PACKAGE_SOURCE_FILES = Makefile LICENSE COPYRIGHT NOTICE \
	$(POFILES) $(WHATS_NEW_POFILES) tools/whats_new_catalogs.py \
	$(addprefix packaging/man/,$(MANPAGES)) \
	$(addprefix debian/,Containerfile changelog control copyright rules preinst postinst prerm postrm triggers package_activation.py check_package.py oh-no-parent-control.lintian-overrides source/format source/options) \
	$(addprefix tools/,bump_version.py render_polkit_policy.py package_notice oh-no-parent-control-login-check execution_policy_ready.py execution_policy_probe execution_probe_gate.c execution_probe_witness.c execution_probe_protocol.h session_limit_check.py session_gate.c session_gate_sync.py pam_oh_no_parent_control.c provision.py) \
	$(addprefix broker/,oh-no-parent-control-broker oh-no-parent-control-migrate-state oh-no-parent-control-uninstall oh-no-parent-control-query-usage) \
	$(addprefix broker/oh_no_parent_control/,$(BROKER_SOURCES)) \
	common/__init__.py $(addprefix common/oh_no_parent_control_ui/,$(COMMON_SOURCES) feedback.css rich_editor/application_ui.js rich_editor/quill.js rich_editor/quill.snow.css rich_editor/quill.js.LICENSE.txt rich_editor/LICENSE) $(COMMON_ICONS) \
	kiosk/oh-no-parent-control $(addprefix kiosk/oh_no_parent_control_kiosk/,$(KIOSK_SOURCES) style.css kiosk-background-still.png kiosk-background-scenery-clear.png fonts/Monocraft.ttf fonts/OFL.txt) \
	$(KIOSK_CJK_FONT_ASSETS) \
	parent/oh-no-parent-control-parent $(addprefix parent/oh_no_parent_control_parent/,$(PARENT_SOURCES) style.css experimental.svg) \
	$(addprefix child/,metadata.json stylesheet.css extension.js request-options.json $(EXTENSION_SOURCES) $(EXTENSION_SCHEMA)) \
	config/config.example.json $(BRANDING_ASSETS) $(PARENT_TITLEBAR_ASSET) data/app_logo_gnome_launcher.png data/kiosk_account_icon.png \
	data/apt/99zz-oh-no-parent-control-reboot-notice \
	data/dbus-1/system-services/com.puffyslippers.OhNoParentControl1.service \
	data/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service \
	data/dbus-1/com.puffyslippers.OhNoParentControl1.xml \
	data/dbus-1/system.d/com.puffyslippers.OhNoParentControl1.conf.in \
	data/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.child.request-own-access.policy.in \
	data/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.kiosk.request-access.policy.in \
	data/polkit-1/rules.d/00-oh-no-parent-control-session.rules \
	data/pam-configs/oh-no-parent-control-session-limits data/pam-configs/oh-no-parent-control-kiosk-only \
	data/pam-configs/onpc-ssh-accounts.cil \
	data/fapolicyd/99-oh-no-parent-control-allow.rules \
	data/fapolicyd/00-oh-no-parent-control-canary.rules \
	data/systemd/oh-no-parent-control-broker.service \
	data/systemd/oh-no-parent-control-session-gate.service \
	data/systemd/oh-no-parent-control-session-gate.path \
	data/systemd/fapolicyd.service.d/oh-no-parent-control-recovery.conf \
	data/systemd/fapolicyd.service.d/oh-no-parent-control-readiness.conf \
	data/systemd/display-manager.service.d/oh-no-parent-control.conf \
	data/systemd/systemd-user-sessions.service.d/oh-no-parent-control.conf \
	data/systemd/fedora/oh-no-parent-control-execution-policy-ready.service \
	data/systemd/fedora/display-manager.service.d/oh-no-parent-control.conf \
	data/systemd/onpc-execution-probe-.service.d/oh-no-parent-control-timeout.conf \
	$(addprefix data/systemd/user/,$(PRODUCT_USER_SERVICES)) \
	data/systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf \
	data/gnome-session/sessions/oh-no-parent-control.session data/wayland-sessions/oh-no-parent-control.desktop \
	data/applications/com.puffyslippers.OhNoParentControl.desktop data/applications/com.puffyslippers.OhNoParentControl.Parent.desktop \
	data/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop
PACKAGE_SOURCE_FILES += packaging/package_activation.py packaging/check_package.py \
	packaging/render_lifecycle.py packaging/stage_distribution.py packaging/fedora_pam.py packaging/purge.py \
	packaging/fedora_execution_policy.py \
	packaging/ubuntu.inc packaging/fedora.inc \
	$(addprefix packaging/lifecycle/,preinst.in postinst.in prerm.in postrm.in grants.inc) \
	rpm/oh-no-parent-control.spec.in rpm/Containerfile
PACKAGE_SOURCE_FILES += tools/export_messages.py
PACKAGE_SOURCE_FILES += $(addprefix child/,$(PLASMA_SOURCES)) child/plasma/metadata.json \
	$(addprefix child/plasma/contents/ui/,$(PLASMA_UI)) data/dbus-1/services/$(PLASMA_SERVICE) \
	data/applications/$(PLASMA_PREFERENCES)
PACKAGE_SOURCE_FILES += data/systemd/accounts-daemon.service.d/oh-no-parent-control.conf
PACKAGE_SOURCE_FILES += tools/kiosk_session.c tools/plasma_locker_pam.h
PACKAGE_SOURCE_FILES += packaging/ubuntu_plasma.py \
	data/pam-configs/oh-no-parent-control-sddm-greeter data/pam-configs/oh-no-parent-control-sddm \
	data/pam-configs/oh-no-parent-control-sddm-fallback \
	data/sddm.conf.d/90-oh-no-parent-control.conf data/plasma/Login.qml data/sddm/qmldir
PACKAGE_SOURCE_FILES += data/plasmalogin/qmldir data/plasmalogin/base/qmldir data/plasmalogin/base/Login.qml \
	data/systemd/user/$(PLASMA_LOGIN_DROPIN)
PACKAGE_SOURCE_FILES += packaging/plasma.py tools/plasma_locker_auth.c tools/plasma_locker_check.py \
	$(PLASMA_ENV) data/pam-configs/oh-no-parent-control-plasma-locker \
	data/dbus-1/system.d/oh-no-parent-control-plasma.conf \
	data/tmpfiles.d/oh-no-parent-control-plasma.conf data/systemd/oh-no-parent-control-broker.service.d/plasma.conf \
	$(addprefix data/systemd/,$(PLASMA_UNITS)) data/systemd/user/$(PLASMA_SESSION_DROPIN)
PACKAGE_SOURCE_FILES += tools/oh-no-parent-control-kiosk-lifecycle \
	packaging/lifecycle_migration.py packaging/distro_pam.py packaging/fedora_selinux.py
PACKAGE_SOURCE_FILES += tools/snap_policy.c tools/snap_policy.bpf.c tools/snap_policy.h

.PHONY: publish updateversion bump-version build install uninstalldeb check-release-version check check-unit check-component check-test-fixtures build-test-fixtures build-test-artifacts verify-test-artifacts check-child-node check-child-gjs check-child-shell check-marker check-coverage check-static check-shell check-gjs _install-product-files _generate-package-activation-manifest pack-extension install-extension

DEB_HOST_ARCH ?= amd64

bump-version:
	@test -n "$(VERSION)" || (echo 'Usage: make bump-version VERSION=x.y [CHANGE="description"]' >&2; exit 2)
	@$(PYTHON) tools/bump_version.py "$(VERSION)" $(if $(CHANGE),--change "$(CHANGE)",)

updateversion:
	@$(PYTHON) -B tools/bump_version.py --latest
	@$(MAKE) --no-print-directory build PACKAGE_FORMAT=$(PACKAGE_FORMAT)

.PHONY: package-source-files

package-source-files:
	@printf '%s\n' $(sort $(PACKAGE_SOURCE_FILES))

check-release-version:
	@$(PYTHON) tools/bump_version.py --check

publish:
	@tools/publish.py

ifeq ($(shell id -u),0)
APT := apt
DNF := dnf
else
APT := sudo apt
DNF := sudo dnf
endif
RPM := rpm

build: export DEB_BUILD_OPTIONS := $(DEB_BUILD_OPTIONS)
build:
	@$(PYTHON) -B tools/build_package.py --architecture "$(DEB_HOST_ARCH)" --format "$(PACKAGE_FORMAT)" --rpm-release "$(RPM_RELEASE)"

.PHONY: build-rpm srpm rpm-source
build-rpm:
	@$(PYTHON) -B tools/build_package.py --architecture "$(DEB_HOST_ARCH)" --format rpm --rpm-release "$(RPM_RELEASE)"

srpm:
	@$(PYTHON) -B tools/build_package.py --architecture "$(DEB_HOST_ARCH)" --format srpm --rpm-release "$(RPM_RELEASE)"

rpm-source:
	@$(PYTHON) -B tools/build_package.py --architecture "$(DEB_HOST_ARCH)" --format rpm-source --rpm-release "$(RPM_RELEASE)"

# Called in a private manifest-selected source copy by build_package.py.
.PHONY: _build-package
_build-package:
	@set -e; \
	step='checking build prerequisites'; \
	trap 'status=$$?; if [ "$$status" -ne 0 ]; then printf "FAIL: build: %s (exit %s)\n" "$$step" "$$status" >&2; fi; exit "$$status"' 0; \
	dpkg-checkbuilddeps || (echo 'Run ./setup.sh --package to install build prerequisites' >&2; exit 1); \
	step='building package'; \
	DEB_BUILD_OPTIONS="$(strip $(DEB_BUILD_OPTIONS) nocheck)" dpkg-buildpackage --build=binary --no-sign -a$(DEB_HOST_ARCH); \
	step='reading package version'; \
	version=$$(dpkg-parsechangelog -S Version); \
	step='reading package architecture'; \
	architecture=$$(dpkg-architecture -qDEB_HOST_ARCH); \
	step='collecting build artifacts'; \
	output_dir="$(CURDIR)/output/deb"; \
	mkdir -p "$$output_dir"; \
	mv "../oh-no-parent-control_$${version}_$${architecture}.deb" "$$output_dir/"; \
	ddeb_file="../oh-no-parent-control-dbgsym_$${version}_$${architecture}.ddeb"; \
	if test -f "$$ddeb_file"; then mv "$$ddeb_file" "$$output_dir/"; fi; \
	mv "../oh-no-parent-control_$${version}_$${architecture}.changes" "$$output_dir/"; \
	mv "../oh-no-parent-control_$${version}_$${architecture}.buildinfo" "$$output_dir/"; \
	printf 'SUCCESS: build completed. Artifacts are in %s\n' "$$output_dir"

install: export ONPC_INSTALL_PACKAGE := $(value INSTALL_PACKAGE)
install:
	@set -e; \
	case "$${ONPC_INSTALL_PACKAGE:-}" in \
		*.deb) install_format=deb ;; \
		*.rpm) install_format=rpm ;; \
		'') install_format='$(PACKAGE_FORMAT)' ;; \
		*) echo 'INSTALL_PACKAGE must be an absolute DEB or RPM path' >&2; exit 1 ;; \
	esac; \
	if [ "$$install_format" = both ]; then \
		if command -v apt >/dev/null 2>&1 && command -v dpkg-query >/dev/null 2>&1; then install_format=deb; \
		elif command -v dnf >/dev/null 2>&1 && command -v rpm >/dev/null 2>&1; then install_format=rpm; \
		fi; \
	fi; \
	case "$$install_format" in \
		deb) $(installdeb) ;; \
		rpm) $(installrpm) ;; \
		*) echo 'Cannot select package format; set PACKAGE_FORMAT=deb or rpm' >&2; exit 1 ;; \
	esac

# Internal installation modules: only the install target invokes them.
define installdeb
	set -e; \
	step='checking prerequisites'; \
	staged_deb=''; \
	trap 'status=$$?; if [ -n "$$staged_deb" ]; then rm -f -- "$$staged_deb"; fi; if [ "$$status" -ne 0 ]; then printf "FAIL: installdeb: %s (exit %s)\n" "$$step" "$$status" >&2; fi; exit "$$status"' 0; \
	deb_file="$${ONPC_INSTALL_PACKAGE:-}"; \
	if [ -n "$$deb_file" ]; then \
		case "$$deb_file" in /*.deb) ;; *) echo 'INSTALL_PACKAGE must be an absolute DEB path' >&2; exit 1 ;; esac; \
		identity=$$(dpkg-deb -f "$$deb_file" Package); \
		[ "$$identity" = oh-no-parent-control ] || { echo 'Unexpected package identity' >&2; exit 1; }; \
	else \
		step='locating built package'; \
		deb_file="$$( $(PYTHON) -B tools/build_targets.py --native-output deb --deb-package)"; \
	fi; \
	test -f "$$deb_file" || (echo "Expected built package $$deb_file; run make build first" >&2; exit 1); \
	echo "Installing $$deb_file"; \
	step='refreshing APT package indexes'; \
	$(APT) update -o APT::Update::Error-Mode=any -o Acquire::Retries=5; \
	step='staging package for APT'; \
	staged_deb="$$(mktemp '/tmp/onpc-installdeb.XXXXXXXXXX.deb')"; \
	cp -- "$$deb_file" "$$staged_deb"; \
	chmod 644 "$$staged_deb"; \
	step='installing package with APT'; \
	$(APT) install --reinstall -o Acquire::Retries=5 "$$staged_deb"
endef

# Latest means the most recently modified binary product RPM, not the SRPM
# or a debug subpackage. DNF resolves dependencies; equal versions are reinstalled.
# Product setup belongs entirely to RPM dependencies and scriptlets, including
# when the package is installed directly from COPR without this checkout.
define installrpm
	set -e; \
	step='locating built package'; \
	trap 'status=$$?; if [ "$$status" -ne 0 ]; then printf "FAIL: installrpm: %s (exit %s)\n" "$$step" "$$status" >&2; fi; exit "$$status"' 0; \
	rpm_file="$${ONPC_INSTALL_PACKAGE:-}"; \
	if [ -n "$$rpm_file" ]; then \
		case "$$rpm_file" in /*.rpm) ;; *) echo 'INSTALL_PACKAGE must be an absolute RPM path' >&2; exit 1 ;; esac; \
	else \
		package_output="$$( $(PYTHON) -B tools/build_targets.py --native-output rpm)"; \
		for candidate in "$$package_output/"oh-no-parent-control-[0-9]*.rpm; do \
			case "$$candidate" in *.src.rpm|*.nosrc.rpm) continue ;; esac; \
			test -f "$$candidate" || continue; \
			if [ -z "$$rpm_file" ] || [ "$$candidate" -nt "$$rpm_file" ]; then rpm_file="$$candidate"; fi; \
		done; \
	fi; \
	test -n "$$rpm_file" || (echo 'No binary product RPM in ./output/rpm; run make build-rpm first' >&2; exit 1); \
	step='reading RPM package identity'; \
	rpm_name="$$( $(RPM) -qp --queryformat '%{NAME}' "$$rpm_file")"; \
	[ "$$rpm_name" = oh-no-parent-control ] || { echo 'Unexpected package identity' >&2; exit 1; }; \
	rpm_identity="$$( $(RPM) -qp --queryformat '%{NAME}-%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}' "$$rpm_file")"; \
	action=install; \
	if $(RPM) -q --quiet "$$rpm_identity"; then action=reinstall; fi; \
	echo "Installing $$rpm_file"; \
	step='installing package with DNF'; \
	$(DNF) "$$action" "$$rpm_file"
endef

uninstalldeb:
	$(APT) remove oh-no-parent-control

# Prepare the current app version's snapshot through the guarded helper.
.PHONY: prepare-appsnapshot
prepare-appsnapshot check-system test-all test-all-verify: export ONPC_MAKE_VM := $(value VM)
prepare-appsnapshot:
	@/usr/bin/python3 -IB tools/vm_selection.py --from-make appsnapshot

# Host controller only. The package is installed and checked with pytest inside the
# fixed snapshot-backed VM. Run from a root shell on the development/VM host.
check-system: export ONPC_SYSTEM_VM_IMAGE := $(value VM_IMAGE)
check-system: export ONPC_SYSTEM_LIST := $(value LIST)
check-system: export ONPC_SYSTEM_QUALIFICATION_FAILURE := $(value QUALIFICATION_FAILURE)
check-system: export ONPC_SYSTEM_ARTIFACT_DIR := $(value ARTIFACT_DIR)
check-system: export ONPC_SYSTEM_AREA := $(value AREA)
check-system: export ONPC_SYSTEM_TEST := $(value TEST)
check-system:
	@/usr/bin/python3 -IB tools/vm_selection.py --from-make system

.PHONY: check-system

# Literal values travel through the environment, never through recipe shell
# interpolation. Both listing and execution use the validated category launcher.
check-e2e: export ONPC_E2E_LIST := $(value LIST)
check-e2e: export ONPC_E2E_SCENARIO := $(value SCENARIO)
check-e2e: export ONPC_E2E_ARTIFACT_DIR := $(value ARTIFACT_DIR)
check-e2e: export ONPC_E2E_VM_IMAGE := $(value VM_IMAGE)
check-e2e: export ONPC_E2E_VM := $(value VM)
check-e2e:
	@/usr/bin/python3 -B tests/e2e/runner.py --from-make

.PHONY: check-e2e

TEST_ENV = PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=broker:kiosk:$${PYTHONPATH:-}
PYTEST = $(TEST_ENV) $(PYTHON) -m pytest
UI_TEST_PYTHON ?= $(CURDIR)/.venv/onpc-ui-tests/bin/python

check-unit:
	@tools/run-unit-tests tests/unit -m "unit or contract"

check-component:
	@tools/run-tests component tests/component -m component
	@$(MAKE) --no-print-directory check-child-node
	@$(MAKE) --no-print-directory check-child-gjs
	@$(MAKE) --no-print-directory check-child-shell
	@tools/run-ui-tests --timeout 900s tests/ui -m ui \
		--ignore=tests/ui/test_child_shell_lifecycle.py

check-test-fixtures:
	@tools/run-unit-tests tests/unit/test_fixture_cleanup_safety.py -q
	@$(PYTEST) tests/fixtures/test_runtime.py -q

build-test-fixtures:
	@test -n "$(OUTPUT_DIR)" || (echo 'Usage: make build-test-fixtures OUTPUT_DIR=/tmp/onpc-test-fixtures-.../payload' >&2; exit 2)
	@$(PYTHON) tests/fixtures/build_test_applications.py --output "$(OUTPUT_DIR)"

# Build the explicitly selected package format and deterministic fixture payload.
# The output directory must be a new registered test allocation.
build-test-artifacts:
	@test "$(PACKAGE_FORMAT)" = deb -o "$(PACKAGE_FORMAT)" = rpm || (echo 'build-test-artifacts requires PACKAGE_FORMAT=deb or PACKAGE_FORMAT=rpm' >&2; exit 2)
	@test -n "$(OUTPUT_DIR)" || (echo 'Usage: make build-test-artifacts PACKAGE_FORMAT=deb|rpm OUTPUT_DIR=...' >&2; exit 2)
	@$(PYTHON) tools/build_test_artifacts.py --package-format "$(PACKAGE_FORMAT)" --output "$(OUTPUT_DIR)"

# Build twice in separate explicit directories, then compare package bytes,
# package metadata/contents, fixture digests, and recorded source inputs.
verify-test-artifacts:
	@test -n "$(FIRST_OUTPUT)" && test -n "$(SECOND_OUTPUT)" || (echo 'Usage: make verify-test-artifacts FIRST_OUTPUT=/tmp/onpc-test-artifacts-.../first SECOND_OUTPUT=/tmp/onpc-test-artifacts-.../second' >&2; exit 2)
	@$(MAKE) --no-print-directory build-test-artifacts PACKAGE_FORMAT="$(PACKAGE_FORMAT)" OUTPUT_DIR="$(FIRST_OUTPUT)"
	@$(MAKE) --no-print-directory build-test-artifacts PACKAGE_FORMAT="$(PACKAGE_FORMAT)" OUTPUT_DIR="$(SECOND_OUTPUT)"
	@$(PYTHON) tools/build_test_artifacts.py --compare "$(FIRST_OUTPUT)" "$(SECOND_OUTPUT)"

check-child-shell:
	@tools/run-ui-tests --timeout 360s tests/ui/test_child_shell_lifecycle.py -m ui -q

check-marker:
	@test -n "$(MARKER)" || (echo 'Usage: make check-marker MARKER=unit' >&2; exit 2)
	@$(PYTEST) -m "$(MARKER)"

check-coverage:
	@$(PYTEST) --cov=broker --cov=parent --cov=kiosk --cov=common --cov=tools --cov-branch \
		--cov-report=term-missing --cov-report=html:artifacts/coverage/html \
		--cov-report=xml:artifacts/coverage/coverage.xml

check-shell:
	@$(PYTHON) tools/check_shell.py

check-gjs:
	@$(PYTHON) tools/check_gjs.py

check-static: check-shell check-gjs

test-all:
	@/usr/bin/python3 -IB tools/vm_selection.py --from-make all

test-all-verify:
	@/usr/bin/python3 -IB tools/vm_selection.py --from-make all-verify

.PHONY: test-all test-all-verify check-source

check-source:
	@$(CC) $(CPPFLAGS) $(CFLAGS) -Wall -Wextra -Werror -fsyntax-only tools/pam_oh_no_parent_control.c
	@for file in extension.js $(filter %.js %.mjs,$(EXTENSION_SOURCES)) $(PLASMA_SOURCES) plasma/contents/ui/launcher.js; do node --check "$(CHILD_DIR)/$$file"; done
	@$(PYTHON) tools/verify_test_traceability.py --mode stage
	# Generated allocations and sibling worktrees are not this checkout's source.
	@$(PYTHON) -c 'import ast,pathlib; [ast.parse(p.read_text(), filename=str(p)) for p in pathlib.Path(".").glob("**/*.py") if p.parts[0] not in ("output", ".worktrees") and ".git" not in p.parts]'
	@$(PYTHON) -c 'import pathlib,xml.etree.ElementTree as E; [E.parse(p) for p in pathlib.Path("data").glob("**/*.xml")]; [E.parse(p) for p in pathlib.Path(".").glob("**/*.policy") if p.parts[0] not in ("output", ".worktrees")]'
	@! grep -REn 'org\.freedesktop\.policykit\.imply|ApproveTimeAndApps|Properties.*Set.*(AppFilter|ActiveExtension)' child data/polkit-1
	@! grep -REn 'resource:///org/gnome/shell|AuthPrompt|UnlockDialog|Main\.screenShield|_estimatedTimes' kiosk broker data config tools README.md

check: check-source
	@$(MAKE) --no-print-directory check-unit
	@tools/run-tests component tests/component -m component

.PHONY: translations check-translations update-pot
.PHONY: message-assets
message-assets: $(MESSAGE_ASSET)

$(MESSAGE_ASSET): common/oh_no_parent_control_ui/messages.py tools/export_messages.py
	$(PYTHON) tools/export_messages.py --output "$@"

translations: $(MOFILES)
	@if test -d po/whats-new; then $(PYTHON) -IB tools/whats_new_catalogs.py compile --output "$(LOCALE_OUTPUT)"; fi

.PHONY: check-whats-new-translations
check-whats-new-translations:
	$(PYTHON) -IB tools/whats_new_catalogs.py check

$(LOCALE_OUTPUT)/%/LC_MESSAGES/$(GETTEXT_DOMAIN).mo: po/%.po
	@mkdir -p "$(@D)"
	@set -e; temporary=$$(mktemp "$@.XXXXXX"); trap 'rm -f "$$temporary"' EXIT; \
		msgfmt --check --check-format -o "$$temporary" "$<"; \
		chmod 0644 "$$temporary"; mv "$$temporary" "$@"

check-translations:
	@set -e; for po in $(POFILES); do msgfmt --check --check-format -o /dev/null "$$po"; done

# Extract only explicitly marked presentation strings. Logs are never localized.
# The second pass shares the same domain while respecting JavaScript syntax.
update-pot:
	xgettext --language=Python --from-code=UTF-8 --force-po --sort-output \
		--add-comments=Translators: --keyword=_ --keyword=gettext --keyword=ngettext:1,2 \
		--keyword=pgettext:1c,2 --keyword=npgettext:1c,2,3 \
		--package-name=$(GETTEXT_DOMAIN) --msgid-bugs-address=support@puffyslippers.com \
		--output="$(POTFILE)" $(I18N_PYTHON_SOURCES)
	xgettext --language=JavaScript --from-code=UTF-8 --join-existing --sort-output \
		--add-comments=Translators: --keyword=_ --keyword=gettext --keyword=ngettext:1,2 \
		--keyword=pgettext:1c,2 --keyword=npgettext:1c,2,3 \
		--output="$(POTFILE)" $(I18N_JS_SOURCES)

pack-extension: message-assets translations
	gnome-extensions pack "$(CHILD_DIR)" --force --out-dir=. --schema="$(EXTENSION_SCHEMA)" $(EXTENSION_SOURCES:%=--extra-source=%) $(EXTENSION_PACK_ASSETS:%=--extra-source=%)

install-extension:
	@./setup.sh --install-extension

# Scoped payload module invoked only by setup.sh; shares the packaging manifest.
.PHONY: _install-development-extension
_install-development-extension:
	install -d "$(EXTENSION_DIR)" "$(EXTENSION_DIR)/schemas"
	rm -f $(foreach file,$(OBSOLETE_EXTENSION_SOURCES),"$(EXTENSION_DIR)/$(file)")
	install -m 0644 $(addprefix $(CHILD_DIR)/,metadata.json stylesheet.css extension.js $(EXTENSION_SOURCES)) "$(EXTENSION_DIR)/"
	install -m 0644 $(EXTENSION_BRANDING_ASSETS) common/oh_no_parent_control_ui/diagnostic_catalog.json common/oh_no_parent_control_ui/languages.json LICENSE COPYRIGHT NOTICE "$(EXTENSION_DIR)/"
	install -m 0644 kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt "$(EXTENSION_DIR)/"
	$(PYTHON) tools/export_messages.py --output "$(EXTENSION_DIR)/messages.json"
	$(MAKE) translations LOCALE_OUTPUT="$(EXTENSION_DIR)/locale"
	install -m 0644 "$(CHILD_DIR)/$(EXTENSION_SCHEMA)" "$(EXTENSION_DIR)/schemas/"
	glib-compile-schemas "$(EXTENSION_DIR)/schemas"
	@echo "Installed $(UUID) to $(EXTENSION_DIR)"

# Internal target used by both distribution package wrappers. Keep product-file
# installation declarative so the package has one authoritative payload map.
_install-product-files:
	$(MAKE) translations LOCALE_OUTPUT="$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/locale"
	install -d "$(DESTDIR)$(PREFIX)/bin" "$(DESTDIR)$(LIBEXECDIR)" "$(DESTDIR)$(PAM_MODULE_DIR)"
	install -m 0755 kiosk/oh-no-parent-control "$(DESTDIR)$(PREFIX)/bin/"
	install -m 0755 kiosk/oh-no-parent-control "$(DESTDIR)$(PREFIX)/bin/oh-no-parent-control-child"
	install -m 0755 parent/oh-no-parent-control-parent "$(DESTDIR)$(PREFIX)/bin/"
	install -m 0755 broker/oh-no-parent-control-broker "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0755 broker/oh-no-parent-control-migrate-state "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0755 broker/oh-no-parent-control-uninstall "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0755 packaging/purge.py "$(DESTDIR)$(PREFIX)/bin/oh-no-parent-control-purge"
	install -d "$(DESTDIR)$(DATADIR)/oh-no-parent-control/lifecycle"
	$(PYTHON) packaging/render_lifecycle.py standalone --distribution "$(PACKAGE_DISTRIBUTION)" --phase postrm --output "$(DESTDIR)$(DATADIR)/oh-no-parent-control/lifecycle/postrm"
	chmod 0644 "$(DESTDIR)$(DATADIR)/oh-no-parent-control/lifecycle/postrm"
ifeq ($(PACKAGE_DISTRIBUTION),ubuntu)
	install -m 0755 tools/package_notice "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-package-notice"
	install -d "$(DESTDIR)$(SYSCONFDIR)/apt/apt.conf.d"
	install -m 0644 data/apt/99zz-oh-no-parent-control-reboot-notice "$(DESTDIR)$(SYSCONFDIR)/apt/apt.conf.d/"
endif
ifeq ($(PACKAGE_DISTRIBUTION),fedora)
	install -m 0755 packaging/fedora_pam.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-fedora-pam"
	install -m 0755 packaging/fedora_execution_policy.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-fedora-execution-policy"
	install -D -m 0644 data/pam-configs/onpc-ssh-accounts.cil "$(DESTDIR)$(DATADIR)/oh-no-parent-control/pam/onpc-ssh-accounts.cil"
endif
	install -m 0755 tools/oh-no-parent-control-login-check "$(DESTDIR)$(LIBEXECDIR)/"
	@for role in wellbeing packages; do \
		$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra -Werror $(LDFLAGS) \
			-DKIOSK_LAUNCH_ROLE=\"$$role\" \
			-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-kiosk-$$role" tools/kiosk_session.c || exit 1; \
		chmod 0755 "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-kiosk-$$role"; \
	done
	install -m 0755 tools/oh-no-parent-control-kiosk-lifecycle "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0755 packaging/distro_pam.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-distro-pam"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/lifecycle"
	install -m 0644 packaging/lifecycle_migration.py packaging/distro_pam.py packaging/plasma.py "$(DESTDIR)$(PRODUCT_LIBDIR)/lifecycle/"
	install -D -m 0644 data/pam-configs/oh-no-parent-control-plasma-locker "$(DESTDIR)$(DATADIR)/oh-no-parent-control/pam/oh-no-parent-control-plasma-locker"
ifeq ($(PACKAGE_DISTRIBUTION),fedora)
	install -m 0644 packaging/fedora_selinux.py "$(DESTDIR)$(PRODUCT_LIBDIR)/lifecycle/"
endif
	install -m 0755 tools/execution_policy_ready.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-policy-ready"
	install -m 0755 tools/execution_policy_probe "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-policy-probe"
	clang -target bpfel -O2 -g -fdebug-compilation-dir=. -Wall -Werror \
		-I/usr/include/$(shell $(CC) -dumpmachine) \
		-c tools/snap_policy.bpf.c -o "$(DESTDIR)$(PRODUCT_LIBDIR)/snap_policy.bpf.o"
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra -Werror $(LDFLAGS) \
		-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-snap-policy" tools/snap_policy.c -lbpf
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra -Werror $(LDFLAGS) \
		-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-probe-gate" tools/execution_probe_gate.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra -Werror $(LDFLAGS) \
		-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-probe-witness" tools/execution_probe_witness.c
	chmod 0755 "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-probe-gate" \
		"$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-execution-probe-witness"
	install -m 0755 broker/oh-no-parent-control-query-usage "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0755 tools/session_limit_check.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-session-limit-check"
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=gnu11 -Wall -Wextra -Werror $(LDFLAGS) \
		-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-session-gate" tools/session_gate.c
	chmod 0755 "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-session-gate"
	install -m 0755 tools/session_gate_sync.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-session-gate-sync"
	$(CC) $(CPPFLAGS) $(CFLAGS) -Wall -Wextra -Werror -fPIC -shared $(LDFLAGS) -Wl,-z,defs \
		$(if $(filter fedora,$(PACKAGE_DISTRIBUTION)),-DLOCKER_ADMIN_GROUP='"wheel"') \
		-o "$(DESTDIR)$(PAM_MODULE_DIR)/pam_oh_no_parent_control.so" \
		tools/pam_oh_no_parent_control.c -lpam -ldl
	chmod 0644 "$(DESTDIR)$(PAM_MODULE_DIR)/pam_oh_no_parent_control.so"
	install -m 0755 packaging/package_activation.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-package-activation"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk" "$(DESTDIR)$(PRODUCT_LIBDIR)/broker/oh_no_parent_control" "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui"
	install -m 0644 common/__init__.py "$(DESTDIR)$(PRODUCT_LIBDIR)/common/"
	install -m 0644 $(addprefix common/oh_no_parent_control_ui/,$(COMMON_SOURCES)) "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/"
	install -m 0644 common/oh_no_parent_control_ui/feedback.css "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/icons"
	install -m 0644 $(COMMON_ICONS) "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/icons/"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/rich_editor"
	install -m 0644 common/oh_no_parent_control_ui/rich_editor/application_ui.js common/oh_no_parent_control_ui/rich_editor/quill.js common/oh_no_parent_control_ui/rich_editor/quill.snow.css common/oh_no_parent_control_ui/rich_editor/quill.js.LICENSE.txt common/oh_no_parent_control_ui/rich_editor/LICENSE "$(DESTDIR)$(PRODUCT_LIBDIR)/common/oh_no_parent_control_ui/rich_editor/"
	install -m 0644 $(addprefix kiosk/oh_no_parent_control_kiosk/,$(KIOSK_SOURCES)) kiosk/oh_no_parent_control_kiosk/style.css kiosk/oh_no_parent_control_kiosk/kiosk-background-still.png kiosk/oh_no_parent_control_kiosk/kiosk-background-scenery-clear.png child/request-options.json "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/"
	$(PYTHON) kiosk/oh_no_parent_control_kiosk/lava_artwork.py --source kiosk/oh_no_parent_control_kiosk/kiosk-background-still.png --output "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/lava-heat.bin"
	chmod 0644 "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/lava-heat.bin"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/fonts"
	install -m 0644 kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/fonts/"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/fonts/fusion-pixel"
	install -m 0644 $(KIOSK_CJK_FONT_ASSETS) "$(DESTDIR)$(PRODUCT_LIBDIR)/kiosk/oh_no_parent_control_kiosk/fonts/fusion-pixel/"
	install -d "$(DESTDIR)$(PRODUCT_LIBDIR)/parent/oh_no_parent_control_parent" "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)" "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/schemas"
	install -m 0644 $(addprefix parent/oh_no_parent_control_parent/,$(PARENT_SOURCES)) parent/oh_no_parent_control_parent/style.css parent/oh_no_parent_control_parent/experimental.svg "$(DESTDIR)$(PRODUCT_LIBDIR)/parent/oh_no_parent_control_parent/"
	# GNOME Shell discovers extensions only when the Shell process starts. Keep
	# one immutable system payload discoverable in every session; the broker
	# controls per-child activation through that child's GNOME settings.
	install -m 0644 $(addprefix $(CHILD_DIR)/,metadata.json stylesheet.css extension.js $(EXTENSION_SOURCES)) "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/"
	install -m 0644 $(EXTENSION_BRANDING_ASSETS) common/oh_no_parent_control_ui/diagnostic_catalog.json common/oh_no_parent_control_ui/languages.json LICENSE COPYRIGHT NOTICE "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/"
	install -m 0644 kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/"
	$(PYTHON) tools/export_messages.py --output "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/messages.json"
	$(MAKE) translations LOCALE_OUTPUT="$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/locale"
	install -m 0644 "$(CHILD_DIR)/$(EXTENSION_SCHEMA)" "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/schemas/"
	glib-compile-schemas "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/schemas"
	install -m 0644 $(addprefix broker/oh_no_parent_control/,$(BROKER_SOURCES)) "$(DESTDIR)$(PRODUCT_LIBDIR)/broker/oh_no_parent_control/"
	install -d "$(DESTDIR)$(DATADIR)/dbus-1/system-services" "$(DESTDIR)$(DATADIR)/dbus-1/interfaces"
	install -m 0644 data/dbus-1/system-services/com.puffyslippers.OhNoParentControl1.service "$(DESTDIR)$(DATADIR)/dbus-1/system-services/"
	install -m 0644 data/dbus-1/com.puffyslippers.OhNoParentControl1.xml "$(DESTDIR)$(DATADIR)/dbus-1/interfaces/"
	install -d "$(DESTDIR)$(DATADIR)/polkit-1/actions" "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)"
	# The broker is the trusted Polkit mechanism for both request front ends.
	$(PYTHON) tools/render_polkit_policy.py --template data/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.child.request-own-access.policy.in --branding data/brand.json --output "$(DESTDIR)$(DATADIR)/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.child.request-own-access.policy"
	$(PYTHON) tools/render_polkit_policy.py --template data/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.kiosk.request-access.policy.in --branding data/brand.json --output "$(DESTDIR)$(DATADIR)/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.kiosk.request-access.policy"
	install -d "$(DESTDIR)$(DATADIR)/polkit-1/rules.d"
	install -m 0644 data/polkit-1/rules.d/00-oh-no-parent-control-session.rules "$(DESTDIR)$(DATADIR)/polkit-1/rules.d/"
	install -d "$(DESTDIR)$(DATADIR)/oh-no-parent-control"
ifeq ($(PACKAGE_DISTRIBUTION),ubuntu)
	install -d "$(DESTDIR)$(DATADIR)/pam-configs"
	install -m 0644 data/pam-configs/oh-no-parent-control-session-limits data/pam-configs/oh-no-parent-control-kiosk-only \
		data/pam-configs/oh-no-parent-control-sddm data/pam-configs/oh-no-parent-control-sddm-greeter \
		data/pam-configs/oh-no-parent-control-sddm-fallback "$(DESTDIR)$(DATADIR)/pam-configs/"
	install -m 0644 packaging/ubuntu_plasma.py "$(DESTDIR)$(PRODUCT_LIBDIR)/lifecycle/"
	install -m 0644 data/sddm.conf.d/90-oh-no-parent-control.conf "$(DESTDIR)$(DATADIR)/oh-no-parent-control/"
	# Load Background.qml in the original directory so relative wallpapers still resolve.
	install -d "$(DESTDIR)$(SDDM_THEMES)"
	install -m 0644 data/plasma/Login.qml data/sddm/qmldir "$(DESTDIR)$(SDDM_THEMES)/"
	set -e; for theme in breeze kubuntu kubuntu-light; do \
		dir="$(DESTDIR)$(SDDM_THEMES)/$$theme"; \
		install -d "$$dir"; \
		ln -sfn "../../$$theme" "$$dir/base"; \
		ln -sfn ../Login.qml "$$dir/Login.qml"; \
		ln -sfn ../qmldir "$$dir/qmldir"; \
		for file in Main.qml metadata.desktop theme.conf theme.conf.user faces; do \
			ln -sfn "base/$$file" "$$dir/$$file"; \
		done; \
	done
else ifeq ($(PACKAGE_DISTRIBUTION),fedora)
	# Extend only the greeter's Breeze screen. Re-export the installed module
	# for all other components, including the ordinary account delegate.
	install -d "$(DESTDIR)$(PLASMA_LOGIN_COMPONENTS)/base"
	install -m 0644 data/plasma/Login.qml data/plasmalogin/qmldir "$(DESTDIR)$(PLASMA_LOGIN_COMPONENTS)/"
	install -m 0644 data/plasmalogin/base/qmldir data/plasmalogin/base/Login.qml \
		"$(DESTDIR)$(PLASMA_LOGIN_COMPONENTS)/base/"
	ln -sfn /usr/lib64/qt6/qml/org/kde/breeze/components "$(DESTDIR)$(PLASMA_LOGIN_COMPONENTS)/native"
	install -D -m 0644 data/systemd/user/$(PLASMA_LOGIN_DROPIN) "$(DESTDIR)$(SYSTEMD_USER_DIR)/$(PLASMA_LOGIN_DROPIN)"
endif
	install -d "$(DESTDIR)$(DATADIR)/oh-no-parent-control/plasma-env"
	install -m 0644 $(PLASMA_ENV) "$(DESTDIR)$(DATADIR)/oh-no-parent-control/plasma-env/"
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=gnu11 -Wall -Wextra -Werror $(LDFLAGS) \
		-o "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-plasma-locker-auth" tools/plasma_locker_auth.c -lpam
	chmod 0755 "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-plasma-locker-auth"
	install -m 0755 tools/plasma_locker_check.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-plasma-locker-check"
	install -m 0644 $(addprefix data/systemd/,$(PLASMA_UNITS)) "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/"
	install -D -m 0644 data/systemd/user/$(PLASMA_SESSION_DROPIN) "$(DESTDIR)$(SYSTEMD_USER_DIR)/$(PLASMA_SESSION_DROPIN)"
	install -D -m 0644 data/systemd/oh-no-parent-control-broker.service.d/plasma.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/oh-no-parent-control-broker.service.d/plasma.conf"
	install -D -m 0644 data/tmpfiles.d/oh-no-parent-control-plasma.conf "$(DESTDIR)$(PREFIX)/lib/tmpfiles.d/oh-no-parent-control-plasma.conf"
	install -D -m 0644 data/dbus-1/system.d/oh-no-parent-control-plasma.conf "$(DESTDIR)$(DATADIR)/dbus-1/system.d/oh-no-parent-control-plasma.conf"
	install -m 0644 data/fapolicyd/99-oh-no-parent-control-allow.rules "$(DESTDIR)$(DATADIR)/oh-no-parent-control/"
	install -m 0644 data/systemd/oh-no-parent-control-broker.service "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/"
	install -D -m 0644 data/systemd/systemd-user-sessions.service.d/oh-no-parent-control.conf \
		"$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/systemd-user-sessions.service.d/oh-no-parent-control.conf"
	install -m 0644 data/systemd/oh-no-parent-control-session-gate.service data/systemd/oh-no-parent-control-session-gate.path "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/"
	install -d "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/accounts-daemon.service.d"
	install -m 0644 data/systemd/accounts-daemon.service.d/oh-no-parent-control.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/accounts-daemon.service.d/"
	install -d "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/fapolicyd.service.d"
	install -m 0644 data/systemd/fapolicyd.service.d/oh-no-parent-control-recovery.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/fapolicyd.service.d/"
	install -d "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/display-manager.service.d"
ifeq ($(PACKAGE_DISTRIBUTION),fedora)
	# Keep the probe outside Fedora's SELinux-confined fapolicyd runtime setup.
	install -m 0644 data/fapolicyd/00-oh-no-parent-control-canary.rules "$(DESTDIR)$(DATADIR)/oh-no-parent-control/"
	install -m 0644 data/systemd/fedora/oh-no-parent-control-execution-policy-ready.service "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/"
	install -m 0644 data/systemd/fedora/display-manager.service.d/oh-no-parent-control.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/display-manager.service.d/"
else
	install -m 0644 data/systemd/fapolicyd.service.d/oh-no-parent-control-readiness.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/fapolicyd.service.d/"
	install -m 0644 data/systemd/display-manager.service.d/oh-no-parent-control.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/display-manager.service.d/"
endif
	install -d "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/onpc-execution-probe-.service.d"
	install -m 0644 data/systemd/onpc-execution-probe-.service.d/oh-no-parent-control-timeout.conf "$(DESTDIR)$(SYSTEMD_SYSTEM_DIR)/onpc-execution-probe-.service.d/"
	install -d "$(DESTDIR)$(SYSTEMD_USER_DIR)/gnome-session@oh-no-parent-control.target.d"
	install -m 0644 $(addprefix data/systemd/user/,$(PRODUCT_USER_SERVICES)) "$(DESTDIR)$(SYSTEMD_USER_DIR)/"
	install -d "$(DESTDIR)$(SYSTEMD_USER_DIR)/default.target.wants" "$(DESTDIR)$(DATADIR)/dbus-1/services"
	ln -sf ../oh-no-parent-control-wellbeing.service "$(DESTDIR)$(SYSTEMD_USER_DIR)/default.target.wants/oh-no-parent-control-wellbeing.service"
	install -m 0644 data/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service "$(DESTDIR)$(DATADIR)/dbus-1/services/"
	# Both panel clients load the very same trusted modules, schema and catalogues.
	install -m 0644 $(addprefix child/,$(PLASMA_SOURCES)) "$(DESTDIR)$(SYSTEM_EXTENSION_DIR)/"
	install -m 0644 data/dbus-1/services/$(PLASMA_SERVICE) "$(DESTDIR)$(DATADIR)/dbus-1/services/"
	install -d "$(DESTDIR)$(PLASMA_DIR)/contents/ui"
	install -m 0644 child/plasma/metadata.json "$(DESTDIR)$(PLASMA_DIR)/"
	install -m 0644 $(addprefix child/plasma/contents/ui/,$(PLASMA_UI)) "$(DESTDIR)$(PLASMA_DIR)/contents/ui/"
	install -D -m 0644 data/applications/$(PLASMA_PREFERENCES) "$(DESTDIR)$(DATADIR)/applications/$(PLASMA_PREFERENCES)"
	install -m 0644 data/systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf "$(DESTDIR)$(SYSTEMD_USER_DIR)/gnome-session@oh-no-parent-control.target.d/"
	install -d "$(DESTDIR)$(DATADIR)/gnome-session/sessions" "$(DESTDIR)$(DATADIR)/gdm/greeter/wayland-sessions" "$(DESTDIR)$(DATADIR)/applications" "$(DESTDIR)$(DATADIR)/icons/hicolor/512x512/apps"
	install -m 0644 data/gnome-session/sessions/oh-no-parent-control.session "$(DESTDIR)$(DATADIR)/gnome-session/sessions/"
	install -m 0644 data/wayland-sessions/oh-no-parent-control.desktop "$(DESTDIR)$(DATADIR)/gdm/greeter/wayland-sessions/"
	install -m 0644 data/app_logo_gnome_launcher.png "$(DESTDIR)$(DATADIR)/icons/hicolor/512x512/apps/com.puffyslippers.OhNoParentControl.png"
	install -m 0644 data/applications/com.puffyslippers.OhNoParentControl.desktop "$(DESTDIR)$(DATADIR)/applications/"
	install -m 0644 data/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop "$(DESTDIR)$(DATADIR)/applications/"
	# GNOME only indexes desktop entries the signed-in user can read. The package
	# maintainer script assigns this file to Ubuntu's administrator group.
	install -m 0640 data/applications/com.puffyslippers.OhNoParentControl.Parent.desktop "$(DESTDIR)$(DATADIR)/applications/"
	install -d "$(DESTDIR)$(DATADIR)/oh-no-parent-control" "$(DESTDIR)$(DATADIR)/doc/oh-no-parent-control"
	install -m 0644 config/config.example.json $(BRANDING_ASSETS) $(PARENT_TITLEBAR_ASSET) data/app_logo_gnome_launcher.png data/kiosk_account_icon.png LICENSE COPYRIGHT NOTICE "$(DESTDIR)$(DATADIR)/oh-no-parent-control/"
	install -m 0644 data/dbus-1/system.d/com.puffyslippers.OhNoParentControl1.conf.in "$(DESTDIR)$(DATADIR)/oh-no-parent-control/"
	install -m 0755 tools/provision.py "$(DESTDIR)$(LIBEXECDIR)/oh-no-parent-control-provision"
	install -m 0644 LICENSE COPYRIGHT NOTICE "$(DESTDIR)$(DATADIR)/doc/oh-no-parent-control/"
	install -d "$(DESTDIR)$(DATADIR)/man/man1"
	install -m 0644 $(addprefix packaging/man/,$(MANPAGES)) "$(DESTDIR)$(DATADIR)/man/man1/"
	ln -sf oh-no-parent-control.1 "$(DESTDIR)$(DATADIR)/man/man1/oh-no-parent-control-child.1"
	$(PYTHON) -B packaging/stage_distribution.py --distribution "$(PACKAGE_DISTRIBUTION)" --root "$(DESTDIR)"
ifneq ($(GENERATE_ACTIVATION_MANIFEST),0)
	$(MAKE) --no-print-directory _generate-package-activation-manifest DESTDIR="$(DESTDIR)" PREFIX="$(PREFIX)" SYSCONFDIR="$(SYSCONFDIR)" LIBEXECDIR="$(LIBEXECDIR)" DATADIR="$(DATADIR)" SYSTEMD_SYSTEM_DIR="$(SYSTEMD_SYSTEM_DIR)" SYSTEMD_USER_DIR="$(SYSTEMD_USER_DIR)" PRODUCT_LIBDIR="$(PRODUCT_LIBDIR)" PAM_MODULE_DIR="$(PAM_MODULE_DIR)" PACKAGE_DISTRIBUTION="$(PACKAGE_DISTRIBUTION)"
endif

_generate-package-activation-manifest:
	$(PYTHON) packaging/package_activation.py generate --root "$(if $(strip $(DESTDIR)),$(DESTDIR),/)" --output "$(DESTDIR)$(DATADIR)/oh-no-parent-control/package-activation.json" $(foreach path,$(ACTIVATION_MANIFEST_PATHS),--include "$(patsubst /%,%,$(path))")

check-child-node:
	@tools/run-tests child-node

check-child-gjs:
	@tools/run-tests child-gjs
