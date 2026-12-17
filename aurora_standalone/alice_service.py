# SPDX-License-Identifier: GPL-2.0-or-later
"""Provider boundary and bounded scene-action bridge for standalone Alice.

This module deliberately ships no network provider. Providers are injected
behind this interface; tests use fakes, while production providers must be
added only after their authorization, billing, credential, and cancellation
behavior is independently verified.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import threading
from typing import Protocol

from .operations import OperationEngine, OperationRequest, OperationResult


MAX_PROMPT_CHARS = 20_000
MAX_REPLY_CHARS = 100_000
MAX_PROPOSAL_OPERATIONS = 8

# Intentionally narrow starter set. All requests still pass through the
# operation engine's schemas, owner-thread check, protection checks, rollback,
# and undo history.
ALICE_ACTION_ALLOWLIST = frozenset({
    "create_box", "create_plane", "create_sphere", "create_cylinder",
    "move_object", "rotate_object", "scale_object", "set_material_color",
})


class AliceError(RuntimeError):
    """Safe-to-display Alice service error."""


class ProviderUnavailable(AliceError):
    pass


class BillingConsentRequired(AliceError):
    pass


class RequestCancelled(AliceError):
    pass


class ProposalNotApproved(AliceError):
    pass


@dataclass(frozen=True)
class ProviderStatus:
    provider_id: str
    display_name: str
    connected: bool
    detail: str
    billing_mode: str = "included"


@dataclass(frozen=True)
class AliceProposal:
    text: str
    actions: tuple[OperationRequest, ...] = ()

    def validate(self) -> None:
        if not isinstance(self.text, str) or len(self.text) > MAX_REPLY_CHARS:
            raise AliceError("Provider returned an invalid or oversized response.")
        if not isinstance(self.actions, tuple) or len(self.actions) > MAX_PROPOSAL_OPERATIONS:
            raise AliceError("Provider returned too many scene operations.")
        for request in self.actions:
            if not isinstance(request, OperationRequest) or request.operation_id not in ALICE_ACTION_ALLOWLIST:
                raise AliceError("Provider proposed an operation that Alice is not allowed to run.")


class AliceProvider(Protocol):
    provider_id: str
    display_name: str
    billing_mode: str

    def status(self) -> ProviderStatus: ...

    def send(self, prompt: str, cancel_event: threading.Event) -> AliceProposal: ...

    def sign_in(self) -> str: ...

    def sign_out(self) -> str: ...


def redact_error(message: object) -> str:
    """Remove common API-token forms before an error can reach UI or logs."""
    text = str(message)
    text = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [redacted]", text)
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
                  "[redacted token]", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "[redacted API key]", text)
    text = re.sub(
        r"(?i)((?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|id[_ -]?token|authorization)\s*[:=]\s*)[^\s,;]+",
        r"\1[redacted]", text,
    )
    return text[:2_000]


class AliceService:
    """Explicit provider selection; never performs automatic fallback."""

    def __init__(self):
        self._providers: dict[str, AliceProvider] = {}
        self._selected: str | None = None

    @property
    def selected_provider_id(self) -> str | None:
        return self._selected

    def register_provider(self, provider: AliceProvider) -> None:
        provider_id = getattr(provider, "provider_id", None)
        billing_mode = getattr(provider, "billing_mode", None)
        if not isinstance(provider_id, str) or not provider_id or provider_id in self._providers:
            raise ValueError("Alice provider IDs must be unique non-empty strings")
        if billing_mode not in {"included", "separate_api"}:
            raise ValueError("Alice provider must declare its billing mode")
        self._providers[provider_id] = provider

    def select_provider(self, provider_id: str | None) -> None:
        if provider_id is not None and provider_id not in self._providers:
            raise ProviderUnavailable("That Alice provider is not registered.")
        self._selected = provider_id

    def provider_statuses(self) -> tuple[ProviderStatus, ...]:
        statuses = []
        for provider in self._providers.values():
            try:
                state = provider.status()
                if isinstance(state, ProviderStatus):
                    statuses.append(ProviderStatus(
                        state.provider_id, state.display_name, state.connected,
                        redact_error(state.detail), state.billing_mode,
                    ))
            except Exception:
                statuses.append(ProviderStatus(
                    provider.provider_id, provider.display_name, False,
                    "Provider status is unavailable.", provider.billing_mode,
                ))
        return tuple(statuses)

    def status(self) -> ProviderStatus | None:
        provider = self._providers.get(self._selected)
        if provider is None:
            return None
        try:
            state = provider.status()
            if not isinstance(state, ProviderStatus):
                return ProviderStatus(provider.provider_id, provider.display_name, False,
                                      "Provider status is unavailable.", provider.billing_mode)
            return ProviderStatus(state.provider_id, state.display_name, state.connected,
                                  redact_error(state.detail), state.billing_mode)
        except Exception:
            return ProviderStatus(provider.provider_id, provider.display_name, False,
                                  "Provider status is unavailable.", provider.billing_mode)

    def sign_in(self) -> str:
        provider = self._selected_provider()
        action = getattr(provider, "sign_in", None)
        if not callable(action):
            raise ProviderUnavailable("The selected Alice provider does not support sign-in.")
        try:
            return redact_error(action())
        except Exception as exc:
            raise AliceError(redact_error(exc)) from None

    def sign_out(self) -> str:
        provider = self._selected_provider()
        action = getattr(provider, "sign_out", None)
        if not callable(action):
            raise ProviderUnavailable("The selected Alice provider does not support sign-out.")
        try:
            return redact_error(action())
        except Exception as exc:
            raise AliceError(redact_error(exc)) from None

    def send(
        self,
        prompt: str,
        *,
        cancel_event: threading.Event | None = None,
        api_billing_consent: bool = False,
    ) -> AliceProposal:
        provider = self._active_provider()
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            raise AliceError(f"Enter a prompt of 1-{MAX_PROMPT_CHARS} characters.")
        if provider.billing_mode == "separate_api" and api_billing_consent is not True:
            raise BillingConsentRequired(
                "This provider uses separately billed API requests. Explicit consent is required for this request."
            )
        cancel_event = cancel_event or threading.Event()
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled before it was sent.")
        try:
            proposal = provider.send(prompt.strip(), cancel_event)
            if cancel_event.is_set():
                raise RequestCancelled("Request cancelled; provider output was discarded.")
            if not isinstance(proposal, AliceProposal):
                raise AliceError("Provider returned an invalid response object.")
            proposal.validate()
            return proposal
        except (BillingConsentRequired, RequestCancelled):
            raise
        except AliceError as exc:
            raise AliceError(redact_error(exc)) from None
        except Exception as exc:
            raise AliceError(redact_error(exc)) from None

    def apply_proposal(
        self,
        engine: OperationEngine,
        proposal: AliceProposal,
        *,
        approved: bool,
        expected_generation: int,
    ) -> tuple[OperationResult, ...]:
        if approved is not True:
            raise ProposalNotApproved("Review and explicitly approve the proposed scene change first.")
        if not isinstance(proposal, AliceProposal):
            raise AliceError("There is no valid Alice proposal to apply.")
        proposal.validate()
        if not proposal.actions:
            raise AliceError("This response does not contain a scene change.")
        # execute_batch enforces the current operation registry and schemas,
        # owner thread, scene generation, protections, rollback, and one undo.
        return engine.execute_batch(proposal.actions, expected_generation=expected_generation)

    def _active_provider(self) -> AliceProvider:
        provider = self._selected_provider()
        status = provider.status()
        if not isinstance(status, ProviderStatus) or not status.connected:
            detail = status.detail if isinstance(status, ProviderStatus) else "Provider status is unavailable."
            raise ProviderUnavailable(redact_error(detail))
        return provider

    def _selected_provider(self) -> AliceProvider:
        provider = self._providers.get(self._selected)
        if provider is None:
            raise ProviderUnavailable("No Alice provider is configured. No request was sent.")
        return provider


class ChatGPTWorkspaceProvider:
    """Standalone adapter for Aurora's existing ChatGPT workspace flow.

    The OAuth/PKCE implementation lives in ``chatgpt_auth`` and is a direct
    runtime-independent port of the already-working Blender application flow.
    This provider never switches to API-key billing.
    """

    provider_id = "chatgpt_workspace"
    display_name = "ChatGPT workspace"
    billing_mode = "included"

    def __init__(self, credential_root):
        from . import chatgpt_auth
        self.auth = chatgpt_auth
        self.credential_root = credential_root

    def status(self) -> ProviderStatus:
        detail = self.auth.status(self.credential_root)
        connected = ("plan authorized" in detail or "plan request verified" in detail)
        return ProviderStatus(self.provider_id, self.display_name, connected,
                              detail, self.billing_mode)

    def sign_in(self, cancel_event: threading.Event | None = None) -> str:
        return self.auth.sign_in(self.credential_root, cancel_event=cancel_event)

    def sign_in_new_account(self, cancel_event: threading.Event | None = None) -> str:
        return self.auth.sign_in(self.credential_root, new=True, cancel_event=cancel_event)

    def sign_out(self) -> str:
        return self.auth.sign_out(self.credential_root)

    def accounts(self):
        return self.auth.profiles(self.credential_root)

    def select_account(self, account_id: str) -> None:
        self.auth.select(self.credential_root, account_id)

    def send(self, prompt: str, cancel_event: threading.Event) -> AliceProposal:
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled before it was sent.")
        text = self.auth.request(
            self.credential_root,
            [{"role": "user", "content": prompt}],
            "",
            "You are Alice, Aurora Nexus's 3D creation assistant. Answer clearly. "
            "Do not claim to modify the scene; this standalone provider adapter "
            "does not yet translate responses into scene operations.",
        )
        if cancel_event.is_set():
            raise RequestCancelled("Request cancelled; provider output was discarded.")
        return AliceProposal(text)
