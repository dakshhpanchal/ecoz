"""`penger <command>` for the settings of the newer features, kept out of penger_daemon's main().

Each entry takes the command's arguments and a report(message, failed=False) function. The
settings are the same flag files the app and the tray use, and the service notices a change
at once (it watches the settings folder), so nothing needs restarting.
"""
import os
import sys
from pathlib import Path

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "penger"


def suspend(args, report):
    """`penger suspend [on|off|<minutes>]`: suspend after the phone walked away (off by default)."""
    import penger_lock
    flag = CONF / "suspend-on"
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        flag.write_text(str(penger_lock.suspend_minutes(flag) or penger_lock.SUSPEND_AFTER_MINUTES))
    elif args and args[0] == "off":
        flag.unlink(missing_ok=True)
    elif args and args[0].isdigit() and 1 <= int(args[0]) <= 240:
        flag.write_text(args[0])
    elif args:
        sys.exit("usage: penger suspend [on|off|<minutes 1-240>]")
    minutes = penger_lock.suspend_minutes(flag)
    report(f"Suspending {minutes} minutes after the phone walked away is on (needs auto-lock)." if minutes
           else "Suspending after the phone walked away is off.")


def place(args, report):
    import penger_places
    penger_places.command(CONF)(args, report)


def live(args, report):
    import penger_live
    penger_live.command(CONF)(args, report)


def switch(label, flag_name, on_when_present, usage):
    """A command that shows or flips one on/off flag file."""
    def command(args, report):
        flag = CONF / flag_name
        CONF.mkdir(parents=True, exist_ok=True)
        if args and args[0] in ("on", "off"):
            if (args[0] == "on") == on_when_present:
                flag.touch()
            else:
                flag.unlink(missing_ok=True)
        elif args:
            sys.exit(f"usage: penger {usage} [on|off]")
        report(f"{label} is {'on' if flag.exists() == on_when_present else 'off'}.")
    return command


def hooks(args, report):
    import penger_hooks
    penger_hooks.cli(CONF, args, report)


def status(args, _report):
    import penger_statusbar
    penger_statusbar.cli(CONF, args)


def commands(args, report):
    import penger_actions
    penger_actions.cli(CONF, args, report)


def secrets(args, report):
    import penger_secrets
    penger_secrets.cli(CONF, args, report)


def stats(args, report):
    import penger_stats
    penger_stats.cli(CONF, args, report)


COMMANDS = {
    "stats": stats,
    "secrets": secrets,
    "commands": commands,
    "status": status,
    "hooks": hooks,
    "desk": switch("Desk mode (phone quiet while you work beside it)", "desk-off", False, "desk"),
    "meeting": switch("Quieting the phone while the camera or microphone is in use", "meeting-on", True, "meeting"),
    "place": place,
    "live": live,
    "suspend": suspend,
    "remote": switch("The media remote (the phone controls the laptop's music, and the laptop the phone's)",
                     "media-remote-off", False, "remote"),
    "dnd-sync": switch("Keeping Do Not Disturb in step with the phone", "dnd-sync-off", False, "dnd-sync"),
    "was-that-you": switch("Asking on the phone when the laptop is unlocked while you're away", "was-that-you-off",
                           False, "was-that-you"),
    "walk-talk": switch("Moving a call back to the phone when you walk away", "walk-talk-off", False, "walk-talk"),
    "walk-talk-return": switch("Bringing the call back to the laptop when you return", "walk-talk-return-off",
                               False, "walk-talk-return"),
    "welcome": switch("The “Welcome back” card after you were away", "welcome-off", False, "welcome"),
    "welcome-ollama": switch("A one-line summary of missed texts from a local Ollama", "welcome-ollama-on", True,
                             "welcome-ollama"),
    "handoff": switch("“Continue on phone” when you walk away (the open page, or a video where you left it)",
                      "handoff-on", True, "handoff"),
    "phone-files": lambda args, report: __import__("penger_phonefiles").cli(CONF, args, report),
    "photos": lambda args, report: __import__("penger_photos").photos_cli(args, report),
    "calls": lambda args, report: __import__("penger_recent_calls").calls_cli(args, report),
    "photo": lambda args, report: __import__("penger_camera").camera_cli("photo")(args, report),
    "scan": lambda args, report: __import__("penger_camera").camera_cli("scan")(args, report),
    "screenshots": lambda args, report: __import__("penger_photos").screenshots_command(CONF)(args, report),
    "left-behind": switch("Warning on the phone when you leave the laptop behind (away from Home)",
                          "left-behind-on", True, "left-behind"),
    "desk-todos": switch("Showing @desk to-dos when you sit down at the laptop", "desk-todos-off", False, "desk-todos"),
    "call-notes": switch("Opening People/<name>.md when that person calls, and logging the call in it",
                         "call-notes-on", True, "call-notes"),
    "standup": lambda args, report: __import__("penger_standup").cli(CONF, args, report),
    "reading": switch("Reading mode (the screen stays on while the phone is right beside you)", "reading-on", True,
                      "reading"),
    "timezone": lambda args, report: __import__("penger_timezone").cli(CONF, args, report),
    "lastseen": lambda args, report: __import__("penger_lastseen").cli(CONF, args, report),
}
