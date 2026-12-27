# SPDX-License-Identifier: GPL-2.0-or-later
"""OpenRouter for Nyx: sign in with the browser, choose an AI model, and ask it.

Each user signs in to their own OpenRouter account and pays for their own use. The key that OpenRouter
gives Nexus is kept in Windows-protected storage; it is never shown, logged, or put in a web address.
Only the conversation is sent: nothing of the scene.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser

from .alice_service import AliceError, AliceProposal, ProviderStatus, RequestCancelled, redact_error
from .chatgpt_auth import AuthError, _dpapi, _NoRedirect

SITE = "https://openrouter.ai"
API = SITE + "/api/v1"
FREE_MODEL = "openrouter/free"
SPENDING_LIMIT = "5"  # US dollars, filled in on OpenRouter's page; the user can change it there
SIGN_IN_SECONDS = 600
MAX_REPLY_TOKENS = 8_000
MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_CHARS = 40_000
MAX_DOWNLOAD = 20_000_000
MAX_STREAM = 8_000_000
FAVORITE_MAKERS = ("anthropic", "openai", "google", "deepseek", "x-ai", "moonshotai", "z-ai")

INSTRUCTIONS = (
    "You are Nyx, the assistant inside Nexus Studio, a 3D program that works much like 3ds Max. People use it "
    "to make models, clothing and avatars for virtual worlds such as OpenSim and Second Life. Many are beginners: "
    "use plain words, keep answers short, and give steps in order. Write plain text without Markdown. "
    "The right column has Command, Nexus and Nyx at its bottom. Command has the pages Create, Modify, "
    "UV / Materials, Hierarchy, Motion, Display, Utilities and Avatar. Modify shows what fits the selection and has "
    "the Modifier List. Nexus has Live Mesh, LOD and Physics, and Cloth. "
    "You cannot see the scene and cannot change it, so never say that you did. If you do not know where "
    "something is in Nexus Studio, say so instead of guessing."
)


@dataclass(frozen=True)
class Model:
    model_id: str
    name: str
    prompt_price: float | None = None  # US dollars for a million tokens; None when it is not known
    reply_price: float | None = None

    @property
    def free(self) -> bool:
        return self.prompt_price == 0 and self.reply_price == 0

    @property
    def price_text(self) -> str:
        """Free, or one to three dollar signs, so prices can be compared at a glance."""
        if self.free:
            return "Free"
        if self.reply_price is None:
            return "Paid"
        return "$" if self.reply_price <= 2 else "$$" if self.reply_price <= 12 else "$$$"

    @property
    def tip(self) -> str:
        if self.free:
            return "Costs nothing. Free models have a daily limit, and their makers may keep what you type"
        if self.reply_price is None:
            return "The price depends on the model that OpenRouter picks"
        return (f"${self.prompt_price:,.2f} for a million tokens you send, ${self.reply_price:,.2f} for a million "
                "it writes. A token is about three quarters of a word")


AUTOMATIC_FREE = Model(FREE_MODEL, "Any free model", 0.0, 0.0)


def _refusal(status: int, body: bytes) -> str:
    source = said = ""
    try:
        detail = json.loads(body.decode("utf-8", errors="replace")).get("error", {})
        said = str(detail.get("message", ""))
        source = str((detail.get("metadata") or {}).get("limit_source", ""))
    except (ValueError, AttributeError):
        pass
    return _explain(status, said, source)


def _explain(status, said: str = "", source: str = "") -> str:
    if status == 401:
        return "OpenRouter no longer accepts this sign-in. Click Disconnect, then Connect OpenRouter."
    if status == 402:
        return "There is not enough credit on your OpenRouter account. Add credit there, or choose a free model."
    if status == 403 and source in {"openrouter_key_limit", "openrouter_guardrail_budget", "openrouter_workspace_budget"}:
        return "The spending limit is reached. Raise it under Usage and Limit, or choose a free model."
    if status == 404:
        return ("This model cannot be used right now, or the privacy settings of your OpenRouter account do not "
                "allow it. Choose another model.")
    if status == 429:
        return ("Too many messages for now, or the free messages of today are used up. "
                "Wait a little, or choose another model.")
    if status in (408, 500, 502, 503, 504):
        return "This model is too busy or not working right now. Try again, or choose another model."
    extra = f" It said: {said[:300]}" if said else ""
    return f"OpenRouter did not accept this ({status}).{extra}"


def _open(request, timeout=30):
    try:
        return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        try:
            body = error.read(65_536)
        except OSError:
            body = b""
        raise AliceError(redact_error(_refusal(error.code, body))) from None
    except (OSError, ValueError):
        raise AliceError("Could not reach OpenRouter. Check the internet connection.") from None


def _json(url: str, body: dict | None = None, key: str = "") -> dict:
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if body is not None:
        headers["Content-Type"] = "application/json"
    data = json.dumps(body).encode() if body is not None else None
    try:
        with _open(urllib.request.Request(url, data=data, headers=headers)) as response:
            raw = response.read(MAX_DOWNLOAD + 1)
        answer = json.loads(raw) if len(raw) <= MAX_DOWNLOAD else None
    except (OSError, ValueError):
        answer = None
    if not isinstance(answer, dict):
        raise AliceError("OpenRouter sent an answer that Nexus cannot read.")
    return answer


# ---- the key -------------------------------------------------------------------------------------

def _key_file(root) -> Path:
    return Path(root) / "openrouter-key.dpapi"


def load_key(root) -> str:
    path = _key_file(root)
    if not path.exists():
        return ""
    try:
        return _dpapi(path.read_bytes(), True).decode()
    except (AuthError, OSError, UnicodeDecodeError):
        raise AliceError("The saved OpenRouter sign-in could not be read. Connect again.") from None


def save_key(root, key: str) -> None:
    path = _key_file(root)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(_dpapi(key.encode()))
        os.replace(temporary, path)
    except (AuthError, OSError):
        raise AliceError("Windows could not save the OpenRouter sign-in safely.") from None
    finally:
        temporary.unlink(missing_ok=True)


# ---- signing in ----------------------------------------------------------------------------------

def _wait_for_code(challenge: str, cancel_event: threading.Event) -> str:
    """Open OpenRouter's page and wait on this computer only for its answer."""
    state, result = secrets.token_urlsafe(32), {}

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass

        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            values = {name: items[0] for name, items in urllib.parse.parse_qs(parsed.query).items()}
            if parsed.path != "/callback":
                self.send_error(404)
                return
            if values.get("code"):
                if not hmac.compare_digest(values.get("state", "").encode(), state.encode()):
                    self.send_error(400)
                    return
                result["code"] = values["code"]
            else:  # OpenRouter sends no state when the user says no
                result["refused"] = True
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"You can close this page and go back to Nexus Studio.")

    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.5
        address = SITE + "/auth?" + urllib.parse.urlencode({
            "callback_url": f"http://localhost:{server.server_port}/callback",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
            "key_label": "Nexus Studio", "limit": SPENDING_LIMIT,
        })
        if not webbrowser.open(address):
            raise AliceError("The web browser could not be opened.")
        end = time.monotonic() + SIGN_IN_SECONDS
        while not result:
            if cancel_event.is_set():
                raise RequestCancelled("Connecting was cancelled.")
            if time.monotonic() > end:
                raise AliceError("Connecting took too long. Click Connect OpenRouter to try again.")
            server.handle_request()
    if "code" not in result:
        raise AliceError("OpenRouter was not connected, because access was not allowed on its page.")
    return result["code"]


# ---- reading a reply -----------------------------------------------------------------------------

def read_reply(response, cancel_event: threading.Event) -> tuple[str, float | None, str]:
    """(text, cost in US dollars, the model that answered) from a streamed reply."""
    text, cost, model, finish, size, done = [], None, "", "", 0, False
    while not done:
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled.")
        try:
            line = response.readline(1_000_001)
        except OSError:
            raise AliceError("The connection stopped before the reply was finished. Try again.") from None
        if not line:
            break
        size += len(line)
        if size > MAX_STREAM or len(line) > 1_000_000:
            raise AliceError("The reply was too long for Nexus.")
        if not line.startswith(b"data:"):
            continue  # empty lines, and notes that only keep the connection open
        raw = line[5:].strip()
        if raw == b"[DONE]":
            done = True
            continue
        try:
            part = json.loads(raw)
            error = part.get("error")
            choice = (part.get("choices") or [{}])[0]
            if error:
                raise AliceError(_explain(error.get("code"), str(error.get("message", ""))))
            piece = (choice.get("delta") or {}).get("content")
            finish = choice.get("finish_reason") or finish
            model = part.get("model") or model
            spent = (part.get("usage") or {}).get("cost")
        except (ValueError, AttributeError, TypeError, IndexError, KeyError):
            raise AliceError("OpenRouter sent an answer that Nexus cannot read.") from None
        if isinstance(piece, str):
            text.append(piece)
        if isinstance(spent, (int, float)) and not isinstance(spent, bool):
            cost = float(spent)
    answer = "".join(text).strip()
    if finish == "error" or not (done or finish):
        raise AliceError("The connection stopped before the reply was finished. Try again.")
    if finish == "length":
        if not answer:
            raise AliceError("This model thought for too long and gave no answer. Try again, or choose another model.")
        answer += "\n\n(The reply was cut off here because it was very long.)"
    if finish == "content_filter" and not answer:
        raise AliceError("The model refused to answer this.")
    if not answer:
        raise AliceError("The model sent an empty reply. Try again, or choose another model.")
    return answer, cost, model


def _price(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number * 1_000_000 if 0 <= number < 1 else None


def read_models(answer: dict) -> tuple[Model, ...]:
    """The models that can hold a written conversation, by name."""
    models = {}
    for item in answer.get("data") or ():
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        made = (item.get("architecture") or {}).get("output_modalities") or ["text"]
        ways = item.get("endpoints")
        if made != ["text"] or (isinstance(ways, list) and "/api/v1/chat/completions" not in ways):
            continue
        pricing = item.get("pricing") or {}
        prompt, reply = _price(pricing.get("prompt")), _price(pricing.get("completion"))
        try:
            per_message = float(pricing.get("request") or 0)
        except (TypeError, ValueError):
            per_message = 1.0
        if prompt is None or reply is None or (per_message and not (prompt or reply)):
            prompt = reply = None
        models[item["id"]] = Model(item["id"], str(item.get("name") or item["id"]).removesuffix("(free)").strip()[:120], prompt, reply)
    models[FREE_MODEL] = AUTOMATIC_FREE
    return tuple(sorted(models.values(), key=lambda model: (model.model_id != FREE_MODEL, model.name.casefold())))


def short_list(models) -> tuple[Model, ...]:
    """A few to start with: the free ones, then the newest of each well-known maker, cheapest first."""
    free = [model for model in models if model.free]
    newest = [model for model in models if not model.free and ":" not in model.model_id
              and model.model_id.startswith("~") and model.model_id.endswith("-latest")
              and model.model_id[1:].split("/")[0] in FAVORITE_MAKERS]
    newest.sort(key=lambda model: (model.reply_price is None, model.reply_price or 0, model.name.casefold()))
    return tuple(free + newest)


def cost_text(cost: float | None) -> str:
    if cost is None:
        return ""
    if cost <= 0:
        return "Free"
    return "Cost: less than $0.0001" if cost < 0.0001 else f"Cost: ${cost:.4f}" if cost < 0.1 else f"Cost: ${cost:.2f}"


class OpenRouterProvider:
    """Nyx on the user's own OpenRouter account. Never switches model or account by itself."""

    provider_id = "openrouter"
    display_name = "OpenRouter"

    def __init__(self, root):
        self.root = root
        self.model = AUTOMATIC_FREE
        self.history: list[dict] = []
        self.last_cost: float | None = None
        self.last_model = ""
        self.spent = 0.0

    @property
    def billing_mode(self) -> str:
        return "included" if self.model.free else "separate_api"

    def status(self) -> ProviderStatus:
        try:
            connected = bool(load_key(self.root))
            detail = "connected" if connected else "not connected"
        except AliceError as error:
            connected, detail = False, str(error)
        return ProviderStatus(self.provider_id, self.display_name, connected, detail, self.billing_mode)

    def sign_in(self, cancel_event: threading.Event | None = None) -> str:
        cancel_event = cancel_event or threading.Event()
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        code = _wait_for_code(challenge, cancel_event)
        key = _json(API + "/auth/keys", {"code": code, "code_verifier": verifier,
                                         "code_challenge_method": "S256"}).get("key")
        if not isinstance(key, str) or not key.strip():
            raise AliceError("OpenRouter did not finish the sign-in. Try again.")
        save_key(self.root, key.strip())
        return "OpenRouter is connected."

    def sign_out(self) -> str:
        try:
            _key_file(self.root).unlink(missing_ok=True)
        except OSError:
            raise AliceError("Windows could not remove the OpenRouter sign-in.") from None
        self.new_chat()
        return ("OpenRouter is disconnected on this computer. To delete the key too, "
                "open openrouter.ai/keys and delete the one named Nexus Studio.")

    def usage_page(self) -> str:
        """The web page of this key, where its owner sees the use and changes the limit."""
        return f"{SITE}/keys/{hashlib.sha256(load_key(self.root).encode()).hexdigest()}"

    def models(self) -> tuple[Model, ...]:
        found = read_models(_json(API + "/models"))
        if len(found) < 2:
            raise AliceError("OpenRouter sent no list of models. Try again later.")
        return found

    def new_chat(self) -> None:
        self.history = []

    def _recent(self) -> list[dict]:
        """The end of the conversation, starting with something the user said."""
        kept, size = [], 0
        for message in reversed(self.history[-MAX_HISTORY_MESSAGES:]):
            size += len(message["content"])
            if size > MAX_HISTORY_CHARS:
                break
            kept.insert(0, message)
        while kept and kept[0]["role"] != "user":
            kept.pop(0)
        return kept

    def send(self, prompt: str, cancel_event: threading.Event) -> AliceProposal:
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled before it was sent.")
        key = load_key(self.root)
        if not key:
            raise AliceError("Connect OpenRouter first.")
        history, question = self.history, {"role": "user", "content": prompt}
        body = {"model": self.model.model_id, "stream": True, "max_tokens": MAX_REPLY_TOKENS,
                "messages": [{"role": "system", "content": INSTRUCTIONS}, *self._recent(), question]}
        self.last_cost, self.last_model = None, ""
        request = urllib.request.Request(
            API + "/chat/completions", data=json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                     "Accept": "text/event-stream"})
        with _open(request, timeout=120) as response:
            text, self.last_cost, self.last_model = read_reply(response, cancel_event)
        self.spent += self.last_cost or 0.0
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled.")
        history += [question, {"role": "assistant", "content": text}]
        return AliceProposal(text)
