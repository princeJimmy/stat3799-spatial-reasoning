from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for server_dir in (
    "locate",
    "depth",
    "pose",
    "segment",
):
    sys.path.insert(0, str(ROOT / "tool_servers" / server_dir))
