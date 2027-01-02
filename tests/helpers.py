import http.cookiejar
import os
import tempfile
import unittest
from pathlib import Path

from aviso.config import load_settings
from aviso.paths import detect_paths

ACCOUNT = """<html><body><script>var id_user = '1234567';</script>
<a href="/logout">Exit</a>
<ul><li><span class="info_title">ID:</span><span id="user-block-info-userid">1234567</span></li>
<li><span class="info_title">Ник:</span><span id="user-block-info-username">fixture_user</span></li>
<li><span class="info_title">Статус:<span class="info_value"><a href="/rating">Стажер</a></span></span></li></ul>
<span id="new-money-rekl">99.99 руб.</span><span id="new-money-ballans">0.21 руб.</span>
</body></html>"""
LOGIN = '<form id="login-form"><input name="func" type="hidden" value="login"><input name="username"><input name="password" type="password"></form>'
MFA = '<form id="two-fa-form"><input name="func" type="hidden" value="2fa"><input name="code"></form>'


class TemporaryUser(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="avs-source-test-")
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        self.paths = detect_paths(home=self.home, bin_dir=self.home / "bin", env={})
        self.settings = load_settings(self.paths, env={})


def cookie_jar(value="test-session-not-a-real-credential"):
    jar = http.cookiejar.MozillaCookieJar()
    jar.set_cookie(http.cookiejar.Cookie(
        version=0, name="PHPSESSID", value=value, port=None, port_specified=False,
        domain="aviso.bz", domain_specified=True, domain_initial_dot=False,
        path="/", path_specified=True, secure=True, expires=None, discard=True,
        comment=None, comment_url=None, rest={"HttpOnly": None}, rfc2109=False,
    ))
    return jar
