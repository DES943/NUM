CXX ?= c++
CXXFLAGS ?= -O3 -std=c++17 -Wall -Wextra
ifeq ($(shell uname -m),aarch64)
CXXFLAGS += -mtune=cortex-a53
endif
# Le même décodeur NUM Link qu'en production sur la N0110.
WIRE ?= $(if $(wildcard ../../wire.h),../../wire.h,../../../../apps/strates/wire.h)
CPPFLAGS += -Isrc -I../../src -I$(dir $(WIRE))
SRC = $(wildcard src/*.cpp)
HDR = $(wildcard src/*.hpp src/*.inc ../../src/*.hpp) $(WIRE)
NUM_ROOT ?= $(abspath ../../../..)
PY ?= $(NUM_ROOT)/tools/pi-sim/.venv/bin/python
.PHONY: all test views
all: build/veillees.so
build:
	mkdir -p build
build/veillees.so: $(SRC) $(HDR) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -fPIC -shared $(SRC) -o $@.tmp
	test -s $@.tmp
	if [ "$$(uname -s)" = Linux ]; then sync -d $@.tmp; fi
	mv $@.tmp $@
build/%: tests/%.cpp $(SRC) $(HDR) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(SRC) $< -o $@
test: all build/check
	build/check
	PYTHONPATH="$(NUM_ROOT)/tools/pi-sim:../.." $(PY) -m unittest discover -s tests -v
views: build/views
	build/views
