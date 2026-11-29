"""A tiny CS2 netcon client, the Linux counterpart of Automation/netcon/cs2-netcon.ps1.

The protocol is engine-provided and portable: connect to 127.0.0.1:<port>, write
ASCII commands terminated by newline, read ASCII output back, no handshake.
"""

from __future__ import annotations

import socket
import sys
import time

DEFAULT_PORT = 29010


def send(port: int, commands: list[str], read_seconds: float = 0.75) -> str:
    """Send commands on one connection and return whatever the engine writes back."""
    payload = "".join(command + "\n" for command in commands).encode("ascii", "replace")
    with socket.create_connection(("127.0.0.1", port), timeout=3.0) as connection:
        connection.settimeout(read_seconds)
        connection.sendall(payload)
        chunks: list[bytes] = []
        deadline = time.monotonic() + read_seconds
        while time.monotonic() < deadline:
            try:
                chunk = connection.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks).decode("utf-8", "replace")


def wait_ready(port: int, timeout_seconds: float = 90.0) -> str:
    """Poll until `mirv_filmmaker health` answers.

    The port opening is not enough: the engine owns the listener, and the hook
    only answers once its pumps are installed. A hook that loaded but failed a
    pattern scan answers with an error instead, so that reply is raised with the
    timeout rather than discarded.
    """
    deadline = time.monotonic() + timeout_seconds
    last = ""
    while time.monotonic() < deadline:
        try:
            reply = send(port, ["mirv_filmmaker health"], read_seconds=0.9)
        except OSError:
            reply = ""
        if reply.strip():
            last = reply.strip()
        if "mirv_filmmaker health:" in reply and "render pump" in reply:
            return reply
        time.sleep(0.5)
    raise TimeoutError(last or "the netcon port never answered")


def main(argv: list[str]) -> int:
    port = DEFAULT_PORT
    batch: list[str] = []
    read_seconds = 0.75
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "-Port" and index + 1 < len(argv):
            port = int(argv[index + 1])
            index += 2
        elif arg == "-CommandBatch" and index + 1 < len(argv):
            batch = [part for part in argv[index + 1].split(";;") if part]
            index += 2
        elif arg == "-ReadSeconds" and index + 1 < len(argv):
            read_seconds = float(argv[index + 1])
            index += 2
        else:
            batch.append(arg)
            index += 1
    if not batch:
        print("usage: netcon.py [-Port 29010] [-ReadSeconds 0.75] 'cmd' ['cmd' ...]", file=sys.stderr)
        return 2
    sys.stdout.write(send(port, batch, read_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
