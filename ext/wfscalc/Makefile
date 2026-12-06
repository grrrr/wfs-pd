# [wfscalc]: delay and gain of all speakers for one source (WFS), a Pd external for host Pd.
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        core against tools/wfsmodel.py (tests/test_core.py), then the external against its abstraction
#                    and the model in Pd (tests/equivtest.py; PD=/path/to/pd)
lib.name = wfscalc
class.sources = wfscalc.c

# the vanilla fallback: an abstraction with the same interface, installed next to the binary
# (in one folder Pd tries the binary first, so it only runs where no binary loads)
datafiles = wfscalc.pd

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder
wfscalc.$(extension).o: wfscalc_core.h

.PHONY: test
test:
	python3 tests/test_core.py
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/equivtest.py
