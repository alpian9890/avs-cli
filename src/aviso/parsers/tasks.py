"""Inert extraction of observed task markup and scalar start metadata."""
from __future__ import annotations

import ast
import html
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

from aviso.errors import UnexpectedResponse
from aviso.parsers.account import Document
from aviso.tasks.models import Candidate, Lease

STRING = r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
SCALAR = "(?:" + STRING + r"|\d+(?:\.\d+)?)"


def reward_amount(value):
    """Parse the server's numeric result before presentation secret masking."""
    text = html.unescape(str(value)[:65536])
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", text, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]*>", " ", text))
    match = re.search(r"(?:начислено|зачислено|оплачено)\s*([0-9]+(?:[.,][0-9]+)?)\s*руб", text, re.I)
    if match:
        try:
            amount = Decimal(match.group(1).replace(",", "."))
            if amount.is_finite() and amount >= 0:
                return str(amount)
        except InvalidOperation:
            pass
    return None


def literal(value):
    if len(value) > 16384:
        raise UnexpectedResponse("Nilai metadata tugas terlalu panjang.")
    try:
        result = ast.literal_eval(value.replace("\\/", "/"))
    except (ValueError, SyntaxError, TypeError, RecursionError) as exc:
        raise UnexpectedResponse("Metadata tugas bukan nilai literal yang dikenal.") from exc
    if type(result) not in (str, int, float):
        raise UnexpectedResponse("Tipe metadata tugas belum didukung.")
    return result


def assignment(text, key):
    match = re.search(r"\b(?:window\.)?" + re.escape(key) + r"\s*=\s*(" + SCALAR + ")", text)
    return literal(match.group(1)) if match else None


def field(text, key):
    match = re.search(r'''(?:\b|["'])''' + re.escape(key) + r'''["']?\s*:\s*(''' + SCALAR + ")", text)
    return literal(match.group(1)) if match else None


def positive_seconds(value):
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if type(value) is not int or not 0 < value <= 86400:
        raise UnexpectedResponse("Durasi tugas harus bilangan detik positif, maksimal 86400.")
    return value


def candidates(text, kind):
    nodes = list(Document(text).root.nodes())
    indexed = {n.attrs["id"]: n for n in nodes if "id" in n.attrs}
    found = []
    if kind == "youtube_views":
        if "count_views_available" not in indexed:
            raise UnexpectedResponse("Struktur daftar YouTube views berubah.")
        for node in nodes:
            match = re.fullmatch(r"ads-link-(\d{1,20})", node.attrs.get("id", ""))
            if not match:
                continue
            children = list(node.nodes())
            if not any(re.search(r'''funcjs\[['"]start_youtube_new['"]\]''', n.attrs.get("onclick", "")) for n in children):
                continue
            identity = match.group(1)
            timer = indexed.get("ads_timer_" + identity)
            if timer is None:
                raise UnexpectedResponse("Timer kandidat YouTube tidak ditemukan.")
            title = indexed.get("link_ads_start_" + identity)
            found.append(Candidate(identity, kind, positive_seconds(timer.attrs.get("value", "")),
                                   title.text()[:300] if title else "YouTube views"))
    else:
        for node in nodes:
            if "start-surfing-btn" not in node.attrs.get("class", "").split():
                continue
            identity, token = node.attrs.get("data-surfing-id", ""), node.attrs.get("data-hash", "")
            if not re.fullmatch(r"\d{1,20}", identity) or not token:
                raise UnexpectedResponse("Descriptor surfing tidak lengkap.")
            found.append(Candidate(identity, kind, positive_seconds(node.attrs.get("data-timer", "")), "Surfing", token))
        if not found and not any("tasks-surf" in n.attrs.get("href", "") for n in nodes):
            raise UnexpectedResponse("Struktur daftar surfing berubah.")
    return found


def instructions(text):
    nodes = list(Document(text).root.nodes())
    cookie = None
    for node in nodes:
        if node.tag != "script" or node.attrs.get("src"):
            continue
        for match in re.finditer(r"document\.cookie\s*=\s*(" + STRING + ")", node.text()):
            value = literal(match.group(1))
            if isinstance(value, str) and value.startswith("show_instruction_view="):
                cookie = value.split(";", 1)[0].partition("=")[2]
    for node in nodes:
        if node.tag == "a" and "youtube_views-channel-button" in node.attrs.get("class", "").split():
            return cookie, node.attrs.get("href")
    return None, None


def youtube_duration_notice(text):
    """Extract the site's separate, task-specific duration acknowledgement."""
    for node in Document(text).root.nodes():
        classes = node.attrs.get("class", "").split()
        if node.tag == "a" and any(c in classes for c in ("btn__notice", "btn__confirm")):
            return node.attrs.get("href")
    return None


def lease(text, candidate, tab_id):
    channel = "channel_send_direct" if candidate.kind == "youtube_views" else "channel_send_surf"
    if channel not in text:
        return None
    values = {key: field(text, key) for key in ("reportId", "taskId", "hash", "videoId", "timer", "tabId", "query", "startDelayMs")}
    if str(values["taskId"]) != candidate.id or values["tabId"] != tab_id:
        raise UnexpectedResponse("Identitas task/tab pada respons start tidak cocok.")
    seconds = positive_seconds(values["timer"])
    target = values["query"]
    if not target:
        match = re.search(r"\btargetUrl\s*=\s*(?:convertUrl\s*\(\s*)?(" + STRING + ")", text)
        if match:
            target = literal(match.group(1))
    if not target:
        for n in Document(text).root.nodes():
            if n.tag == "meta" and n.attrs.get("http-equiv", "").lower() == "refresh":
                match = re.search(r"url\s*=\s*(.+)", n.attrs.get("content", ""), re.I)
                if match:
                    target = html.unescape(match.group(1).strip())
    if not isinstance(target, str) or len(target) > 16384 or urlsplit(target).scheme not in ("https", "http"):
        raise UnexpectedResponse("URL tujuan task tidak valid.")
    if candidate.kind == "youtube_views" and not all(values.get(k) for k in ("reportId", "hash", "videoId")):
        raise UnexpectedResponse("Lease YouTube belum lengkap.")
    delay = values["startDelayMs"] if values["startDelayMs"] is not None else 3000
    if type(delay) is not int or not 0 <= delay <= 60000:
        raise UnexpectedResponse("Delay awal task tidak valid.")
    return Lease(candidate.id, candidate.kind, seconds, delay, target, tab_id,
                 str(values["reportId"] or ""), str(values["hash"] or ""), str(values["videoId"] or ""))
