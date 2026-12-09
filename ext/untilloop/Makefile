# [untilloop]: the counting loop as a Pd external for host Pd (the abstraction lib/untilloop.pd is the vanilla fallback).
#   make PDINCLUDEDIR=/path/to/pure-data/src
#   make test        the external against its abstraction (tests/untiltest.py; PD=/path/to/pd)
lib.name = untilloop
class.sources = untilloop.c

# Pd tries a binary before an abstraction of the same name: where this loads it shadows ../../lib/untilloop.pd

PDLIBBUILDER_DIR = ../tapmatrix/pd-lib-builder
include $(PDLIBBUILDER_DIR)/Makefile.pdlibbuilder

.PHONY: test
test:
	PDINCLUDE=$(PDINCLUDEDIR) python3 tests/untiltest.py
