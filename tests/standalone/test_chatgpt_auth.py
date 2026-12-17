# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline regression tests for the migrated ChatGPT workspace sign-in flow."""

from __future__ import annotations

from contextlib import nullcontext
import threading
import unittest
from unittest.mock import patch

from aurora_standalone import chatgpt_auth as auth
from aurora_standalone.alice_service import (
    AliceError, AliceService, ChatGPTWorkspaceProvider, ProviderStatus,
)


class ChatGPTWorkspaceAuthTests(unittest.TestCase):
    def test_callback_workspace_state_success_error_and_cancel(self):
        self.assertEqual(("client-1", "code-1"), auth.validate_callback(
            {"state": "nonce-state", "client_id": "client-1", "code": "code-1"},
            "nonce-state", "dynamic_agent_client",
        ))
        with self.assertRaisesRegex(auth.AuthError, "state did not match"):
            auth.validate_callback({"state": "wrong", "code": "x"}, "expected", "client-1")
        for result in ({"state": "s", "error": "access_denied"}, {"state": "s"}):
            with self.assertRaisesRegex(auth.AuthError, "declined or cancelled"):
                auth.validate_callback(result, "s", "client-1")
        with self.assertRaisesRegex(auth.AuthError, "inconsistent account"):
            auth.validate_callback({"state": "s", "client_id": "other", "code": "x"},
                                   "s", "client-1")

    def test_cancelled_browser_wait_does_not_open_browser_or_exchange_credentials(self):
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(auth.webbrowser, "open") as browser:
            with self.assertRaisesRegex(auth.AuthError, "cancelled"):
                auth._callback("state", "verifier", "nonce", "urn:uuid:test",
                               "dynamic_agent_client", cancelled)
        browser.assert_not_called()

    def test_sign_in_records_verified_identity_and_workspace_plan_permission(self):
        database = {"host": "urn:uuid:test", "active": "", "profiles": {}}
        saved = []

        def save(_root, value):
            saved.append({key: item.copy() if isinstance(item, dict) else item
                          for key, item in value.items()})

        response = {
            "token_type": "Bearer", "access_token": "access-secret",
            "refresh_token": "refresh-secret", "id_token": "id-secret",
            "expires_in": 3600, "scope": auth.SCOPE,
        }
        with patch.object(auth, "_locked", return_value=nullcontext()), \
             patch.object(auth, "_load", return_value=database), \
             patch.object(auth, "_save", side_effect=save), \
             patch.object(auth, "_callback", return_value=("client-1", "one-time-code", "http://127.0.0.1/callback")), \
             patch.object(auth, "_json", return_value=response) as token_exchange, \
             patch.object(auth, "_identity", return_value={"subject": "account-subject", "email": "n@example.test"}):
            message = auth.sign_in("unused-test-root")
        self.assertIn("ChatGPT connected", message)
        self.assertEqual("client-1", database["active"])
        self.assertEqual("account-subject", database["profiles"]["client-1"]["subject"])
        self.assertIn(auth.PLAN, database["profiles"]["client-1"]["scopes"])
        self.assertEqual("authorization_code", token_exchange.call_args.args[1]["grant_type"])
        self.assertTrue(saved)
        # No status or user-facing result includes bearer/refresh/ID token values.
        with patch.object(auth, "_load", return_value=database):
            status = auth.status("unused-test-root")
        self.assertIn("plan authorized", status)
        for secret in ("access-secret", "refresh-secret", "id-secret"):
            self.assertNotIn(secret, message + status)

    def test_callback_cancel_does_not_exchange_or_replace_existing_session(self):
        database = {"host": "urn:uuid:test", "active": "old", "profiles": {
            "old": {"client_id": "old", "subject": "prior", "access_token": "prior-secret"},
        }}
        with patch.object(auth, "_locked", return_value=nullcontext()), \
             patch.object(auth, "_load", return_value=database), \
             patch.object(auth, "_save"), \
             patch.object(auth, "_callback", side_effect=auth.AuthError("ChatGPT sign-in was declined or cancelled.")), \
             patch.object(auth, "_json") as token_exchange:
            with self.assertRaisesRegex(auth.AuthError, "declined or cancelled"):
                auth.sign_in("unused-test-root", new=True)
        token_exchange.assert_not_called()
        self.assertEqual("prior-secret", database["profiles"]["old"]["access_token"])
        self.assertEqual("old", database["active"])

    def test_token_validation_preserves_refresh_and_tracks_workspace_plan_scope(self):
        prior = {"refresh_token": "refresh-secret", "scopes": [auth.PLAN]}
        result = auth._tokens({
            "token_type": "Bearer", "access_token": "new-access-secret",
            "expires_in": 3600, "scope": auth.PLAN,
        }, prior)
        self.assertEqual("refresh-secret", result["refresh_token"])
        self.assertIn(auth.PLAN, result["scopes"])
        denied = auth._tokens({
            "token_type": "Bearer", "access_token": "x", "expires_in": 3600,
            "scope": "openid profile",
        }, {})
        self.assertNotIn(auth.PLAN, denied["scopes"])

    def test_expired_workspace_session_refreshes_without_losing_authorized_scope(self):
        database = {"active": "client-1", "profiles": {"client-1": {
            "client_id": "client-1", "subject": "subject", "email": "n@example.test",
            "access_token": "old-access-secret", "refresh_token": "old-refresh-secret",
            "id_token": "old-id-secret", "scopes": [auth.PLAN], "expires_at": 0,
            "verified": True,
        }}}
        refreshed = {"token_type": "Bearer", "access_token": "new-access-secret",
                     "refresh_token": "new-refresh-secret", "expires_in": 3600,
                     "scope": auth.PLAN}
        with patch.object(auth, "_load", return_value=database), \
             patch.object(auth, "_json", return_value=refreshed) as token_exchange, \
             patch.object(auth, "_save"):
            _db, profile = auth._session("unused-test-root")
        self.assertEqual("new-access-secret", profile["access_token"])
        self.assertEqual("new-refresh-secret", profile["refresh_token"])
        self.assertEqual("old-id-secret", profile["id_token"])
        self.assertTrue(profile["verified"])
        self.assertEqual("refresh_token", token_exchange.call_args.args[1]["grant_type"])

    def test_sign_out_clears_tokens_and_does_not_revoke_when_no_refresh_token(self):
        database = {"host": "urn:uuid:test", "active": "client-1", "profiles": {
            "client-1": {"client_id": "client-1", "email": "n@example.test",
                         "access_token": "access-secret", "id_token": "id-secret",
                         "scopes": [auth.PLAN], "expires_at": 9999999999, "verified": True},
        }}

        with patch.object(auth, "_locked", return_value=nullcontext()), \
             patch.object(auth, "_load", return_value=database), \
             patch.object(auth, "_save"), \
             patch.object(auth, "_open") as network:
            self.assertEqual("Signed out.", auth.sign_out("unused-test-root"))
        network.assert_not_called()
        self.assertNotIn("access_token", database["profiles"]["client-1"])
        self.assertNotIn("id_token", database["profiles"]["client-1"])
        with patch.object(auth, "_load", return_value=database):
            self.assertEqual("ChatGPT not connected", auth.status("unused-test-root"))

    def test_workspace_account_selection_keeps_other_authorized_profiles(self):
        database = {"host": "urn:uuid:test", "active": "work", "profiles": {
            "work": {"client_id": "work", "email": "work@example.test", "access_token": "work-secret"},
            "personal": {"client_id": "personal", "email": "personal@example.test", "access_token": "personal-secret"},
        }}

        def save(_root, value):
            persisted.update(value)

        persisted = {}
        with patch.object(auth, "_locked", return_value=nullcontext()), \
             patch.object(auth, "_load", return_value=database), \
             patch.object(auth, "_save", side_effect=save):
            auth.select("unused-test-root", "personal")
        self.assertEqual("personal", persisted["active"])
        self.assertIn("work", persisted["profiles"])
        self.assertIn("personal", persisted["profiles"])

    def test_provider_uses_workspace_path_and_never_falls_back_to_api(self):
        provider = ChatGPTWorkspaceProvider("unused-test-root")
        provider.auth = type("FakeAuth", (), {
            "status": staticmethod(lambda _root: "account | plan authorized, not tested"),
            "request": staticmethod(lambda *_args, **_kwargs: (_ for _ in ()).throw(
                auth.AuthError("workspace request denied; no API fallback"))),
            "sign_in": staticmethod(lambda _root: "browser sign-in started"),
            "sign_out": staticmethod(lambda _root: "signed out"),
        })
        service = AliceService()
        service.register_provider(provider)
        service.select_provider(provider.provider_id)
        self.assertTrue(service.status().connected)
        with self.assertRaises(AliceError) as caught:
            service.send("hello")
        self.assertIn("no API fallback", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
