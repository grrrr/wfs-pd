#!/usr/bin/env python3
"""The [wfs.spkcalc] external against tools/wfsmodel.py: tests/calctest.py with the external in front of the abstraction.

    python3 spkcalctest.py [n_cases] [seed]     (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h; in Docker: tests/docker/run.sh python3 ...)

calctest.py builds ext/wfs.spkcalc/wfs.spkcalc.c into its temporary folder when SPKCALC_EXT is set; Pd loads that binary
before the abstraction lib/wfs.spkcalc.pd, so [wfs.calc] runs its speaker loop on the C code."""
import os, subprocess, sys

here = os.path.dirname(os.path.abspath(__file__))
env = dict(os.environ, SPKCALC_EXT="1")
sys.exit(subprocess.run([sys.executable, os.path.join(here, "..", "..", "..", "tests", "calctest.py")] + sys.argv[1:], env=env).returncode)
