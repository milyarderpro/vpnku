"""Gum widgets and Rich output for the owner's terminal."""

import os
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
from vpn_manager.linux.gum import find_gum
from vpn_manager.messages import error_text
from vpn_manager.output import Report

INTERACTION_TIMEOUT = 3600
Choice = tuple[str, str]
Request = Callable[..., Report]


def one_line(value: str) -> str:
    return "".join(char if char.isprintable() else " " for char in value)


def report_error(ui: "Terminal", error: VpnError) -> None:
    heading = {2: "Check input", 3: "Permission denied", 4: "VPN busy"}.get(
        error.exit_code, "Operation failed"
    )
    ui.notice(heading, Text(one_line(error_text(str(error))), style="yellow"))


def remaining_seconds(deadline_ns: int) -> float:
    return max(0, deadline_ns - time.monotonic_ns()) / 1_000_000_000


class Terminal:
    def __init__(self, gum: str, *, no_color: bool = False) -> None:
        self.searches: dict[str, tuple[str, str]] = {}
        self.drawn_rows = 0
        self.pending: tuple[object, ...] = ()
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
        gum = find_gum()
        if gum.path is None:
            raise InputError(f"Gum {gum.status}. {gum.hint}")
        return cls(gum.path, no_color=no_color)

    @contextmanager
    def screen(self) -> Iterator[None]:
        sys.stdout.write("\x1b[?1049h")
        sys.stdout.flush()
        try:
            yield
        finally:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()

    def notice(self, *lines: object) -> None:
        self.pending = lines

    def draw(self, *lines: object) -> None:
        sys.stdout.write("\x1b[H\x1b[2J")
        sys.stdout.flush()
        with self.console.capture() as capture:
            for line in (*lines, *self.pending):
                self.console.print(line)
        rendered = capture.get()
        self.drawn_rows = len(rendered.splitlines())
        sys.stdout.write(rendered)
        sys.stdout.flush()
        self.pending = ()

    def choose(
        self,
        choices: list[Choice],
        *,
        selected: str = "",
        search: bool = False,
        search_id: str = "",
        hint: str = "Esc Back",
        header: str = "",
        timeout_seconds: float = INTERACTION_TIMEOUT,
    ) -> str | None:
        help_text = f"↑↓ Move   Enter Select   {hint}"
        if self.console.width < len(help_text):
            help_text = f"↑↓ Enter  {hint}"
        self.console.print(Text(help_text, style="dim"))
        if header:
            self.console.print(Text(header, style="dim"))
            self.drawn_rows += 1
        query, last = self.searches.get(search_id, ("", "")) if search else ("", "")
        selected = selected or last
        if selected and selected != last:
            query = ""
        while True:
            matches = [
                (key, label) for key, label in choices if query.casefold() in label.casefold()
            ]
            if search:
                if not selected and matches:
                    selected = matches[0][0]
                prompt = "Search…" if matches else "No matches · Search…"
                matches.insert(0, ("", f"{prompt} {query}".rstrip()))
            labels = self._labels(matches)
            focus = next((label for label, key in labels.items() if key == selected), None)
            if not focus and search and query and len(labels) > 1:
                focus = list(labels)[1]
            picked = self._choose_label(list(labels), focus, timeout_seconds)
            if picked is None:
                if search and query:
                    query = ""
                    self.searches.pop(search_id, None)
                    continue
                return None
            key = labels.get(picked)
            if not search or key != "":
                if search and key:
                    self.searches[search_id] = query, key
                return key
            # Gum filter only returns a label. Keep the query separately so Back
            # restores both the filtered list and the exact item, including ties.
            value = self._widget(
                [
                    "input",
                    "--no-show-help",
                    "--placeholder=Search…",
                    f"--value={query}",
                    f"--width={max(10, self.console.width - 3)}",
                ]
            )
            if value is not None:
                query = value.strip()
                selected = next(
                    (key for key, label in choices if query.casefold() in label.casefold()), ""
                )

    def _labels(self, choices: list[Choice]) -> dict[str, str]:
        labels = {}
        width = max(8, self.console.width - 3)
        for key, label in choices:
            text = Text(one_line(label))
            text.truncate(width, overflow="ellipsis")
            visible = text.plain
            index = 1
            while visible in labels:
                index += 1
                suffix = f" #{index}"
                text.truncate(width - len(suffix), overflow="ellipsis")
                visible = text.plain + suffix
            labels[visible] = key
        return labels

    def _choose_label(
        self, labels: list[str], selected: str | None, timeout_seconds: float
    ) -> str | None:
        # Reserve rows for the widget's prompt and pagination.
        available = self.console.height - self.drawn_rows - 4
        height = max(2, min(12, available, len(labels)))
        flags = [
            "choose",
            "--header=",
            "--cursor=› ",
            f"--cursor.foreground={self.color}",
            f"--selected.foreground={self.color}",
        ]
        flags += [
            f"--height={height}",
            "--no-show-help",
            f"--timeout={max(1, int(timeout_seconds * 1000))}ms",
        ]
        return self._widget(
            [*flags, "--", *labels], data=selected, timeout_seconds=timeout_seconds + 1
        )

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

    def confirm(self, title: str, action: str, *details: object) -> bool | None:
        self.draw(Text(title, style="bold yellow"), *details)
        choice = self.choose([("cancel", "Cancel"), ("confirm", action)])
        return None if choice is None else choice == "confirm"

    def result(self, title: str, *details: object) -> None:
        with self.console.capture() as capture:
            for detail in details:
                self.console.print(detail)
        if len(capture.get().splitlines()) <= max(1, self.console.height - 15):
            self.notice(Text(title, style="bold"), *details)
        else:
            self.page(title, *details)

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
            raise VpnError("Gum could not open this screen. Run vpn doctor to check Gum.")
        return result.stdout.removesuffix("\n")
