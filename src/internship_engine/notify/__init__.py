"""Notify layer — self-alerts to the user's phone (the 'machine can be off' half).

A scheduled cloud run (GitHub Actions) does scrape -> rank -> ``notify``; this layer
pushes the freshly-discovered high-fit roles to the user's own Telegram. It is a
*self-notification* channel; the codebase
still has no capability to send email/messages to employers (law #2). Reads warehouse
views only, like ``digest``/``web``.
"""
