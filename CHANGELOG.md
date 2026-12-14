# Changelog

## 2026-12-15 — Morandi popup theme, folder depth strategy, full localization, and deterministic sorting

- Refreshed the popup with a matte Morandi light/dark palette (no glow or gradients), compact segmented navigation, 3×2 bento summary metrics, per-category bulk actions (Agree all / Reject all / Restore all), bookmark domain badges, and quick search filtering.
- Added a three-tier **Folder depth** strategy (`flat` / `balanced` / `deep`) enforced in both prompt directives and `PlanCompiler` depth/density guardrails, plus cross-batch folder variant normalization and optional local zero-token duplicate detection (`autoDedup`).
- Made **Post-organization sort** execute deterministically after mutations using `Intl.Collator` (keeping subfolders first) with reversible `REORDER_FOLDER` undo support.
- Completed Chinese/English localization across UI controls, endpoint previews, tooltips, runtime job progress, guardrail annotations, and LLM output language, with browser-language auto-detection on first launch.

## 2026-12-13 — Faster planning and execution

- Added a 15-minute session cache for validated batches, a one-time refresh option and a count of reused batches in the preview.
- Reused working request formats across batches and added cancellable backoff for temporary failures. Failed batches stop pending requests.
- Reused verified nodes within a single action, separated older undo entries from the active log and skipped writes for moves already completed.
- Fixed background job startup, progress and completion races. Planning deadlines account for the number of in-scope batches.

## 2026-12-13 — Classification history and folder corrections

- Generation and revision can use up to six scoped examples of successful moves, prioritizing manual corrections. The **Strategy** tab controls whether requests include these hints. Undo removes the associated history.
- Use **Change folder** to correct a suggested destination before execution. Notes on bookmarks with identical titles now refer to individual node IDs.
- Conflicting suggestions and ambiguous destinations go to review. Revisions preserve rejected decisions and correctly replace moves with review items.
- The popup loads details when a group is expanded and refreshes saved results when background jobs finish.

## 2026-11-04 — Clearer popup layout and accessible plan review

- Refreshed the popup with a consistent green palette, light/dark themes, clearer form spacing, empty-state guidance, a collapsible plan import, and sticky execution controls.
- Status messages remain visible across all four sections; reduced-motion preferences and keyboard tab navigation are supported.
- Added an explicit **Edit note** button with accessible labels for per-action revision notes. Request errors preserve the current plan preview and notes.
- Fixed rejected `keep_for_review` items remaining in the review category, so **Undo Reject** is available.
- Added regression coverage for tab navigation, document language, note controls, preview preservation, and rejected review items.

## 2026-09-30 — Anthropic/Gemini protocols, compatibility-fallback 4xx

### Extension

- **New protocols**: Anthropic Messages and Gemini generateContent join the OpenAI-compatible styles. New endpoint modes: `anthropic` (`POST {base}/messages`, `x-api-key` + `anthropic-version` headers, plain-JSON prompting) and `gemini` (`POST {base}/models/{model}:generateContent`, `x-goog-api-key` header; `generationConfig.responseMimeType: application/json` with plain-JSON downgrade)
- **Auto host detection**: `auto` mode puts the native protocol first when the base URL host is `api.anthropic.com` or `generativelanguage.googleapis.com`, keeping the OpenAI chain as backup; exact `/messages` and `:generateContent` base URLs lock the corresponding chain
- **Compatibility-fallback 4xx**: HTTP 400/404/405/415/422 now advance to the next attempt instead of aborting the run, mirroring the CLI's `COMPATIBILITY_FALLBACK_STATUS_CODES`; 401/403 still abort immediately. Fixes providers that reject structured `response_format` with `400 This response_format type is unavailable now.`

### Tests

- Regression test reproducing the 400 `response_format` rejection (falls back to the next format and succeeds)
- Contract, payload (URL/headers/body), and response-extractor tests for both new protocols; e2e tests covering Anthropic planning, Gemini host auto-detection, and the Gemini json → plain downgrade

## 2026-07-21 — Extension module split (ai / background / popup / shared)

### Extension

- **Module split**: `service_worker.js`, `popup.js`, and `ai_planner.js` were split into `ai/`, `background/`, `popup/`, and `shared/` submodules. The original files remain as thin orchestrators: `service_worker.js` loads everything via `importScripts`, `popup.html` loads `popup/` modules via `<script>` tags, `offscreen.html` loads the `ai/` chain
- **Namespace**: all modules attach frozen exports under the global `BookmarkAdvisor` namespace (`Protocol`, `PlanSchema`, `AiEndpoint`, `PathUtils`, `Storage`, `Background.*`, `AI.*`, `Popup.*`)
- **New modules**: `shared/` (message_protocol, plan_schema, ai_endpoint, path_utils, storage); `background/` (bookmark_api, bookmark_tree, action_handlers, plan_executor, execution_policy, undo_log, snapshot_export, job_store, job_handlers, job_lifecycle, offscreen_client, message_router); `ai/` (fast_rules, snapshot_model, batching, prompt_codec, response_codec, provider_client, plan_compiler); `popup/` (runtime_client, job_state, secrets, settings_store, i18n, plan_view)
- **Compatibility facades**: `storage_helpers.js` and `action_constants.js` remain as thin facades over `shared/storage.js`/`shared/path_utils.js` and `shared/plan_schema.js`
- **Still no build step**: vanilla JS loaded directly — no bundler, no npm

### Python

- `snapshot_io.py` diffing refactored around a `_match_bookmark_entries` helper; no behavior change

### Tests

- 25 new extension module test files (one per split module) plus a boot-order test; entry-level suites updated to the new wiring

## 2026-05-10 — Fast models, cached batching, delta revision, MV3 keepalive

### Extension

- **Fast defaults**: default extension model updated to `gpt-5.4-mini`; model hints now recommend `gpt-5.4-mini`, `deepseek-v4-flash`, and `gemini-2.5-flash`
- **Cached part batching**: large folders are split into 50-bookmark prompt parts with concurrency 3; returned activations are merged and deduplicated before compile/finalize
- **Prompt cache alignment**: batched prompts keep shared instructions, rules, and folder catalog before part-specific bookmark rows; official OpenAI calls include `prompt_cache_key`, with 24h retention for supported models
- **Delta-only revision**: revision prompts return only changed activations; unchanged existing plan rows are preserved locally
- **MV3 keepalive hardening**: offscreen LLM calls send 15s keepalive pings, service worker jobs use a `chrome.alarms` watchdog, and execution writes per-action checkpoints for partial recovery
- **Settings persistence**: LLM settings auto-save on blur/pagehide/visibility changes without implicitly saving API keys

### Bug fixes

- **Foreground execution**: `apply-reviewed-plan` runs as a synchronous foreground operation instead of a background job, eliminating stale-state race conditions
- **Undo log accuracy**: only newly created folders are recorded in the undo log; `delete_empty_folder` records post-mutation state
- **Empty title guard**: empty-string title fallback no longer matches wrong bookmarks during locate-before-mutate
- **Focus scope for remove_duplicate**: `remove_duplicate` actions now go through the same focus-path policy check as other action types
- **Offscreen reliability**: creating-promise guard prevents duplicate document creation; hard timeout includes body read time; LLM stage verifies offscreen is alive before dispatching
- **Job lifecycle hardening**: active job storage stores only a summary to reduce `chrome.storage` pressure; job state updates spread the persisted `current` object first to prevent partial writes
- **Path normalization**: `pathWithinScope` uses normalized paths for focus-scope comparisons; `nodeParentPath` and `ensureFolderPath` use the bookmark tree index instead of linear search
- **Action constants**: `EXECUTION_ORDER`, `EXECUTABLE_ACTIONS`, and `EXECUTABLE_STATUSES` extracted to `action_constants.js` shared module
- **Unified logging**: `swLog()` replaces direct `console.log` calls in service worker; `nonNegativeInteger` replaces misleading `positiveInteger`
- **Explicit CSP**: manifest declares `content_security_policy` with script-src restricted to `self`
- **Cancel cleanup**: `cancelActiveJob` always sends `offscreen-cancel` to the offscreen document; orphan offscreen storage results are cleaned on startup

### Tests

- Full suite verified after the consolidation: `149 passed`

## 2026-05-06 — Offscreen LLM recovery, review agreement, empty-folder cleanup

### Extension

- **Offscreen LLM runtime**: long-running AI plan generation and revision now run through `offscreen.html`/`offscreen.js`, with persisted result recovery after service worker wakeups
- **Review agreement**: actions grouped under "needs review" get a quick agree option; agreed `keep_for_review` rows can execute as no-op report entries
- **Empty-folder cleanup**: new `delete_empty_folder` action type removes only folders that are still empty at execution time, and undo recreates the empty folder path
- **Manifest version**: extension version bumped to `0.1.1` so reloads can confirm the new service worker bundle is active

### Python

- Reviewed plan execution, AI action normalization, and reporting now recognize `delete_empty_folder`

### Tests

- Added regression coverage for offscreen lifecycle recovery, agreed review no-op execution, and empty-folder deletion/rejection behavior

## 2026-05-05 — Background job cancellation, heartbeat, stale detection

### Extension

- **Service worker heartbeat**: background jobs send periodic heartbeat updates to prevent being marked stale during long-running operations
- **Popup staleness detection**: when the popup opens, it checks whether a running background job has exceeded the 30-minute stale threshold and auto-marks it as failed
- **AbortSignal support**: AI planner (`ai_planner.js`) accepts an `AbortSignal` for cooperative cancellation of LLM requests, with fetch keep-alive to extend MV3 service worker lifetime during awaits
- **Hard cancel**: "Force Stop" button now immediately aborts the active background job via `AbortController`
- **Cooperative cancellation**: cancellation sets a `cancellation_requested_at` timestamp; the job fails gracefully with the cancel reason preserved
- **Startup cleanup**: service worker startup automatically detects and fails background jobs that were interrupted by a restart (jobs stale > 60 seconds)
- **Popup job stage**: running jobs display their current stage (export / LLM / save / finalize) in the popup status

### Tests

- Added regression coverage for heartbeat behavior, stale job detection, cooperative cancellation, hard cancel, and startup cleanup

## 2026-05-03 — Undo, quarantine, policy engine, per-action status, retry control

### Extension

- **Undo log**: every execution records pre-mutation state (parentId, title). "Undo Last Execution" reverses the most recent batch with one click
- **Quarantine delete**: duplicate bookmarks are moved to `_Quarantine` instead of being permanently deleted — safe to undo or manually review
- **Policy engine**: focus-path is enforced at execution time. Actions that would escape the focused folder are blocked with a clear reason
- **Per-action review**: each proposed action shows its own approve button and revise note field, independent of category grouping. Fixes a bug where proposed actions in non-review categories had no approve button
- **Continue button**: after execution, "Generate New Plan for Remaining" appears if the plan still has unreviewed items
- **Max retries**: new input field (default 1, range 0-3) alongside request timeout. Controls how many times the AI planner retries after a lint failure
- **Cancel job**: "Force Stop" button appears during background jobs to trigger cancellation and reset state
- **Unified target field**: AI activation schema now uses a single `target` field instead of separate `destination_path`/`create_path`/`new_title`
- **Pipe-delimited encoding**: snapshot and plan are encoded as pipe-separated values in LLM prompts, reducing token consumption
- **Shared path helper**: `pathWithinScope` extracted to `storage_helpers.js` for reuse across service worker and AI planner
- **Undo type constants**: `UNDO_MOVE`, `UNDO_RENAME`, `UNDO_DELETE_FOLDER` replace stringly-typed action types

### Tests

- New tests for policy engine (blocks/allows focus path), undo log (records before-state, reverses moves), quarantine (moves instead of deletes)
- Updated activation schema in test payloads to match the new `target` field format
- Updated retry behavior tests: explicit `maxRetries` parameter, default changed from 3 to 1

## 2026-05-01 — Service worker mutation lock, locator verification

### Extension

- Service worker mutation lock prevents concurrent plan executions
- Bookmark/folder locator verification before every mutation — catches stale IDs
- Self-descendant guard on move_folder — prevents moving a folder into itself
- Invalid actions now raise errors instead of silently failing

## 2026-04-29 — Focus scope, blocked status, MV3 timeout cap

### Extension

- Focus scope field in popup restricts AI planning to a specific folder tree
- `blocked` action status for low-confidence actions that should not execute
- MV3 service worker lifecycle timeout capped at 300 seconds
- Body read timeout added to HTTP fetch — prevents hanging on slow responses

## 2026-04-27 — Job runner file lock, extension waiting phase

### Python

- Job runner uses a file lock to prevent concurrent job execution
- Extension waiting phase in job runner polls for background job completion
- Artifact path validation before writing execution reports

## 2026-04-25 — HTTPS enforcement, snapshot identity

### Extension

- OpenAI-compatible base URL must be HTTPS — plain HTTP is rejected
- Snapshot content identity hash prevents stale review reuse when bookmarks change

## 2026-04-20 — Dark+amber operations console

### Extension

- Redesigned popup with dark theme and amber accent colors
- Category-based action preview with expand/collapse
- Confidence dots (high/medium/low) on each action
- i18n support for English and Chinese
