"""Warm the local workshop CLI executable and verify JSON-RPC, without opening a thread."""

import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import threading
import logging
import tempfile
import time

CLI = os.environ.get("P4_MAKER_CODEX") or "/usr/lib/chatgpt/resources/codex.real"


def _read_ahead(deadline):
    # On rotational Docker storage the loader's scattered page faults can
    # dwarf RPC time. Ask Linux to fetch the executable sequentially once,
    # in reclaimable page cache. Never copy, pin or replace the executable.
    if not hasattr(os, "posix_fadvise") or not hasattr(os, "POSIX_FADV_WILLNEED"):
        return
    try:
        with open(CLI, "rb") as binary:
            fd = binary.fileno()
            size = min(os.fstat(fd).st_size, 320 * 1024 * 1024)
            chunk = 1024 * 1024
            for offset in range(0, size, chunk):
                if time.monotonic() >= deadline:
                    break
                os.posix_fadvise(fd, offset, min(chunk, size - offset), os.POSIX_FADV_WILLNEED)
    except OSError:
        pass  # Best effort. The ordinary initialize probe remains authoritative.


def prime(timeout=22):
    start = time.monotonic()
    if timeout >= 10:
        _read_ahead(start + 4)
    ok = False
    with tempfile.TemporaryDirectory(prefix="p4-local-cli-", dir="/dev/shm") as temporary:
        home = Path(temporary)
        env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "CODEX_HOME": str(home), "LANG": "C.UTF-8"}
        proc = subprocess.Popen(
            [
                CLI,
                "app-server",
                "-c",
                "analytics.enabled=false",
                "-c",
                "feedback.enabled=false",
                "-c",
                "mcp_servers={}",
            ],
            cwd=home,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            request = {
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": "p4_local_readiness", "version": "1.0"},
                    "capabilities": {"experimentalApi": True},
                },
            }
            proc.stdin.write(json.dumps(request, separators=(",", ":")).encode() + b"\n")
            proc.stdin.flush()
            data = bytearray()
            deadline = start + timeout
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while len(data) < 65536:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        break
                    chunk = os.read(proc.stdout.fileno(), min(4096, 65536 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in data:
                        response = json.loads(data.partition(b"\n")[0])
                        ok = (
                            isinstance(response, dict)
                            and response.get("id") == 1
                            and isinstance(response.get("result"), dict)
                        )
                        break
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except ProcessLookupError:
                proc.wait()
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
            proc.stdin.close()
            proc.stdout.close()
    return {
        "available": ok,
        "seconds": round(time.monotonic() - start, 3),
        "scope": "local CLI initialize only",
    }


finished = threading.Event()
_once = threading.Lock()
_started = False


def start():
    """Begin one local-only probe; never delay the HTTP listener or a workshop visit."""
    global _started
    if (
        os.environ.get("P4_DIRECT_WEBRTC") != "1"
        or os.environ.get("P4_LIVE_VOICE_MODE") != "codex-realtime"
    ):
        return
    with _once:
        if _started:
            return
        worker = threading.Thread(target=_background, name="workshop-cli-prime", daemon=True)
        worker.start()
        _started = True


def _background():
    try:
        import owned_commands
        # A fresh subreaper owns the executable and descendants even if this
        # HTTP process exits during startup. The child uses an empty CODEX_HOME.
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve())]
        owned_commands.run(command, timeout=25, check=True, stderr=subprocess.DEVNULL)
    except (ImportError, OSError, ValueError, subprocess.SubprocessError):
        logging.warning(
            "Workshop CLI startup probe unavailable. The next voice visit can initialize normally."
        )
    finally:
        finished.set()


if __name__ == "__main__":
    receipt = prime()
    print(json.dumps(receipt), flush=True)
    sys.exit(0 if receipt["available"] else 1)
