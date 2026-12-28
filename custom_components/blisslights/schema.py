"""The schema library Home Assistant uses.

Home Assistant 2026.9 replaced voluptuous with probatio, which has the same API.
Newer releases alias the old name only as a transition aid.
"""

try:
    import probatio as vol
except ImportError:  # Home Assistant 2026.8 and older
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
