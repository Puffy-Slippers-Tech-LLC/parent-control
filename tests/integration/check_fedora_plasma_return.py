#!/usr/bin/python3
"""Qualify password entry and continued keyboard input on stock Fedora KDE."""

import sys

from check_graphical_smoke import main
from private_artifacts import require
from vm_config import selected


if __name__ == '__main__':
    require(selected().family in ('fedora44-kde-x86_64', 'fedora45-kde-x86_64'),
            'plasma-return:fedora-kde-required')
    sys.exit(main(provision_credentials=True, fedora_plasma_return=True))
