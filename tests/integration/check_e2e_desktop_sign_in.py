#!/usr/bin/python3
"""Qualify desktop sign-in by command with accounts the GNOME-only rule leaves alone."""
import sys
from check_graphical_smoke import main as smoke
from tools.test_storage import named_input


def main():
    return smoke(assets=named_input(), provision_credentials=True,
                 challenges=True, challenge_profile='desktop-sign-in')


if __name__ == '__main__':
    sys.exit(main())
