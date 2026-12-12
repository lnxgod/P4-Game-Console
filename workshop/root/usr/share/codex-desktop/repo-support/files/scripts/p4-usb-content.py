#!/usr/bin/env python3
"""Install hash-gated game content through the Console OS programming USB port."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import binascii
from dataclasses import dataclass
import glob
import hashlib
import json
import struct
import sys
import time
from pathlib import Path
from typing import BinaryIO

import serial

# Select the transport for the explicit browser or local console port.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from p4_serial import open_data_port

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


ROOT = Path(__file__).resolve().parents[1]
IDLE_BAUD = 115_200
QUAKE_BYTES = 18_689_235
QUAKE_SHA256 = "35a9c55e5e5a284a159ad2a62e0e8def23d829561fe2f54eb402dbc0a9a946af"
DOOM_BYTES = 4_196_020
DOOM_SHA256 = "1d7d43be501e67d927e415e0b8f3e29c3bf33075e859721816f652a526cac771"
CHEX_WAD_BYTES = 12_361_532
CHEX_WAD_SHA256 = "d8eb5277918883f490fb1a4be3c9a8588df2dbaee6dc4beb8df4929148bbffb1"
CHEX_DEH_BYTES = 20_367
CHEX_DEH_SHA256 = "8c0345089fb227fa7f71c25a6c6e31ff5bd4bea0580f286cd74e05918d72dd40"
MANIFEST_MAGIC = b"P4M1"
READY_MAGIC = b"P4R1"
HIGH_MAGIC = b"P4H1"
CHUNK_MAGIC = b"P4C1"
ACK_MAGIC = b"P4A1"
DONE_MAGIC = b"P4D1"
CONTENT_KIND_QUAKE_SHAREWARE = 1
CONTENT_KIND_DOOM_SHAREWARE = 2
CONTENT_KIND_CHEX_QUEST_WAD = 3
CONTENT_KIND_CHEX_QUEST_DEH = 4
CONTENT_KIND_FREEDOOM2 = 5

STATUS_NAMES = {
    0: "ok",
    1: "bad-manifest",
    2: "storage-unavailable",
    3: "destination-occupied",
    4: "io-error",
    5: "sequence-error",
    6: "chunk-crc-error",
    7: "sha256-error",
    8: "transfer-timeout",
    9: "unsupported",
    10: "already-present",
}


class TransferError(RuntimeError):
    pass


class TransferTimeout(TransferError):
    pass


@dataclass(frozen=True)
class ContentSpec:
    command: str
    kind: int
    bytes: int
    sha256: str
    default_path: Path


CONTENT_SPECS = {
    "doom": ContentSpec(
        command="doom",
        kind=CONTENT_KIND_DOOM_SHAREWARE,
        bytes=DOOM_BYTES,
        sha256=DOOM_SHA256,
        default_path=ROOT / "local-data/doom/doom1.wad",
    ),
    "quake": ContentSpec(
        command="quake",
        kind=CONTENT_KIND_QUAKE_SHAREWARE,
        bytes=QUAKE_BYTES,
        sha256=QUAKE_SHA256,
        default_path=ROOT / "local-data/quake/id1/pak0.pak",
    ),
    "chex-wad": ContentSpec(
        command="chex-wad",
        kind=CONTENT_KIND_CHEX_QUEST_WAD,
        bytes=CHEX_WAD_BYTES,
        sha256=CHEX_WAD_SHA256,
        default_path=ROOT / "local-data/doom/chex.wad",
    ),
    "chex-deh": ContentSpec(
        command="chex-deh",
        kind=CONTENT_KIND_CHEX_QUEST_DEH,
        bytes=CHEX_DEH_BYTES,
        sha256=CHEX_DEH_SHA256,
        default_path=ROOT / "local-data/doom/chex.deh",
    ),
}


CONTENT_METADATA = json.loads((ROOT / "third_party/game-data.json").read_text())
ORIGINAL_FREEDOOM2 = next(g for g in CONTENT_METADATA["game_data"]
                         if g["id"] == "freedoom-0.13.0-phase-2")
CONTENT_SPECS["freedoom2"] = ContentSpec(
    command="freedoom2", kind=CONTENT_KIND_FREEDOOM2,
    bytes=ORIGINAL_FREEDOOM2["size_bytes"], sha256=ORIGINAL_FREEDOOM2["sha256"],
    default_path=ROOT / ORIGINAL_FREEDOOM2["local_path"],
)
ARENA_BUNDLE = CONTENT_METADATA["game_changers_ai_bundle"]
for arena_file in ARENA_BUNDLE["files"]:
    CONTENT_SPECS[arena_file["command"]] = ContentSpec(
        command=arena_file["command"], kind=arena_file["usb_kind"],
        bytes=arena_file["size_bytes"], sha256=arena_file["sha256"],
        default_path=ROOT / arena_file["local_path"],
    )


def arena_inputs(iwad: Path, pack: Path, dwango: Path):
    result = []
    for entry in ARENA_BUNDLE["files"]:
        spec = CONTENT_SPECS[entry["command"]]
        if entry["symbol"] == "BASE":
            path = iwad
        elif entry.get("source_group") == "repository":
            path = ROOT / entry["local_path"]
        else:
            path = (dwango if entry["symbol"].startswith("DWANGO") else pack) / entry.get("pack_path", entry["filename"])
        result.append((spec, path.absolute()))
    # No serial connection or device writes until every local input passes.
    for spec, path in result:
        validate_content(path, spec)
    return result


def crc32(data: bytes) -> int:
    return binascii.crc32(data) & 0xFFFF_FFFF


def validate_content(path: Path, spec: ContentSpec) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise TransferError(f"input must be one regular file: {path}")
    if path.stat().st_size != spec.bytes:
        raise TransferError(
            f"wrong {spec.command} content size: "
            f"expected {spec.bytes}, got {path.stat().st_size}"
        )
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != spec.sha256:
        raise TransferError(
            f"input is not the exact supported {spec.command} content"
        )
    return digest.digest()


def make_manifest(kind: int, size: int, digest: bytes) -> bytes:
    body = struct.pack(
        "<4sBBHI32s",
        MANIFEST_MAGIC,
        kind,
        0,
        0,
        size,
        digest,
    )
    return body + struct.pack("<I", crc32(body))


def make_chunk(sequence: int, payload: bytes) -> bytes:
    if not payload or len(payload) > 4096:
        raise TransferError("chunk length is outside the protocol bound")
    return struct.pack(
        "<4sIHHI", CHUNK_MAGIC, sequence, len(payload), 0, crc32(payload)
    ) + payload


def detect_port() -> str:
    candidates = sorted(
        set(glob.glob("/dev/cu.wchusbserial*") + glob.glob("/dev/cu.usbserial-*"))
    )
    if len(candidates) != 1:
        rendered = ", ".join(candidates) if candidates else "none"
        raise TransferError(
            f"expected one connected badge programming port, found: {rendered}; use --port"
        )
    return candidates[0]


def open_port(path: str) -> serial.Serial:
    connection = open_data_port(path, baudrate=IDLE_BAUD, timeout=0.02, write_timeout=10)
    connection.reset_input_buffer()
    return connection


def write_all(connection: serial.Serial, data: bytes) -> None:
    offset = 0
    while offset < len(data):
        count = connection.write(data[offset:])
        if count <= 0:
            raise TransferError("USB serial write stopped")
        offset += count


class WireReader:
    """Retain trailing bytes when USB delivers multiple protocol frames at once."""

    def __init__(self, connection: serial.Serial, raw_log: BinaryIO | None = None) -> None:
        self.connection = connection
        self.raw_log = raw_log
        self.buffer = bytearray()
        self.boot_ready_events = 0
        self.resume_events = 0
        self.audit_tail = b""

    def observe(self, block: bytes) -> None:
        if self.raw_log is not None:
            self.raw_log.write(block)
            self.raw_log.flush()
        markers = (b"P4_CONSOLE_OS READY board=", b"P4_USB_CONTENT READY resume=1 reboot=0")
        combined = self.audit_tail + block
        self.boot_ready_events += combined.count(markers[0])
        self.resume_events += combined.count(markers[1])
        # Independent tails prevent recounting a shorter marker retained in a
        # longer tail. Keep only incomplete suffixes of either marker.
        suffix = 0
        for marker in markers:
            for length in range(1, len(marker)):
                if combined.endswith(marker[:length]): suffix = max(suffix, length)
        self.audit_tail = combined[-suffix:] if suffix else b""


    def frame(self, marker: bytes, frame_bytes: int, timeout: float,
              startup_manifest: bytes | None = None) -> bytes:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            location = self.buffer.find(marker)
            if location >= 0 and len(self.buffer) >= location + frame_bytes:
                result = bytes(self.buffer[location:location + frame_bytes])
                del self.buffer[:location + frame_bytes]
                return result
            if marker == ACK_MAGIC:
                terminal = self.buffer.find(DONE_MAGIC)
                if terminal >= 0 and len(self.buffer) >= terminal + 41:
                    status = self.buffer[terminal + 4]
                    received = struct.unpack_from("<I", self.buffer, terminal + 5)[0]
                    del self.buffer[:terminal + 41]
                    # Keep the same whole-file retry policy as a missing ACK.
                    # READY remains buffered and must still be observed before
                    # restarting; never replay an ambiguous individual chunk.
                    raise TransferTimeout(
                        "device ended transfer while waiting for P4A1: "
                        f"status={status_name(status)}({status}) received_bytes={received}"
                    )
            # Native Serial/JTAG may reboot on port-open. A manifest sent
            # before the driver starts is lost; retry only upon an explicit
            # service-ready marker, never while the card is hashing a file.
            if startup_manifest is not None and b"P4_USB_CONTENT READY" in self.buffer:
                write_all(self.connection, startup_manifest)
                startup_manifest = None
            if location < 0 and len(self.buffer) > 65536:
                del self.buffer[:-256]
            block = self.connection.read(max(1, self.connection.in_waiting))
            if block:
                self.observe(block)
                self.buffer.extend(block)
            else:
                time.sleep(0.005)
        raise TransferTimeout(f"badge did not return {marker.decode('ascii')} in time")


def status_name(status: int) -> str:
    return STATUS_NAMES.get(status, f"unknown-{status}")


def wait_for_content_ready(
    connection: serial.Serial, reader: WireReader, timeout: float = 600.0
) -> bool:
    # The activation response already proves the complete on-card digest.
    # Demand-validated boards intentionally do not hash every WAD at boot.
    connection.baudrate = IDLE_BAUD
    try:
        reader.frame(b"P4_USB_CONTENT READY", len(b"P4_USB_CONTENT READY"), timeout)
        return True
    except TransferError:
        return False


def install_content(spec: ContentSpec, path: Path, port: str, *, connection=None, reader=None) -> None:
    print(f"P4_H1 validating kind={spec.command} path={path}")
    digest = validate_content(path, spec)
    manifest = make_manifest(spec.kind, spec.bytes, digest)

    with (open_port(port) if connection is None else nullcontext(connection)) as connection:
        print(f"P4_H1 using port={port} baud={IDLE_BAUD}")
        reader = reader if reader is not None else WireReader(connection)
        time.sleep(0.25)
        write_all(connection, manifest)
        # Already-installed content is re-hashed before the badge reports that
        # result. Slow 1-bit cards can need several minutes for this gate.
        ready = reader.frame(READY_MAGIC, 11, 600.0, startup_manifest=manifest)
        status = ready[4]
        transfer_baud = struct.unpack_from("<I", ready, 5)[0]
        chunk_bytes = struct.unpack_from("<H", ready, 9)[0]
        if status == 10:
            print("P4_H1 INSTALLED result=already-present hash=verified")
            return
        if status != 0:
            raise TransferError(f"badge rejected manifest: {status_name(status)}")
        if transfer_baud != 921_600 or not 1 <= chunk_bytes <= 4096:
            raise TransferError(
                f"badge proposed unsupported transport: baud={transfer_baud} chunk={chunk_bytes}"
            )

        connection.baudrate = transfer_baud
        reader.frame(HIGH_MAGIC, 4, 5.0)
        started = time.monotonic()
        last_percent = -1
        sequence = 0
        sent = 0
        with path.open("rb") as stream:
            while True:
                payload = stream.read(chunk_bytes)
                if not payload:
                    break
                write_all(connection, make_chunk(sequence, payload))
                ack = reader.frame(ACK_MAGIC, 9, 20.0)
                ack_sequence = struct.unpack_from("<I", ack, 4)[0]
                ack_status = ack[8]
                if ack_sequence != sequence or ack_status != 0:
                    raise TransferError(
                        "badge rejected chunk "
                        f"{sequence}: ack={ack_sequence} status={status_name(ack_status)}"
                    )
                sent += len(payload)
                sequence += 1
                percent = sent * 100 // spec.bytes
                if percent >= last_percent + 5 or percent == 100:
                    elapsed = max(time.monotonic() - started, 0.001)
                    rate_kib = sent / elapsed / 1024
                    print(
                        f"P4_H1 progress={percent:3d}% bytes={sent}/{spec.bytes} "
                        f"rate={rate_kib:.0f}KiB/s"
                    )
                    last_percent = percent

        # Final activation includes a complete SD readback hash. Do not turn a
        # slow card into a false host-side failure while that proof is active.
        done = reader.frame(DONE_MAGIC, 41, 900.0)
        done_status = done[4]
        installed_bytes = struct.unpack_from("<I", done, 5)[0]
        installed_digest = done[9:41]
        if done_status != 0:
            raise TransferError(f"badge failed activation: {status_name(done_status)}")
        if installed_bytes != spec.bytes or installed_digest != digest:
            raise TransferError("badge completion proof does not match the source")
        elapsed = time.monotonic() - started
        print(
            f"P4_H1 ACTIVATED bytes={installed_bytes} sha256={digest.hex()} "
            f"seconds={elapsed:.1f}"
        )
        if not wait_for_content_ready(connection, reader):
            raise TransferError(
                "content activated, but the transfer service did not return to ready before timeout"
            )
        print(f"P4_H1 PASS transfer_service=ready kind={spec.command} hash=verified")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description=(
            "Copy verified game content to a running P4 Console OS through "
            "the H1 USB-UART port."
        )
    )
    subparsers = result.add_subparsers(dest="kind", required=True)
    for command, spec in CONTENT_SPECS.items():
        content = subparsers.add_parser(
            command,
            help=f"install the exact supported {command} game data",
        )
        content.add_argument(
            "input", nargs="?", type=Path, default=spec.default_path
        )
        content.add_argument("--port")
        content.add_argument("--raw-log", type=Path,
                             help="create a new binary log of all received USB bytes")
    arena = subparsers.add_parser("game-changers-ai", help="install the verified compact Arena base + Pure Hades + DWANGO 5 bundle and all 17 files/notices")
    arena.add_argument("input", nargs="?", type=Path, default=CONTENT_SPECS["arena-base"].default_path)
    arena.add_argument("--dwango", type=Path, default=CONTENT_SPECS["dwango5"].default_path.parent)
    arena.add_argument("--pack", type=Path, default=CONTENT_SPECS["pure-hades"].default_path.parent)
    arena.add_argument("--port")
    arena.add_argument("--raw-log", type=Path,
                       help="create a new binary log of all received USB bytes")
    chex = subparsers.add_parser(
        "chex",
        help="install the verified CHEX.WAD and CHEX.DEH pair",
    )
    chex.add_argument(
        "wad", nargs="?", type=Path,
        default=CONTENT_SPECS["chex-wad"].default_path,
    )
    chex.add_argument(
        "deh", nargs="?", type=Path,
        default=CONTENT_SPECS["chex-deh"].default_path,
    )
    chex.add_argument("--port")
    chex.add_argument("--raw-log", type=Path,
                      help="create a new binary log of all received USB bytes")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    reader = None
    try:
        arena_files = arena_inputs(args.input, args.pack, args.dwango) if args.kind == "game-changers-ai" else []
        port = args.port or detect_port()
        if arena_files:
            files = arena_files
        elif args.kind == "chex":
            files = [(CONTENT_SPECS["chex-wad"], args.wad.absolute()),
                     (CONTENT_SPECS["chex-deh"], args.deh.absolute())]
        else:
            files = [(CONTENT_SPECS[args.kind], args.input.absolute())]
        # Preflight the complete batch before opening native USB. Reopening
        # between files can itself reset the Tab5 on this host.
        for spec, path in files:
            validate_content(path, spec)
        with (args.raw_log.open("xb") if args.raw_log else nullcontext(None)) as raw_log, \
                open_port(port) as connection:
            reader = WireReader(connection, raw_log=raw_log)
            for spec, path in files:
                for attempt in range(2):
                    try:
                        install_content(spec, path, port, connection=connection, reader=reader)
                        break
                    except TransferTimeout as error:
                        # Never replay an ambiguous chunk. Wait until the
                        # device has closed/discarded staging and is idle, then
                        # retry the exact file once on this same connection.
                        if attempt or not wait_for_content_ready(connection, reader, 30.0):
                            raise
                        print(f"P4_H1 RETRY kind={spec.command} device_ready=1 connection_reused=1 reason={error}")
            print(f"P4_H1 BATCH PASS files={len(files)} connections=1 "
                  f"boot_ready_events={reader.boot_ready_events} resume_events={reader.resume_events}")
    except (OSError, serial.SerialException, TransferError) as error:
        if reader is not None:
            print(f"P4_H1 BATCH FAILED boot_ready_events={reader.boot_ready_events} "
                  f"resume_events={reader.resume_events}", file=sys.stderr)
        print(f"P4_H1 FAILED reason={error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
