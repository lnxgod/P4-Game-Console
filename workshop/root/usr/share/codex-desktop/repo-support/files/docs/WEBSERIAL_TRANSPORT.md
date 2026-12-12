# Browser-connected native game content

The explicit port `webserial://esp32` supports the existing `p4-transfer.py`,
`p4-usb-content.py`, and `p4-debug-control.py` tools through the workshop's local
Web Serial bridge. The self-contained handler requires Python and pySerial 3.5;
it has no esptool dependency and is portable with this repository.

In Chrome on the computer holding the Tab5, use **Map ESP32** and select the
intended board. Keep that browser open. The container bridge must be running on
loopback port 8788. No mapping is restored automatically after disconnection.
A missing, disconnected, or busy mapping fails without choosing another device.
A network-isolated task may also be unable to reach the loopback bridge. For an
already authorized device operation, request approved execution outside that
sandbox for the exact content command. Do not disable isolation or grant broader
access; a permission error is not a reason to rebuild the transport or retry writes.
USB vendor/product IDs describe the mapping; they do not prove chip/unit identity.

After the adult authorizes transfer of the selected, checked game to the intended
Tab5 (with its microSD inserted and compatible Game Changers AI OS running):

```sh
/opt/codex-serial/bin/python scripts/p4-transfer.py push /absolute/path/GAME.P4G --port webserial://esp32
```

Outside the workshop, use a Python environment with pySerial and a compatible
local bridge. Existing `/dev/tty*` and `/dev/cu.*` paths retain their normal serial
implementation. File/package bounds, names, payload hashes, acknowledgements,
device staging and final digest checks are unchanged. Resource sidecars retain
the normal resource-first workflow. A transfer result is not a physical playtest.
Do not use `--class exchange` to evade native cartridge validation.

The adapter does not authorize an upload, remove, reset, diagnostic input, or
firmware flash. Follow the existing Add Game workflow and session authorization.
On Linux the content/debug tools recognize the console's native USB CDC port
by its USB vendor and product IDs (`303a:1001`). They inherit its current modem
lines on open and clear hangup-on-close so transfers leave the console running.
Other serial adapters and the browser mapping start with inactive modem lines.
The browser owns Web Serial controls; there is no local file descriptor or PTY.

## OS installation is a separate boundary

`flash-console-os-tab5.py` still requires its exact-unit authorization, artifact,
security, predecessor and partition checks, a local character device, and pinned
esptool **4.12.0**. It does not accept this browser URL. The workshop's generic
`webserial-esptool` uses **5.5.0** and must not be substituted for that guarded
installer. Use a separately authorized supported local-serial OS-install route;
do not relax its checks or run raw write-flash commands as a workaround.

## Tests without hardware

Run `python scripts/tests/test-p4-webserial.py` with pySerial installed. It uses
only an in-process fake HTTP bridge and synthetic protocol responses; it never
opens a device. Existing content and debug protocol tests remain applicable.
