import asyncio
import errno
import os
import signal
import socket
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import start_process

LOOPBACK = "127.0.0.1"
INTERNAL_SOCKS_PORT = 1080
MAX_RELAY_SESSIONS = 128
RELAY_DIRECTORY = Path("/run/vpn-manager-relays")
SOCKS_GREETING = b"\x05\x01\x00"
SOCKS_ACCEPTED = b"\x05\x00"

OpenStream = Callable[[], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


def relay_socket(profile: str) -> Path:
    return RELAY_DIRECTORY / profile / "socks.sock"


def notify_ready() -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notifier:
            notifier.sendto(b"READY=1", address)
    print("VPN Manager: proxy siap.", flush=True)


def socks_responds(port: int) -> bool:
    try:
        with socket.create_connection((LOOPBACK, port), timeout=2) as client:
            client.sendall(SOCKS_GREETING)
            return client.recv(2, socket.MSG_WAITALL) == SOCKS_ACCEPTED
    except OSError:
        return False


async def _copy_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


async def _close_stream(writer: asyncio.StreamWriter) -> None:
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), timeout=2)
    except (OSError, TimeoutError):
        writer.transport.abort()


def relay_handler(
    connect: OpenStream, max_sessions: int = MAX_RELAY_SESSIONS
) -> Callable[[asyncio.StreamReader, asyncio.StreamWriter], None]:
    active: set[asyncio.Task[None]] = set()

    async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = None
        try:
            remote_reader, peer = await asyncio.wait_for(connect(), timeout=3)
            try:
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(_copy_stream(reader, peer))
                    tasks.create_task(_copy_stream(remote_reader, writer))
            except* OSError:
                writer.transport.abort()
        except (OSError, TimeoutError):
            writer.transport.abort()
        finally:
            if peer is not None:
                await _close_stream(peer)
            await _close_stream(writer)

    def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(active) >= max_sessions:
            writer.close()
            return
        task = asyncio.create_task(relay(reader, writer))
        active.add(task)
        task.add_done_callback(active.discard)

    return accept


async def run_until_stopped(server: Awaitable[None]) -> None:
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await server
    except asyncio.CancelledError:
        return
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


async def serve_host(profile: str, port: int) -> None:
    async def connect() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_unix_connection(relay_socket(profile))

    try:
        listener = await asyncio.start_server(
            relay_handler(connect), LOOPBACK, port, family=socket.AF_INET
        )
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            raise VpnError("VPN Manager: port proxy lokal sudah digunakan.") from None
        raise
    async with listener:
        notify_ready()
        await listener.serve_forever()


async def _await_microsocks(process: asyncio.subprocess.Process) -> None:
    for _ in range(30):
        if process.returncode is not None:
            break
        if await asyncio.to_thread(socks_responds, INTERNAL_SOCKS_PORT):
            return
        await asyncio.sleep(0.1)
    raise VpnError("VPN Manager: proxy gagal.")


async def serve_namespace(profile: str) -> None:
    async def connect() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_connection(LOOPBACK, INTERNAL_SOCKS_PORT)

    socket_path = relay_socket(profile)
    socket_path.unlink(missing_ok=True)
    process = await start_process(["microsocks", "-i", LOOPBACK, "-p", str(INTERNAL_SOCKS_PORT)])
    try:
        await _await_microsocks(process)
        listener = await asyncio.start_unix_server(relay_handler(connect), socket_path)
        async with listener:
            socket_path.chmod(0o600)
            notify_ready()
            await process.wait()
            raise VpnError("VPN Manager: proxy gagal.")
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            await process.wait()
        socket_path.unlink(missing_ok=True)
