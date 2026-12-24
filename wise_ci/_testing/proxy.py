"""The session's advisory proxy: a mitmdump running the snapshot addon; never shipped.

The proxy answers every advisory service from `_testing/advisories/` and forwards every other request, so no case
reads a live advisory path by omission. Its certificate authority is generated for the session.
"""

import socket
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import certifi

ADDON = Path(__file__).resolve().parent / "advisories" / "addon.py"
START_SECONDS = 60


def closed_port() -> int:
    """Find a local port nothing listens on.

    Returns:
        The port, free at the time of the call.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_until_listening(process: subprocess.Popen[bytes], port: int, log: Path) -> None:
    """Wait for the proxy to accept connections.

    Args:
        process: The proxy's process.
        port: The port it listens on.
        log: The file holding the proxy's own output.

    Raises:
        RuntimeError: When the proxy exits, or does not listen within the start-up bound.
    """
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"the advisory proxy exited {process.returncode}:\n{log.read_text()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"the advisory proxy did not listen within {START_SECONDS} seconds:\n{log.read_text()}")


@contextmanager
def running(directory: Path) -> Generator[dict[str, str]]:
    """Run the advisory proxy for the block.

    Args:
        directory: Where the proxy keeps its certificate authority, its CA bundle and its log; created.

    Yields:
        dict[str, str]: The transport variables a process needs to reach the network through the proxy and trust its
            authority.
    """
    directory.mkdir(parents=True)
    port = closed_port()
    log = directory / "proxy.log"
    argv = [
        sys.executable,
        "-c",
        "from mitmproxy.tools.main import mitmdump; mitmdump()",
        "--listen-host",
        "127.0.0.1",
        "--listen-port",
        str(port),
        "--set",
        f"confdir={directory / 'confdir'}",
        "--set",
        "termlog_verbosity=error",
        "-s",
        str(ADDON),
    ]
    with log.open("wb") as output:
        process = subprocess.Popen(argv, stdout=output, stderr=output)
        try:
            _wait_until_listening(process, port, log)
            authority = directory / "confdir" / "mitmproxy-ca-cert.pem"
            bundle = directory / "ca-bundle.pem"
            bundle.write_text(Path(certifi.where()).read_text() + "\n" + authority.read_text())
            url = f"http://127.0.0.1:{port}"
            yield {
                "HTTPS_PROXY": url,
                "https_proxy": url,
                "SSL_CERT_FILE": str(bundle),
                "REQUESTS_CA_BUNDLE": str(bundle),
                "NODE_EXTRA_CA_CERTS": str(authority),
            }
        finally:
            process.terminate()
            process.wait(timeout=30)
