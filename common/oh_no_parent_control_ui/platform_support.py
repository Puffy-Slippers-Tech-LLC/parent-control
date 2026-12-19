"""Whether the running OS is an officially supported product family.

The package carries data/platform-support.json, generated from the development
registry. The configured login manager distinguishes families that share
an OS ID and package. Missing sign-in hooks do not change the family.
An unknown family or unreadable map counts as unsupported.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
import json
import platform

from .build_info import data_dir


@dataclass(frozen=True)
class Platform:
    family: str
    # Operating-system name and version for display, e.g. "Ubuntu 26.10".
    name: str
    official_support: bool


def distribution_id(os_id: str, *, manager: str) -> str:
    return "kubuntu" if manager == "sddm" and os_id == "ubuntu" else os_id


def detect(release: dict[str, str], machine: str, support: dict, *, manager: str) -> Platform:
    os_id = distribution_id(release.get("ID", ""), manager=manager)
    version = release.get("VERSION_ID", "")
    name = "Kubuntu" if os_id == "kubuntu" else release.get("NAME", "Linux")
    family = f"{os_id}{version}"
    if os_id == "fedora":
        if manager == "plasmalogin":
            family += "-kde"
            name = "Fedora KDE"
        elif manager != "gdm":
            # In particular, an upgrade may have retained SDDM.
            return Platform("unknown", f"{name} {version}".strip(), False)
    family += f"-{machine}"
    name = f"{name} {version}".strip()
    return Platform(family, name, support.get(family) is True)


@cache
def current(*, manager: str) -> Platform:
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    try:
        support = json.loads((data_dir() / "platform-support.json").read_text(encoding="utf-8"))
        support = support["official_support"]
        if not isinstance(support, dict):
            raise ValueError("official_support must be an object")
    except (OSError, ValueError, KeyError, TypeError):
        support = {}
    return detect(release, platform.machine(), support, manager=manager)
