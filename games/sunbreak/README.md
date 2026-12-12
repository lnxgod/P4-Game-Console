# Sunbreak

A single-player scrolling arcade platformer and a developer preview for Tab5.
Cross the station, jump over vents and gaps, and find shelter during the core
encounters. Score and lives are session-only. This is a disabled draft in
`GAMES/WIP`, not part of the standard bundle.

| Input | Action |
| --- | --- |
| Left / Right | Run and face the firing direction |
| A | Jump; press again in the air to double-jump |
| B | Hold to fire |
| Up / Down | Aim up, duck, drop through thin ledges or aim down |
| Down + B | Burst when the charge meter is full |
| Start / Back | Start or pause / return to Console OS |

## Pick up development

Use the [P4 game SDK](../../docs/GAME_SDK.md). The C simulation is separate from
the P4 adapter, which draws directly into the host's 768×480 RGB565 frame and
uses standard controls. The game remains playable without audio. Artwork is
drawn from original geometry; existing Console OS fonts supply the lettering.
No imported game images, recordings, firmware, or hardware setup files are
included. The manifest makes no new licensing assertion for this draft.

From the repository root, use the project's CMake, Ninja, and SDL3 host setup:

```sh
cmake -S games/sunbreak -B build-host/sunbreak -G Ninja
cmake --build build-host/sunbreak
ctest --test-dir build-host/sunbreak --output-on-failure
make play-game GAME=sunbreak
```

The focused host test covers the simulation through both boss forms and a
restart, plus the P4 adapter's start, basic controls, native framebuffer
padding and launcher return. No Tab5 install, on-device sound or performance
check has been performed. Keep the game disabled while the native cartridge
build, physical controls, performance, and readability are validated.
