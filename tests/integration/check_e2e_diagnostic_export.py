#!/usr/bin/python3
"""Qualify API exports, archived contents and draft preservation."""
import sys
from check_graphical_smoke import main as smoke
from tools.test_storage import named_input


def main():
    return smoke(assets=named_input(), provision_credentials=True, diagnostic_export=True)


if __name__ == '__main__':
    sys.exit(main())
