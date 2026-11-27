"""Start the local FastAPI backend and React/Vite frontend in one terminal."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parent


def find_node(explicit: str | None = None) -> str | None:
    """Find Node outside PATH too (including a project-local portable runtime)."""
    override = explicit or os.environ.get("NODE_BINARY")
    if override:
        candidate = Path(override).expanduser()
        return str(candidate.resolve()) if candidate.is_file() else shutil.which(override)
    on_path = shutil.which("node")
    if on_path:
        return on_path
    candidates = [ROOT / ".tools/node/node.exe", ROOT / ".tools/node/bin/node"]
    if os.name == "nt":
        for variable, relative in (
            ("ProgramFiles", "nodejs/node.exe"),
            ("ProgramFiles(x86)", "nodejs/node.exe"),
            ("LOCALAPPDATA", "Programs/nodejs/node.exe"),
            ("LOCALAPPDATA", "Volta/bin/node.exe"),
            ("NVM_SYMLINK", "node.exe"),
            ("VOLTA_HOME", "bin/node.exe"),
        ):
            if base := os.environ.get(variable):
                candidates.append(Path(base) / relative)
    return next((str(path.resolve()) for path in candidates if path.is_file()), None)


@dataclass
class Service:
    name: str
    command: list[str]
    cwd: Path
    url: str
    env: dict[str, str] | None = None


def available_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def child_options() -> dict:
    if os.name == "nt":
        # Pipe output into this terminal without opening extra console windows.
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def stop_child(process: subprocess.Popen) -> None:
    if os.name == "nt":
        # Kill only the owned process tree, including Uvicorn reload workers and Vite helpers.
        if process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=10, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            pass
        # The group can still contain workers even if its original process exited.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)


def forward_output(name: str, stream) -> None:
    for line in stream:
        print(f"[{name}] {line.rstrip()}", flush=True)


def ready(url: str) -> bool:
    try:
        # Local services should not go through a user's system HTTP proxy.
        with build_opener(ProxyHandler({})).open(url, timeout=.5) as response:
            return response.status == 200
    except (URLError, TimeoutError, OSError):
        return False


def run_services(services: list[Service], startup_timeout: float = 30) -> int:
    children, readers = [], []
    try:
        for service in services:
            process = subprocess.Popen(service.command, cwd=service.cwd, env=service.env,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding="utf-8", errors="replace", **child_options())
            children.append((service, process))
            reader = threading.Thread(target=forward_output, args=(service.name, process.stdout), daemon=True)
            reader.start()
            readers.append(reader)
        deadline = time.monotonic() + startup_timeout
        pending = {service.name for service in services}
        while True:
            for service, process in children:
                if process.poll() is not None:
                    print(f"\n{service.name} exited (code {process.returncode}); stopping both services.", flush=True)
                    return 1
            for service in services:
                if service.name in pending and ready(service.url):
                    pending.remove(service.name)
            if not pending:
                break
            if time.monotonic() >= deadline:
                print(f"\nStartup timed out: {', '.join(sorted(pending))}. Check the logs above.", flush=True)
                return 1
            time.sleep(.15)
        print("\nBoth services are ready. Press Ctrl+C to stop them.\n", flush=True)
        while True:
            for service, process in children:
                if process.poll() is not None:
                    print(f"\n{service.name} exited (code {process.returncode}); stopping both services.", flush=True)
                    return 1
            time.sleep(.25)
    except KeyboardInterrupt:
        print("\nStopping backend and frontend…", flush=True)
        return 0
    except OSError as exc:
        print(f"Unable to start a service: {exc}", file=sys.stderr)
        return 1
    finally:
        for service, process in reversed(children):
            try:
                stop_child(process)
            except (OSError, subprocess.TimeoutExpired):
                print(f"Could not fully stop {service.name} (PID {process.pid}).", file=sys.stderr)
        for reader in readers:
            reader.join(timeout=1)
        for _, process in children:
            if process.stdout and not any(reader.is_alive() for reader in readers):
                process.stdout.close()


def port_number(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("Port must be between 1 and 65535.")
    return port


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=port_number, default=8000)
    parser.add_argument("--frontend-port", type=port_number, default=5173)
    parser.add_argument("--no-reload", action="store_true", help="Disable the backend source-code reloader")
    parser.add_argument("--node", help="Path to Node.js (also configurable with NODE_BINARY)")
    args = parser.parse_args(argv)
    if args.api_port == args.frontend_port:
        parser.error("Backend and frontend must use different ports.")
    for port in (args.api_port, args.frontend_port):
        if not available_port(port):
            parser.error(f"Port {port} is occupied. Stop that server or choose another port.")
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    executable = str(python) if python.is_file() else sys.executable
    node = find_node(args.node)
    vite = ROOT / "dashboard/node_modules/vite/bin/vite.js"
    if not node:
        parser.error("Node.js was not found. Install Node.js LTS and reopen PowerShell, "
                     "or pass --node 'C:/path/to/node.exe'. NODE_BINARY and .tools/node/ are also supported.")
    if not vite.is_file():
        parser.error("Frontend dependencies are missing. Run 'pnpm install' inside dashboard/ first.")
    check = subprocess.run([executable, "-c", "import fastapi, uvicorn"], capture_output=True,
                           timeout=15, **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
    if check.returncode:
        parser.error("Python dependencies are missing. Run 'uv sync --locked' in the project root first.")
    api = f"http://127.0.0.1:{args.api_port}"
    frontend = f"http://127.0.0.1:{args.frontend_port}"
    backend_command = [executable, "-u", "-m", "uvicorn", "api.main:app", "--app-dir", "src",
                       "--host", "127.0.0.1", "--port", str(args.api_port)]
    if not args.no_reload:
        backend_command += ["--reload", "--reload-dir", "src"]
    frontend_env = {**os.environ, "DASHBOARD_API_PROXY_TARGET": api, "VITE_API_BASE_URL": "",
                    "PATH": str(Path(node).parent) + os.pathsep + os.environ.get("PATH", "")}
    print(f"Node.js:   {node}\nDashboard: {frontend}\nAPI docs:  {api}/docs\n", flush=True)
    return run_services([
        Service("backend", backend_command, ROOT, api + "/health"),
        Service("frontend", [node, str(vite), "--host", "127.0.0.1", "--port", str(args.frontend_port), "--strictPort"],
                ROOT / "dashboard", frontend, frontend_env),
    ])


if __name__ == "__main__":
    raise SystemExit(main())
