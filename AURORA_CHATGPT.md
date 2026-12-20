# Nexus Studio ChatGPT Workspace Sign-in

## Standalone migration status - 2026-12-17

Nikki confirmed that the Blender-based Nexus Studio application successfully completed ChatGPT workspace sign-in and plan inference. This is verified Nexus Studio behavior and remains Alice's preferred sign-in path. The earlier standalone review incorrectly described this proven flow as unsupported and removed it from the available UI; that wording and behavior are corrected in this increment.

`aurora_standalone/chatgpt_auth.py` is a Blender-independent port of the existing flow. It retains browser authorization with PKCE, state and nonce validation, signed ID-token verification, account/workspace profiles, plan-scope checks, token refresh, and sign-out. `ChatGPTWorkspaceProvider` connects it to the standalone Alice provider boundary. Tokens remain in the existing Windows DPAPI-protected session format under the standalone application's local data directory; credentials are not written to QSettings, `.nexus` projects, logs, diagnostics, or preference exports. The standalone app uses its own protected session store and asks the user to sign in there; it does not copy credentials from the Blender configuration directory.

The standalone port is **implemented in source** and covered by offline test doubles. No real browser sign-in, credential exchange, live account, or provider request was initiated in this increment. Windows runtime behavior must be verified in a later authorized test build. The proven legacy implementation remains unchanged at `scripts/startup/bl_ui/aurora_alice_chatgpt.py`.

The ChatGPT workspace provider never falls back to manual API billing. Manual API-key access remains a separate optional provider; it is not connected here, and any implementation must require an explicit user choice and per-request billing consent.

## Existing preview flow and behavior

The implementation below records the established legacy authentication design and operational behavior. Keep it as the migration reference; do not replace it with API-key authentication or an unrelated OAuth redesign.

The [ChatGPT Business overview](https://help.openai.com/en/articles/8792828-chatgpt-business-overview) and [billing guidance](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform) distinguish ChatGPT workspace use from API billing. Aurora's established workspace sign-in path remains preferred. The separately billed manual API route stays optional and never activates automatically.

Official sources checked 2026-12-14:
- https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt
- https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations
- https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps

Direct Responses integration selected, not Codex app-server: no additional shell tool process is necessary for the bounded native modeling operations. Windows browser OAuth dynamic registration uses loopback, PKCE S256, state, nonce, issued client ID, stable host ID, signed ID-token validation using PyJWT/cryptography, separate account registrations, DPAPI storage, serialized renewal and revocation. The model catalog is queried with the same plan token; only completed inference verifies eligibility. Streaming uses store=false, stream=true and does not send max_output_tokens. The public API endpoint is used, never ChatGPT backend endpoints. No cookies or browser data collected. Manual API provider requires explicit consent for every request. No automatic fallback.

Business/Team: Nikki's successful legacy sign-in and plan inference are verified project behavior. The standalone port preserves workspace authorization and plan-scope checks. A fresh standalone interactive sign-in and inference have not yet been run. Workspace policy errors should direct the user to the workspace administrator; buying API credits does not fix workspace authorization restrictions.

Scope: this authorization does not expose ChatGPT chats, projects, files, memory or connectors. User can manually copy or export permitted project context into local notes; do not scrape ChatGPT or import cookies. Preview supports eligible text/image/file inputs according to the selected model, but Nexus currently sends text and opted-in selected metadata only. Hosted file search, Files upload API and hosted MCP are unsupported by the plan flow. Local project history is opt-in per request, keyed by saved blend path and registration, stored locally as JSON (not encrypted, may contain sensitive prompts), editable/deletable notes and 40-message rolling history. No automatic sync or cross-account sharing; Save As changes project identity. Manual API history is scoped by key fingerprint. Older shared manual history stays on disk and is never automatically imported. Use Local Project Memory sends notes, modeling standards, approved decisions and up to 12 recent messages. Delete all project memory clears the current scope. Unsaved scenes cannot persist history. No browser cookies, passwords or unsupported tokens.

Verification: the legacy Windows implementation has passed interactive account/workspace authorization and plan inference. The standalone port is source-tested with mocked callbacks, token exchanges, identities, cancellation, workspace scopes and sign-out; it does not read the legacy credential directory or send any network request in automated tests. Standalone Windows GUI sign-in, renewal, sign-out revocation and inference remain runtime checks for an authorized test build. The standalone module uses Windows DPAPI and currently does not offer protected sign-in on other platforms. No API billing fallback is present.
