"""Exercise launcher cleanup with real local HTTP child processes."""
import runpy
from pathlib import Path
import socket
import sys
import time
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_find_node_without_path(tmp_path, monkeypatch):
    launcher = runpy.run_path(str(ROOT / "run_dashboard.py"))
    find_node = launcher["find_node"]
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("NODE_BINARY", raising=False)
    find_node.__globals__["ROOT"] = tmp_path
    portable = tmp_path / ".tools/node/node.exe"
    portable.parent.mkdir(parents=True)
    portable.touch()
    assert find_node() == str(portable.resolve())
    custom = tmp_path / "custom Node.exe"
    custom.touch()
    monkeypatch.setenv("NODE_BINARY", str(custom))
    assert find_node() == str(custom.resolve())
    assert find_node(str(portable)) == str(portable.resolve())
    # An invalid explicit override must not silently pick a different installation.
    assert find_node(str(tmp_path / "missing.exe")) is None


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize("outcome", ["exit", "timeout", "interrupt"])
def test_launcher_stops_owned_services(outcome):
    launcher = runpy.run_path(str(ROOT / "run_dashboard.py"))
    run_services = launcher["run_services"]
    service = launcher["Service"]
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    server = service("backend", [sys.executable, "-u", "-m", "http.server", str(port),
                                 "--bind", "127.0.0.1"], ROOT, url)
    if outcome == "exit":
        # Wait for the sibling to be listening before failing, so cleanup is observable.
        command = ("import time, urllib.request\n"
                   "from urllib.error import URLError\n"
                   "for _ in range(100):\n"
                   " try:\n"
                   f"  urllib.request.build_opener(urllib.request.ProxyHandler({{}})).open('{url}', timeout=.2); break\n"
                   " except (URLError, OSError): time.sleep(.05)\n"
                   "raise SystemExit(3)\n")
        sibling = service("frontend", [sys.executable, "-c", command], ROOT, url)
    elif outcome == "timeout":
        sibling = service("frontend", [sys.executable, "-c", "import time; time.sleep(30)"],
                          ROOT, f"http://127.0.0.1:{free_port()}")
    else:
        sibling_port = free_port()
        sibling = service("frontend", [sys.executable, "-u", "-m", "http.server", str(sibling_port),
                                       "--bind", "127.0.0.1"], ROOT, f"http://127.0.0.1:{sibling_port}")

        def interrupt_after_startup(seconds):
            if seconds == .25:
                raise KeyboardInterrupt
            time.sleep(seconds)

        run_services.__globals__["time"] = SimpleNamespace(
            monotonic=time.monotonic, sleep=interrupt_after_startup)
    assert run_services([server, sibling], startup_timeout=2 if outcome == "timeout" else 10) == (
        0 if outcome == "interrupt" else 1)
    assert launcher["available_port"](port)
    if outcome == "interrupt":
        assert launcher["available_port"](sibling_port)
