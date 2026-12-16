"""`python -m brillq_signal` runs the same command line tool as `brillq-signal`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
