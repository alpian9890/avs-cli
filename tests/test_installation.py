import hashlib
import json
import os
import stat
import tarfile
from pathlib import Path
from unittest import mock

from helpers import TemporaryUser
from aviso.config import load_settings, set_user_agent
from aviso.errors import AvsError
from aviso.paths import detect_paths
from aviso.services.installation import Executable, create_backup, install_self, load_metadata, uninstall_self
from aviso.utils.files import atomic_write, write_json


class InstallationTests(TemporaryUser):
    def source(self, marker=b"fixture"):
        path = self.home / ("distribution-" + marker.decode())
        path.write_bytes(b"\x7fELF" + marker * 128)
        return Executable(path, True)

    def test_effective_owner_paths_ignore_spoofed_user_name(self):
        root = detect_paths(home=self.home, uid=0, env={"USER": "someone-else"})
        ordinary = detect_paths(home=self.home, uid=123456, env={"USER": "root"})
        self.assertEqual(root.binary, Path("/usr/local/bin/avs"))
        self.assertEqual(root.username, "root")
        self.assertEqual(ordinary.binary, self.home / ".local/bin/avs")
        self.assertEqual(ordinary.data, self.home / ".aviso")
        self.assertFalse(ordinary.is_root)

    def test_preview_writes_nothing_and_source_cannot_install(self):
        result = install_self(self.paths, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertFalse(self.paths.data.exists())
        with self.assertRaises(AvsError):
            install_self(self.paths)
        self.assertFalse(self.paths.data.exists())

    def test_copy_owner_permissions_preserve_config_and_idempotence(self):
        source = self.source()
        install_self(self.paths, executable=source)
        self.assertEqual(self.paths.binary.read_bytes(), source.path.read_bytes())
        self.assertEqual(stat.S_IMODE(self.paths.binary.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(self.paths.config.stat().st_mode), 0o600)
        metadata = load_metadata(self.paths)
        self.assertEqual(metadata["installed_by_uid"], self.paths.uid)
        self.assertEqual(metadata["installed_by_user"], self.paths.username)
        set_user_agent(self.paths, "fixture-agent/1.0")
        atomic_write(self.paths.data / "env", b"AVISO_EMAIL=fixture@example.invalid\n")
        install_self(self.paths, executable=source)
        install_self(self.paths, executable=Executable(self.paths.binary, True))
        self.assertEqual(load_settings(self.paths, env={}).user_agent, "fixture-agent/1.0")
        self.assertIn(b"fixture@example.invalid", (self.paths.data / "env").read_bytes())

    def test_verified_upgrade_but_unmanaged_file_is_not_overwritten(self):
        install_self(self.paths, executable=self.source())
        newer = self.source(b"newer")
        install_self(self.paths, executable=newer)
        self.assertEqual(self.paths.binary.read_bytes(), newer.path.read_bytes())
        self.paths.binary.write_bytes(b"unmanaged")
        with self.assertRaises(AvsError):
            install_self(self.paths, executable=self.source())
        self.assertEqual(self.paths.binary.read_bytes(), b"unmanaged")

    def test_backup_is_verified_private_and_contains_runtime_data(self):
        install_self(self.paths, executable=self.source())
        atomic_write(self.paths.data / "env", b'AVISO_PASSWORD="fixture-password"\n')
        atomic_write(self.paths.data / "usage/Asia/Jakarta/example.json", b"{}")
        result = uninstall_self(self.paths, backup=True)
        self.assertFalse(self.paths.binary.exists())
        self.assertFalse(self.paths.data.exists())
        backup = Path(result["backup"])
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        with tarfile.open(backup) as archive:
            self.assertIn(".aviso/config.toml", archive.getnames())
            self.assertIn(".aviso/usage/Asia/Jakarta/example.json", archive.getnames())
            self.assertEqual(archive.extractfile(".aviso/env").read(), b'AVISO_PASSWORD="fixture-password"\n')

    def test_failed_backup_prevents_all_deletion(self):
        install_self(self.paths, executable=self.source())
        with mock.patch("aviso.services.installation.create_backup", side_effect=AvsError("backup failed")):
            with self.assertRaises(AvsError):
                uninstall_self(self.paths, backup=True)
        self.assertTrue(self.paths.binary.exists())
        self.assertTrue(self.paths.config.exists())

    def test_keep_data_and_refuse_backup_inside_data(self):
        install_self(self.paths, executable=self.source())
        with self.assertRaises(AvsError):
            uninstall_self(self.paths, backup_path=self.paths.data / "backup.tar.gz")
        self.assertTrue(self.paths.binary.exists())
        uninstall_self(self.paths, keep_data=True)
        self.assertTrue(self.paths.config.exists())
        self.assertFalse(self.paths.binary.exists())

    def test_symlink_modified_binary_and_forged_target_are_rejected(self):
        install_self(self.paths, executable=self.source())
        protected = self.home / "unrelated"
        protected.write_text("keep me")
        metadata = load_metadata(self.paths)
        metadata["binary"] = str(protected)
        write_json(self.paths.data / "install.json", metadata)
        with self.assertRaises(AvsError):
            uninstall_self(self.paths)
        self.assertEqual(protected.read_text(), "keep me")
        metadata["binary"] = str(self.paths.binary)
        write_json(self.paths.data / "install.json", metadata)
        self.paths.binary.unlink()
        self.paths.binary.symlink_to(protected)
        with self.assertRaises(AvsError):
            uninstall_self(self.paths)
        self.assertEqual(protected.read_text(), "keep me")

    def test_backup_refuses_symlink_and_preserves_outside_file(self):
        install_self(self.paths, executable=self.source())
        outside = self.home / "outside"
        outside.write_text("untouched")
        (self.paths.data / "external").symlink_to(outside)
        with self.assertRaises(AvsError):
            uninstall_self(self.paths, backup=True)
        self.assertEqual(outside.read_text(), "untouched")
        self.assertTrue(self.paths.binary.exists())
