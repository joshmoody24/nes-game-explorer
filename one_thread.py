"""One thread per process for numpy's math library, unless the environment already says otherwise. Import this before
anything that imports numpy: the library reads these only when it loads.

Each worker is one emulator on one core: a per-step matrix multiply (learned places) that spawned a thread per core in
every worker ran 16 parallel runs at 70 frames/s each, and a wrapper that loaded numpy before go_explore could set
these took ~6 cores per run (audit, Dec 19). Child processes inherit them."""
import os

for _variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_variable, "1")
