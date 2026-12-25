"""Check the release ZIP against the runtime tree without extracting it."""

import re
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = "scripts/release-files.txt"
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    rb"|(?im:^\s*(?:PrivateKey|PresharedKey)\s*=\s*[A-Za-z0-9+/]{43}=)"
    rb"|\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{82}|AKIA[A-Z0-9]{16})\b"
)


def check(package: Path) -> None:
    runtime = {"docs/install.sh", MANIFEST}
    for pattern in ("scripts/*", "src/vpn_manager/**/*.py", "systemd/*"):
        runtime.update(
            path.relative_to(ROOT).as_posix() for path in ROOT.glob(pattern) if path.is_file()
        )

    with zipfile.ZipFile(package) as archive:
        files = [item for item in archive.infolist() if not item.is_dir()]
        names = [item.filename for item in files]
        manifest = archive.read(MANIFEST).decode().splitlines()
        if set(manifest) != runtime - {MANIFEST} or len(manifest) != len(runtime) - 1:
            raise SystemExit("Release manifest does not match the runtime tree.")
        if set(names) != runtime or len(names) != len(runtime):
            raise SystemExit("ZIP contains missing, extra or duplicate runtime files.")
        directories = {
            str(parent) + "/"
            for name in runtime
            for parent in PurePosixPath(name).parents
            if parent.parts
        }
        if any(item.is_dir() and item.filename not in directories for item in archive.infolist()):
            raise SystemExit("ZIP contains an unexpected directory.")
        if archive.testzip() is not None:
            raise SystemExit("ZIP failed its CRC check.")
        for item in files:
            source = ROOT / item.filename
            mode = stat.S_IFMT(item.external_attr >> 16)
            if mode not in (0, stat.S_IFREG) or source.is_symlink() or not item.file_size:
                raise SystemExit(f"Expected a nonempty regular file: {item.filename}")
            data = archive.read(item)
            if data != source.read_bytes():
                raise SystemExit(f"ZIP differs from the release checkout: {item.filename}")
            if SECRET.search(data):
                raise SystemExit(f"Possible secret in {item.filename}")
    print(f"Validated {len(files)} runtime files, manifest, CRC and secret scan.")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
