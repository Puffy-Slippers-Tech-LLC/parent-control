"""Whether the running OS is an officially supported product family.

The package carries data/platform-support.json, generated from the development
registry. A family is ``<os-release ID><VERSION_ID>-<machine>``, for example
``ubuntu26.10-x86_64``. Stock Kubuntu ships Ubuntu's os-release, so Ubuntu with
the Plasma sign-in pairing is the Kubuntu family. A family missing from that map,
or an unreadable map or os-release, counts as not officially supported.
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


def distribution_id(os_id: str, *, plasma: bool) -> str:
    return "kubuntu" if plasma and os_id == "ubuntu" else os_id


def detect(release: dict[str, str], machine: str, support: dict, *, plasma: bool) -> Platform:
    if distribution_id(release.get("ID", ""), plasma=plasma) == "kubuntu":
        release = {**release, "ID": "kubuntu", "NAME": "Kubuntu"}
    family = f"{release.get('ID', '')}{release.get('VERSION_ID', '')}-{machine}"
    name = f"{release.get('NAME', 'Linux')} {release.get('VERSION_ID', '')}".strip()
    return Platform(family, name, support.get(family) is True)


@cache
def current(*, plasma: bool) -> Platform:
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
    return detect(release, platform.machine(), support, plasma=plasma)
