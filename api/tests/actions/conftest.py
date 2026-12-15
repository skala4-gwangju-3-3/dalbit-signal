import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "signal"))
from _dbenv import real_db  # noqa: E402,F401  (fixture)
