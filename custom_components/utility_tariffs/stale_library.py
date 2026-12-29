"""What to do when the tariff library in memory is older than this integration needs.

Another integration that uses the library can load it before Home Assistant installs the version
this one asks for. The new version is then on disk and the old one stays in memory until the next
start. This module and `const.py` import nothing from the library, so they always load.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)
_LIBRARY = "utility_tariffs_lib"
HELP_URL = "https://github.com/macuistin/ha-utility-tariffs/blob/main/docs/troubleshooting.md"


def is_library_error(err: ImportError) -> bool:
    """Whether the import failed on something the tariff library in memory does not have."""
    return (err.name or "").partition(".")[0] == _LIBRARY


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Ask for a restart, which loads the installed library, and set nothing up."""
    _LOGGER.error(
        "An older version of the tariff library is still in memory. Restart Home Assistant once "
        "more to load the installed one"
    )
    ir.async_create_issue(
        hass, DOMAIN, "restart_needed", is_fixable=False, severity=ir.IssueSeverity.ERROR,
        translation_key="restart_needed", learn_more_url=HELP_URL,
    )
    return False
