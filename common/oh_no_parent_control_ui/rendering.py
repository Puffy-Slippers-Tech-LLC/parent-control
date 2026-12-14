"""Rendering setup shared by the GTK apps."""

import os
from pathlib import Path


def add_product_icons(display):
    """Find the product's own icons, whichever icon theme the desktop uses."""
    from gi.repository import Gtk
    Gtk.IconTheme.get_for_display(display).add_search_path(
        str(Path(__file__).with_name("icons")))


def configure_renderer():
    """Reduce software rendering overhead for two-dimensional GTK windows.

    The request form needs GTK's 3D renderer for the gateway perspective.
    """
    # Software GL compiles shaders and maintains a separate texture cache
    # for every process, including windows on inactive desktops.
    if "GSK_RENDERER" in os.environ:
        return
    if os.environ.get("LIBGL_ALWAYS_SOFTWARE") == "1" or not any(Path("/dev/dri").glob("renderD*")):
        os.environ["GSK_RENDERER"] = "cairo"
