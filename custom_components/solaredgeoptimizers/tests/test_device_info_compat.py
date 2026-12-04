"""Unit tests for DeviceInfo compatibility helpers (Issue #84)."""
from __future__ import annotations

import dataclasses
import sys
import types
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _ensure_package() -> None:
    if "solaredgeoptimizers" not in sys.modules:
        pkg = types.ModuleType("solaredgeoptimizers")
        pkg.__path__ = [str(_ROOT)]
        pkg.__file__ = str(_ROOT / "__init__.py")
        sys.modules["solaredgeoptimizers"] = pkg


_ensure_package()

from solaredgeoptimizers.device_info_compat import (  # noqa: E402
    device_info_identifiers,
    device_info_with_model,
)

_IDS = {("solaredgeoptimizers", "site_123")}


@dataclasses.dataclass(frozen=True, slots=True)
class _DataclassDeviceInfo:
    """Stand-in for the dataclass-based Home Assistant DeviceInfo (no dict access)."""

    identifiers: set | None = None
    model: str | None = None


class TestDeviceInfoIdentifiers(unittest.TestCase):
    def test_dataclass(self):
        self.assertEqual(device_info_identifiers(_DataclassDeviceInfo(identifiers=_IDS)), _IDS)

    def test_dict(self):
        self.assertEqual(device_info_identifiers({"identifiers": _IDS}), _IDS)

    def test_missing_or_none(self):
        self.assertEqual(device_info_identifiers(None), set())
        self.assertEqual(device_info_identifiers({}), set())
        self.assertEqual(device_info_identifiers(_DataclassDeviceInfo()), set())


class TestDeviceInfoWithModel(unittest.TestCase):
    def test_dataclass_replaced_not_mutated(self):
        original = _DataclassDeviceInfo(identifiers=_IDS, model="old")
        updated = device_info_with_model(original, "new")
        self.assertEqual(updated.model, "new")
        self.assertEqual(updated.identifiers, _IDS)
        self.assertEqual(original.model, "old")

    def test_dict_copied_not_mutated(self):
        original = {"identifiers": _IDS}
        updated = device_info_with_model(original, "new")
        self.assertEqual(updated, {"identifiers": _IDS, "model": "new"})
        self.assertNotIn("model", original)

    def test_unknown_type_returned_unchanged(self):
        sentinel = object()
        self.assertIs(device_info_with_model(sentinel, "new"), sentinel)


if __name__ == "__main__":
    unittest.main()
