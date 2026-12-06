# [wfs.srcparam]: the per-update source parameters of wfs.src~ (sigma, air-damping cutoff, tc and tap lists), a Pd external.
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        core against tools/wfsmodel.py (tests/test_core.py), then the external against its abstraction in Pd
lib.name = wfs.srcparam
class.sources = wfs.srcparam.c

# the vanilla fallback (same interface) is ../../lib/wfs.srcparam.pd, next to wfs.src~.pd;
# Pd tries a binary before an abstraction of the same name

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder
wfs.srcparam.$(extension).o: wfs_srcparam_core.h

.PHONY: test
test:
	python3 tests/test_core.py
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/equivtest.py
