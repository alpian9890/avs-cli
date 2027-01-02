"""Synthetic protocol samples; no live account, token, URL, or task snapshots."""
import json
from urllib.parse import parse_qs, urlsplit

from helpers import ACCOUNT
from aviso.client import Response

YOUTUBE_LIST = ACCOUNT + '''
<span id="count_views_available">1</span>
<script>var sid="fixture-session-binding";</script>
<table id="ads-link-41"><a id="link_ads_start_41" onclick="funcjs['start_youtube_new'](41,1)">Fixture view</a>
<input id="ads_timer_41" value="1"><input id="ads_video_id_41" value="abcdefghijk"></table>
<table id="likes-link-71"><a onclick="funcjs['start_youtube_like'](71,1)">Like only</a></table>
<table id="ads-link-72"><a onclick="funcjs['start_youtube_subscribe'](72,1)">Subscribe only</a><input id="ads_timer_72" value="10"></table>
'''
SURF_LIST = ACCOUNT + '''<a href="/tasks-surf">Surfing</a>
<script>window.hash_users="fixture-surf-binding";</script>
<button class="start-surfing-btn" data-surfing-id="51" data-hash="fixture-surf-token" data-timer="10" data-url="https://target.example/">Start</button>'''
EMPTY_YOUTUBE = ACCOUNT + '<span id="count_views_available">0</span><script>var sid="fixture-session-binding";</script>'
EMPTY_SURF = ACCOUNT + '<a href="/tasks-surf">Surfing</a><script>window.hash_users="fixture-surf-binding";</script>'
PRECHECK = '<script>window.YT_CHECK={testMode:false};</script>'


def instruction(tab):
    return ('''<p>Откройте YouTube-видео и посмотрите не менее 10 секунд.</p>
<script>document.cookie="show_instruction_view=yes; path=/";</script>'''
            + '<a class="youtube_views-channel-button" href="/go/create-task-view.php?id=41&amp;tabId='
            + tab + '&amp;yt_checked=1">Начать просмотр</a>')


def duration_notice(tab, *, following=None):
    target = following or ('/go/create-task-view.php?id=41&amp;tabId=' + tab
                           + '&amp;yt_checked=1&amp;btn_confirm_redirect=1')
    return ('<div class="center-container"><p>Чтобы просмотр засчитался, посмотрите видео минимум '
            '4 минуты</p><a class="btn__notice" href="' + target + '">Начать просмотр</a></div>')


def start_body(kind, tab, *, duration=None):
    if kind == "youtube_views":
        values = {"reportId": "fixture-report", "taskId": 41, "hash": "fixture-confirm-hash",
                  "videoId": "abcdefghijk", "timer": duration if duration is not None else 1,
                  "tabId": tab, "query": "https://www.youtube.com/watch?v=abcdefghijk"}
        return "<script>const channel=new BroadcastChannel('channel_send_direct');channel.postMessage(" + json.dumps(values) + ");</script>"
    values = {"reportId": "fixture-report-surf", "taskId": 51,
              "timer": duration if duration is not None else 10,
              "tabId": tab, "startDelayMs": 3000}
    return ("<script>let targetUrl=convertUrl('https://href.li/?http://target.example/');"
            "const channel=new BroadcastChannel('channel_send_surf');channel.postMessage(" + json.dumps(values) + ");</script>")


class ProtocolClient:
    origin = "https://aviso.bz"

    def __init__(self, kind, clock=None):
        self.kind, self.clock = kind, clock
        self.jar = []
        self.calls, self.confirm_times = [], []
        self.confirm_error = None
        self.listings = []
        self.tab = ""
        self.start_duration = None
        self.duration_notice = False

    def request(self, path, **kwargs):
        self.calls.append((path, kwargs))
        if path.startswith(self.origin):
            path = path[len(self.origin):]
        if path in ("/tasks-youtube", "/tasks-surf"):
            text = self.listings.pop(0) if self.listings else (YOUTUBE_LIST if self.kind == "youtube_views" else SURF_LIST)
            return Response(200, text.encode(), self.origin + path)
        if path.startswith("/go/create-task-view.php"):
            query = parse_qs(urlsplit(path).query)
            self.tab = query["tabId"][0]
            if "yt_checked" not in query:
                text = PRECHECK
            elif not any(c.name == "show_instruction_view" for c in self.jar):
                text = instruction(self.tab)
            elif self.duration_notice and query.get("btn_confirm_redirect") != ["1"]:
                text = duration_notice(self.tab)
            else:
                text = start_body("youtube_views", self.tab, duration=self.start_duration)
            return Response(200, text.encode(), self.origin + path)
        if path.endswith("ajax-serf.php"):
            self.tab = kwargs["data"]["tabId"]
            return Response(200, start_body("surfing", self.tab, duration=self.start_duration).encode(), self.origin + path)
        if self.clock:
            self.confirm_times.append(self.clock())
        if self.confirm_error:
            raise self.confirm_error
        if (kwargs.get("data") or {}).get("func") == "refuse-serf":
            reply = {"success": True, "message": "Вы отказались от выполнения"}
        elif self.kind == "youtube_views":
            reply = {"error": False, "html": "Задача выполнена. На ваш счет начислено <b>0.022</b> руб.",
                     "code": "throw new Error('never execute');"}
        else:
            reply = {"success": True, "message": "Задача выполнена. На ваш счет начислено <b>0.017</b> руб."}
        return Response(200, json.dumps(reply, ensure_ascii=False).encode(), self.origin + path)
