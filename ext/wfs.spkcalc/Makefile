# [wfs.spkcalc]: delay and gain of one speaker, a Pd external for host Pd (the abstraction lib/wfs.spkcalc.pd is the fallback).
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        the external against the model (tests/spkcalctest.py: tests/calctest.py with the external; PD=/path/to/pd)
lib.name = wfs.spkcalc
class.sources = wfs.spkcalc.c

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder

.PHONY: test
test:
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/spkcalctest.py
