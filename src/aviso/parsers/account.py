"""Read only the account fields required by status."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.parse import urlsplit

from aviso.errors import AuthenticationRequired, UnexpectedResponse


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    parent: Node | None = None
    content: list = field(default_factory=list)

    def nodes(self):
        yield self
        for item in self.content:
            if isinstance(item, Node):
                yield from item.nodes()

    def text(self) -> str:
        return "".join(item.text() if isinstance(item, Node) else item for item in self.content).strip()


class Document(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.current = self.root
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.current)
        self.current.content.append(node)
        if tag not in self.VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        cursor = self.current
        while cursor.parent:
            if cursor.tag == tag:
                self.current = cursor.parent
                return
            cursor = cursor.parent

    def handle_data(self, text):
        self.current.content.append(text)


def parse_account(html: str) -> dict:
    nodes = list(Document(html).root.nodes())
    indexed = {node.attrs["id"]: node for node in nodes if "id" in node.attrs}
    logged_out = "login-form" in indexed or "two-fa-form" in indexed
    logout = any(n.tag == "a" and urlsplit(n.attrs.get("href", "")).path.strip("/") == "logout" for n in nodes)
    if logged_out or (not logout and "user-block-info-userid" not in indexed):
        raise AuthenticationRequired("Sesi belum aktif atau kedaluwarsa; jalankan avs login.")
    try:
        identity = indexed["user-block-info-userid"].text()
        nickname = indexed["user-block-info-username"].text()
        balance_text = indexed["new-money-ballans"].text()
        rank = next(n.text() for n in nodes if n.tag == "a"
                    and urlsplit(n.attrs.get("href", "")).path.strip("/") == "rating"
                    and n.parent and "info_value" in n.parent.attrs.get("class", "").split())
        match = re.fullmatch(r"\s*(-?[0-9][0-9\s\xa0]*(?:[.,][0-9]+)?)\s*(?:руб\.?|₽)\s*", balance_text)
        if not identity.isdecimal() or int(identity) <= 0 or not nickname or not rank or not logout or not match:
            raise ValueError
        balance = Decimal(re.sub(r"[\s\xa0]", "", match.group(1)).replace(",", "."))
    except (KeyError, StopIteration, ValueError, InvalidOperation) as exc:
        raise UnexpectedResponse("Struktur halaman akun berubah; informasi akun tidak ditebak.") from exc
    return {"id": int(identity), "nickname": nickname, "rank": rank,
            "balance": str(balance), "currency": "RUB"}
