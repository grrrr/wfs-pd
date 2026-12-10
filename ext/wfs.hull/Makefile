# [wfs.hull]: the hull, a Pd external for host Pd (the abstraction lib/wfs.hull.pd is the fallback).
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        the external against its abstraction (tests/hulltest.py; PD=/path/to/pd)
lib.name = wfs.hull
class.sources = wfs.hull.c

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder

.PHONY: test
test:
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/hulltest.py
