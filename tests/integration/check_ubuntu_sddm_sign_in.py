#!/usr/bin/python3
"""Qualify SDDM selected on Ubuntu, GDM automatic sign-in and GDM's restoration."""

import sys

from check_graphical_smoke import main as smoke
from private_artifacts import require
from tools.test_storage import named_input
from vm_config import selected


if __name__ == '__main__':
    require(selected().family == 'ubuntu26.04-x86_64', 'sddm-sign-in:ubuntu-required')
    sys.exit(smoke(assets=named_input(), provision_credentials=True, sddm_sign_in='ubuntu'))
