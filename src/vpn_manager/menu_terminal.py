"""Gum widgets and Rich output for the owner's terminal."""

import os
import shutil
import subprocess
import sys
import termios
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from math import ceil
from threading import Event, Thread

from rich.console import Console
from rich.text import Text

from vpn_manager.errors import InputError, PermissionError, VpnError
from vpn_manager.linux.commands import run_terminal
from vpn_manager.messages import error_text
from vpn_manager.output import Report

INSTALL_HINT = "Install Gum 0.17+ from https://github.com/charmbracelet/gum/releases."
INTERACTION_TIMEOUT = 3600
Choice = tuple[str, str]
Request = Callable[..., Report]


def one_line(value: str) -> str:
    return "".join(char if char.isprintable() else " " for char in value)


def report_error(ui: "Terminal", error: VpnError) -> None:
    heading = {2: "Check input", 3: "Permission denied", 4: "VPN busy"}.get(
        error.exit_code, "Operation failed"
    )
    ui.message(heading, Text(one_line(error_text(str(error))), style="yellow"))


def remaining_seconds(deadline_ns: int) -> float:
    return max(0, deadline_ns - time.monotonic_ns()) / 1_000_000_000


class Terminal:
    def __init__(self, gum: str, *, no_color: bool = False) -> None:
        self.gum = gum
        self.environment = {
            key: value for key, value in os.environ.items() if not key.startswith("GUM_")
        }
        no_color = no_color or "NO_COLOR" in self.environment
        color = "6" if not no_color else ""
        self.color = color
        if no_color:
            self.environment["NO_COLOR"] = "1"
            self.environment["CLICOLOR_FORCE"] = "0"
        self.console = Console(no_color=no_color, highlight=False, markup=False)

    @classmethod
    def open(cls, *, no_color: bool) -> "Terminal":
        if os.geteuid() == 0:
            raise PermissionError("Run vpn menu as the owner without sudo.")
        if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
            raise InputError(
                "Run vpn menu in an interactive terminal. See vpn --help for CLI commands."
            )
        if not (gum := shutil.which("gum")):
            raise InputError(f"Gum is required for vpn menu. {INSTALL_HINT}")
        terminal = cls(gum, no_color=no_color)
        version = terminal._widget(["--version"], timeout_seconds=5)
        if not version or not version.startswith("gum version "):
            raise InputError(INSTALL_HINT)
        release = version.split()[2].lstrip("v").split(".")
        try:
            supported = (int(release[0]), int(release[1])) >= (0, 17)
        except (IndexError, ValueError):
            supported = False
        if not supported:
            raise InputError(INSTALL_HINT)
        return terminal

    @contextmanager
    def screen(self) -> Iterator[None]:
        sys.stdout.write("\x1b[?1049h")
        sys.stdout.flush()
        try:
            yield
        finally:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()

    def draw(self, *lines: object) -> None:
        sys.stdout.write("\x1b[H\x1b[2J")
        sys.stdout.flush()
        for line in lines:
            self.console.print(line)

    def choose(
        self,
        choices: list[Choice],
        *,
        selected: str = "",
        search: bool = False,
        hint: str = "Esc Back",
        header: str = "",
        timeout_seconds: float = INTERACTION_TIMEOUT,
    ) -> str | None:
        self.console.print(Text(f"↑↓ Move   Enter Select   {hint}", style="dim"))
        if header:
            self.console.print(Text(header, style="dim"))
        labels = {label: key for key, label in choices}
        selected_label = (
            next((label for key, label in choices if key == selected), None) if selected else None
        )
        if search and selected_label is not None:
            picked = self._choose_with_search(list(labels), selected_label, timeout_seconds)
        else:
            picked = self._choose_label(list(labels), selected_label, search, timeout_seconds)
        return labels.get(picked) if picked is not None else None

    def _choose_with_search(
        self, labels: list[str], selected: str, timeout_seconds: float
    ) -> str | None:
        # Gum filter's preselection keeps returning the old item even after the cursor moves.
        search_label = "Search…"
        while search_label in labels:
            search_label += "…"
        browsable = [search_label, *labels]
        deadline = time.monotonic() + timeout_seconds
        while (remaining := deadline - time.monotonic()) > 0:
            picked = self._choose_label(browsable, selected, False, remaining)
            if picked != search_label:
                return picked
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.console.print(Text("Esc twice to return to the full list", style="dim"))
            picked = self._choose_label(labels, None, True, remaining)
            if picked is not None:
                return picked
        return None

    def _choose_label(
        self, labels: list[str], selected: str | None, search: bool, timeout_seconds: float
    ) -> str | None:
        # Reserve rows for the widget's prompt and pagination.
        height = max(2, min(12, self.console.height // 2, len(labels)))
        if search:
            flags = [
                "filter",
                "--strict",
                f"--indicator.foreground={self.color}",
                f"--match.foreground={self.color}",
                "--placeholder=Search…",
            ]
            data = None
        else:
            flags = [
                "choose",
                "--header=",
                "--cursor=› ",
                f"--cursor.foreground={self.color}",
                f"--selected.foreground={self.color}",
            ]
            data = selected
        flags += [
            f"--height={height}",
            "--no-show-help",
            f"--timeout={max(1, int(timeout_seconds * 1000))}ms",
        ]
        return self._widget([*flags, "--", *labels], data=data, timeout_seconds=timeout_seconds + 1)

    def input(self, title: str, *, value: str = "", placeholder: str = "") -> str | None:
        self.draw(Text(title, style="bold"), Text("Enter Continue   Esc Cancel", style="dim"))
        return self._widget(
            [
                "input",
                "--no-show-help",
                "--char-limit=0",
                f"--width={max(10, self.console.width - 3)}",
                f"--value={value}",
                f"--placeholder={placeholder}",
            ]
        )

    def secret(self, title: str) -> str | None:
        descriptor = sys.stdin.fileno()
        try:
            original = termios.tcgetattr(descriptor)
            hidden = original.copy()
            hidden[3] &= ~termios.ECHO
            termios.tcsetattr(descriptor, termios.TCSADRAIN, hidden)
        except termios.error:
            raise InputError("Cannot hide private key input in this terminal.") from None
        try:
            self.draw(Text(title, style="bold"), Text("Enter Continue   Esc Cancel", style="dim"))
            return self._widget(["input", "--password", "--no-show-help", "--char-limit=64"])
        finally:
            try:
                termios.tcsetattr(descriptor, termios.TCSAFLUSH, original)
            except termios.error:
                raise InputError("Cannot restore terminal settings.") from None

    def confirm(self, title: str, action: str, *details: object) -> bool:
        self.draw(Text(title, style="bold yellow"), *details)
        return (
            self.choose([("cancel", "Cancel"), ("confirm", action)], hint="Esc Cancel") == "confirm"
        )

    def message(self, title: str, *details: object) -> None:
        self.draw(Text(title, style="bold"), *details)
        self.choose([("back", "Back")])

    def page(self, title: str, *details: object) -> None:
        # Keep reports on the same screen as the menu, without a nested Gum pager.
        with self.console.capture() as capture:
            for detail in details:
                self.console.print(detail)
        lines = Text.from_ansi(capture.get()).split("\n")
        size = max(1, self.console.height - 8)
        pages = max(1, ceil(len(lines) / size))
        index = 0
        while True:
            heading = title if pages == 1 else f"{title} · {index + 1}/{pages}"
            start = index * size
            self.draw(Text(heading, style="bold"), *lines[start : start + size])
            choices = []
            if index + 1 < pages:
                choices.append(("next", "Next page"))
            if index:
                choices.append(("previous", "Previous page"))
            action = self.choose([*choices, ("back", "Back")])
            if action not in ("next", "previous"):
                return
            index += 1 if action == "next" else -1

    @contextmanager
    def progress(self, label: str) -> Iterator[None]:
        """Animate one row only while the foreground request owns the screen."""
        stream = sys.stdout
        if not stream.isatty():
            yield
            return
        stopped = Event()
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        fd = stream.fileno()

        def animate() -> None:
            if stopped.wait(0.3):
                return
            try:
                width = max(1, os.get_terminal_size(fd).columns - 1)
                # Draw the label once. Subsequent frames touch only the first cell.
                os.write(fd, ("\x1b[?25l\x1b[H\x1b[2J" + f"{frames[0]} {label}"[:width]).encode())
                index = 0
                while not stopped.wait(0.125):
                    index += 1
                    frame = frames[index % len(frames)]
                    if index == 8:
                        width = max(1, os.get_terminal_size(fd).columns - 1)
                        line = f"{frame} Waiting for VPN Manager · {label}"
                        os.write(fd, ("\r\x1b[2K" + line[:width]).encode())
                    else:
                        os.write(fd, ("\r" + frame).encode())
            except OSError:
                # A disconnected terminal must not interrupt the admin request.
                pass
            finally:
                with suppress(OSError):
                    os.write(fd, b"\r\x1b[2K\x1b[?25h")

        ticker = Thread(target=animate, daemon=True)
        ticker.start()
        try:
            yield
        finally:
            stopped.set()
            ticker.join()

    @contextmanager
    def countdown(self, deadline_ns: int) -> Iterator[None]:
        """Update one reserved row without reopening Gum or polling the admin process."""
        stopped = Event()

        def tick() -> None:
            while not stopped.is_set():
                remaining = remaining_seconds(deadline_ns)
                seconds = ceil(remaining)
                line = f" Save window: {seconds:>3}s"
                # Preserve Gum's cursor and draw the timer in one terminal write.
                try:
                    os.write(sys.stdout.fileno(), f"\x1b7\x1b[1;1H\x1b[2K{line}\x1b8".encode())
                except OSError:
                    break
                if not seconds:
                    break
                stopped.wait(remaining - seconds + 1)

        ticker = Thread(target=tick, daemon=True)
        ticker.start()
        try:
            yield
        finally:
            stopped.set()
            ticker.join()

    def _widget(
        self,
        arguments: list[str],
        *,
        data: str | None = None,
        timeout_seconds: float = INTERACTION_TIMEOUT,
    ) -> str | None:
        try:
            result = run_terminal(
                self.gum,
                arguments,
                timeout_seconds=timeout_seconds,
                environment=self.environment,
                data=data,
            )
        except subprocess.TimeoutExpired:
            return None
        if result.returncode in (1, 124, 130, -2):
            return None
        if result.returncode != 0:
            raise VpnError(f"Gum could not open this screen. {INSTALL_HINT}")
        return result.stdout.removesuffix("\n")
