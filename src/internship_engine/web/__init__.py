"""Local control panel — a single-user, read-only web view over the warehouse.

This is a *presentation* layer, the web sibling of ``digest/`` (CLAUDE.md §3): it
reads the warehouse VIEWS only and renders HTML. It never calls an external API,
never scores, never scrapes, and — like every layer — has **no send path** (law #2).
It exists so the human-in-the-loop can review the ranked shortlist, referrers,
applications, and run health from a phone or PC.
"""
