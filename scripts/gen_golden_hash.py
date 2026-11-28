"""Print the golden realization hash for Root_Seed 20261120 (task 6.7)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import numpy  # noqa: E402

from ghostshift.engine.realization import draw_realization, realization_hash  # noqa: E402

print(realization_hash(draw_realization(20261120)))
print(numpy.__version__)
print(sys.version.split()[0])
