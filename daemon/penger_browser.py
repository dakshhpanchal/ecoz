"""The browser extension's side of the service: send tabs and selections to the phone, and list the
links the phone sent here.

The extension has no network permission. It talks to a small native-messaging host
(integrations/browser/penger-browser-host), which the browser starts only while it needs it, and the
host calls POST /v1/browser on this service, on this laptop only. Nothing here runs between calls:
the list of the phone's links is a few strings in memory, filled when the phone sends a link anyway.
"""
import collections
import json
import threading
import time
from urllib.parse import urlparse

MAX_BODY = 256 * 1024     # fifty tabs with long URLs fit easily
MAX_URL = 4096
MAX_TITLE = 300
MAX_TEXT = 32 * 1024
MAX_TABS = 50
RECENT = 20               # links from the phone kept for the extension's list


def web_url(value):
    """value if it is an http(s) link of sane length, else None."""
    url = str(value or "").strip()
    if len(url) > MAX_URL or any(c in url for c in "\r\n\0"):
        return None
    parts = urlparse(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def clean_title(value):
    return " ".join(str(value or "").split())[:MAX_TITLE]


class Browser:
    def __init__(self, publish, clock=time.time):
        self._publish = publish   # Hub.publish
        self._clock = clock
        self._lock = threading.Lock()
        self._recent = collections.deque(maxlen=RECENT)

    # ---- the phone's links ---------------------------------------------------------------
    def phone_link(self, url):
        """The phone sent a link (it was opened here too): remember it for the extension's list."""
        url = web_url(url)
        if url is None:
            return
        with self._lock:
            for item in list(self._recent):
                if item["url"] == url:
                    self._recent.remove(item)
            self._recent.appendleft({"url": url, "at": int(self._clock())})

    def recent(self):
        with self._lock:
            return list(self._recent)

    # ---- the extension's requests --------------------------------------------------------
    def answer(self, msg):
        """One request from the native host. Returns (http status, reply dict)."""
        op = msg.get("op")
        if op == "recent":
            return 200, {"ok": True, "links": self.recent()}
        if op == "tab":
            url = web_url(msg.get("url"))
            if url is None:
                return 400, {"ok": False, "error": "Only web pages (http and https) can be sent."}
            return 200, {"ok": True, "status": self._publish({"type": "url", "value": url})}
        if op == "tabs":
            raw = msg.get("tabs")
            if not isinstance(raw, list):
                return 400, {"ok": False, "error": "bad request"}
            tabs = []
            for tab in raw[:MAX_TABS]:
                url = web_url(tab.get("url")) if isinstance(tab, dict) else None
                if url is not None:
                    tabs.append({"url": url, "title": clean_title(tab.get("title")) or urlparse(url).netloc})
            if not tabs:
                return 400, {"ok": False, "error": "No web pages to send."}
            if len(tabs) == 1:
                return 200, {"ok": True, "count": 1, "status": self._publish({"type": "url", "value": tabs[0]["url"]})}
            status = self._publish({"type": "tabs", "value": json.dumps({"tabs": tabs})})
            return 200, {"ok": True, "count": len(tabs), "status": status}
        if op == "text":
            text = str(msg.get("text") or "")
            if not text.strip() or len(text) > MAX_TEXT or "\0" in text:
                return 400, {"ok": False, "error": "Nothing to send, or too long."}
            url = web_url(text)  # a selected link opens on the phone instead of being copied
            event = {"type": "url", "value": url} if url else {"type": "text", "value": text}
            return 200, {"ok": True, "status": self._publish(event)}
        return 400, {"ok": False, "error": "unknown op"}

    def handle(self, request):
        """FEATURE_REQUESTS["/v1/browser"]: wrapped in penger_relay.local_only by the service."""
        import penger_relay
        msg = penger_relay.read_json(request, MAX_BODY)
        if msg is None:
            return request._json(400, {"ok": False, "error": "bad request"})
        code, reply = self.answer(msg)
        request._json(code, reply)
