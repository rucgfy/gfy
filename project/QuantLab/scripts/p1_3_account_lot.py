"""Run the P1.3 four-group account-lot and minimum-commission decomposition."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.experiments.account_lot_decomposition import main

if __name__ == "__main__":
    raise SystemExit(main())
