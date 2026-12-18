"""Bounded reads of top-level public comments. Never follow provider-supplied URLs."""
import os
import re
from datetime import datetime

import httpx

from . import social


def identifier(value):
    if not re.fullmatch(r'[0-9]+(?:_[0-9]+){0,2}', str(value)):
        raise ValueError("Invalid Meta identifier")
    return str(value)


def access(conn):
    if social.effective_connection_health(conn) == "reconnect":
        return "reconnect"
    meta = social.json_meta(conn)
    if conn.platform == "facebook":
        if "MODERATE" not in (meta.get("tasks") or []):
            return "moderator"
        required = {"pages_manage_engagement", "pages_read_user_content", "pages_read_engagement"}
    elif meta.get("auth_provider") == "instagram_login":
        required = {"instagram_business_manage_comments"}
    else:
        required = {"instagram_manage_comments", "pages_read_engagement"}
    return "ready" if required <= set(re.split(r'[,\s]+', conn.scope or "")) else "permission"


class MetaComments:
    def __init__(self, conn, db):
        self.instagram = conn.platform == "instagram"
        self.owner = identifier(conn.account_id)
        self.username = conn.username
        self.header = {"Authorization": "Bearer " + social.access_token(conn, db)}
        version = os.environ.get("META_GRAPH_VERSION", "v23.0")
        self.base = f"https://graph.facebook.com/{version}"
        if self.instagram and social.json_meta(conn).get("auth_provider") == "instagram_login":
            self.base = f"https://graph.instagram.com/{version}"
        self.fields = "id,text,username,timestamp,hidden" if self.instagram else "id,message,from,created_time,can_comment,is_hidden"

    def read(self, path, fields, **extra):
        r = httpx.get(f"{self.base}/{path}", params={"fields": fields, **extra},
                      headers=self.header, timeout=6, follow_redirects=False)
        r.raise_for_status()
        value = r.json()
        if not isinstance(value, dict) or "error" in value:
            raise ValueError("Meta read failed")
        return value

    def comment(self, raw):
        if self.instagram:
            name = raw.get("username") or ""
            mine = bool(name and name.casefold() == self.username.casefold())
            author = name or "Instagram user"
        else:
            sender = raw.get("from") or {}
            mine = str(sender.get("id")) == self.owner
            author = sender.get("name") or "Facebook user"
        if mine or raw.get("hidden") or raw.get("is_hidden") or raw.get("can_comment") is False:
            return None
        text = raw.get("text" if self.instagram else "message") or ""
        if not text.strip():
            return None
        return dict(cid=identifier(raw["id"]), author=author[:100], text=text[:4000],
                    date=raw["timestamp" if self.instagram else "created_time"])

    def recent(self):
        edge, body = ("media", "caption") if self.instagram else ("posts", "message")
        # Ask for visible interest and a bounded check for replies from our own account.
        # Meta can grant comment reads without permitting every optional field.
        nested = "replies.limit(5){username}" if self.instagram else "comments.limit(5){from}"
        fields = f"id,{body},comments.limit(10){{{self.fields},like_count,{nested}}}"
        try:
            posts = self.read(f"{self.owner}/{edge}", fields, limit=5)["data"]
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (400, 403):
                raise
            fields = f"id,{body},comments.limit(10){{{self.fields}}}"
            posts = self.read(f"{self.owner}/{edge}", fields, limit=5)["data"]
        items = []
        for post in posts[:5]:
            for raw in post.get("comments", {}).get("data", [])[:10]:
                row = self.comment(raw)
                if row:
                    row.update(post=(post.get(body) or "")[:1500], post_id=identifier(post["id"]))
                    row["time"] = datetime.fromisoformat(row["date"].replace('Z', '+00:00')).timestamp()
                    likes = raw.get("like_count")
                    if type(likes) is int and likes >= 0:
                        row["likes"] = likes
                    replies = (raw.get("replies" if self.instagram else "comments") or {}).get("data") or []
                    if self.instagram:
                        row["answered"] = bool(self.username) and any(
                            (reply.get("username") or "").casefold() == self.username.casefold() for reply in replies)
                    else:
                        row["answered"] = any(str((reply.get("from") or {}).get("id")) == self.owner for reply in replies)
                    items.append(row)
        return items

    def unchanged(self, item):
        row = self.comment(self.read(identifier(item["cid"]), self.fields))
        return row and all(row[key] == item[key] for key in ("cid", "text", "author"))

    def publish(self, cid, message):
        edge = "replies" if self.instagram else "comments"
        # Exactly one attempt. A transport error or an incomplete response is not a safe retry.
        response = httpx.post(f"{self.base}/{identifier(cid)}/{edge}", data={"message": message},
                              headers=self.header, timeout=12, follow_redirects=False)
        response.raise_for_status()
        body = response.json()
        if body.get("error"):
            raise ValueError("Unconfirmed")
        return identifier(body["id"])
