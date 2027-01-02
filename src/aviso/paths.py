"""User ownership and runtime paths."""

from __future__ import annotations

import os
import pwd
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class RuntimePaths:
    home: Path
    uid: int
    username: str
    bin_dir: Path

    @property
    def data(self) -> Path:
        return self.home / ".aviso"

    @property
    def config(self) -> Path:
        return self.data / "config.toml"

    @property
    def binary(self) -> Path:
        return self.bin_dir / "avs"

    @property
    def is_root(self) -> bool:
        return self.uid == 0


def detect_paths(
    *, home: Path | None = None, uid: int | None = None,
    bin_dir: Path | None = None, env: Mapping[str, str] | None = None,
) -> RuntimePaths:
    values = os.environ if env is None else env
    effective_uid = os.geteuid() if uid is None else uid
    try:
        account = pwd.getpwuid(effective_uid)
        username, account_home = account.pw_name, Path(account.pw_dir)
    except KeyError:
        username, account_home = str(effective_uid), Path.home()
    if home is not None:
        selected_home = home
    elif effective_uid == 0 and values.get("SUDO_UID"):
        selected_home = account_home
    else:
        selected_home = Path(values.get("HOME") or account_home)
    selected_home = selected_home.expanduser().absolute().resolve()
    target = bin_dir if bin_dir is not None else (
        Path("/usr/local/bin") if effective_uid == 0 else selected_home / ".local/bin"
    )
    return RuntimePaths(selected_home, effective_uid, username, target.expanduser().absolute())
