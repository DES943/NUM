# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

NUM is a personal fork of **Upsilon** (itself derived from Omega/Epsilon) for the **NumWorks N0110**. It runs in **slot A** of the Upsilon bootloader; slot B holds the unmodified official Epsilon for exams, so nothing here should touch slot B. The project's own work is the **Chat** app plus its USB link; next steps are a Raspberry Pi Zero 2 WH module (USB ↔ Bluetooth/Wi-Fi) and Python libraries in `python/` to use that link. The README, the comments and the commit messages are in French.

## Commands

A Python venv is required (`lz4`, `pypng`, `stringcase`). Activate it in every new shell, or the build fails with `No module named lz4`:

```bash
source .venv/bin/activate
```

The build scripts (macOS only) **never push unless `--push` is given**:

```bash
./scripts/build-simu.sh            # macOS simulator → builds/simulator/*.zip
./scripts/build-simu.sh --run      # build, then open the simulator
./scripts/build-device.sh          # slot-A image (epsilon.A.bin) → builds/device/slotA/
./scripts/build-simu.sh --push     # also git add/commit/push builds/ (same flag for build-device.sh)
```

Raw make:

```bash
make PLATFORM=simulator -j8                                   # simulator (.app in output/release/simulator/macos/)
make MODEL=bootloader OMEGA_USERNAME="Martin" epsilon.A.bin   # slot-A image for the Upsilon bootloader (4 MB slot)
make MODEL=n0110 binpack                                      # standalone firmware for a calculator WITHOUT the bootloader, not used here
make PLATFORM=simulator clean                                 # or `make clean` for device
```

- Flash `builds/device/slotA/epsilon.A.bin` into slot A only, by hand with TI-Planet's webDFU in Chrome or Edge. Never flash a `binpack`: it is the layout for a calculator without the bootloader.

Tests (the quiz framework; `QUIZ_CASE(name)` in `apps/*/test/`, `poincare/test/`, etc.):

```bash
make PLATFORM=simulator test.bin -j8
./output/release/simulator/macos/<arch>/test.bin --headless
```

The runner executes every compiled `QUIZ_CASE` and has no filter option. To run a subset, build with fewer test sources. Scenario tests (`tests/*.esc`) use `make PLATFORM=simulator TARGET=blackbox ... integration_tests` (see `build/targets.blackbox.mak`).

## Build configuration

- `build/config.mak` holds the defaults: `EPSILON_APPS` (a new app must be added here), `EPSILON_I18N`, `EPSILON_COUNTRIES` and the theme.
- `PLATFORM` (`device` or `simulator`) and `MODEL` (`bootloader`, `n0110` or `n0100`) select `build/platform.*.mak` and `build/targets.*.mak`.
- The top-level `Makefile` forces a single language and no uLab on `n0100`.
- **French only**: `EPSILON_I18N ?= fr`. A new i18n message only needs a `base.fr.i18n` entry. The other `base.*.i18n` files are still in the repo but are not compiled.
- Generated i18n files can go stale: `apps/i18n.cpp` and `apps/i18n.h` under `output/` are **not** regenerated when `EPSILON_I18N` changes. Delete them, or clean, after changing the list of languages.

## Architecture

The layers, from bottom to top:
- `ion/`: hardware abstraction (keyboard, display, USB, timing). It has device, simulator and dummy backends.
- `kandinsky/`: drawing.
- `escher/`: UI toolkit (responders, views, view controllers).
- `poincare/`: CAS.
- `python/`: MicroPython.
- `apps/`: one directory per app.

Apps register through their own `Makefile`: `apps += Ns::App`, `app_headers`, `apps_src`, `app_images` and `i18n_files`. `apps/Makefile` generates the container from these lists.

There is **no dynamic allocation on device**. Large buffers live inside app objects or snapshots.

### Chat app (`apps/chat/`)

- `ChatController` talks only to the abstract `Chat::Transport` (`transport.h`), which has three methods: `isConnected`, `send` and `receive`. `receive` is called by a 300 ms timer.
- `app.h` picks the concrete transport at compile time, based on flags set in `apps/chat/Makefile`:
  - `CHAT_USE_USB` (`PLATFORM=device`): `UsbTransport`.
  - `CHAT_USE_TCP` (simulator with `TARGET=linux` only): `TcpTransport`.
  - Otherwise, including the **macOS simulator**: `LoopbackTransport`.
- To add a new link, implement `Transport` and add a branch in `app.h` and in the Makefile.

### USB link (`ion/src/device/shared/usb/chat*.cpp`)

- The public API is `Ion::USB::Chat` in `ion/include/ion/usb.h`: `start`, `stop`, `poll`, `send`, `receive` and `hostIsConnected`.
- `start()` soft-disconnects USB, then builds a custom `ChatDevice` with placement-new into memory **provided by the app**. That memory is `k_storageSize` bytes, held in `UsbTransport::m_storage`, and a `static_assert` guards it.
- While the Chat app is open, the calculator stops being a DFU device; `stop()` restores normal USB.
- `poll(ms)` must be called regularly to service host requests. `UsbTransport` does this on every `send` and `receive`.
- The simulator gets stub implementations from `ion/src/shared/dummy/usb.cpp`.

## Git

- `origin` is `DES943/NUM` (push here); `upstream` is the official Upsilon repo (read-only). The main branch is `upsilon-dev`.
- `apps/rpn` and `apps/atomic` are git submodules.
- `builds/` is tracked on purpose, since it holds the published binaries. `output/` is not tracked.
- The Upsilon app version string is in `build/config.mak` (`UPSILON_VERSION`).
