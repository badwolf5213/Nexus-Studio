# SPDX-License-Identifier: GPL-2.0-or-later
"""OpenRouter for Nyx, without the internet and without a real account."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nexus_studio import nyx_openrouter as nyx
from nexus_studio.alice_service import AliceError, AliceService, BillingConsentRequired, RequestCancelled

KEY = "sk-or-v1-0123456789abcdef"
CATALOG = {"data": [
    {"id": "~anthropic/claude-opus-latest", "name": "Claude Opus", "pricing": {"prompt": "0.000005", "completion": "0.000025"}},
    {"id": "~openai/gpt-mini-latest", "name": "GPT Mini", "pricing": {"prompt": "0.0000002", "completion": "0.000001"}},
    {"id": "maker/odd", "name": "Odd One", "pricing": {"prompt": "0.000001", "completion": "0.000003"}},
    {"id": "maker/gift:free", "name": "Gift (free)", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "openrouter/auto", "name": "Auto", "pricing": {"prompt": "-1", "completion": "-1"}},
    {"id": "maker/by-call", "name": "By call", "pricing": {"prompt": "0", "completion": "0", "request": "0.01"}},
    {"id": "maker/painter", "name": "Painter", "architecture": {"output_modalities": ["image"]},
     "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "maker/finder", "name": "Finder", "endpoints": ["/api/v1/embeddings"], "pricing": {"prompt": "0", "completion": "0"}},
    "nonsense",
]}


def stream(*parts, done=True):
    lines = [b": OPENROUTER PROCESSING\n", b"\n"]
    for part in parts:
        lines += [b"data: " + json.dumps(part).encode() + b"\n", b"\n"]
    return io.BytesIO(b"".join(lines) + (b"data: [DONE]\n\n" if done else b""))


def words(text, **extra):
    return {"model": "maker/gift:free", "choices": [{"delta": {"content": text}, **extra}]}


GOOD = (words("Hel"), words("lo"), words("", finish_reason="stop"), {**words("", finish_reason="stop"), "usage": {"cost": 0.0021}})


class OpenRouterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.provider = nyx.OpenRouterProvider(Path(folder.name) / "OpenRouter")
        # The tests run on every system; the real protection has its own test below.
        change = patch.object(nyx, "_dpapi", side_effect=lambda data, decrypt=False: data[::-1])
        change.start()
        self.addCleanup(change.stop)

    def ask(self, prompt="Hi", answer=None, cancel=None):
        with patch.object(nyx, "_open", return_value=answer or stream(*GOOD)) as opened:
            result = self.provider.send(prompt, cancel or threading.Event())
        self.request = opened.call_args.args[0]
        self.body = json.loads(self.request.data)
        return result.text

    def browse(self, change):
        """Play the browser: answer the address that Nexus opened."""
        def open_page(address):
            self.address = urllib.parse.urlsplit(address)
            self.asked = {name: value[0] for name, value in urllib.parse.parse_qs(self.address.query).items()}

            def visit():
                for answer in change(self.asked):
                    page = self.asked["callback_url"].replace("localhost", "127.0.0.1") + "?" + urllib.parse.urlencode(answer)
                    try:
                        with urllib.request.urlopen(page, timeout=5) as response:
                            response.read()
                    except urllib.error.HTTPError as error:
                        self.refused.append(error.code)
                        error.close()
            self.refused = []
            self.visitor = threading.Thread(target=visit)
            self.visitor.start()
            self.addCleanup(self.visitor.join)
            return True
        return patch.object(nyx.webbrowser, "open", side_effect=open_page)

    def test_signing_in_keeps_the_key_and_proves_who_asked(self):
        sent = {}

        def exchange(url, body=None, key=""):
            sent.update(url=url, body=body)
            return {"key": KEY}
        with self.browse(lambda asked: [{"code": "forged", "state": "wrong"}, {"code": "good", "state": asked["state"]}]), \
                patch.object(nyx, "_json", side_effect=exchange):
            self.assertIn("connected", self.provider.sign_in())
        self.visitor.join()
        self.assertEqual([400], self.refused)
        self.assertEqual(("https", "openrouter.ai", "/auth"), self.address[:3])
        self.assertEqual("https://openrouter.ai/api/v1/auth/keys", sent["url"])
        self.assertEqual("good", sent["body"]["code"])
        proof = base64.urlsafe_b64encode(hashlib.sha256(sent["body"]["code_verifier"].encode()).digest()).rstrip(b"=")
        self.assertEqual(proof.decode(), self.asked["code_challenge"])
        self.assertNotIn(sent["body"]["code_verifier"], self.address.query)
        self.assertEqual("5", self.asked["limit"])
        self.assertTrue(self.provider.status().connected)
        self.assertEqual(KEY, nyx.load_key(self.provider.root))
        self.assertNotIn(KEY.encode(), nyx._key_file(self.provider.root).read_bytes())
        self.assertNotIn(KEY, self.provider.usage_page())
        self.assertIn("disconnected", self.provider.sign_out())
        self.assertFalse(self.provider.status().connected)

    def test_saying_no_and_cancelling_keep_nothing(self):
        with self.browse(lambda asked: [{"error": "access_denied"}]), self.assertRaisesRegex(AliceError, "not allowed"):
            self.provider.sign_in()
        cancel = threading.Event()
        cancel.set()
        with self.browse(lambda asked: []), self.assertRaises(RequestCancelled):
            self.provider.sign_in(cancel)
        self.assertFalse(self.provider.status().connected)

    def test_a_message_sends_the_conversation_and_reads_the_cost(self):
        nyx.save_key(self.provider.root, KEY)
        self.assertEqual("Hello", self.ask("First"))
        self.assertEqual(0.0021, self.provider.last_cost)
        self.assertEqual("maker/gift:free", self.provider.last_model)
        self.assertEqual("Bearer " + KEY, self.request.get_header("Authorization"))
        self.assertNotIn(KEY, self.request.full_url + self.request.data.decode())
        self.assertEqual("openrouter/free", self.body["model"])
        self.ask("Second")
        self.assertEqual(["system", "user", "assistant", "user"], [m["role"] for m in self.body["messages"]])
        self.assertAlmostEqual(0.0042, self.provider.spent)
        self.provider.new_chat()
        self.ask("Third")
        self.assertEqual(["system", "user"], [m["role"] for m in self.body["messages"]])

    def test_a_long_conversation_forgets_its_start(self):
        nyx.save_key(self.provider.root, KEY)
        for number in range(30):
            self.ask(f"Question {number}")
        self.assertLessEqual(len(self.body["messages"]), nyx.MAX_HISTORY_MESSAGES + 2)
        self.assertEqual("user", self.body["messages"][1]["role"])
        self.provider.history = [{"role": "user", "content": "x" * 30_000}, {"role": "assistant", "content": "y" * 30_000}]
        self.ask("Short")
        self.assertEqual(2, len(self.body["messages"]))

    def test_failed_and_stopped_replies_are_not_remembered(self):
        nyx.save_key(self.provider.root, KEY)
        cancel = threading.Event()

        class Stopped(io.BytesIO):
            def readline(self, *args):
                cancel.set()
                return super().readline(*args)
        cases = [
            (stream(words("Half"), done=False), "stopped before"),
            (stream(words("A"), {"error": {"code": 502, "message": "down"}, "choices": [{"finish_reason": "error"}]}), "too busy"),
            (stream(words("", finish_reason="length")), "thought for too long"),
            (stream(words("", finish_reason="stop")), "empty reply"),
            (io.BytesIO(b"data: {broken\n"), "cannot read"),
            (io.BytesIO(b"data: [1]\n"), "cannot read"),
        ]
        for answer, text in cases:
            with self.subTest(text), self.assertRaisesRegex(AliceError, text):
                self.ask(answer=answer)
        with self.assertRaises(RequestCancelled):
            self.ask(answer=Stopped(stream(*GOOD).getvalue()), cancel=cancel)
        self.assertEqual([], self.provider.history)
        self.assertIn("cut off", self.ask(answer=stream(words("Much", finish_reason="length"))))

    def test_refusals_say_what_to_do_and_never_show_the_key(self):
        budget = {"error": {"message": "x", "metadata": {"limit_source": "openrouter_key_limit"}}}
        for status, body, text in (
                (401, {}, "Disconnect"), (402, {}, "credit"), (403, budget, "spending limit"), (404, {}, "another model"),
                (429, {}, "free messages"), (503, {}, "too busy"), (400, {"error": {"message": f"bad {KEY}"}}, "It said"),
                (418, ["odd"], "418")):
            error = urllib.error.HTTPError(nyx.API, status, "", {}, io.BytesIO(json.dumps(body).encode()))
            with self.subTest(status), patch.object(urllib.request.OpenerDirector, "open", side_effect=error), \
                    self.assertRaisesRegex(AliceError, text) as caught:
                nyx._json(nyx.API)
            self.assertNotIn(KEY, str(caught.exception))
        with patch.object(urllib.request.OpenerDirector, "open", side_effect=urllib.error.URLError("no")), \
                self.assertRaisesRegex(AliceError, "internet"):
            nyx._json(nyx.API)

    def test_the_list_has_only_models_that_write_and_knows_what_is_free(self):
        models = {model.model_id: model for model in nyx.read_models(CATALOG)}
        self.assertNotIn("maker/painter", models)
        self.assertNotIn("maker/finder", models)
        self.assertEqual({"openrouter/free", "maker/gift:free"}, {key for key, model in models.items() if model.free})
        self.assertEqual(["$$$", "$", "$$", "Paid", "Paid"], [models[key].price_text for key in (
            "~anthropic/claude-opus-latest", "~openai/gpt-mini-latest", "maker/odd", "openrouter/auto", "maker/by-call")])
        self.assertEqual(["openrouter/free", "maker/gift:free", "~openai/gpt-mini-latest", "~anthropic/claude-opus-latest"],
                         [model.model_id for model in nyx.short_list(nyx.read_models(CATALOG))])

    def test_a_paid_model_needs_a_yes(self):
        nyx.save_key(self.provider.root, KEY)
        service = AliceService()
        service.register_provider(self.provider)
        service.select_provider("openrouter")
        self.provider.model = nyx.Model("maker/odd", "Odd", 1.0, 3.0)
        with patch.object(nyx, "_open") as opened, self.assertRaises(BillingConsentRequired):
            service.send("Hi")
        opened.assert_not_called()
        with patch.object(nyx, "_open", return_value=stream(*GOOD)):
            self.assertEqual("Hello", service.send("Hi", api_billing_consent=True).text)

    def test_costs_are_easy_to_read(self):
        self.assertEqual(["", "Free", "Cost: less than $0.0001", "Cost: $0.0021", "Cost: $1.50"],
                         [nyx.cost_text(cost) for cost in (None, 0, 0.00001, 0.0021, 1.5)])


@unittest.skipUnless(sys.platform == "win32", "Windows protects the key")
class ProtectedKeyTests(unittest.TestCase):
    def test_windows_protects_the_key(self):
        with tempfile.TemporaryDirectory() as folder:
            nyx.save_key(folder, KEY)
            self.assertNotIn(KEY.encode(), nyx._key_file(folder).read_bytes())
            self.assertEqual(KEY, nyx.load_key(folder))
            self.assertEqual(["openrouter-key.dpapi"], os.listdir(folder))
            nyx._key_file(folder).write_bytes(b"damaged")
            with self.assertRaisesRegex(AliceError, "Connect again"):
                nyx.load_key(folder)
            self.assertFalse(nyx.OpenRouterProvider(folder).status().connected)


class OpenRouterWindowTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = QSettings(str(Path(folder.name) / "s.ini"), QSettings.Format.IniFormat)
        self.key = ""
        for change in (patch.object(nyx, "load_key", side_effect=lambda root: self.key),
                       patch.object(nyx, "save_key", side_effect=lambda root, key: setattr(self, "key", key)),
                       patch.object(nyx, "_json", return_value=CATALOG),
                       patch.object(nyx.OpenRouterProvider, "sign_out", side_effect=self.sign_out)):
            change.start()
            self.addCleanup(change.stop)
        self.window = self.open()
        self.panel = self.window.openrouter_panel

    def sign_out(self):
        self.key = ""
        return "OpenRouter is disconnected"

    def open(self):
        from nexus_studio.qt_app import NexusMainWindow
        with patch("nexus_studio.qt_app.QSettings", return_value=self.settings):
            window = NexusMainWindow()
        window._confirm_discard = lambda: True
        self.addCleanup(self.close, window)
        return window

    def close(self, window):
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def wait(self, ready):
        end = time.monotonic() + 5
        while not ready() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(ready())

    def pick(self, provider="openrouter"):
        box = self.window.alice_provider_select
        box.setCurrentIndex(box.findData(provider))

    def connect_account(self):
        self.pick()
        with patch.object(nyx, "_wait_for_code", return_value="code"), patch.object(nyx, "_json", return_value={"key": KEY}):
            self.panel.connect_button.click()
            self.assertFalse(self.panel.cancel_button.isHidden())
            self.assertIn("web browser", self.window.alice_connection_status.text())
            self.wait(lambda: not self.panel.connecting)

    def load(self):
        self.panel.load_models()
        self.wait(lambda: self.panel.models)

    def talk(self):
        return self.window.alice_conversation.toPlainText()

    def send(self, text="Hi", answer=None):
        with patch.object(nyx, "_open", return_value=answer or stream(*GOOD)) as opened:
            self.window.alice_composer.setPlainText(text)
            self.window.send_alice_message()
            self.wait(lambda: self.window._alice_request_worker is None)
        return opened

    def test_chatgpt_stays_first_and_openrouter_is_remembered(self):
        self.assertEqual("chatgpt_workspace", self.window.alice_service.selected_provider_id)
        self.assertTrue(self.panel.isHidden())
        self.pick()
        self.assertFalse(self.panel.isHidden())
        self.assertTrue(self.window.alice_account_button.isHidden())
        self.assertTrue(self.window.alice_connection_explanation.isHidden())
        self.assertFalse(self.window.alice_send_button.isEnabled())
        self.assertEqual("openrouter", self.open().alice_service.selected_provider_id)

    def test_connect_ask_and_disconnect(self):
        self.connect_account()
        self.assertEqual(KEY, self.key)
        self.assertTrue(self.panel.connect_button.isHidden())
        self.assertFalse(self.panel.connected_box.isHidden())
        self.assertTrue(self.window.alice_send_button.isEnabled())
        generation = self.window.engine.generation
        with patch.object(nyx, "_open", return_value=stream(*GOOD)):
            self.window.alice_composer.setPlainText("Hi")
            self.window.send_alice_message()
            self.assertFalse(self.panel.model_box.isEnabled())
            self.window._run("create_box", {"name": "Box", "dimensions": (1, 1, 1)})  # working on is fine
            self.wait(lambda: self.window._alice_request_worker is None)
        self.assertNotEqual(generation, self.window.engine.generation)
        self.assertIn("Hello", self.talk())
        self.assertIn("$0.0021", self.panel.cost.text())
        self.assertTrue(self.panel.model_box.isEnabled())
        self.panel.new_chat_button.click()
        self.assertEqual("", self.talk().strip())
        self.panel.disconnect_button.click()
        self.assertFalse(self.window.alice_send_button.isEnabled())
        self.assertFalse(self.panel.connect_button.isHidden())
        self.assertNotIn(KEY, self.talk())

    def test_a_paid_model_asks_once_and_is_remembered(self):
        from PySide6.QtWidgets import QMessageBox
        self.connect_account()
        self.load()
        box = self.panel.model_box
        self.assertEqual(["Any free model  ·  Free", "Gift  ·  Free", "GPT Mini  ·  $", "Claude Opus  ·  $$$"],
                         [box.itemText(row) for row in range(box.count())])
        box.setCurrentIndex(3)
        with patch("nexus_studio.nyx_openrouter_panel.QMessageBox.question") as question:
            question.return_value = QMessageBox.StandardButton.No
            self.window.alice_composer.setPlainText("Hi")
            with patch.object(nyx, "_open") as opened:
                self.window.send_alice_message()
            opened.assert_not_called()
            self.assertEqual("Hi", self.window.alice_composer.toPlainText())
            question.return_value = QMessageBox.StandardButton.Yes
            self.assertEqual("~anthropic/claude-opus-latest", json.loads(self.send().call_args.args[0].data)["model"])
            self.send()
            self.assertEqual(2, question.call_count)
        again = self.open().openrouter_panel
        self.assertEqual("~anthropic/claude-opus-latest", again.provider.model.model_id)
        self.assertFalse(again.provider.model.free)

    def test_more_models_can_be_searched(self):
        from nexus_studio.nyx_openrouter_panel import ModelDialog
        dialog = ModelDialog(nyx.read_models(CATALOG), "maker/odd")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual("maker/odd", dialog.chosen().model_id)
        dialog.search.setText("free")
        self.assertFalse(dialog.use.isEnabled())
        self.assertEqual(2, sum(not dialog.list.item(row).isHidden() for row in range(dialog.list.count())))
        dialog.list.setCurrentRow(0)
        self.assertEqual("openrouter/free", dialog.chosen().model_id)

    def test_problems_are_told_in_the_conversation(self):
        self.connect_account()
        with patch.object(self.panel.provider, "models", side_effect=AliceError("No internet")):
            self.panel.load_models()
            self.wait(lambda: self.panel._list_job is None)
        self.assertIn("No internet", self.talk())
        self.send(answer=stream({"error": {"code": 429, "message": ""}}))
        self.assertIn("Too many messages", self.talk())
        self.assertTrue(self.window.alice_send_button.isEnabled())

    def test_closing_nexus_stops_waiting_for_the_browser(self):
        self.pick()
        waiting = threading.Event()

        def wait_for_code(_challenge, cancel):
            waiting.set()
            cancel.wait(5)
            raise RequestCancelled("Connecting was cancelled.")
        with patch.object(nyx, "_wait_for_code", side_effect=wait_for_code):
            self.panel.connect_button.click()
            self.assertTrue(waiting.wait(5))
            self.window.close()
            self.assertTrue(self.window._alice_pool.waitForDone(2000))
        self.assertEqual("", self.key)


if __name__ == "__main__":
    unittest.main()
