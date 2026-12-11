# Workshop handheld player

The instructor can play a checked project without taking over a student’s screen. Tab5 uses the actual native cartridge. Core2 FACES uses the checked project’s C++ source and its 320×240 host interface. Student progress stays unchanged.

## Build and test

Use Python 3.10 or newer and a local Docker engine. Run these commands in this directory. The build stages only the player and four Game API headers. The Workshop distribution includes frozen copies of those headers.

```sh
python3 -B build.py
python3 -B test_player.py
python3 -B check.py /path/to/GAME.P4G
python3 -B check.py /path/to/core2/main
```

The checker reads the selected game, submits A and Right, then counts distinct RGB565 frames and frames with audio. A matching uppercase `.P4R` resource is picked up next to a cartridge. The checker never opens a serial port. A still title screen or silence can be intentional. Use interactive play to check the game’s rules. Measure device frame rate and responsiveness on physical hardware.

## Instructor workflow

In the Workshop desktop manager, choose **Student games** for an online laptop or **Game store** for a published game. Press **Play**. Move with arrows or WASD, use Z or Space for A, X for B, Enter for Start and Q for Back or Select. Use the pointer for Tab5 touch. The on-screen buttons support held and simultaneous inputs. Press Escape to close. Restart discards the temporary game state.

**Flash…** lists matching USB connections under the selected laptop or **This Mac**. Choose the button beside the intended port to install that game. Core2 requires its Games menu. Tab5 requires Console OS, an inserted microSD card and USB Drive mode off. The transfer validates the device, reserves its port, checks existing content and verifies the final checksum. Occupied slots with a different version stay intact. A failed transfer needs a fresh port selection. Never run another installer on that port at the same time.

## Integration

`host.py` starts a disposable container with no host mount, network or privileged user. The only runner inputs are a bounded game package and eight-byte controller samples. The player uses the v1 cartridge host interface under RV32 QEMU. It supports native 768×480 rendering, touch, digital input, simulated tilt, tones, stereo PCM and optional resources. Hardware-specific services such as persistent console saves, live sensors and multiplayer sessions require the device. The Core2 player compiles the checked game.cpp with its support headers inside the same container boundary. Keep the Docker engine local.

`player.js`, `player.css` and `service.py` provide the manager controls. The instructor service must authenticate each request, enforce same origin, supply authorized laptop and store readers, and expire inactive sessions. It serves the client and style under `manager/player/` and routes start, frame, stop, ports, flash and status to `Service.action`. Use an opaque session owner derived by the server. Only local frames can briefly reuse an authorization check. Game and USB actions require a fresh check. The client receives pixels and audio, never learner source or serial access.

The USB adapter in `transfer.py` integrates with the provisioned Workshop fleet, its checked content-transfer modules and pyserial. A standalone Console checkout can build the player and rehearse games locally. Classroom enrollment, USB access through managed laptops and the private dashboard require the separate Workshop installation.
