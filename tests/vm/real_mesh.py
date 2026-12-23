"""Two kernel TUN clients on the private TAP, with local control and DERP."""

import json
import os
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Callable

from kernel_isolation import cleanup_child

SERVER = "https://10.0.2.2"
OPTIONS = ["up", "--accept-dns=false", "--login-server=" + SERVER]
HEADSCALE = ["./headscale", "-c", "config.yaml", "-o", "json"]
CLIENT = ["./tailscale", "--socket=/run/lab.sock"]


def start(stack: ExitStack, ssh: Callable[..., str]) -> None:
    os.umask(0o077)
    # /run is private tmpfs. Restore the runner's resolver symlink target there.
    resolver = Path("/etc/resolv.conf").resolve()
    if resolver.is_relative_to("/run") and not resolver.exists():
        resolver.parent.mkdir(parents=True, exist_ok=True)
        resolver.write_text("nameserver 127.0.0.1\n")
    log = stack.enter_context(Path("peer.log").open("w"))
    for program in (["./headscale", "-c", "config.yaml", "serve"],
                    ["./tailscaled", "--socket=/run/lab.sock", "--statedir=/run/client",
                     "--no-logs-no-support", "--port=41641"]):
        process = subprocess.Popen(
            program, env={**os.environ, "SSL_CERT_FILE": str(Path("control.crt").resolve())},
            stdout=subprocess.DEVNULL,
            stderr=log if program[0] == "./tailscaled" else subprocess.DEVNULL,
        )
        stack.callback(cleanup_child, process)
    for _ in range(300):
        if process.poll() is not None:
            print(Path("peer.log").read_text()[-1600:])
            raise RuntimeError("Peer tailscaled exited before registration")
        if Path("hs.sock").is_socket() and Path("/run/lab.sock").is_socket():
            break
        time.sleep(0.1)
    else:
        print(Path("peer.log").read_text()[-1600:])
        raise RuntimeError("Missing Headscale or tailscaled socket")
    user = json.loads(subprocess.check_output([*HEADSCALE, "users", "create", "lab"], timeout=10))

    def key() -> bytes:
        result = subprocess.check_output(
            [*HEADSCALE, "preauthkeys", "create", "-u", str(user["id"])], timeout=10,
        )
        return json.loads(result)["key"].encode()

    ssh("sudo tar --no-same-owner -xf - -C /usr/local/bin && "
        "sudo sed -i 's|^ExecStart=.*|Environment=SSL_CERT_FILE=/usr/local/bin/control.crt\\n"
        "ExecStart=/usr/local/bin/tailscaled --port=41641 --no-logs-no-support|' "
        "/etc/systemd/system/lab-mesh.service && sudo systemctl daemon-reload && "
        "sudo systemctl enable --now lab-mesh", Path("mesh.tar").read_bytes())
    ssh("sudo tailscale " + " ".join(OPTIONS) +
        " --hostname=guest --auth-key=file:/dev/stdin", key())
    assert ssh("sudo tailscale ip -4") == "100.64.10.1"
    subprocess.run([*CLIENT, *OPTIONS, "--hostname=peer", "--auth-key=file:/dev/stdin"],
                   input=key(), check=True, timeout=45)
    assert subprocess.check_output([*CLIENT, "ip", "-4"]).strip() == b"100.64.10.2"
    print("PASS two tailscaled 1.106.6 nodes registered with Headscale 0.29.9", flush=True)


def path_check() -> None:
    subprocess.run([*CLIENT, "ping", "--c=3", "--timeout=3s", "100.64.10.1"],
                   check=True, timeout=15)
