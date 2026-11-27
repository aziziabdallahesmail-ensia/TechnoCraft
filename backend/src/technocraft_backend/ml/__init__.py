"""SATIM Pulse backend."""
import os as _os

# torch, LightGBM and XGBoost each ship an OpenMP runtime; loaded in one process (deep-ensemble
# consensus + forecaster) they can abort with "OMP: Error #179". Single-threaded OpenMP is also
# what keeps every model bit-for-bit deterministic. Must run before any of them is imported.
_os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
_os.environ.setdefault("OMP_NUM_THREADS", "1")
