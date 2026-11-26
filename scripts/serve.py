"""Start the Plans Overlay local web server (thin wrapper).

    python serve.py                 # http://127.0.0.1:8765
    python serve.py --port 9000 --open

All logic lives in revdiff.server; this stays a stable entry point so
``python scripts/serve.py`` keeps working for every install guide.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from revdiff import server  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(server.main(sys.argv[1:]))
