"""Build a native single-file executable exclusively in GitHub Actions."""

from __future__ import annotations

import hashlib
import os
import platform
import struct
import subprocess
import sys
from pathlib import Path

TARGETS = {"amd64": ("x86_64", "X64", 62), "arm64": ("aarch64", "ARM64", 183)}


def require_github_actions(arch: str, environment: dict[str, str] | None = None,
                           machine: str | None = None) -> None:
    values = os.environ if environment is None else environment
    if values.get("GITHUB_ACTIONS") != "true" or not values.get("GITHUB_RUN_ID"):
        raise RuntimeError("Build binary hanya diizinkan melalui GitHub Actions; build lokal ditolak.")
    if arch not in TARGETS:
        raise RuntimeError("Arsitektur build tidak didukung.")
    expected_machine, runner_arch, _ = TARGETS[arch]
    if (machine or platform.machine()) != expected_machine or values.get("RUNNER_ARCH") != runner_arch:
        raise RuntimeError("Gunakan runner Linux native yang sesuai dengan arsitektur target.")
    if platform.system() != "Linux":
        raise RuntimeError("Builder ini memerlukan Linux.")
    if any(values.get(name) for name in ("AVISO_EMAIL", "AVISO_PASSWORD", "AVISO_2FA_CODE")):
        raise RuntimeError("Credential AVISO tidak boleh berada pada lingkungan build.")


def main() -> int:
    arch = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        require_github_actions(arch)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[2]
    output = root / "dist"
    output.mkdir(exist_ok=True)
    name = f"avs-linux-{arch}"
    environment = dict(os.environ, PYTHONPATH=str(root / "src"))
    subprocess.run([
        sys.executable, "-m", "nuitka", "--mode=onefile",
        "--assume-yes-for-downloads", "--include-package=aviso",
        "--jobs=2", f"--output-dir={output}", f"--output-filename={name}",
        str(root / "scripts/build/entrypoint.py"),
    ], cwd=root, env=environment, check=True)
    binary = output / name
    with binary.open("rb") as handle:
        header = handle.read(20)
        handle.seek(0)
        checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    if header[:4] != b"\x7fELF" or header[5] != 1 or struct.unpack_from("<H", header, 18)[0] != TARGETS[arch][2]:
        raise RuntimeError("Arsitektur ELF hasil build tidak sesuai target.")
    binary.chmod(0o755)
    (output / (name + ".sha256")).write_text(f"{checksum}  {name}\n")
    subprocess.run([sys.executable, "scripts/smoke_binary.py", str(binary)], cwd=root, check=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(f"### {name}\n\nSize: {binary.stat().st_size} bytes\n\nSHA-256: `{checksum}`\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
