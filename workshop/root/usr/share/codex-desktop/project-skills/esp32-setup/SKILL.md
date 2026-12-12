---
name: esp32-setup
description: "Set up or provision P4 Console OS with exact-revision precompiled Tab5 packages, Kids Mode native games and verified Chex Quest content. Use for initial installation, storage selection and first boot; other boards require explicitly requested legacy maintenance. Ask about microSD; current Tab5 game storage is SD-only. Use esp32-add-game for compatible game-only updates."
---

# ESP32 - Set Up

## Workshop coordination

In the Game Workshop, apply [the shared workflow](../tutorial-studio/references/workflow.md) for guided entry/exit, confirmed intent, the same saved chat/game, models and team ownership. For Weekend, use the supplied codingSettings for the lead, workers and repairs. In the regular Workshop, build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If the selected model is unavailable, keep the project and tell the instructor. Keep child prompts brief: reuse answers, ask one useful question and avoid another interview after confirmation.

Full creative builds coordinate gameplay, graphics/animation, sound/music and verification with explicit contracts and separate file ownership, up to four active subagents across the tree and any lower tool capacity. Start graphics AND sound concurrently; workers do not spawn workers. The coordinator integrates and serializes all state-changing `workshop-mission` commands after source writers finish, with real checks/render/audio evidence. Small fixes or hardware-only tasks use only useful lanes. Parallel work does not authorize device operations or replace the exact-board gates below; preserve pending human play and device acceptance.

Use this skill first for an OS installation or first-time console setup in this
repository. It coordinates the board-specific build, content and guarded install
workflows; it does not replace their device bindings or hardware checks.
M5Stack Tab5 is the maintained target; use other boards only for explicitly
requested legacy maintenance.

## Reuse the workshop installation

The workshop already has `/workspace/P4-Game-Console`, its locked tools and managed skills. Read the recorded built-in setup and `esp32-webserial` before preparing or identifying a device. Do not clone, reinstall the SDK, ask storage questions or flash merely to create/preview a game. Use the existing mapped browser connection when applicable; OS installation still requires the exact-unit guarded route and its supported local-serial transport. Creating artwork and sound does not expand installation scope.

### Native Workshop device button

The native laptop's **Install device software** button offers the included,
hash-bound **Kids Mode** release without compiling or changing the child's game.
An older laptop that offers 0.59 needs the updated installer or the matching
Kids Mode release before it provisions a classroom Tab5.
It can run while a game builds. The learner’s explicit install request or button
press starts installation on the single connected classroom Tab5 without another
approval. If several consoles are connected, ask which one. The worker checks the
same hashed unit, revision 1.x, 16 MiB capacity, security state and all four
reviewed images before writing, then verifies device checksums. It blocks
sleep/idle suspension while the USB operation runs. A browser mapping or serial
monitor must release that port first; do not interrupt an existing game upload.

This button installs the OS only; continue the normal SD content preparation
and transfer below for games and Chex. It preserves SD files and never formats
the card. The workshop owner has specified that classroom devices always have
SD cards; reuse that choice without another storage interview.

Disconnected or unresponsive does **not** mean missing firmware. The button
reports missing software only after reading erased expected boot headers;
unrecognized software is replaced only as part of that explicit install request. Matching installed
software avoids another flash. Missing startup confirmation remains a request
for the instructor to inspect the screen and SD card, even after checksums pass.
This bundled release is not automatically the newest source build. Use the
repository's guarded route below for another reviewed version or board; never
substitute arbitrary firmware, bypass revision/security checks, or reflash the
OS for an ordinary compatible game-only upload.

## Establish the installation choices

Use information already supplied in the conversation; do not ask again.

1. Identify the physical board and exact unit. Ask only if the target is unclear;
   do not infer a board from a serial-port name.
2. Ask: **"Will this console have a microSD card installed?"** Offer Yes / No.
   Do not silently infer the owner's intended storage from a currently mounted
   card. Continue read-only preparation while waiting.
3. For a weekend classroom Tab5 with microSD, use **Kids Mode**, the default
   firmware profile. Install the standard native games and Chex Quest. Respect a
   request to skip Chex or to install just one game.

Kids Mode excludes Doom, Freedoom, Doom Arena and their add-ons. Do not fetch
or transfer their data, including on a reused card. Keep the card and its saves
intact. A non-classroom full build requires the instructor to select
`P4_KIDS_MODE=0` explicitly. Confirm the chosen release was built with the
intended profile before installing firmware.

For basic games, use the enabled native manifests under `games/` and their
required resource sidecars, following [library policy](../../../docs/GAME_LIBRARY.md).
Incomplete prototypes stay out of default bundles; retain an explicitly requested
WIP title with its status visible. System tools and diagnostics retain
`SYSTEM/TOOLS` and `SYSTEM/TESTS` folders. Measure the final native bundle rather
than hard-coding a game count or size. Size the card for the selected games and all their required resources.

## Require native game presentation

Every maintained Tab5 game must render directly at 768×480 RGB565; follow
[the presentation standard](../../../docs/GAME_ART.md). Validate required high
resolution in native manifests and C descriptors. Inspect the intended OS's
resolution gates/build flags as well: a package declaration alone cannot prove
its launch mode. Never enable low-resolution title overrides, use `--low-res`
or upscale a completed 320×200 frame to make a bundle fit or run faster.
Canonical 320×200 touch coordinates remain input units.

During authorized device acceptance, record `surface=768x480` for each tested
native game with exact package/OS/unit bindings and readable active play. Engine
ports use their owning acceptance workflow and verify actual game framebuffer
resolution. Preserve missing or failed qualification explicitly; do not convert
historical low-resolution receipts or a successful upload into native acceptance.
Legacy board source/recovery contracts remain for explicitly requested work.

## Prepare a fresh checkout

Run commands from the repository root. Use the checked-in skills and scripts;
no personal skill directory or machine-specific SDK path is required. For a
Tab5 installation, prefer `make prebuilt` and `make install-tools`, then
activate `.tools/install-python/bin/activate`. Read
[prebuilt installation](../../../docs/INSTALL_PREBUILT.md) for the lightweight
clone, cached exact-revision package, manifest-bound guarded flash and content
paths. No SDK/compiler is needed for this path. If the exact package is absent,
report that fact and choose the matching CI artifact or a source build; never
substitute an older release or silently start a long compile.

For a source build, read `toolchain.lock.json`; use `make setup` only when its
pinned tools are absent, then `make verify` as described by the
[platform workflow](../esp32-fix-console/references/workflow.md).
Use that environment's Python for serial transfer (pyserial is required); the
data-preparation helper below uses only the Python standard library and Git.
Preserve SDK/component locks, existing saves, installed data and preferences.

## Choose a supported storage route

Read `AGENTS.md`, `toolchain.lock.json`, the selected board profile and its
board document. Use `../esp32-fix-console/SKILL.md` for the locked
build/install route and `../esp32-add-game/SKILL.md` for content validation and
transfer. Use other board/testing skills only where their actual scope applies;
the Elecrow acceptance workflow is not a Tab5 installer.

**Current Tab5 game storage requires microSD.** Read
[the storage status](references/tab5-storage.md) before promising a no-SD
installation or automatic internal-plus-SD expansion.

| User choice | Current Tab5 outcome |
| --- | --- |
| Has microSD | Kids Mode native games and Chex Quest on the card |
| No microSD | Prepare and verify local content, then report the unimplemented internal-storage route; do not call an SD-only flash a completed no-SD install |
| Adds microSD later | The current SD backend can mount a supported card at startup; internal starter content and combined catalogs are not implemented |

For SD setup, verify a supported FAT card mounts and has room for the measured
bundle, data, saves and temporary upload files. Mount failure does not authorize
formatting or deleting files. Insert/remove the card with power off, then restart;
live insertion/removal is not established. A future internal-storage route needs
its own implementation, capacity checks, migration and exact-device evidence.

For other boards, verify their own storage capabilities and installation route.
The Tab5 capacity calculation does not authorize repartitioning an Elecrow,
Olimex or Waveshare device.

## Prepare Chex Quest on the host

With microSD selected, use the [data helper](../../../scripts/prepare-game-data.py)
from the Kids Mode release. Older SDKs have a combined data option that also
downloads Doom. Check the installed helper's `--help` for `--chex-only`. If the
option is missing, use the matching Kids Mode checkout for data preparation.
An unknown or missing profile belongs with the instructor; keep the native
games available in the meantime.

```sh
python3 scripts/prepare-game-data.py --chex-only --sd
```

The helper verifies the pinned archive, WAD and patch using
[`third_party/game-data.json`](../../../third_party/game-data.json). Keep the
original notices and both verified files in ignored local storage. A successful
preparation still needs a transfer to the card. If either verification fails,
report the failed file and retry from the pinned source.

## Build, install and verify

Measure the actual OS image, game files, filesystem overhead and free space
needed for saves and atomic uploads. Retain two appropriately sized OS update
slots where supported. Account for temporary replacement files and firmware
update staging, not only steady-state content size.

Firmware backups, snapshots and backup manifests are never required for an
install, including a new unit. Do not capture firmware or ask for backup
confirmation. Backups run only as a separately requested operation; recovery
can rebuild old source. Preserve existing recovery artifacts and current user
content affected by a layout migration.
Use the exact-board guarded installer with immutable artifact hashes and an
explicit port. A partition change needs a layout-aware migration that preserves user
content without requiring a firmware backup; an app-only install cannot create internal game storage.
Honor installation authorization already given in the session without asking
for the same permission again.

For a prebuilt Tab5 SD route, use the verified package's `firmware/` and
`content/` directories and `--prebuilt` guarded install as documented in
`docs/INSTALL_PREBUILT.md`. The local authorization must bind the manifest
digest as well as all image hashes; preserve all device checks and app-only
predecessor checks against reviewed build artifacts. No backup file or manifest
is required. A source build instead uses the locked environment and:
```sh
make console-os-tab5-idf
```
This target already runs the focused Tab5 artifact verifier. Use the standalone
verifier when inspecting an existing build rather than repeating it by default.
Preserve chosen peripheral feature selections when preparing a successor for
an existing exact-unit authorization; use the matching
[platform route](../esp32-fix-console/SKILL.md).

Use `scripts/flash-console-os-tab5.py` with the exact unit, authorization digest
and port as documented in `docs/boards/M5STACK_TAB5.md`. Its current guarded
route uses A/B/C to select reviewed authorization entries. Every Tab5, including
a new unit, needs its own verified model and hashed live identity; the classroom Tab5
configuration and explicit current-device request supply the intent without
another human confirmation. Never inherit another unit's measured identity. First-layout installation requires no old
firmware. After a verified install, load content over the
connected native USB-C cable:
```sh
python scripts/p4-transfer.py push-bundle apps/console_os/build-tab5/sd-card --port <explicit-port>
```
For a prebuilt bundle, replace `apps/console_os/build-tab5/sd-card` with
`build-host/prebuilt/tab5/<source-commit>/content` in `push-bundle`.
For Chex on the classroom card, transfer its verified WAD and patch together:
```sh
python scripts/p4-usb-content.py chex --port <explicit-port>
```
These are existing **SD-backed** commands, not proof of a no-SD route. Use the
documented successor commands once internal storage support exists.

Complete focused package/build checks. Routine authorized Tab5 firmware writes
use device checksum verification; use `--verification full-readback` only for
recovery, diagnostics or an explicit request, and record the method that ran.
Content transfers retain verified device readback receipts. Bind any selected
or already-installed protected cartridge, including Red Dragon, to the
compatible OS lineage; keep required `.P4R` resources with their cartridges.
This does not add development games to a standard installation. Record the
exact OS, game/data hashes, unit and transfer receipts. A failed Chex
WAD or patch transfer leaves Chex incomplete, even when the other file succeeded.

## Complete initial configuration and acceptance

After the authorized install, with that exact unit running the launcher:

1. Confirm SD mounted, catalog entries and covers are present, and free space
   permits saves and later atomic updates. An icon alone does not prove data
   readiness. Keep existing saves and preferences during upgrades.
2. Read the device clock and, for first-time setup, synchronize UTC from the
   host's correct clock with verified hardware readback:
   ```sh
   python scripts/p4-transfer.py clock --port <explicit-port>
   python scripts/p4-transfer.py clock --sync --port <explicit-port>
   ```
   The current UI displays UTC. Record failed or invalid clock status honestly.
3. In **Control Panel > Preferences**, confirm startup/game volume and Appearance.
   Apply preferences already supplied by the owner; otherwise preserve current
   values. Verify mute and an audible setting when acoustic testing is authorized.
   Do not erase saved preferences to manufacture a first-boot experience.
4. On the Kids Mode launcher, check that Doom and Arena stay hidden, including
   with a previously used card. Exercise a native game, return, and verify saved
   progress after restart. Launch Chex and return after both data files have
   verified transfer receipts. Record sound and physical
   input feedback separately from frame-cadence measurements.
5. Configure/test a controller or linked-console session only when requested;
   use the relevant repository skill and the selected firmware's actual support.
   Data downloads happen on the host and do not require inventing device Wi-Fi
   credentials or enabling unverified radio/USB-host features.

Report installed OS/content, storage used/free, local preparation versus device
readback, clock/preferences, Kids Mode visibility and Chex status, and any acceptance
still pending. A successful build or transfer does not prove smooth gameplay.
The future no-SD route additionally needs absent-card boot/play/save tests and
later-card/removal/conflicting-ID tests from the storage reference; do not mark
those complete on current SD-only firmware.

## Game Changers AI OS release quality

For game-related work, apply [the launch and remix gates](../../../docs/LAUNCH_QUALITY.md).
Preserve gameplay and saves, keep incomplete titles out of default bundles,
and distinguish native-size art, operator feedback and measured P4 cadence.

## Standard and development content

Standard bundles exclude disabled manifests and every `GAMES/WIP` title.
Byte Buddy, Red Dragon, Skyline Leap and Tide Maze require an explicit
`make install-dev GAME=<slug> PORT=<port>`; see the
[developer install guide](../../../games/README.md#developer-installs).
Tide Maze is disabled and removed from the product library at the owner's
request; preserve its source, package/save identity and failed device
acceptance. Feature Blast Circuit, with Wacky Wheels as an installed fallback.
Preserve hidden games' source, package IDs and saves.

## Missing laptop development packages

On the native Workshop laptop, the coordinator may install a genuinely missing
Debian development dependency with this standalone command:

```sh
/usr/bin/sudo -n /usr/local/sbin/workshop-install-packages PACKAGE_NAME
```

Replace PACKAGE_NAME with the actual Debian package name; multiple names are
allowed. The installed helper uses signed Debian repositories and adds packages
without upgrading or removing the existing toolchain. Already installed tools
need no action. Use the exact command without environment prefixes, shell
chaining, apt options or local package paths. This scoped command is authorized;
do not send a routine package approval to the child. Workers report missing
dependencies to the coordinator so installation is serialized.

If the helper reports an unavailable package, a required system upgrade or a
network failure, preserve its reason and ask the instructor only when needed;
continue independent work. Never widen sandbox permissions, edit approval rules,
replace locked SDK versions or switch to a general root shell to get around the
helper. Package installation alone does not request a device write. An explicit learner
or instructor send/flash/install request authorizes that operation without another
confirmation; use the native Workshop device handler and preserve its checks. The native configuration already enables
the fast service tier for regular course builds with GPT-6.2 Sol at extra-high reasoning.
Weekend uses the supplied codingSettings for the entire team.
