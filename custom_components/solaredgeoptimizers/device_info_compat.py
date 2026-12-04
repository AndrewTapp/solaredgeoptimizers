"""
SolarEdge Optimizers Integration - DeviceInfo compatibility helpers (device_info_compat.py)

Home Assistant changed ``DeviceInfo`` from a ``TypedDict`` (plain dict at runtime) to a dataclass and
deprecated dict-style access (``.get()``, ``.keys()``, ``{**info}`` unpacking); that access stops working
in Home Assistant 2027.12.0 (Issue #84). The integration has no minimum Home Assistant version, so these
helpers read and update a DeviceInfo on both shapes. This module deliberately imports nothing from
Home Assistant so it can be unit tested without HA Core installed.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any


def device_info_identifiers(device_info: Any) -> set[tuple[str, str]]:
    """Return the ``identifiers`` of a DeviceInfo (dataclass or dict form), or an empty set."""
    if device_info is None:
        return set()
    if dataclasses.is_dataclass(device_info) and not isinstance(device_info, type):
        identifiers = getattr(device_info, "identifiers", None)
    elif isinstance(device_info, Mapping):
        identifiers = device_info.get("identifiers")
    else:
        identifiers = getattr(device_info, "identifiers", None)
    return set(identifiers) if identifiers else set()


def device_info_with_model(device_info: Any, model: str) -> Any:
    """Return a copy of a DeviceInfo with ``model`` replaced (dataclass or dict form)."""
    if dataclasses.is_dataclass(device_info) and not isinstance(device_info, type):
        return dataclasses.replace(device_info, model=model)
    if isinstance(device_info, Mapping):
        updated = dict(device_info)
        updated["model"] = model
        return updated
    return device_info
