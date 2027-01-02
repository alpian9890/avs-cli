"""The two observed AVISO task protocols; no execution of server JavaScript."""
from __future__ import annotations

import http.cookiejar
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit, urlunsplit

from aviso.errors import AuthenticationRequired, UnexpectedResponse
from aviso.parsers.account import parse_account
from aviso.parsers.auth import require_session
from aviso.parsers.tasks import assignment, candidates, instructions, lease, reward_amount, youtube_duration_notice
from aviso.tasks.models import Outcome, TaskCooldown, TaskRejected


def cooldown_seconds(value):
    try:
        if str(value).isdigit():
            return min(86400, max(1, int(value)))
        instant = parsedate_to_datetime(value)
        return min(86400, max(1, (instant - datetime.now(timezone.utc)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return 20


class TaskAdapter:
    def __init__(self, kind, client, visitor, messages, account_id, tab_id, checkpoint=lambda _operation: None):
        if kind not in ("youtube_views", "surfing"):
            raise ValueError("Unsupported task kind")
        self.kind, self.client, self.visitor, self.messages = kind, client, visitor, messages
        self.account_id, self.tab_id, self.checkpoint = account_id, tab_id, checkpoint
        self.route = "/tasks-youtube" if kind == "youtube_views" else "/tasks-surf"
        self.binding = None

    def _check(self, response, *, reading=False):
        require_session(response)
        if reading and response.status == 429:
            raise TaskCooldown("Server membatasi request (HTTP 429). " + self._error_message(response),
                               cooldown_seconds(response.header("Retry-After")))
        if response.status != 200:
            raise UnexpectedResponse(f"AVISO HTTP {response.status}: " + self._error_message(response))
        return response

    def _error_message(self, response):
        try:
            value = json.loads(response.body)
            if isinstance(value, dict):
                for key in ("message", "html", "error"):
                    if isinstance(value.get(key), str) and value[key]:
                        return self.messages.text(value[key])
        except (ValueError, UnicodeError):
            pass
        return self.messages.error_page(response.text)

    def read(self):
        response = self._check(self.client.request(self.route), reading=True)
        account = parse_account(response.text)
        if account["id"] != self.account_id:
            raise AuthenticationRequired("Identitas akun berubah; hentikan runner dan login ulang.")
        self.messages.add(account.get("email"), account.get("nickname"))
        self.binding = assignment(response.text, "sid" if self.kind == "youtube_views" else "hash_users")
        self.messages.add(self.binding)
        return candidates(response.text, self.kind)

    def _request(self, operation, path, *, data=None, referer=None, ajax=False):
        self.checkpoint(operation)
        return self._check(self.client.request(path, data=data, referer=referer or self.route,
                           ajax=ajax, replay_safe=False, follow_redirects=False))

    def _youtube_link(self, following, candidate, *, duration_notice=False):
        target = urlsplit(urljoin(self.client.origin, following))
        query = parse_qs(target.query)
        if ((target.scheme, target.netloc, target.path) != ("https", "aviso.bz", "/go/create-task-view.php")
                or target.fragment or query.get("id") != [candidate.id]
                or query.get("tabId") != [self.tab_id]
                or (duration_notice and query.get("btn_confirm_redirect") != ["1"])):
            raise UnexpectedResponse("Link mulai pada halaman YouTube tidak cocok dengan task/tab.")
        return urlunsplit(target)

    def _start_youtube(self, candidate):
        query = urlencode({"id": candidate.id, "tabId": self.tab_id, "show-notify": "yes"})
        response = self._request("start_youtube", "/go/create-task-view.php?" + query)
        completed = set()
        # These are explicit page transitions, never retries after an ambiguous request.
        for _step in range(3):
            if "channel_send_direct" in response.text:
                break
            if "window.YT_CHECK" in response.text and "precheck" not in completed:
                result = self.visitor.touch("https://www.youtube.com/iframe_api", resource=True)
                if not result.ok or not any("javascript" in h for h in result.content_types):
                    raise UnexpectedResponse("Resource YouTube IFrame API belum dapat diakses.")
                target = urlsplit(response.url)
                fields = parse_qs(target.query)
                fields["yt_checked"] = ["1"]
                following = urlunsplit(target._replace(query=urlencode(fields, doseq=True)))
                response = self._request("youtube_precheck_complete", self._youtube_link(following, candidate))
                completed.add("precheck")
                continue
            preference, following = instructions(response.text)
            if preference is not None and following and "instructions" not in completed:
                if len(preference) > 2048 or any(ord(c) < 33 or c in ";," for c in preference):
                    raise UnexpectedResponse("Cookie instruksi tidak valid.")
                following = self._youtube_link(following, candidate)
                self.client.jar.set_cookie(http.cookiejar.Cookie(0, "show_instruction_view", preference,
                    None, False, "aviso.bz", False, False, "/", True, True, None, True, None, None, {}, False))
                response = self._request("youtube_instruction_complete", following)
                completed.add("instructions")
                continue
            following = youtube_duration_notice(response.text)
            if following and "duration_notice" not in completed:
                following = self._youtube_link(following, candidate, duration_notice=True)
                response = self._request("youtube_duration_notice_complete", following)
                completed.add("duration_notice")
                continue
            break
        return response

    def start(self, candidate):
        if not isinstance(self.binding, str) or not self.binding:
            raise UnexpectedResponse("Binding sesi task tidak ditemukan; daftar perlu diperiksa.")
        if self.kind == "surfing":
            response = self._request("start_surfing", "/ajax/earnings/ajax-serf.php", data={
                "id": candidate.id, "hash": candidate.hash, "func": "go-serf",
                "auto_redirect": "true", "tabId": self.tab_id})
        else:
            response = self._start_youtube(candidate)
        result = lease(response.text, candidate, self.tab_id)
        if result is None:
            message = self.messages.error_page(response.text)
            if message != "Format respons tugas belum dikenali.":
                raise TaskRejected(message)
            raise UnexpectedResponse(message)
        self.messages.add(result.hash, result.report_id)
        return result

    def _json(self, response):
        try:
            reply = json.loads(response.body)
            if not isinstance(reply, dict):
                raise ValueError
        except (ValueError, UnicodeError) as exc:
            raise UnexpectedResponse("Body konfirmasi AVISO bukan JSON yang dikenal.") from exc
        return reply

    def confirm(self, active):
        if self.kind == "surfing":
            response = self._request("confirm_surfing", "/ajax/earnings/serf_status.php", data={
                "id": active.task_id, "func": "confirm-serf", "hash": self.binding,
                "tabId": self.tab_id}, ajax=True)
        else:
            response = self._request("confirm_youtube", "/ajax/earnings/ajax-youtube-external.php", data={
                "hash": active.hash, "sid": unquote(self.binding), "task_id": active.task_id,
                "report_id": active.report_id, "video_id": active.video_id, "timer": active.duration}, ajax=True)
        reply = self._json(response)
        raw_message = reply.get("message") or reply.get("html") or ""
        message = self.messages.text(raw_message)
        if self.kind == "surfing":
            if type(reply.get("success")) is not bool:
                raise UnexpectedResponse("Konfirmasi surfing tidak mempunyai status success yang dikenal.")
            accepted = reply["success"]
        else:
            if type(reply.get("error")) is not bool:
                raise UnexpectedResponse("Konfirmasi YouTube tidak mempunyai status error yang dikenal.")
            accepted = not reply["error"]
        if accepted and not message:
            raise UnexpectedResponse("Konfirmasi tidak memuat pesan hasil; outcome belum dapat dipastikan.")
        reward = reward_amount(raw_message) if accepted else None
        return Outcome(accepted, message or "Сервер отклонил подтверждение.", reward)

    def cancel_after_failed_visit(self, active):
        # Only surfing cancellation has a positively observed success response.
        if self.kind != "surfing":
            return None
        response = self._request("cancel_surfing", "/ajax/earnings/serf_status.php", data={
            "id": active.task_id, "func": "refuse-serf", "hash": self.binding,
            "tabId": self.tab_id}, ajax=True)
        reply = self._json(response)
        if reply.get("success") is not True:
            return None
        return self.messages.text(reply.get("message") or "Task dibatalkan setelah kunjungan gagal.")
