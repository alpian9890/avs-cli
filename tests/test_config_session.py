import json
import os
import stat
import tomllib
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import TemporaryUser, cookie_jar
from aviso.config import DEFAULT_USER_AGENT, ensure_config, load_settings, read_config, set_user_agent
from aviso.errors import AuthenticationRequired, AvsError, ConfigError
from aviso.stores.credentials import credential_pair, read_credentials, save_credentials
from aviso.stores.session import SessionStore
from aviso.utils.files import atomic_write, read_json, write_json


class ConfigSessionTests(TemporaryUser):
    def test_defaults_are_read_only_and_template_matches_settings(self):
        self.assertEqual(self.settings.user_agent, DEFAULT_USER_AGENT)
        self.assertFalse(self.paths.data.exists())
        ensure_config(self.paths)
        self.assertEqual(read_config(self.paths)["http"]["get_retries"], 1)
        self.assertEqual(stat.S_IMODE(self.paths.data.stat().st_mode), 0o700)

    def test_ua_writer_preserves_values_and_environment_priority(self):
        ensure_config(self.paths)
        raw = self.paths.config.read_text().replace("read_timeout_seconds = 15.0", "read_timeout_seconds = 42.0")
        atomic_write(self.paths.config, raw.encode())
        agent = 'test/1.0 "quoted" \\ path'
        set_user_agent(self.paths, agent)
        self.assertEqual(load_settings(self.paths, env={}).http["read_timeout_seconds"], 42)
        self.assertEqual(load_settings(self.paths, env={}).user_agent, agent)
        self.assertEqual(load_settings(self.paths, env={"AVISO_USER_AGENT": "environment/1"}).user_agent, "environment/1")
        self.assertEqual(load_settings(self.paths, user_agent="cli/1", env={"AVISO_USER_AGENT": "environment/1"}).user_agent, "cli/1")
        set_user_agent(self.paths, None)
        self.assertEqual(load_settings(self.paths, env={}).user_agent_source, "default")

    def test_bad_ua_config_and_symlinks_are_not_overwritten(self):
        ensure_config(self.paths)
        original = self.paths.config.read_bytes()
        for value in ("", "bad\r\nInjected: yes", "\x1b[2J", "é", "a" * 1025):
            with self.assertRaises(ConfigError):
                set_user_agent(self.paths, value)
            self.assertEqual(self.paths.config.read_bytes(), original)
        atomic_write(self.paths.config, b"schema_version = true\n")
        with self.assertRaises(ConfigError):
            set_user_agent(self.paths, "new/1")
        self.assertEqual(self.paths.config.read_bytes(), b"schema_version = true\n")
        self.paths.config.unlink()
        outside = self.home / "config-target"
        outside.write_text("do not change")
        self.paths.config.symlink_to(outside)
        with self.assertRaises(AvsError):
            set_user_agent(self.paths, "new/1")
        self.assertEqual(outside.read_text(), "do not change")

    def test_credentials_are_literal_and_account_passwords_are_not_mixed(self):
        save_credentials(self.paths, "one@example.invalid", 'test"\\\n$()')
        self.assertEqual(read_credentials(self.paths)["AVISO_PASSWORD"], 'test"\\\n$()')
        self.assertEqual(credential_pair(self.paths, email="two@example.invalid", environment={}), ("two@example.invalid", None))
        save_credentials(self.paths, "two@example.invalid", None)
        self.assertEqual(read_credentials(self.paths)["AVISO_PASSWORD"], "")

    def test_invalid_credential_encoding_has_a_safe_error(self):
        atomic_write(self.paths.data / "env", b"\xffAVISO_PASSWORD=fixture-sensitive-value")
        with self.assertRaises(ConfigError) as captured:
            read_credentials(self.paths)
        self.assertNotIn("fixture-sensitive-value", str(captured.exception))

    def test_active_pending_binding_and_digest_validation(self):
        store = SessionStore(self.paths)
        store.save(cookie_jar("active"), {"id": 1234567, "auth_user_agent": "agent/1"})
        store.save(cookie_jar("pending"), {"email": "fixture@example.invalid", "auth_user_agent": "agent/1",
            "created_at": datetime.now(timezone.utc).isoformat()}, pending=True)
        active, metadata = store.load("agent/1")
        self.assertEqual(next(iter(active)).value, "active")
        with self.assertRaises(AuthenticationRequired):
            store.load("different/2")
        self.assertTrue((self.paths.data / "pending-login.json").exists())
        atomic_write(self.paths.data / "cookies.txt", b"tampered")
        with self.assertRaises(AuthenticationRequired):
            store.load("agent/1")

    def test_pending_expiry_and_success_cleanup(self):
        store = SessionStore(self.paths)
        store.save(cookie_jar(), {"auth_user_agent": "agent/1", "created_at":
            (datetime.now(timezone.utc) - timedelta(minutes=16)).isoformat()}, pending=True)
        with self.assertRaises(AuthenticationRequired):
            store.load("agent/1", pending=True)
        store.save(cookie_jar(), {"id": 1234567, "auth_user_agent": "agent/1"})
        self.assertFalse((self.paths.data / "pending-cookies.txt").exists())
        self.assertEqual(stat.S_IMODE((self.paths.data / "cookies.txt").stat().st_mode), 0o600)

    def test_failed_metadata_commit_restores_old_active_session(self):
        store = SessionStore(self.paths)
        store.save(cookie_jar("previous"), {"id": 1234567, "auth_user_agent": "agent/1"})
        with mock.patch("aviso.stores.session.write_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                store.save(cookie_jar("new"), {"id": 7654321, "auth_user_agent": "agent/1"})
        restored, metadata = store.load("agent/1")
        self.assertEqual(next(iter(restored)).value, "previous")
        self.assertEqual(metadata["id"], 1234567)
