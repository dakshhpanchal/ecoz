"""Recent calls: the phone's call log on the laptop's Calls page, with names from its contacts.

Fetched from the phone (through penger_relay) each time the page opens or `penger calls` runs, and
kept in memory only: never written to disk or the journal. Needs "Calls on the laptop" on in the
phone app.
"""
import re
import sys
import time

import penger_relay

MAX_CALLS = 50
TYPES = ("incoming", "outgoing", "missed", "rejected", "blocked", "voicemail", "other")
NUMBER = re.compile(r"[+0-9][0-9 ()\-]{2,24}")   # the rule the phone and the service apply for dialing


def clean_calls(data):
    """The phone's list, field by field. Calls from hidden numbers keep an empty number (no call back)."""
    calls = data.get("calls") if isinstance(data, dict) else None
    out = []
    for c in calls if isinstance(calls, list) else []:
        if len(out) >= MAX_CALLS:
            break
        try:
            number = str(c.get("number", ""))[:40]
            kind = str(c.get("type", "other"))
            out.append({"number": number if NUMBER.fullmatch(number) else "", "name": str(c.get("name", ""))[:100],
                        "type": kind if kind in TYPES else "other", "date": int(c.get("date", 0)),
                        "duration": max(0, int(c.get("duration", 0)))})
        except (AttributeError, TypeError, ValueError):
            continue
    return out


class RecentCalls:
    def __init__(self, relay):
        self._relay = relay

    def fetch(self):
        answer = self._relay.ask({"op": "calls"}, timeout=20)
        if not answer.get("ok"):
            return {"ok": False, "error": str(answer.get("error", "The phone couldn't read its calls."))[:300]}
        return {"ok": True, "calls": clean_calls(answer.get("data"))}

    def handle(self, request):
        """POST /v1/calls/recent (the app and the CLI, local only)."""
        request._json(200, self.fetch())


def describe(call):
    """One line for a call: when, which way, who."""
    when = time.strftime("%a %d %b %H:%M", time.localtime(call["date"] / 1000)) if call["date"] else "?"
    who = call["name"] or call["number"] or "Hidden number"
    extra = f"  {call['number']}" if call["name"] and call["number"] else ""
    return f"{when}  {call['type']:<9} {who}{extra}"


def calls_cli(args, report, ask=None):
    """`penger calls`: the phone's recent calls."""
    if args:
        sys.exit("usage: penger calls")
    if ask is None:
        from penger_ui import client

        def ask():
            try:
                code, reply = client.request("POST", "/v1/calls/recent", {}, timeout=25)
            except client.ServiceDown:
                return {"ok": False, "error": "The Penger service isn't running."}
            return reply if code == 200 else {"ok": False, "error": reply.get("error", "refused")}
    reply = ask()
    if not reply.get("ok"):
        return report(reply.get("error", "Couldn't read the calls."), failed=True)
    report("\n".join(describe(c) for c in reply["calls"]) or "No calls.")


def attach(relay, feature_requests):
    """Registers the endpoint; called once by the service."""
    calls = RecentCalls(relay)
    feature_requests["/v1/calls/recent"] = penger_relay.local_only(calls.handle)
    return calls
