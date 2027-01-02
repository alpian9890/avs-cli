import json
import stat
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import TemporaryUser, cookie_jar
from aviso.browser import (
    BUNDLED_CHROME_VERSION, DEFAULT_USER_AGENT, USER_AGENT_TEMPLATE, VERSION_CACHE_NAME,
    VERSION_ORIGIN, VERSION_PATH, VERSION_URL, cached_version,
)
from aviso.client import Response
from aviso.config import ensure_config, load_settings, set_user_agent
from aviso.errors import AvsError, NetworkError
from aviso.services.installation import Executable, install_self
from aviso.services.useragent import refresh_default_version
from aviso.stores.session import SessionStore
from aviso.utils.files import write_json


def version_response(version="161.0.8240.7", *, platform="android", channel="stable"):
    return Response(200, json.dumps({"versions": [{
        "version": version,
        "name": f"chrome/platforms/{platform}/channels/{channel}/versions/{version}",
    }]}).encode(), VERSION_URL)


class UserAgentTests(TemporaryUser):
    def refresh(self, *, response=None, error=None, force=False):
        factory, tracker, progress = mock.Mock(), mock.Mock(), mock.Mock()
        if error:
            factory.return_value.request.side_effect = error
        else:
            factory.return_value.request.return_value = response or version_response()
        with mock.patch("aviso.services.useragent.Client", factory):
            result = refresh_default_version(self.settings, tracker, progress, force=force)
        return result, factory, tracker, progress

    def seed(self, version="161.0.8240.7", *, hours_old=0):
        write_json(self.paths.data / VERSION_CACHE_NAME, {
            "schema_version": 1, "platform": "android", "channel": "stable",
            "version": version, "source_url": VERSION_URL,
            "checked_at": (datetime.now(timezone.utc) - timedelta(hours=hours_old)).isoformat(),
        })

    def test_default_is_exact_pixel_profile_and_config_retains_auto_mode(self):
        self.assertEqual(DEFAULT_USER_AGENT, USER_AGENT_TEMPLATE.format(version=BUNDLED_CHROME_VERSION))
        self.assertIn("(Linux; Android 14; Pixel 8 Pro)", self.settings.user_agent)
        self.assertNotIn("Chrome/100.0.0.0", self.settings.user_agent)
        self.assertFalse(self.paths.data.exists())
        ensure_config(self.paths)
        self.assertIn('user_agent = "auto"', self.paths.config.read_text())
        self.assertEqual(load_settings(self.paths, env={}).user_agent, DEFAULT_USER_AGENT)

    def test_fetch_is_android_stable_and_cookie_free_with_shared_accounting(self):
        result, factory, tracker, progress = self.refresh()
        self.assertEqual(result.version, "161.0.8240.7")
        self.assertEqual(result.source, "live")
        self.assertEqual(factory.call_args.kwargs, {"origin": VERSION_ORIGIN})
        self.assertIs(factory.call_args.args[1], tracker)
        self.assertIs(factory.call_args.args[2], progress)
        self.assertEqual(factory.call_args.args[0].http["get_retries"], 0)
        factory.return_value.request.assert_called_once_with(VERSION_PATH)
        factory.return_value.close.assert_called_once()
        self.assertEqual(stat.S_IMODE((self.paths.data / VERSION_CACHE_NAME).stat().st_mode), 0o600)
        resolved = load_settings(self.paths, env={})
        self.assertEqual(resolved.user_agent, USER_AGENT_TEMPLATE.format(version="161.0.8240.7"))

    def test_fresh_cache_avoids_network_and_force_refresh_replaces_it(self):
        self.seed()
        result, factory, *_ = self.refresh()
        self.assertEqual(result.source, "cache")
        factory.assert_not_called()
        result, factory, *_ = self.refresh(response=version_response("162.0.8300.5"), force=True)
        self.assertEqual(result.source, "live")
        self.assertIn("Chrome/162.0.8300.5", load_settings(self.paths, env={}).user_agent)

    def test_offline_uses_cache_or_bundled_version_and_reports_fallback(self):
        result, _, _, progress = self.refresh(error=NetworkError("offline"))
        self.assertEqual(result.source, "bundled")
        progress.warning.assert_called_once()
        self.seed(hours_old=48)
        result, _, _, progress = self.refresh(error=NetworkError("offline"))
        self.assertEqual(result.source, "stale-cache")
        self.assertEqual(result.version, "161.0.8240.7")
        progress.warning.assert_called_once()

    def test_wrong_platform_channel_or_bad_payload_never_becomes_android_stable(self):
        for response in (version_response(platform="linux"), version_response(channel="beta"),
                         version_response("not-a-version"), Response(200, b"[]", VERSION_URL),
                         Response(200, b'{"versions":[]}', VERSION_URL)):
            with self.subTest(response=response.body):
                result, _, _, progress = self.refresh(response=response)
                self.assertEqual(result.source, "bundled")
                self.assertFalse((self.paths.data / VERSION_CACHE_NAME).exists())
                progress.warning.assert_called_once()

    def test_custom_config_environment_and_cli_are_not_replaced_by_cache(self):
        self.seed()
        set_user_agent(self.paths, "custom/1.0")
        self.assertEqual(load_settings(self.paths, env={}).user_agent, "custom/1.0")
        self.assertEqual(load_settings(self.paths, env={"AVISO_USER_AGENT": "env/2"}).user_agent, "env/2")
        self.assertEqual(load_settings(self.paths, user_agent="flag/3", env={}).user_agent, "flag/3")
        set_user_agent(self.paths, None)
        self.assertIn("Chrome/161.0.8240.7", load_settings(self.paths, env={}).user_agent)

    def test_reading_status_does_not_refresh_or_rewrite_session(self):
        self.seed(hours_old=48)
        original_ua = load_settings(self.paths, env={}).user_agent
        store = SessionStore(self.paths)
        store.save(cookie_jar(), {"id": 1234567, "auth_user_agent": original_ua})
        with mock.patch("aviso.services.useragent.Client", side_effect=AssertionError("no implicit network")):
            settings = load_settings(self.paths, env={})
            self.assertEqual(settings.user_agent, original_ua)
            store.load(settings.user_agent)

    def test_install_initializer_is_not_called_for_preview_or_source(self):
        initializer = mock.Mock(return_value={"user_agent": DEFAULT_USER_AGENT})
        install_self(self.paths, dry_run=True, initialize_user_agent=initializer)
        initializer.assert_not_called()
        with self.assertRaises(AvsError):
            install_self(self.paths, initialize_user_agent=initializer)
        initializer.assert_not_called()
        source = self.home / "distribution-fixture"
        source.write_bytes(b"\x7fELFfixture")
        result = install_self(self.paths, executable=Executable(source, True), initialize_user_agent=initializer)
        initializer.assert_called_once()
        self.assertEqual(result["user_agent"], DEFAULT_USER_AGENT)
