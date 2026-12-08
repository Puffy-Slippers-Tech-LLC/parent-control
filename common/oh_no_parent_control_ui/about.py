"""Brand-backed About dialog shared by the GTK front ends."""

from __future__ import annotations

from common.oh_no_parent_control_ui import messages as m
from common.oh_no_parent_control_ui.translation_widgets import (
    localized, set_text, accessible_text, context_for, set_portal_uri,
    register_retranslation,
)
from .localization import portal_url

import json
from pathlib import Path
from urllib.parse import quote

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk

from .accessibility import (
    add_identified_window_controls,
    describe_control,
    set_automation_id,
)
from .build_info import data_dir as _data_dir, source_commit
from .dialog_layout import FittedDialogContent


_ABOUT_LOGO_WIDTH = 126
_ABOUT_LOGO_HEIGHT = 128
_PRIVACY_URL = "https://tech.puffyslippers.com/oh-no-parent-control/privacy/"
_SOURCE_URL = "https://github.com/Puffy-Slippers-Tech-LLC/parent-control/commit/"


def branding_asset_path(filename: str) -> Path:
    """Return a package-installed branding asset without accepting path traversal."""
    if not filename or Path(filename).name != filename:
        raise ValueError("branding asset filename must be a plain filename")
    return _data_dir() / filename


def _load_json(name: str) -> dict:
    value = json.loads((_data_dir() / name).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain a JSON object")
    return value


def branding() -> dict:
    """Return the product's shared, package-installed branding data."""
    values = _load_json("brand.json")
    for name in ("app_name", "vendor_name", "app_url", "help_url", "contact"):
        if not isinstance(values.get(name), str) or not values[name]:
            raise ValueError(f"brand.json {name} must be a non-empty string")
    return values


def app_name() -> str:
    """Return the product name from the shared branding record."""
    return branding()["app_name"]


def app_version() -> str:
    """Return the release version declared by this installed application."""
    version = _load_json("app.json").get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("app.json version must be a non-empty string")
    return version


def _launch_uri(uri: str) -> None:
    Gio.AppInfo.launch_default_for_uri(uri, None)


def _version_label(links_enabled: bool) -> Gtk.Label:
    version = app_version()
    commit = source_commit()
    link = bool(commit and links_enabled)
    if commit:
        commit_id = commit[:7]
        if link:
            version = GLib.markup_escape_text(version)
            commit_id = f'<a href="{_SOURCE_URL}{commit}">{commit_id}</a>'
        text = m.VERSION_WITH_COMMIT % {"app_version": version, "commit_id": commit_id}
    else:
        text = m.VERSION_APP_VERSION_S % {"app_version": version}
    label = localized(Gtk.Label, label=text, use_markup=link, wrap=True,
                      justify=Gtk.Justification.CENTER, halign=Gtk.Align.CENTER,
                      css_classes=["dim-label"])
    set_automation_id(label, "about-version")
    return label


def _detail_row(icon_name: str | None, label: str, value: str, uri: str | None, *,
                links_enabled: bool, icon_filename: str | None = None) -> Gtk.Box:
    row = Gtk.Box(spacing=16, margin_top=8, margin_bottom=8)
    identity = label.lower().replace(" ", "-")
    set_automation_id(row, f"about-{identity}-row")
    icon = (Gtk.Image.new_from_file(str(_data_dir() / icon_filename))
            if icon_filename else Gtk.Image(icon_name=icon_name))
    icon.set_pixel_size(32)
    icon.set_valign(Gtk.Align.CENTER)
    row.append(icon)
    copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
    label_widget = localized(Gtk.Label, label=label, xalign=0, css_classes=["about-detail-label"])
    set_automation_id(label_widget, f"about-{identity}-label")
    copy.append(label_widget)
    if uri and links_enabled:
        # LinkButton delegates activation to GTK's URI launcher.  Besides
        # handling pointer clicks, this makes the links reachable by keyboard
        # and exposes their target to assistive technology.
        value_widget = Gtk.LinkButton.new_with_label(uri, value)
        set_portal_uri(value_widget, uri)
        set_text(value_widget, 'label', value)
        value_widget.set_halign(Gtk.Align.START)
        value_widget.add_css_class("about-link")
        value_widget.add_css_class("about-detail-value")
    else:
        value_widget = localized(Gtk.Label, label=value, xalign=0,
                                 css_classes=["about-detail-value"])
    if isinstance(value_widget, Gtk.LinkButton):
        describe_control(
            value_widget, m.ABOUT_DETAIL_LABEL % {'label': label, 'value': value},
            m.OPEN_ABOUT_DETAIL % {'label': label},
            automation_id=f"about-{identity}-value",
        )
    else:
        set_automation_id(value_widget, f"about-{identity}-value")
    if uri and value == uri:
        # The Website row displays the URL itself, including in the kiosk where
        # it is plain text. Keep its copy and accessible name in the same locale
        # as the destination without retaining the native widget in a closure.
        native = value_widget.weak_ref()

        def refresh_url(_translations):
            widget = native()
            current_uri = portal_url(uri, context_for(widget).language)
            set_text(widget, 'label', current_uri)
            if isinstance(widget, Gtk.LinkButton):
                accessible_text(widget, [Gtk.AccessibleProperty.LABEL], [
                    m.ABOUT_DETAIL_LABEL % {'label': label, 'value': current_uri},
                ])

        register_retranslation(value_widget, refresh_url)
    copy.append(value_widget)
    row.append(copy)
    return row


class _AboutLogo(Gtk.Widget):
    """Render the full-resolution launcher artwork at the original logo size."""

    __gtype_name__ = "OhNoAboutLogo"

    def __init__(self):
        super().__init__()
        self._texture = Gdk.Texture.new_from_filename(
            str(branding_asset_path("app_logo_gnome_launcher.png")),
        )

    def do_measure(self, orientation, _for_size):
        size = (_ABOUT_LOGO_WIDTH if orientation == Gtk.Orientation.HORIZONTAL
                else _ABOUT_LOGO_HEIGHT)
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        width = self.get_width()
        height = self.get_height()
        if width <= 0 or height <= 0:
            return
        texture_width = self._texture.get_width()
        texture_height = self._texture.get_height()
        scale = min(width / texture_width, height / texture_height)
        paint_width = texture_width * scale
        paint_height = texture_height * scale
        bounds = Graphene.Rect().init(
            (width - paint_width) / 2,
            (height - paint_height) / 2,
            paint_width,
            paint_height,
        )
        snapshot.append_scaled_texture(
            self._texture, Gsk.ScalingFilter.TRILINEAR, bounds,
        )


class AboutDialog(Gtk.Window):
    """A modal product About dialog.

    ``links_enabled=False`` keeps kiosk information visible without offering
    browser, mail-client, or local-file launches.
    """

    def __init__(self, parent: Gtk.Window, *, links_enabled: bool = True):
        values = branding()
        super().__init__(title=m.ABOUT, transient_for=parent, modal=True)
        set_text(self, 'title', m.ABOUT)
        set_automation_id(self, "about-dialog")
        self.add_css_class("about-dialog")
        header = Gtk.HeaderBar()
        add_identified_window_controls(header, "about-window-controls")
        self.set_titlebar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                          margin_top=18, margin_bottom=18,
                          margin_start=24, margin_end=24)

        logo = _AboutLogo()
        logo.set_halign(Gtk.Align.CENTER)
        logo.set_margin_top(16)
        content.append(logo)
        title = localized(Gtk.Label, label=values["app_name"], css_classes=["title-1"],
                          halign=Gtk.Align.CENTER, margin_top=10)
        set_automation_id(title, "about-product-name")
        content.append(title)
        content.append(_version_label(links_enabled))
        content.append(localized(Gtk.Label, label=m.HELPING_FAMILIES_BUILD_HEALTHY_DIGITAL_HABITS,
                                 css_classes=["dim-label"], halign=Gtk.Align.CENTER,
                                 margin_bottom=16))
        content.append(Gtk.Separator())
        content.append(_detail_row(None, m.WEBSITE, values["app_url"],
                                   values["app_url"], links_enabled=links_enabled,
                                   icon_filename="company_icon_32.png"))
        content.append(_detail_row("security-high-symbolic", m.PRIVACY,
                                   m.PRIVACY_POLICY, _PRIVACY_URL,
                                   links_enabled=links_enabled))
        subject = f"{values['app_name']}: Feedbacks"
        # Some mail clients display '+' from form-style query encoding
        # literally. Percent encoding is unambiguous for a mailto URI.
        email_uri = f"mailto:{values['contact']}?subject={quote(subject, safe='')}"
        content.append(_detail_row("mail-unread-symbolic", m.SUPPORT, values["contact"],
                                   email_uri, links_enabled=links_enabled))
        license_path = _data_dir() / "LICENSE"
        content.append(_detail_row("text-x-generic-symbolic", m.LICENSE,
                                   "GNU General Public License v3.0",
                                   license_path.as_uri(), links_enabled=links_enabled))
        notices_path = _data_dir() / "NOTICE"
        content.append(_detail_row("dialog-information-symbolic", m.LEGAL_NOTICES,
                                   m.MALCONTENT_INTEGRATION_AND_BUNDLED_FONT_NOTICES,
                                   notices_path.as_uri(), links_enabled=links_enabled))
        integration_notice = localized(Gtk.Label, 
            label=(m.USES_THE_SEPARATELY_INSTALLED_MALCONTENT_PARENTAL_CONTROLS_SERVI),
            wrap=True, justify=Gtk.Justification.CENTER, halign=Gtk.Align.FILL,
            css_classes=["dim-label"], margin_top=4,
        )
        set_automation_id(integration_notice, "about-integration-notice")
        content.append(integration_notice)
        content.append(Gtk.Box(vexpand=True))
        copyright_notice = localized(Gtk.Label, 
            label=m.COPYRIGHT % {'vendor': values['vendor_name']},
            justify=Gtk.Justification.CENTER, css_classes=["dim-label"],
            halign=Gtk.Align.CENTER,
        )
        set_automation_id(copyright_notice, "about-copyright")
        content.append(copyright_notice)
        # Legal notices must remain reachable on short or scaled displays.
        scroller = Gtk.ScrolledWindow(
            child=content, hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True, focusable=True,
        )
        set_automation_id(scroller, "about-content")
        self.set_child(FittedDialogContent(scroller, 460, 680))


def open_help(owner: Gtk.Window, section: str = "") -> None:
    """Open the product help page, or one of its sections, in the registered browser."""
    uri = portal_url(branding()["help_url"], context_for(owner).language)
    _launch_uri(f"{uri}#{section}" if section else uri)
