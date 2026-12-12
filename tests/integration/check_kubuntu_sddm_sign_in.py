#!/usr/bin/python3
"""Qualify fresh SDDM password entry and the installed Plasma destination."""

import sys

from check_graphical_smoke import main as smoke
from private_artifacts import require
from tools.test_storage import named_input
from vm_config import selected


if __name__ == '__main__':
    require(selected().family == 'kubuntu26.04-x86_64', 'sddm-sign-in:kubuntu-required')
    sys.exit(smoke(assets=named_input(), provision_credentials=True, sddm_sign_in=True))
