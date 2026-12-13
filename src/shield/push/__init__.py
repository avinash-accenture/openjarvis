"""Notifications to your devices (Web Push) for approvals and the briefing.

Nothing is sent until a device turns notifications on in Settings. Each
message is encrypted for that device (RFC 8291), so the push service that
carries it (Apple's, for an iPhone) sees only that a message was sent, when,
and to which device, never what it says. SHIELD sends only to the known push
services in ``webpush.PUSH_HOSTS``.
"""
