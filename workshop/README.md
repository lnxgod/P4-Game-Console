# Weekend Builder and Workshop

This directory contains the Workshop desktop runtime, Docker setup, Weekend game writer and handheld checks. A normal checkout of P4 Game Console includes these sources. A provisioned station supplies the saved interview, learner project and verified USB delivery. The examples below run locally without a sign-in, connected device or station.

| Task | Start here |
| --- | --- |
| Follow the interview, edit or remix workflow | [Weekend Workshop skill](../.agents/skills/weekend-workshop/SKILL.md) |
| Change the prompts given to a handheld writer | [Coordinator](root/usr/local/lib/codex-tools/weekend_preview.py), [originality checks](root/usr/local/lib/codex-tools/weekend_native_game.py) |
| Build for the original Core2 with FACES | [Core2 skill](root/usr/share/codex-desktop/project-skills/core2-faces-game/SKILL.md), [SDK](root/usr/share/codex-desktop/core2-faces/support/core2_game.hpp) |
| Edit the scrolling platformer starter | [Froze sources](lab/core2-froze-engine/), [course](lab/core2-froze-engine/starter/course.h) |
| Run the desktop | [Docker setup](docker/README.md) |
| Rehearse a live session | [Weekend Arcade operator guide](native/weekend-event/README.md) |

## Try a complete Core2 route

Use a POSIX shell, Python 3.11 and a C++17 compiler. From this directory, create the practice game in a fresh temporary directory. The replay starts the game, jumps three gaps, reaches the goal and restarts.

```sh
tools=root/usr/share/codex-desktop/project-skills/core2-faces-game/tools
scratch=$(mktemp -d) &&
python3 "$tools/new_scroller.py" "$scratch/game" --id practice-run --title "Practice Run" &&
python3 "$tools/review_motion.py" "$scratch/game" lab/core2-froze-engine/starter-replay.json
```

The starter should report 11 matching snapshots and an empty `differentFrames` list. The checker draws the full 320×240 RGB565 canvas over two different initial pixel patterns, compares sparse and continuous rendering and varies the update intervals. It reports unchanged stretches, tone triggers and CPU work on the host. It cannot measure the Core2 display, FACES response or speaker. A still image during a pause may be intentional.

Use the starter only for new side-scrolling platform games. Build the player's own mechanic, art, course, sound and tests. Workshop keeps the creation's manifest and ID. For an edit or remix, continue in the selected project. Review a replay for that particular game, including a miss and the busiest scene. The motion report guides the writer. Delivery checks the built game and its receipt separately.

## Run the checks

From this directory, use a Python 3.11 environment with pytest 9 and Pillow, plus Git, Bash, OpenSSL and a C++17 compiler.

```sh
python3 lab/core2-froze-engine/tools/sync_workshop.py --check
python3 -m pytest -q tests
```

After editing the engine or starter, run the sync command without `--check` to regenerate the bundled offline tool. Review the generated changes and rerun the tests. [Station source pins](native/station/weekend_147_core2.json) describe reviewed package inputs. Changes to those files need a new release review.

## What an update changes

The Core2 improvements run on the builder. An already prepared Core2 with the Games menu needs no OS reflash. Use the signed station update through Laptop Manager and restart the desktop to load the tools. A live USB session uses the version on its image. Previously installed games keep their original code until edited, checked and delivered again. Test responsive play on the device before showing a game.

The [package verifier](native/station/verify_package.py) checks an externally supplied station package on Linux with `dpkg-deb`. The [Arcade package recipe](native/weekend-event/build-native.py) also requires locally supplied maintenance kits. Deployment tools, classroom profiles, sign-ins, private keys, firmware images, prebuilt cartridges and device kits stay outside this checkout. The pinned M5 driver archive contains library source and license files for offline compilation.
