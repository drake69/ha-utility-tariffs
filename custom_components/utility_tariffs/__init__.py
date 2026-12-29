"""Utility Tariffs: current tariff prices, windows and bills for Home Assistant."""

from __future__ import annotations

from .stale_library import is_library_error

try:
    from .lifecycle import (
        async_remove_entry,
        async_setup,
        async_setup_entry,
        async_unload_entry,
    )
except ImportError as err:
    if not is_library_error(err):
        raise
    # Home Assistant then sets nothing up and shows the repair, rather than a failed import.
    from .stale_library import async_setup

__all__ = ["async_remove_entry", "async_setup", "async_setup_entry", "async_unload_entry"]
