"""Exercise a CI-built binary using an isolated home and installation directory."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="avs-binary-smoke-") as directory:
        temporary = Path(directory)
        environment = {k: v for k, v in os.environ.items()
                       if not k.startswith("AVISO_") and k not in ("PYTHONPATH", "SUDO_UID", "SUDO_USER")}
        environment["HOME"] = str(temporary)
        environment["NO_COLOR"] = "1"
        bindir = temporary / "bin"

        def run(*arguments: str, program: Path = binary, expected: int = 0) -> str:
            result = subprocess.run([str(program), *arguments], env=environment,
                                    cwd=temporary, text=True, capture_output=True, timeout=90)
            if result.returncode != expected:
                raise RuntimeError(f"Binary smoke test gagal: {arguments[0]}, exit={result.returncode}")
            return result.stdout

        run("--version")
        for command in ("install", "uninstall", "login", "status", "usage", "useragent", "env", "start"):
            run(command, "--help")
        run("install", "--bin-dir", str(bindir))
        installed = bindir / "avs"
        with binary.open("rb") as left, installed.open("rb") as right:
            if hashlib.file_digest(left, "sha256").digest() != hashlib.file_digest(right, "sha256").digest():
                raise RuntimeError("Installer tidak menyalin outer binary yang benar.")
        metadata = json.loads((temporary / ".aviso/install.json").read_text())
        if metadata["installed_by_uid"] != os.geteuid():
            raise RuntimeError("Pemilik instalasi tidak sesuai pengguna efektif.")
        run("install", "--bin-dir", str(bindir), program=installed)
        before_local_commands = json.loads(run("usage", "--days", "2", "--json", program=installed))["totals"]["requests"]
        env_status = json.loads(run("env", "--json", program=installed))
        if env_status["ready"] or any(field["is_set"] for field in env_status["stored"].values()):
            raise RuntimeError("Credential awal harus kosong.")
        if set(env_status["stored"]) != {"AVISO_EMAIL", "AVISO_PASSWORD"}:
            raise RuntimeError("Key default file env tidak lengkap.")
        environment.update(AVISO_EMAIL="ci@example.invalid", AVISO_PASSWORD="ci-test-only-password")
        try:
            masked_output = run("env", "--json", program=installed)
            masked = json.loads(masked_output)
            if not masked["ready"] or any(field["is_set"] for field in masked["stored"].values()):
                raise RuntimeError("Status credential environment tidak sesuai.")
            for key in ("AVISO_EMAIL", "AVISO_PASSWORD"):
                if environment[key] in masked_output or masked["effective"][key]["value"] != "********":
                    raise RuntimeError("Command env tidak menyamarkan credential.")
        finally:
            environment.pop("AVISO_EMAIL", None)
            environment.pop("AVISO_PASSWORD", None)
        run("useragent", "set", "avs-ci-smoke/1.0", program=installed)
        ua = json.loads(run("useragent", "--json", program=installed))
        if ua["user_agent"] != "avs-ci-smoke/1.0":
            raise RuntimeError("User-agent tidak tersimpan.")
        usage = json.loads(run("usage", "--days", "2", "--json", program=installed))
        if usage["totals"]["requests"] != before_local_commands:
            raise RuntimeError("Command lokal melakukan request server.")
        run("status", "--json", program=installed, expected=3)
        for task in ("--surfing", "--youtube-views"):
            report = json.loads(run("start", task, "--max-tasks", "1", "--json", program=installed, expected=3))
            if report["network"]["requests"] != 0:
                raise RuntimeError("Runner tanpa sesi menghubungi server.")
        run("uninstall", "--yes", "--backup", "--bin-dir", str(bindir), program=installed)
        if installed.exists() or (temporary / ".aviso").exists():
            raise RuntimeError("Uninstall tidak membersihkan target pengujian.")
        if len(list((temporary / ".aviso-backups").glob("*.tar.gz"))) != 1:
            raise RuntimeError("Backup uninstall tidak tersedia.")
    print("Binary smoke test: passed (isolated home/bin; no AVISO credentials).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
