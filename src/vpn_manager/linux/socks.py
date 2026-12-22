import asyncio
import errno
import os
import signal
import socket
import sys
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
CLOSE_TIMEOUT_SECONDS = 1
PROXY_FAILURE_MESSAGES = {
    "VPN Manager: port proxy lokal sudah digunakan.",
    "VPN Manager: relay melewati batas waktu berhenti.",
    "VPN Manager: microsocks melewati batas waktu berhenti.",
}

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


async def _close_streams(*writers: asyncio.StreamWriter, abort: bool) -> None:
    try:
        for writer in writers:
            if abort:
                writer.transport.abort()
            else:
                writer.close()
        with suppress(TimeoutError):
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS):
                await asyncio.gather(*(writer.wait_closed() for writer in writers),
                                     return_exceptions=True)
    finally:
        # Cancellation can arrive while a normal close is still flushing its buffer.
        for writer in writers:
            writer.transport.abort()


class Relay:
    def __init__(self, connect: OpenStream) -> None:
        self.connect = connect
        self.sessions: dict[asyncio.Task[None], asyncio.StreamWriter] = {}
        self.closing = False

    def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.closing or len(self.sessions) >= MAX_RELAY_SESSIONS:
            writer.transport.abort()
            return
        task = asyncio.create_task(self._forward(reader, writer))
        self.sessions[task] = writer
        task.add_done_callback(self._session_done)

    def _session_done(self, task: asyncio.Task[None]) -> None:
        self.sessions.pop(task, None)
        if not task.cancelled() and task.exception() is not None:
            print("VPN Manager: penerusan sesi proxy gagal.", file=sys.stderr)

    async def _forward(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = None
        try:
            async with asyncio.timeout(3):
                remote_reader, peer = await self.connect()
            try:
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(_copy_stream(reader, peer))
                    tasks.create_task(_copy_stream(remote_reader, writer))
            except* OSError:
                writer.transport.abort()
        except (OSError, TimeoutError):
            writer.transport.abort()
        finally:
            writers = (writer,) if peer is None else (writer, peer)
            await _close_streams(*writers, abort=self.closing)

    async def close(self, listener: asyncio.Server) -> None:
        self.closing = True
        listener.close()
        # Closing the listener leaves established transports open on Python 3.12.
        sessions = tuple(self.sessions.items())
        for task, writer in sessions:
            writer.transport.abort()
            task.cancel()
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS * 2):
                await asyncio.gather(*(task for task, _ in sessions), return_exceptions=True)
                await listener.wait_closed()
        except TimeoutError:
            raise VpnError("VPN Manager: relay melewati batas waktu berhenti.") from None


async def run_until_stopped(server: Awaitable[None]) -> None:
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    stopping = False

    def stop() -> None:
        nonlocal stopping
        if not stopping:
            stopping = True
            task.cancel()

    loop.add_signal_handler(signal.SIGTERM, stop)
    try:
        await server
    except asyncio.CancelledError:
        if not stopping:
            raise
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


async def serve_host(profile: str, port: int) -> None:
    async def connect() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_unix_connection(relay_socket(profile))

    relay = Relay(connect)
    try:
        listener = await asyncio.start_server(
            relay.accept, LOOPBACK, port, family=socket.AF_INET
        )
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            raise VpnError("VPN Manager: port proxy lokal sudah digunakan.") from None
        raise
    try:
        notify_ready()
        # serve_forever() waits for clients on cancellation before our cleanup can run.
        await asyncio.get_running_loop().create_future()
    finally:
        await relay.close(listener)


async def _await_microsocks(process: asyncio.subprocess.Process) -> None:
    for _ in range(30):
        if process.returncode is not None:
            break
        if await asyncio.to_thread(socks_responds, INTERNAL_SOCKS_PORT):
            return
        await asyncio.sleep(0.1)
    raise VpnError("VPN Manager: proxy gagal.")


async def _stop_microsocks(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.terminate()
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS):
                await process.wait()
        except TimeoutError:
            raise VpnError("VPN Manager: microsocks melewati batas waktu berhenti.") from None


async def serve_namespace(profile: str) -> None:
    async def connect() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_connection(LOOPBACK, INTERNAL_SOCKS_PORT)

    socket_path = relay_socket(profile)
    socket_path.unlink(missing_ok=True)
    process = await start_process(["microsocks", "-i", LOOPBACK, "-p", str(INTERNAL_SOCKS_PORT)])
    try:
        await _await_microsocks(process)
        relay = Relay(connect)
        listener = await asyncio.start_unix_server(relay.accept, socket_path)
        try:
            socket_path.chmod(0o600)
            notify_ready()
            await process.wait()
            raise VpnError("VPN Manager: proxy gagal.")
        finally:
            await relay.close(listener)
    finally:
        try:
            await _stop_microsocks(process)
        finally:
            socket_path.unlink(missing_ok=True)
