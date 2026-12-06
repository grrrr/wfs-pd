# [wfs.calc]: delay and gain of all speakers for one source (WFS), a Pd external for host Pd.
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        core against tools/wfsmodel.py (tests/test_core.py), then the external against its abstraction
#                    and the model in Pd (tests/equivtest.py; PD=/path/to/pd)
lib.name = wfs.calc
class.sources = wfs.calc.c

# the vanilla fallback (an abstraction with the same interface) is ../../lib/wfs.calc.pd, next to wfs.mcvoice~.pd;
# Pd tries a binary before an abstraction of the same name, so it only runs where no binary loads

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder
wfs.calc.$(extension).o: wfs_calc_core.h

.PHONY: test
test:
	python3 tests/test_core.py
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/equivtest.py
