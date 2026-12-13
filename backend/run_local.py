"""Run the desktop site, authentication service, workspace service and gateway."""
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

import httpx

from backend import setup_db
from backend.common.config import ROOT

HOST = "127.0.0.1"


def in_use(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind((HOST, port))
        except OSError:
            return True
        return False


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def launch(stack: ExitStack, client: httpx.Client, port: int, module: str | None = None):
    if module:
        args = ["uvicorn", f"{module}:app", "--host", HOST, "--port", str(port),
                "--no-access-log", "--no-proxy-headers"]
        path = "/health"
    else:
        args = ["http.server", str(port), "--bind", HOST, "--directory", "frontend"]
        path = "/"
    child = subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT)
    stack.callback(stop, child)
    deadline = time.monotonic() + 30
    while child.poll() is None and time.monotonic() < deadline:
        try:
            if client.get(f"http://{HOST}:{port}{path}").status_code == 200:
                return child
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    raise SystemExit(f"Service startup failed on port {port}.")


def main() -> None:
    with ExitStack() as stack, httpx.Client(timeout=2, trust_env=False) as client:
        for port in (8000, 8001, 8009):
            if in_use(port):
                raise SystemExit(f"Port {port} is in use. Check existing services before launching.")
        reuse_frontend = in_use(3000)
        if reuse_frontend:
            for path in ("index.html", "auth.js"):
                try:
                    served = client.get(f"http://{HOST}:3000/{path}").content
                except httpx.HTTPError:
                    raise SystemExit("Port 3000 is not serving this project.") from None
                if served != (ROOT / "frontend" / path).read_bytes():
                    raise SystemExit("Port 3000 is not serving this project.")
        setup_db.main()
        children = [
            launch(stack, client, 8001, "backend.control.auth.main"),
            launch(stack, client, 8009, "backend.control.workspace.main"),
            launch(stack, client, 8000, "backend.gateway.main"),
        ]
        if not reuse_frontend:
            children.append(launch(stack, client, 3000))
        print("Ready: http://localhost:3000/   Ctrl+C to stop.", flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.5)
        raise SystemExit("A local service exited. Stopping the remaining services.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
