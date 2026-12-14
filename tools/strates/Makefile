CXX ?= c++
CXXFLAGS ?= -O3 -std=c++17 -Wall -Wextra
# In a checkout the wire format belongs to NUM. The installer ships the same header to the Pi.
WIRE = $(if $(wildcard wire.h),wire.h,../../apps/strates/wire.h)
CPPFLAGS += -Isrc -I$(dir $(WIRE))
ifeq ($(shell uname -m),aarch64)
CXXFLAGS += -mtune=cortex-a53
endif
NUM_ROOT ?= $(abspath $(if $(wildcard ../pi-sim/pisim),../..,../NUM))
export NUM_ROOT
PY ?= $(NUM_ROOT)/tools/pi-sim/.venv/bin/python
SRC = $(wildcard src/*.cpp)
HDR = $(wildcard src/*.hpp) $(WIRE)
.PHONY: all test bench firmware simulator views run
all: build/strates.so veillees
.PHONY: veillees
veillees:
	$(MAKE) -C games/veillees all
build:
	mkdir -p build
build/strates.so: $(SRC) $(HDR) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -fPIC -shared $(SRC) -o $@.tmp
	test -s $@.tmp
	if [ "$$(uname -s)" = Linux ]; then sync -d $@.tmp; fi
	mv $@.tmp $@
build/%: tools/%.cpp $(SRC) $(HDR) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(SRC) $< -o $@
build/check: tests/check.cpp $(SRC) $(HDR) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(SRC) $< -o $@
test: all build/check
	$(MAKE) -C games/veillees test
	build/check
	$(PY) -m unittest discover -s tests -v
bench: build/bench
	build/bench
views: build/views
	build/views
firmware:
	cd "$(NUM_ROOT)" && ./scripts/build-device.sh --no-push
simulator:
	PATH="$(NUM_ROOT)/.venv/bin:$$PATH" $(MAKE) -C "$(NUM_ROOT)" PLATFORM=simulator ARCH=$$(uname -m) -j4 epsilon.bin
	mkdir -p dist
	cp "$(NUM_ROOT)/output/release/simulator/macos/$$(uname -m)/epsilon.bin" dist/strates-sim-$$(uname -m)
run: all
	$(PY) strates.py --link tcp
