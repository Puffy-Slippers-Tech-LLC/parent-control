"""Development-only fixtures for the parent UI preview."""

import copy
from pathlib import Path

from common.oh_no_parent_control_ui.grant_client import GrantStatus
from common.oh_no_parent_control_ui.platform_support import Platform
from common.oh_no_parent_control_ui.test_identities import preview_users

PREVIEW_USERS = preview_users("child")
# The preview shows the notice a parent sees on a not officially supported OS.
PREVIEW_PLATFORM = Platform("ubuntu26.10-x86_64", "Ubuntu 26.10", False)
PREVIEW_THUNDERBIRD_ICON = str(Path(__file__).with_name("thunderbird-default128.png"))
PREVIEW_PREFERENCES = {
    1001: {
        "parent_control_enabled": True,
        "daily_time_limit_minutes": 90,
        "apps": {
            "thunderbird_thunderbird.desktop": {
                "state": "allowed",
                "targets": ["/snap/bin/thunderbird"],
                "patterns": ["ABC"],
                "user_saved_match_rule": True,
            },
            "lunarclient.desktop": {
                "state": "permanent",
                "targets": ["/home/riley/Applications/Lunar Client-3.8.0.AppImage"],
                "patterns": ["/home/riley/Applications/Lunar Client-*.AppImage"],
                "user_saved_match_rule": True,
            },
            "com.mojang.Minecraft.desktop": {
                "state": "conditional",
                "targets": ["app/com.mojang.Minecraft/x86_64/stable"],
                "patterns": [],
                "user_saved_match_rule": False,
            },
            "steam.desktop": {
                "state": "conditional",
                "targets": ["/usr/bin/steam"],
                "patterns": [],
                "user_saved_match_rule": False,
            },
        },
        "request": {},
    },
    1002: {
        "parent_control_enabled": False,
        "daily_time_limit_minutes": 60,
        "apps": {},
        "request": {},
    },
}
PREVIEW_APPS = (
    {
        "id": "thunderbird_thunderbird.desktop",
        "name": "Thunderbird",
        "description": "Email and calendar",
        "icon": PREVIEW_THUNDERBIRD_ICON,
        "targets": ["/snap/bin/thunderbird"],
        "suggested_patterns": ["ABC"],
    },
    {
        "id": "lunarclient.desktop",
        "name": "Lunar Client",
        "description": "Play Minecraft",
        "icon": "lunar-client",
        "targets": ["/home/riley/Applications/Lunar Client-3.8.0.AppImage"],
        "suggested_patterns": ["/home/riley/Applications/Lunar Client-*.AppImage"],
    },
    {
        "id": "com.mojang.Minecraft.desktop",
        "name": "Minecraft",
        "description": "Play Minecraft",
        "icon": "com.mojang.Minecraft",
        "targets": ["app/com.mojang.Minecraft/x86_64/stable"],
        "suggested_patterns": [],
    },
    {
        "id": "steam.desktop",
        "name": "Steam",
        "description": "Play games",
        "icon": "steam",
        "targets": ["/usr/bin/steam"],
        "suggested_patterns": [],
    },
)


class PreviewBrokerClient:
    """In-memory representative data for GUI work without system services."""

    def __init__(self):
        self._preferences = copy.deepcopy(PREVIEW_PREFERENCES)
        self._revoked = set()
        self._language = ""
        self._whats_new_seen = False

    def get_own_whats_new(self):
        from broker.oh_no_parent_control.whats_new import read_history, product_version
        from common.oh_no_parent_control_ui.about import app_version
        version = product_version(app_version())
        records = read_history(Path(__file__).resolve().parents[2] / 'docs/VersionHistory.md')
        return {'product_version': version, 'records': [dict(record, auto_show=False)
                for record in records if record['ProductVersion'] == version]}

    def acknowledge_own_whats_new(self, _version):
        self._whats_new_seen = True
        return self.get_own_whats_new()

    def get_own_language(self):
        return self._language

    def set_own_language(self, language):
        self._language = language
        return language

    def list_users(self):
        return PREVIEW_USERS

    def get_preferences(self, uid):
        return copy.deepcopy(self._preferences[uid])

    def recover_child_extension(self, uid):
        return self._preferences[uid]["parent_control_enabled"]

    def get_policy_warnings(self, _uid):
        return []

    def list_apps(self, _uid):
        return copy.deepcopy(PREVIEW_APPS)

    def list_running_soft_blocked_apps(self, uid):
        return [app_id for app_id, policy in self._preferences[uid]["apps"].items()
                if policy["state"] == "conditional"]

    def get_screen_time_status(self, uid):
        daily = 47 * 60
        saved = 0 if uid in self._revoked else 8 * 60
        return GrantStatus(0, 0, daily, saved, daily + saved, 0, saved, "none", 0, 0, False), None

    def set_preferences(self, uid, value):
        self._preferences[uid] = copy.deepcopy(value)
        return self.get_preferences(uid)

    def set_parent_control(self, uid, enabled, daily_limit_minutes):
        preferences = self._preferences[uid]
        preferences["parent_control_enabled"] = enabled
        preferences["daily_time_limit_minutes"] = daily_limit_minutes
        return self.get_preferences(uid)

    def revoke_one_time_grant(self, uid):
        self._revoked.add(uid)
