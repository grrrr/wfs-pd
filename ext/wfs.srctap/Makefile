# [wfs.srctap]: the srctap, a Pd external for host Pd (the abstraction lib/wfs.srctap.pd is the fallback).
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        the external against its abstraction (tests/srctaptest.py; PD=/path/to/pd)
lib.name = wfs.srctap
class.sources = wfs.srctap.c

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder

.PHONY: test
test:
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/srctaptest.py
