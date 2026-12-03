"""Unit tests for lifetime aggregation helpers and auth-failure heuristics."""
from __future__ import annotations

import json
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

_ROOT = Path(__file__).resolve().parents[1]


def _ensure_stubs() -> None:
    """Stub optional third-party deps so tests run without HA / full env."""
    if "pytz" not in sys.modules:
        pytz = types.ModuleType("pytz")
        pytz.UTC = object()
        sys.modules["pytz"] = pytz

    if "requests" not in sys.modules:
        try:
            import requests as _requests_real  # noqa: F401
        except ImportError:
            requests = types.ModuleType("requests")

            class HTTPError(Exception):
                def __init__(self, *args, response=None, **kwargs):
                    super().__init__(*args)
                    self.response = response

            class Session:  # minimal stand-in
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                headers = {}

            requests.HTTPError = HTTPError
            requests.RequestException = Exception
            requests.Session = Session
            requests.get = MagicMock()
            requests.post = MagicMock()
            session_mod = types.ModuleType("requests.sessions")
            session_mod.Session = Session
            sys.modules["requests"] = requests
            sys.modules["requests.sessions"] = session_mod
            requests.sessions = session_mod
            requests.auth = types.SimpleNamespace(HTTPBasicAuth=MagicMock)
            requests.exceptions = types.SimpleNamespace(
                ConnectionError=ConnectionError,
                Timeout=TimeoutError,
            )

    # Register package without executing custom-component __init__ (which imports HA).
    if "solaredgeoptimizers" not in sys.modules:
        pkg = types.ModuleType("solaredgeoptimizers")
        pkg.__path__ = [str(_ROOT)]
        pkg.__file__ = str(_ROOT / "__init__.py")
        sys.modules["solaredgeoptimizers"] = pkg


_ensure_stubs()

import solaredgeoptimizers.solaredgeoptimizers as legacy  # noqa: E402
import solaredgeoptimizers.api_dual as api_dual  # noqa: E402
import solaredgeoptimizers.exceptions as exceptions  # noqa: E402
import solaredgeoptimizers.solaredge_one_api as one_api  # noqa: E402
from solaredgeoptimizers.const import STRING_LIFETIME_PORTAL_OVERRIDE_MAX_RATIO  # noqa: E402
from solaredgeoptimizers.solaredge_one_api import (  # noqa: E402
    _redact_url_for_log,
    solaredge_one,
)


class TestSiteLifetimeFromLayout(unittest.TestCase):
    def test_optimizer_only_sum(self):
        data = {
            "A": {"unscaledEnergy": 1000},
            "B": {"unscaledEnergy": 2000},
            "C": {"unscaledEnergy": 3000},
        }
        self.assertEqual(legacy._site_lifetime_kwh_from_layout_energy(data), 6.0)

    def test_empty_or_invalid(self):
        self.assertIsNone(legacy._site_lifetime_kwh_from_layout_energy(None))
        self.assertIsNone(legacy._site_lifetime_kwh_from_layout_energy({}))
        self.assertIsNone(
            legacy._site_lifetime_kwh_from_layout_energy({"x": {"unscaledEnergy": "bad"}})
        )


class TestAuthHeuristics(unittest.TestCase):
    def test_auth_related_error_error001(self):
        self.assertTrue(api_dual._is_auth_related_error(Exception("ERROR001 - HTTP CODE: 401")))
        self.assertTrue(api_dual._is_auth_related_error(Exception("ERROR001 - HTTP CODE: 498")))
        self.assertFalse(api_dual._is_auth_related_error(Exception("ERROR001 - HTTP CODE: 500")))
        self.assertFalse(api_dual._is_auth_related_error(Exception("network down")))

    def test_auth_related_solar_edge_auth_error(self):
        self.assertTrue(api_dual._is_auth_related_error(exceptions.SolarEdgeAuthError("bad")))


class TestLegacyGoneHeuristics(unittest.TestCase):
    def test_legacy_gone_messages(self):
        self.assertTrue(
            api_dual._is_legacy_gone_error(
                Exception("Legacy layout endpoint returned HTTP 410 Gone")
            )
        )
        self.assertTrue(
            api_dual._is_legacy_gone_error(Exception("Expecting value: line 1 column 1 (char 0)"))
        )
        self.assertTrue(
            api_dual._is_legacy_gone_error(Exception("Legacy layout response was empty"))
        )
        self.assertFalse(api_dual._is_legacy_gone_error(Exception("network down")))


class TestEmptyOptimizerWorkers(unittest.TestCase):
    def test_one_lifetime_empty_serials_returns_empty(self):
        client = object.__new__(solaredge_one)
        empty_site = MagicMock()
        empty_site.inverters = []
        client.requestListOfAllPanels = MagicMock(return_value=empty_site)
        self.assertEqual(client._fetch_lifetime_energy_uncached(), {})

    def test_legacy_request_all_data_empty_optimizers_returns_empty(self):
        client = object.__new__(legacy.solaredgeoptimizers)
        empty_site = MagicMock()
        empty_site.inverters = []
        client.requestListOfAllPanels = MagicMock(return_value=empty_site)
        client._get_optimizer_status_lookup = MagicMock(return_value={})
        client._get_cached_lifetime_energy = MagicMock(return_value={})
        self.assertEqual(client.requestAllData(), [])


class TestPortalRatioConstant(unittest.TestCase):
    def test_ratio_is_positive(self):
        self.assertGreater(STRING_LIFETIME_PORTAL_OVERRIDE_MAX_RATIO, 1.0)


class TestRedactUrl(unittest.TestCase):
    def test_redacts_query(self):
        url = "https://monitoring.solaredge.com/mfe/auth/callback?code=SECRET&state=x"
        redacted = _redact_url_for_log(url)
        self.assertNotIn("SECRET", redacted)
        self.assertIn("***", redacted)

    def test_plain_url_unchanged(self):
        url = "https://login.solaredge.com/login"
        self.assertEqual(_redact_url_for_log(url), url)


class TestDecodeResult(unittest.TestCase):
    def setUp(self):
        self.client = object.__new__(legacy.solaredgeoptimizers)

    def test_se_systemdata_line(self):
        payload = {"serialNumber": "ABC", "measurements": {"Power": 12.5}}
        text = f"var x = 1;\nSE.systemData = {json.dumps(payload)};\nother();"
        self.assertEqual(self.client.decodeResult(text), payload)

    def test_embedded_json_fallback(self):
        payload = {"serialNumber": "XYZ", "ok": True}
        text = f"prefix noise {json.dumps(payload)} trailing"
        self.assertEqual(self.client.decodeResult(text), payload)

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            self.client.decodeResult("no json here at all")


class TestClientLifecycle(unittest.TestCase):
    def test_dual_close_attempts_both_backends_and_is_idempotent(self):
        client = object.__new__(api_dual.SolarEdgeDualAPI)
        client._closed = False
        client._one = MagicMock()
        client._legacy = MagicMock()
        client._one.close.side_effect = RuntimeError("one close failed")

        client.close()
        client.close()

        client._one.close.assert_called_once_with(log_summary=False)
        client._legacy.close.assert_called_once_with(log_summary=False)

    def test_dual_rejects_work_after_close(self):
        client = object.__new__(api_dual.SolarEdgeDualAPI)
        client._closed = True

        with self.assertRaisesRegex(RuntimeError, "closed"):
            client.check_login()

    def test_one_close_waits_for_inflight_operation(self):
        client = object.__new__(solaredge_one)
        client._closed = False
        client._inflight = 0
        client._inflight_cond = threading.Condition()
        client._close_wait_sec = 1.0
        client._token_lock = threading.Lock()
        client._access_token = "token"
        client._refresh_token = "refresh"
        operation_finished = threading.Event()
        client._begin_request()

        def finish_operation():
            time.sleep(0.05)
            client._end_request()
            operation_finished.set()

        thread = threading.Thread(target=finish_operation)
        thread.start()
        client.close(log_summary=False)
        thread.join(timeout=1)

        self.assertTrue(operation_finished.is_set())
        self.assertTrue(client._closed)
        self.assertIsNone(client._access_token)
        self.assertIsNone(client._refresh_token)

    def test_one_close_timeout_still_clears_tokens(self):
        client = object.__new__(solaredge_one)
        client._closed = False
        client._inflight = 1
        client._inflight_cond = threading.Condition()
        client._close_wait_sec = 0.01
        client._token_lock = threading.Lock()
        client._access_token = "token"
        client._refresh_token = "refresh"

        with self.assertLogs(
            "solaredgeoptimizers.solaredge_one_api", level="WARNING"
        ) as captured:
            client.close(log_summary=False)

        self.assertTrue(any("in-flight" in message for message in captured.output))
        self.assertIsNone(client._access_token)
        self.assertIsNone(client._refresh_token)

    def test_one_rejects_new_work_after_close(self):
        client = object.__new__(solaredge_one)
        client._closed = True
        client._inflight = 0
        client._inflight_cond = threading.Condition()

        with self.assertRaisesRegex(RuntimeError, "closed"):
            client._begin_request()

    def test_legacy_close_waits_and_closes_tracked_session(self):
        client = object.__new__(legacy.solaredgeoptimizers)
        client._closed = False
        client._inflight = 1
        client._inflight_cond = threading.Condition()
        client._close_wait_sec = 1.0
        client._thread_local = threading.local()
        client._sessions_lock = threading.Lock()
        session = MagicMock()
        client._all_sessions = {session}

        def finish_request():
            time.sleep(0.05)
            client._end_request()

        thread = threading.Thread(target=finish_request)
        thread.start()
        client.close(log_summary=False)
        thread.join(timeout=1)

        session.close.assert_called_once_with()
        self.assertTrue(client._closed)
        self.assertEqual(client._inflight, 0)


class _FakeLoginResponse:
    """Minimal context-manager response for the OAuth login POST."""

    def __init__(self, status_code, text="", url="https://login.solaredge.com/login?x=1", headers=None):
        self.status_code = status_code
        self.text = text
        self.url = url
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestLoginRejectedIssue82(unittest.TestCase):
    """Wrong portal password must surface as 401 (reauth), not legacy 410 (Issue #82)."""

    _PARAMS = {"lang": "en"}
    _BODY = {"username": "u", "password": "p"}
    _PAGE = "https://login.solaredge.com/login?lang=en"

    def _post(self, response):
        session = MagicMock()
        session.post.return_value = response
        return one_api._oauth_post_credentials_and_follow(session, self._PARAMS, self._BODY, self._PAGE)

    def test_400_with_incorrect_password_body_raises_auth_error(self):
        response = _FakeLoginResponse(400, "Invalid input: Incorrect username or password.")
        with self.assertRaises(exceptions.SolarEdgeAuthError):
            self._post(response)

    def test_400_without_marker_is_not_auth_error(self):
        response = _FakeLoginResponse(400, "Invalid input: missing field")
        self.assertEqual(self._post(response), response.url)

    def test_other_status_with_marker_text_is_not_auth_error(self):
        response = _FakeLoginResponse(200, "Incorrect username or password")
        self.assertEqual(self._post(response), response.url)

    def test_one_check_login_returns_401_on_auth_error(self):
        client = object.__new__(solaredge_one)
        client.siteid = "123"
        client._get = MagicMock(side_effect=exceptions.SolarEdgeAuthError("rejected"))
        self.assertEqual(client.check_login(), 401)

    def test_one_check_login_returns_0_on_generic_oauth_failure(self):
        client = object.__new__(solaredge_one)
        client.siteid = "123"
        client._get = MagicMock(side_effect=Exception("OAuth callback failed"))
        self.assertEqual(client.check_login(), 0)

    def _dual(self, code_one, code_legacy):
        client = object.__new__(api_dual.SolarEdgeDualAPI)
        client._closed = False
        client._use_solaredge_one = True
        client._one = MagicMock()
        client._one.check_login.return_value = code_one
        client._legacy = MagicMock()
        client._legacy.check_login.return_value = code_legacy
        return client

    def test_dual_check_login_prefers_401_over_legacy_410(self):
        self.assertEqual(self._dual(401, 410).check_login(), 401)

    def test_dual_check_login_without_auth_signal_still_returns_410(self):
        self.assertEqual(self._dual(0, 410).check_login(), 410)

    def test_dual_verify_authentication_raises_on_rejected_credentials(self):
        with self.assertRaises(exceptions.SolarEdgeAuthError):
            self._dual(401, 410).verify_authentication()


if __name__ == "__main__":
    unittest.main()
