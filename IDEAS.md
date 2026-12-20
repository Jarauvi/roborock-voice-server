# Feature ideas

These are ideas for possible later work, not current behavior.

## Home Assistant state context

Optionally make an allowlist of Home Assistant entity states available as
context for AI-generated robot announcements. Home Assistant automations would
continue to decide when to call the server; the server would only enrich the
announcement context. If unavailable, robot announcements should continue
without the extra context.
