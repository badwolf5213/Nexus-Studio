# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline tests for the standalone Alice provider/action boundary."""

from __future__ import annotations

import threading
import unittest

from aurora_standalone.alice_service import (
    AliceError, AliceProposal, AliceService, BillingConsentRequired,
    ProviderStatus, ProviderUnavailable, ProposalNotApproved, RequestCancelled,
)
from aurora_standalone.operations import OperationEngine, OperationError, OperationRequest
from aurora_standalone.scene import Scene


class FakeProvider:
    def __init__(self, *, provider_id="fake", display_name="Offline Test Provider",
                 billing_mode="included", response=None, error=None, cancel=False):
        self.provider_id = provider_id
        self.display_name = display_name
        self.billing_mode = billing_mode
        self.response = response or AliceProposal("A safe reply")
        self.error = error
        self.cancel = cancel
        self.connected = False
        self.calls = 0
        self.sign_in_calls = 0
        self.sign_out_calls = 0

    def status(self):
        return ProviderStatus(self.provider_id, self.display_name, self.connected,
                              "Connected" if self.connected else "Not connected", self.billing_mode)

    def sign_in(self):
        self.sign_in_calls += 1
        self.connected = True
        return "Connected for offline test"

    def sign_out(self):
        self.sign_out_calls += 1
        self.connected = False
        return "Disconnected for offline test"

    def send(self, prompt, cancel_event):
        self.calls += 1
        if self.cancel:
            cancel_event.set()
        if self.error:
            raise RuntimeError(self.error)
        return self.response


class AliceServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = AliceService()
        self.provider = FakeProvider()
        self.service.register_provider(self.provider)

    def test_provider_selection_status_and_sign_in_out(self):
        self.assertIsNone(self.service.status())
        with self.assertRaises(ProviderUnavailable):
            self.service.select_provider("missing")
        self.service.select_provider("fake")
        self.assertFalse(self.service.status().connected)
        self.assertEqual("Connected for offline test", self.service.sign_in())
        self.assertTrue(self.service.status().connected)
        self.assertEqual("Disconnected for offline test", self.service.sign_out())
        self.assertFalse(self.service.status().connected)
        self.assertEqual((1, 1), (self.provider.sign_in_calls, self.provider.sign_out_calls))

    def test_no_provider_or_disconnected_provider_never_sends(self):
        with self.assertRaisesRegex(ProviderUnavailable, "No request was sent"):
            self.service.send("hello")
        self.assertEqual(0, self.provider.calls)
        self.service.select_provider("fake")
        with self.assertRaises(ProviderUnavailable):
            self.service.send("hello")
        self.assertEqual(0, self.provider.calls)

    def test_separately_billed_provider_requires_consent_for_each_request(self):
        api = FakeProvider(provider_id="api-fake", billing_mode="separate_api")
        api.connected = True
        self.service.register_provider(api)
        self.service.select_provider("api-fake")
        with self.assertRaises(BillingConsentRequired):
            self.service.send("hello", api_billing_consent=False)
        self.assertEqual(0, api.calls)
        result = self.service.send("hello", api_billing_consent=True)
        self.assertEqual("A safe reply", result.text)
        self.assertEqual(1, api.calls)
        with self.assertRaises(BillingConsentRequired):
            self.service.send("next request", api_billing_consent=False)
        self.assertEqual(1, api.calls)

    def test_provider_errors_are_redacted_before_display(self):
        self.provider.connected = True
        self.provider.error = (
            "bad response Bearer secret-token api_key=sk-proj-1234567890123456 "
            "refresh_token=refresh-secret"
        )
        self.service.select_provider("fake")
        with self.assertRaises(AliceError) as caught:
            self.service.send("hello")
        message = str(caught.exception)
        self.assertNotIn("secret-token", message)
        self.assertNotIn("sk-proj-1234567890123456", message)
        self.assertNotIn("refresh-secret", message)
        self.assertIn("[redacted", message)

    def test_cancellation_before_and_during_provider_call_discards_result(self):
        self.provider.connected = True
        self.service.select_provider("fake")
        already_cancelled = threading.Event()
        already_cancelled.set()
        with self.assertRaises(RequestCancelled):
            self.service.send("hello", cancel_event=already_cancelled)
        self.assertEqual(0, self.provider.calls)
        self.provider.cancel = True
        with self.assertRaises(RequestCancelled):
            self.service.send("hello")
        self.assertEqual(1, self.provider.calls)

    def test_unknown_action_and_unapproved_proposal_are_rejected(self):
        self.provider.connected = True
        self.provider.response = AliceProposal("unsafe", (
            OperationRequest("delete_object", {"object_id": "not-a-real-id"}),
        ))
        self.service.select_provider("fake")
        with self.assertRaisesRegex(AliceError, "not allowed"):
            self.service.send("delete the scene")
        scene = Scene()
        engine = OperationEngine(scene)
        safe = AliceProposal("Create a block", (
            OperationRequest("create_box", {"name": "Alice Block", "dimensions": (1, 2, 3)}),
        ))
        with self.assertRaises(ProposalNotApproved):
            self.service.apply_proposal(engine, safe, approved=False,
                                       expected_generation=engine.generation)
        self.assertEqual({}, scene.objects)

    def test_fake_provider_proposal_uses_allowlist_transaction_undo_and_generation_guard(self):
        self.provider.connected = True
        self.provider.response = AliceProposal("Create the block", (
            OperationRequest("create_box", {"name": "Alice Block", "dimensions": (1, 2, 3)}),
        ))
        self.service.select_provider("fake")
        proposal = self.service.send("make a block")
        scene = Scene()
        engine = OperationEngine(scene)
        results = self.service.apply_proposal(
            engine, proposal, approved=True, expected_generation=engine.generation,
        )
        self.assertEqual("create_box", results[0].operation_id)
        self.assertEqual(["Alice Block"], [obj.name for obj in scene.objects.values()])
        self.assertTrue(engine.undo())
        self.assertEqual({}, scene.objects)
        scene.add_box("Concurrent user edit", (1, 1, 1))
        with self.assertRaisesRegex(OperationError, "Scene changed"):
            self.service.apply_proposal(engine, proposal, approved=True,
                                        expected_generation=engine.generation - 1)
        self.assertEqual(["Concurrent user edit"], [obj.name for obj in scene.objects.values()])


if __name__ == "__main__":
    unittest.main()
