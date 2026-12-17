"""The Penger desktop app: one window for everything you do on purpose with the phone.

The app only talks to the running service (penger_daemon.py serve) through its local HTTPS API. It
holds no state of its own on disk, and nothing in the background depends on it being open.
"""
