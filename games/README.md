# Native games and utilities

[Back to P4 Game Console](../README.md)

Each folder below owns a native C game's `game.json`, source, art, tests and
README. Console OS loads its `.P4G` cartridge; a declared `.P4R` supplies extra
resources. The manifest is the source of truth for identity, version, category,
capabilities and inclusion. An enabled manifest outside `GAMES/WIP` makes a package eligible for
the bundle, not automatically release-qualified.

The maintained catalog contains **11 games and 3 utilities**. All 14 require
`video-highres` in both `game.json` and their C descriptor, and render directly
into **768×480 RGB565** on Tab5. The maintained registry check rejects an
enabled release title that makes this capability optional. Canonical 320×200
touch coordinates are input units; they do not select a smaller framebuffer.
Legacy rendering source and labeled host diagnostics remain available for
explicitly requested legacy maintenance.

The [performance contract](../docs/GAME_PERFORMANCE.md) targets 60 FPS and
requires a measured actual-device release floor of 30 FPS at 768×480. Native
capabilities, host timings and large captures do not establish that floor;
verify the runtime surface and preserve exact package, OS and Tab5 evidence.
Blast Circuit 0.2.9 has a recorded owner exception accepting approximately
19 FPS on its measured OS 0.77/unit candidate; the general floor stays 30 FPS.

## Contribute a test game

Start from a fresh branch. From the repository root, try `make play-game GAME=av_test` to check the simulator with Sound & Motion. See [Test Game](../.agents/skills/esp32-test-game/SKILL.md) for the headless checks and controller mapping.

For an original test game, run `python3 scripts/new-game.py "Star Hop" --folder GAMES/PLATFORM --dry-run` with your own title and folder. Check the proposed identity before removing `--dry-run`. Leave drafts disabled while you work. Use the same simulator with the new folder slug. For a remix, give the copy a fresh identity and replay the parent to check it still works.

Commit the game's source, manifest, original or licensed assets, focused tests and README together. Update both game inventories and open a pull request with the controls, expected result, test steps and any checks still needed on the device. Keep generated build directories, signing material, account data and learner sessions out of the commit.

## Games

| Game | Category | What you do | Players / mode | Availability |
| --- | --- | --- | --- | --- |
| [Air Hockey](p4_air_hockey/README.md) | Sports | Move your paddle by touch; play the CPU or a friend. | Solo vs CPU; 2 linked | Included |
| [Blast Circuit](blast_circuit/README.md) | Arcade | Bomb battles with three arenas, bots and a level editor. | Solo vs bots; 2–4 linked | Included candidate |
| [Checkers](checkers/README.md) | Tabletop | Compulsory captures, chained jumps and kings. | 2 on one device or 2 linked | Included |
| [Color Clash](color_clash/README.md) | Cards | Match colors and action cards to empty your hand. | Solo vs CPUs; 2–4 linked | Included |
| [Frog Hop](frog_hop/README.md) | Arcade | Cross traffic and rivers to fill five lily-pad homes. | Solo | Included |
| [Maze Chase](maze_chase/README.md) | Arcade | Collect pellets, power up and evade the spirits. | Solo | Included |
| [Rummy 500](p4_rummy/README.md) | Cards | Draw, build melds, lay off cards and reach 500. | Solo vs CPUs; 2–4 linked | Included |
| [Solitaire](solitaire/README.md) | Cards | Klondike with direct-touch cards and drag-and-drop. | Solo | Included |
| [Space Invaders](space_invaders/README.md) | Arcade | Defend destructible shields against alien waves. | Solo | Included |
| [Texas Hold'em](texas_holdem/README.md) | Cards | Poker with betting, all-ins and side pots. | 2–4 local human/CPU seats; 2–4 linked | Included |
| [Yahtzee](p4_yahtzee/README.md) | Tabletop | Roll, hold dice and fill the scorecard. | 2–4 pass-and-play or linked | Included |

Held-back games are available only through an explicit developer install:

| Game | Category | What you do | Players / mode | Availability |
| --- | --- | --- | --- | --- |
| [Byte Buddy](byte_buddy/README.md) | WIP | Raise a dragon, explore Signal City and play activities. | Solo | Developer install only; requires resource sidecar |
| [Red Dragon](lord/README.md) | WIP | A text-and-ANSI fantasy adventure with saved progression. | Solo; 2-player linked profile / realm features | Developer install only; protected OS pairing |
| [Skyline Leap](skyline_leap/README.md) | WIP | A rooftop platformer retained for further development. | Solo | Developer install only; unfinished |
| [Sunbreak](sunbreak/README.md) | WIP | Cross a station, clear hazards and take cover from the core. | Solo | Developer preview only; no Tab5 qualification |
| [Tide Maze](tide_maze/README.md) | Arcade | Tilt a flooded marble maze and collect pearls. | Solo; 2 linked co-op | Removed from product library; development only; lag acceptance failed |

## Utilities

- [Calculator](calculator/README.md): Integer calculator with a touch keypad.
- [Input Monitor](input_test/README.md): Inspect normalized buttons and touch input.
- [Sound & Motion](av_test/README.md): Check screen patterns, animation and tones.

Doom, Chex Quest and Doom Arena by Game Changers use the OS-integrated engine.
Wacky Wheels and Quake use separate port workflows. Find their own READMEs in
the [root inventory](../README.md#engine-games-and-ports). Pure Hades is a map
pack, not a native cartridge.

Those engine workflows are outside this 14-title native catalog. Current
[Wacky Wheels](../scripts/wacky/README.md) source requires a 320×200 render
surface, the [Doom engine](../docs/DOOM.md) is compiled at 320×200, and
[Quake](../ports/quake/README.md) renders at 512×300 before scaling into a
768×450 view. Their displayed output does not qualify direct 768×480 rendering.
These source contracts remain unchanged; native engine rendering and device
performance need separate work and acceptance.

## Build and play

Run commands from the repository root with the pinned development tools ready.
Replace `frog_hop` with the owning directory name, not the launcher title:

```sh
make play-game GAME=frog_hop
cmake -S tools/p4-game-host -B build-host/play-frog_hop -G Ninja -DP4_GAME=frog_hop
cmake --build build-host/play-frog_hop
ctest --test-dir build-host/play-frog_hop --output-on-failure
```

Use the game's README for focused rules/protocol tests and resource setup.
`make play-game` also previews disabled drafts; direct CMake configurations
need `-DP4_ALLOW_DRAFT_GAME=ON` for them. Some games require resource sidecars.

## Install on Tab5

Build/package with [ESP32 - Add Game](../.agents/skills/esp32-add-game/SKILL.md)
and the [SDK](../docs/GAME_SDK.md). The enabled bundle comes from
`make console-os-tab5-idf`; firmware construction itself does not flash a unit.
For an existing compatible OS, leave the console at the launcher and use its
actual native USB-C port:

```sh
python3 scripts/p4-transfer.py push /absolute/path/GAME.P4G --port /dev/cu.usbmodem...
```

If the manifest declares resources, validate and upload the matching `.P4R`
before the cartridge. Preserve saves and package IDs. Protected titles such
as Red Dragon need their exact paired OS lineage; follow the SDK's
[protected-payload contract](../docs/GAME_SDK.md#protected-game-payloads).
A compatible game-only update normally needs no OS reflash. First-time OS
installation belongs to [ESP32 - Set Up](../.agents/skills/esp32-setup/SKILL.md).

The updated required-native cartridges select 768×480 on a compatible OS.
A cartridge update preserves the installed firmware; the shared presenter
changes take effect only after a separate guarded OS flash. See Blast Circuit
for the exact installed package, OS, unit and owner-accepted 19 FPS result.

## Developer installs

Byte Buddy, Red Dragon, Skyline Leap and Tide Maze are hidden from standard installs.
Their sources, game IDs and save namespaces remain intact. Local previews still
work with `make play-game GAME=<slug>`. To explicitly install Byte Buddy on a
Tab5 that is at the launcher:

```sh
make install-dev GAME=byte_buddy PORT=/dev/cu.usbmodem...
```

Use `GAME=skyline_leap` or `GAME=tide_maze` for those disabled drafts. Tide Maze
was removed from the product library at the owner’s request on 2026-10-07; its
source, save identity and failed device acceptance remain preserved. `make dev-games` builds all development
cartridges into `apps/console_os/build-tab5/dev-games/GAMES`, separate from the
normal `sd-card/GAMES` bundle. The installer copies only the selected game and
its required resources. Standard `push-bundle` rejects WIP cartridges unless
`--include-dev` is explicitly supplied. Ordinary `push` remains an individual
file operation for deliberate custom workflows.

Red Dragon additionally requires `PROTECTED_PAYLOAD_SHA256=<64 hex digits>`
from the **installed OS's frozen lineage evidence**. The installer rejects a
mismatched payload before opening USB. An OS rebuild alone is not evidence
that the device has that matching OS; follow the protected-payload contract.
Holding back a game never deletes its saves or retires its IDs.

## Test status and multiplayer

Per-title READMEs and their linked records separate host tests, interactive
play, installation and physical acceptance. A linked player count is a game
protocol capability, not proof that those many tablets have been tested.
The 2026-10-07 native-library update passed sanitized 768×480 SDL smokes for
the 13 titles updated alongside Blast Circuit and Tide Maze, 21 focused
game tests and two utility tests. These host checks preserve explicit legacy
fixtures; they do not qualify device readability, input or the 30 FPS floor.
Blast Circuit retains its own exact-artifact device status. Tide Maze was
subsequently disabled and removed from the product library; its earlier failed
acceptance is retained in its README and records.
Tab5 Local Wi-Fi permits up to four where the game profile supports it;
Bluetooth and USB serial permit two. Games use OS Host/Join and the shared
start barrier; same-device play is a separate mode.

Use [ESP32 - Start Here](../.agents/skills/esp32-start/SKILL.md) to select the
workflows automatically. Follow [library policy](../docs/GAME_LIBRARY.md),
[presentation](../docs/GAME_ART.md) and [performance](../docs/GAME_PERFORMANCE.md).
Keep [retired identities](retired.json) reserved. A new scaffold stays disabled
until it has a complete, play-tested loop and honest device status.
