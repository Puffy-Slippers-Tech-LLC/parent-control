"""Reduce software rendering overhead for two-dimensional GTK windows.

The request form needs GTK's 3D renderer for the gateway perspective.
"""

import os
from pathlib import Path


def configure_renderer():
    # Software GL compiles shaders and maintains a separate texture cache
    # for every process, including windows on inactive desktops.
    if "GSK_RENDERER" in os.environ:
        return
    if os.environ.get("LIBGL_ALWAYS_SOFTWARE") == "1" or not any(Path("/dev/dri").glob("renderD*")):
        os.environ["GSK_RENDERER"] = "cairo"
