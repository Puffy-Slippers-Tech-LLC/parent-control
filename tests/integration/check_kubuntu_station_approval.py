#!/usr/bin/python3
"""Qualify a real approval from the request station opened at SDDM."""

import sys

from check_graphical_smoke import main as smoke
from private_artifacts import require
from tools.test_storage import named_input
from vm_config import selected


if __name__ == '__main__':
    require(selected().family == 'kubuntu26.04-x86_64', 'station-approval:kubuntu-required')
    sys.exit(smoke(assets=named_input(), provision_credentials=True, sddm_sign_in='station-approval'))
