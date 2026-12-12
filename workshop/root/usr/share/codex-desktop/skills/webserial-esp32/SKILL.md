---
name: webserial-esp32
description: Find, inspect, flash, and reset an ESP32 attached to the user's browsing computer through this Unraid desktop's Map ESP32 button. Use when a board is mapped through Web Serial rather than attached physically to Unraid.
---

On the native Workshop laptop, use the shared workflow’s
`/usr/local/bin/workshop-device status|send|install` route for a connected
classroom Tab5. The learner’s explicit request authorizes that operation with
no second confirmation. The browser mapping details below apply to Docker.


The browser owns the physical USB serial port. Its authenticated WebSocket bridge exposes a pySerial transport at `webserial://esp32` inside this container, not a `/dev/ttyUSB*` device. Checking only Linux USB device files will miss it.

Run `webserial-status` to see whether a board is mapped, whether another program is using it, and its USB VID/PID. If unmapped, ask the user to click **Map ESP32**, choose **Codex in Docker**, and select their board in Chrome/Edge. The browser tab and USB cable must remain connected.

Use `webserial-esptool` for normal Espressif commands. It supplies the port and retains USB identity and control signals. For example:

```sh
webserial-esptool chip-id
webserial-esptool flash-id
webserial-esptool --chip esp32p4 write-flash @flash_args
```

The last example is run from the build directory containing that project's generated `flash_args` and binaries. Use the actual build's chip, flash addresses, flash mode, and board-specific instructions; do not invent offsets or reuse another board's image. Probe only when the task calls for it: connecting may reset the board. A request to map or identify a board does not authorize flashing or erasing it. When flashing is requested, use the existing user-authorized build and report esptool's verification result. Do not erase the entire chip or change eFuses as part of routine flashing.

Only one program can own the mapping at a time. A disconnected tab or port invalidates the session; report that and have the user remap before retrying. Native USB devices may re-enumerate after reset; select the new port if necessary. Do not retry writes indefinitely after a transport failure.

The separate **Browser firmware flasher** mode uses browser esptool-js and `publish-firmware`; it cannot own the same port simultaneously with Docker mode.

## Workshop coordination boundary

When this transport is part of a workshop build, read `/usr/share/codex-desktop/project-skills/tutorial-studio/references/workflow.md` (installed project equivalent: `.agents/skills/tutorial-studio/references/workflow.md`). Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If Sol is unavailable, keep the project and tell the instructor. Keep the confirmed intent, same chat and owned game. Full creative builds coordinate up to four active subagents across the tree with separate file ownership and concurrent graphics AND sound; transport-only work needs no artificial team. The coordinator alone integrates and runs serialized mission state commands.

Parallel creative workers do not own this mapped port or gain device permission. Run one authorized exact-device operation at a time, preserve acknowledgements/digest checks, and inspect its real result before continuing. Device errors are not permission to reset the board, bypass guarded installation or claim a hardware pass from a host preview. Keep child-facing guidance to one useful short prompt; ask the instructor only for a real connection or technical blocker. The learner’s explicit flash/send/install request supplies authorization; do not ask for another approval.

## Persistent context

`webserial-status` is a cheap bridge-state read, not a USB probe. Reuse its
`connectionId` and `observations` while the mapping remains live. Record actual
findings with `webserial-status --connection ID --remember 'finding'`; stale IDs
are rejected. Disconnect/restart invalidates current findings. Historical
`lastConnection` is never evidence of a current mapping or permission to write.
The private event snapshot is `/config/.local/state/codex-desktop/webserial-state.json`.
Setup/tool versions are recorded in `/config/.local/state/codex-desktop/builtin-setup.json`.
For P4-Game-Console/Tab5, read the project's `esp32-webserial` skill and retain its
exact-unit guarded installation workflow and tool-version requirements.
