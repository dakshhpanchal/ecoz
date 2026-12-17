"""Talks to the running ecoz service on 127.0.0.1, the same way the `ecoz` command does.

Every call can block for up to its timeout, so the UI runs them through run_async(), never on the
GTK thread.
"""
import http.client
import json
import os
import ssl
import threading
from pathlib import Path

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ecoz"
PORT = int(os.environ.get("ECOZ_PORT", "8765"))


class ServiceDown(Exception):
    """The service isn't running (or isn't reachable on this laptop)."""


def request(method, path, body=None, timeout=3.0):
    """One request to the local service. Returns (HTTP status, JSON reply). Raises ServiceDown."""
    try:
        token = (CONF / "token").read_text().strip()  # read every time: forgetting the phone changes it
        ctx = ssl.create_default_context(cafile=str(CONF / "cert.pem"))  # trust only the service's own certificate
    except (OSError, ssl.SSLError) as e:
        raise ServiceDown(f"no ecoz identity yet ({e})") from e
    ctx.check_hostname = False
    conn = http.client.HTTPSConnection("127.0.0.1", PORT, context=ctx, timeout=timeout)
    try:
        payload = json.dumps(body) if body is not None else None
        conn.request(method, path, payload, {"Authorization": f"Bearer {token}"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"{}")
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise ServiceDown(str(e)) from e
    finally:
        conn.close()


def status():
    code, reply = request("GET", "/v1/status")
    if code != 200:
        raise ServiceDown(reply.get("error", f"status {code}"))
    return reply


def presence():
    code, reply = request("GET", "/v1/presence")
    return reply if code == 200 else {}


def push(kind, value, timeout=5.0):
    """Laptop -> phone, as `ecoz send/ring/call/...` does. Returns the reply ({"status": ...}) or {"error": ...}."""
    code, reply = request("POST", "/v1/push", {"type": kind, "value": value}, timeout)
    if code != 200:
        return {"error": reply.get("error", "The service refused that.")}
    return reply


def sms(request_body):
    """List threads, read one, or send. The phone may take a while, so the timeout is long."""
    try:
        code, reply = request("POST", "/v1/sms", request_body, timeout=20)
    except ServiceDown:
        return {"ok": False, "error": "The ecoz service isn't running."}
    return reply if code == 200 else {"ok": False, "error": reply.get("error", "The service refused that.")}


def set_phone_setting(setting_id, on):
    """Change a setting kept on the phone (or one both sides keep). Returns the service's status word."""
    code, reply = request("POST", "/v1/settings/phone", {"id": setting_id, "on": bool(on)}, timeout=5)
    if code != 200:
        return reply.get("error", "The service refused that.")
    return reply.get("status", "")


def run_async(work, done):
    """Run work() on a thread, then done(result) on the GTK thread. An exception becomes the result."""
    from gi.repository import GLib

    def run():
        try:
            result = work()
        except Exception as e:  # handed to done(), which shows it
            result = e
        GLib.idle_add(lambda: done(result) and False)

    threading.Thread(target=run, daemon=True).start()


def notifications():
    code, reply = request("GET", "/v1/notifications")
    if code != 200:
        raise ServiceDown(reply.get("error", f"status {code}"))
    return reply.get("notifications", [])


def hide_notification(key):
    code, reply = request("POST", "/v1/notifications/hide", {"key": key})
    return code == 200
