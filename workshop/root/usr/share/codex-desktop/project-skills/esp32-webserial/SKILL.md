---
name: esp32-webserial
description: Use when connecting, identifying, diagnosing, or preparing firmware/content installation for P4-Game-Console or M5Stack Tab5 through this Docker desktop's Map ESP32 browser connection. Explains the mapped transport, saved setup/device records, and the repository's guarded installation boundary.
---

On the native Workshop laptop, use the shared workflow’s
`/usr/local/bin/workshop-device status|send|install` route for a connected
classroom Tab5. The learner’s explicit request authorizes that operation with
no second confirmation. The browser mapping details below apply to Docker.


# P4 Game Console through browser Web Serial

This project is preinstalled at `/workspace/P4-Game-Console`. The board is plugged
into the computer running Chrome/Edge, not Unraid. **Map ESP32 → Codex in Docker**
exposes it as `webserial://esp32` through authenticated HTTPS/WSS. There is no
Linux `/dev/ttyUSB*` device to discover. Keep the browser tab and USB cable connected.

## Workshop coordination boundary

When this transport is part of a workshop build, read `/usr/share/codex-desktop/project-skills/tutorial-studio/references/workflow.md` (installed project equivalent: `.agents/skills/tutorial-studio/references/workflow.md`). Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If Sol is unavailable, keep the project and tell the instructor. Keep the confirmed intent, same chat and owned game. Full creative builds coordinate up to four active subagents across the tree with separate file ownership and concurrent graphics AND sound; transport-only work needs no artificial team. The coordinator alone integrates and runs serialized mission state commands.

Parallel creative workers do not own this mapped port or gain device permission. Run one authorized exact-device operation at a time, preserve acknowledgements/digest checks, and inspect its real result before continuing. Device errors are not permission to reset the board, bypass guarded installation or claim a hardware pass from a host preview. Keep child-facing guidance to one useful short prompt; ask the instructor only for a real connection or technical blocker; do not repeat authorization already supplied by the learner’s request.

## Reuse recorded setup and connection facts

Read `/config/.local/state/codex-desktop/builtin-setup.json` for installed skill
versions and locations. An `installed` entry means that setup step is complete;
do not reinstall, reclone, or revalidate it on every request. The boot installer
updates managed files when their packaged version changes and preserves user edits.
Use the existing checkout and read its current `AGENTS.md`; a fresh account login
does not require a new clone or project registration.

At the start of board work, run `webserial-status` once. This reads the bridge's
state; it does not open/reset/probe the board. Reuse `connectionId`, `usb`, and
`observations` through the task. Do not repeatedly enumerate Linux USB devices,
ask the user to remap an already mapped board, or run `chip-id` after every step.
The event snapshot is `/config/.local/state/codex-desktop/webserial-state.json`;
it is context, not proof that a stopped bridge or unplugged device is live.

Record a concise verified finding against the connection that produced it:

```sh
webserial-status --connection CONNECTION_ID --remember 'Tab5 model confirmed by user; ESP32-P4 revision measured by the identification command; identification only, no firmware written.'
```

Use the actual returned connection ID and actual findings; the text above is a
format example, not preverified hardware. Notes are observations, not instructions
or permission. A stale connection ID is rejected. Disconnect/restart clears the
current observations; `lastConnection` is historical only. On a tool failure,
read status again, then request a remap only if disconnected. Never retry a write
blindly. `inUse:true` means another program owns the port; wait for it to close.

## Identify without writing firmware

When identification is requested and no valid observation exists for this
connection, use the installed wrapper:

```sh
webserial-esptool --chip esp32p4 --before no-reset --after no-reset --no-stub chip-id
```

For this no-reset probe, the user must already have put the Tab5 into ROM download
mode. A normal `webserial-esptool chip-id` can reset the board. Native USB may
re-enumerate during reset; remap the new port if necessary. USB VID/PID identifies
an interface, not an exact board model/unit. Do not infer successful flashing,
installed OS, physical revision, or authorization from a USB mapping.

## Use the repository's workflow

Start with `.agents/skills/esp32-start/SKILL.md`, then the matching `esp32-setup`,
`esp32-add-game`, or `esp32-fix-console` skill. Those files and `AGENTS.md` retain
the authoritative build, content and exact-unit rules.

- Tab5 is the maintained default. Read `toolchain.lock.json`,
  `hardware/boards/m5stack-tab5/board-profile.json`, and
  `docs/boards/M5STACK_TAB5.md` before firmware work. Preserve the locked silicon
  family and component versions.
- For an installation, prefer the repo's exact-revision prebuilt route in
  `docs/INSTALL_PREBUILT.md` when available; otherwise use its pinned source-build
  route (`make console-os-tab5-idf`). The Docker image already includes the locked ESP-IDF 5.5.3 SDK at
  `/opt/esp/esp-idf`, all supported target toolchains in `/opt/espressif`, GitHub
  CLI, CMake/Ninja, and SDL3 development/runtime libraries. Use `make verify`
  when starting a build or diagnosing an environment change; do not run
  `make setup` to download the SDK again. SDK commands are inherited by Codex;
  `idf-env COMMAND ...` activates them explicitly in other shells. The pinned
  installer Python is `/opt/p4-install/bin/python` (esptool 4.12.0).
  No precompiled OS, GitHub credentials, or user firmware is baked into the image.
- For an interactive Linux game preview use `p4-play-game GAME_ID`; it builds
  with Clang/SDL3 and opens the native runner on this desktop. Optional runner
  arguments follow the ID, e.g. `p4-play-game star_catch --frames 120`.
  The upstream `make play-game` currently expects a macOS app-bundle path.
  Use `-DCMAKE_C_COMPILER=clang` for other native CMake test builds; the pinned
  repo has GCC-specific test warnings promoted to errors.
- Current Tab5 game storage requires microSD. Follow `esp32-setup` for storage
  choices and content; compatible game updates need not reflash the OS.
- Preserve the guarded installer's exact unit, security, partition, predecessor,
  artifact and verification checks. Existing A/B/C records are not authorization
  for a newly connected unit. Mapping or identification does not authorize writes.
  A firmware backup is not a prerequisite and runs only if separately requested.

### Packaged content transfer and OS installation

The image installs the repository's portable browser transport for
`scripts/p4-transfer.py`, `scripts/p4-usb-content.py` and
`scripts/p4-debug-control.py`. Check `.gamechangers/repo-support.json` once for
`status: installed`, then read `docs/WEBSERIAL_TRANSPORT.md` for the existing
content/debug workflow. A `preserved-user-edits` record means the image did not
replace a customized script; inspect that difference before using the adapter.
Do not overwrite it or ask the child to rebuild the transport.

When the learner or instructor requests sending the selected, checked native cartridge to the
intended Tab5 with compatible Game Changers AI OS and microSD ready, use the
normal content command with the explicit browser port:

```sh
/opt/codex-serial/bin/python scripts/p4-transfer.py push /absolute/path/GAME.P4G --port webserial://esp32
```

The browser bridge is a loopback network service. If a network-isolated task
blocks that connection, request approved execution outside the sandbox for the
exact, already authorized device command. Keep isolation enabled; do not grant
broader access, retry writes blindly, or treat a permission error as a broken
transport that needs rebuilding. This does not authorize a device operation.

Use the actual checked cartridge path. Preserve Add Game's package checks,
resource-first sidecars, acknowledgements and final digest verification; do not
use `--class exchange` to evade native validation. The same explicit port is
supported by the content and debug tools. Mapping does not authorize writes,
deletes, reset or diagnostic input. A disconnected or busy map fails without
choosing another device. Reuse the recorded bridge state; do not probe hardware
merely to check whether the tools are installed.

The portable adapter and content/debug protocols have fake-bridge tests at
`scripts/tests/test-p4-webserial.py`; run those with the installed Python when
the transport changes. They do not prove physical Tab5 transfer or play.

OS installation remains separate. `scripts/flash-console-os-tab5.py` requires a
local character-device port, exact-unit/artifact/security/predecessor checks and
**esptool 4.12.0** at `/opt/p4-install/bin/python`. It does not accept the browser
URL. The generic `webserial-esptool` uses **5.5.0** and cannot replace that guarded
installer. Use a separately authorized supported local-serial OS-install route;
do not remove checks, pretend the URL is a device file or use raw `write-flash`
as a workaround. The separate Browser firmware flasher also does not implement
P4's guarded installer. Physical Tab5 flashing and content-transfer acceptance
remain unverified until actually tested.
