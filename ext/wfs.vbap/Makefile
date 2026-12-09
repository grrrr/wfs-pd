# [wfs.vbap]: the VBAP pair of the hybrid's high band, a Pd external for host Pd (the abstraction lib/wfs.vbap.pd is the fallback).
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        the external against its abstraction (tests/vbaptest.py; PD=/path/to/pd)
lib.name = wfs.vbap
class.sources = wfs.vbap.c

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder

.PHONY: test
test:
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/vbaptest.py
