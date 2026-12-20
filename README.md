[简体中文](README.zh-CN.md)

# Bookmark Advisor

AI-first Microsoft Edge bookmark organizer. The normal workflow is the Edge extension: generate a guarded AI plan, review every proposed action, execute through `chrome.bookmarks`, and undo the latest execution if needed. The Python CLI is available for snapshot export, URL review queues, enriched snapshots, and deeper offline checks.

## Use The Extension

1. Open `edge://extensions`, enable developer mode, and load the `extension/` directory as an unpacked extension.
2. Open the extension popup, switch to **AI Service**, and set:
   - **API base URL**: `https://api.openai.com/v1`, another OpenAI-compatible HTTPS endpoint, `https://api.anthropic.com/v1` (Anthropic), or `https://generativelanguage.googleapis.com/v1beta` (Gemini)
   - **Model**: `gpt-5.4-mini` by default; fast compatible models work best
   - **API key**: saved as AES-GCM ciphertext in `chrome.storage.local`
3. Return to **Organize**, optionally pick a focus folder, then click **Generate AI Plan**.
4. Review each action. For ordinary bookmark moves, **Change folder** selects another existing folder in scope and marks the move ready to execute without a model request. You can also use **Edit note** and **Revise Loaded Plan** to ask AI for changes. Both update the plan before you execute it.
5. Click **Execute Reviewed Plan**. Execution happens in Edge via `chrome.bookmarks`, not by editing the bookmarks file.
6. Use **Undo Last Execution** if the latest batch needs to be reversed.
7. Click **Generate New Plan for Remaining** to continue with unreviewed items.

The popup follows your system's light or dark theme. Status messages stay visible across sections, and execution controls stay at the bottom while you review. Use Left/Right arrows or Home/End to switch tabs with the keyboard. Saved JSON plans can be loaded under **Already have a plan? Import it**.

The extension has no build step and no SDK dependency. It uses raw `fetch` and speaks three protocol families: OpenAI-compatible (Responses / Chat Completions / Completions), Anthropic Messages, and Gemini generateContent. In `auto` mode it tries `chat_json_object → chat_json_schema → chat_plain_json → completions_plain_json → responses_json_schema` on generic hosts, and puts the native protocol first when the base URL is on `api.anthropic.com` or `generativelanguage.googleapis.com`. Providers that reject a `response_format` or endpoint shape (HTTP 400/404/405/415/422) fall through to the next format instead of failing the run.

### Caching and retries

Generation can reuse validated results for 15 minutes in the current browser session, up to 64 batches. The preview shows how many batches were reused. Select **Skip the 15-minute cache for this run** to request fresh classifications. Revising an existing plan always calls the model.

Cache keys distinguish endpoints, protocols, models, credentials, exact prompts and the bookmarks in the batch. Entries contain a request fingerprint, expiration, summary and model suggestions. The cache omits plaintext credentials and raw requests. Hits are rechecked against the current snapshot and rules. If a run fails, completed batches remain available when you retry. Changes to the folder catalog, history or instructions may affect multiple batches.

Later batches prefer a format that worked earlier in the same job. Temporary network errors and rate limits get one delayed retry in the same format. When the provider requests more than 30 seconds of delay, the extension asks you to try later. Authentication failures stop the job. **Max retries** separately controls retries for invalid model output.

## Adjusting Settings

The popup has four sections. Each controls a different part of the workflow:

**Organize:**
- **Scope** — restrict planning and execution to a single folder tree. Leave empty to plan across all folders.
- **Organization notes** — optional instructions for how the AI should group bookmarks.
- **Plan review and execution** — generate, load, revise, execute, undo, continue, and download reports.

**AI Service:**
- **API base URL** — OpenAI, another OpenAI-compatible HTTPS endpoint, Anthropic, or Gemini.
- **API key** — saved as AES-GCM ciphertext in `chrome.storage.local`.
- **Model** — fast models (`gpt-5.4-mini`, `deepseek-v4-flash`, `gemini-2.5-flash`) work best. Reasoning/thinking models are much slower.
- **Advanced connection settings** — endpoint mode (Auto fallback, Responses API, Chat Completions, Completions, Anthropic Messages, Gemini), request timeout, and retry count.

**Strategy:**
- **Classification history** is on by default. Each generation or revision request can include up to six relevant examples within 600 characters. Each example contains a short title, domain, current folder and an edit marker. Manual corrections take priority, with up to two different folders per domain. Current instructions and guardrails take precedence over examples.
- History starts with successful moves after the update and follows the last 20 execution batches in the local undo log. Only in-scope bookmarks whose URLs and destination folders still match are eligible. Undone, failed, proposed, rule-forced and quarantined items are excluded. Turning history off omits examples from requests and keeps undo available.
- **Planning style** — how aggressive the AI is: `balanced` (default, reasonable moves, uncertain items stay for review), `conservative` (only move high-confidence items), or `aggressive` (try to categorize everything, allow new folder creation).
- **Root loose bookmark protection** — when **on** (default), bookmarks sitting directly under root folders (e.g. Favorites Bar, Other Favorites) are left in place. Switch to **off** if you want the AI to move them into subfolders.
- **Max actions** — cap on how many actions the LLM proposes in one request (1–80, default 40). Lower values finish faster; higher values cover more bookmarks per run.
- **Sort order** — how bookmarks are ordered after reorganization: keep original order (default), sort by title A→Z, or Z→A.

**Diagnostics:**
- **Language** — UI language: English or Chinese (default English).
- **Export snapshot** — download the current bookmark tree for backup or offline checks.
- **Security note** — review the local key-storage warning.

## What Is Safe By Design

| Guardrail | Behavior |
|-----------|----------|
| Per-action review | Nothing executes until the individual action is approved or otherwise executable |
| Focus scope | Planning and execution can be restricted to one folder tree |
| Policy engine | Out-of-scope mutations are blocked at execution time |
| Undo log | Parent/title pre-state is recorded so the most recent execution can be reversed |
| Quarantine | Duplicate bookmarks move to `_Quarantine` instead of being permanently deleted |
| Empty-folder cleanup | `delete_empty_folder` re-checks emptiness before removal; undo recreates the folder |
| Locator checks | Bookmark/folder IDs are re-read before mutation |
| Background jobs | Offscreen keepalive pings, `chrome.alarms`, hard cancel, startup recovery, and execution checkpoints |

Large folders use batches of 50 bookmarks, up to three at a time. Each batch gets its own examples and asks for at most the smaller of the configured action limit and the batch size. Revisions return only changed rows and preserve unchanged actions locally. Conflicting model suggestions for the same bookmark go to review. Ordinary AI moves to missing folders need confirmation unless the plan also approves creating the folder.

## CLI Tools

Use the CLI when you need file-based artifacts, URL review sidecars, snapshot diffs, or a stricter offline planning path.

```bash
# Always set PYTHONPATH because this is a src-layout package.
PYTHONPATH=src python3 -m bookmark_advisor <command>
```

### Snapshot And Review

```bash
# Export current Edge bookmarks
PYTHONPATH=src python3 -m bookmark_advisor export-snapshot

# Build a review queue for public URLs
PYTHONPATH=src python3 -m bookmark_advisor build-review-queue \
  --snapshot data/snapshots/snapshot_YYYYMMDD_HHMMSS.json

# Merge reviewed URLs back into the snapshot
PYTHONPATH=src python3 -m bookmark_advisor enrich-snapshot \
  --snapshot data/snapshots/snapshot_YYYYMMDD_HHMMSS.json \
  --reviews data/reviews/url_review_YYYYMMDD_HHMMSS.json
```

### AI Planning

```bash
# Generate a draft plan (OpenAI or compatible provider)
OPENAI_API_KEY=... OPENAI_BASE_URL=https://your-provider.example/v1 \
PYTHONPATH=src python3 -m bookmark_advisor plan-ai \
  --snapshot data/snapshots/enriched_snapshot_YYYYMMDD_HHMMSS.json \
  --rules config/rules.yaml \
  --model gpt-5.4-mini

# Finalize draft → reviewed plan
PYTHONPATH=src python3 -m bookmark_advisor finalize-plan \
  --input data/plans/draft_YYYYMMDD_HHMMSS.json

# Diff two snapshots
PYTHONPATH=src python3 -m bookmark_advisor diff-snapshot \
  --before data/snapshots/before.json --after data/snapshots/after.json
```

The CLI planner uses the official `openai` Python SDK. Set `OPENAI_BASE_URL` for compatible providers. Auto fallback is `responses/json_schema → chat.completions/json_schema → chat.completions/json_object → chat.completions/plain_json`.

### Job Runner

```bash
# Init a reorg job
PYTHONPATH=src python3 -m bookmark_advisor init-job --workspace . --primary-backend extension

# Run the next pending phase
PYTHONPATH=src python3 -m bookmark_advisor run-job --job data/jobs/reorg_*/reorg-job.json
```

The job runner steps through export → review-queue → enrich → ai-plan → finalize sequentially, with a file lock and extension waiting phase.

## Common Checks

```bash
# Full test suite
PYTHONPATH=src python3 -m pytest tests/

# Python CLI tests only
PYTHONPATH=src python3 -m unittest discover -s tests

# Focused extension tests
python -m pytest tests/test_extension_service_worker_state.py \
  tests/test_extension_plan_lint.py \
  tests/test_extension_endpoint_urls.py \
  tests/test_extension_popup_state.py -x -q

# Syntax check a reviewed plan
python3 -m json.tool data/plans/reviewed_plan.json
```

## Architecture

```
extension/          ← Edge MV3 extension (vanilla JS, no build step)
src/bookmark_advisor/  ← Python CLI (setuptools src-layout)
config/rules.yaml   ← Guardrails: protected paths, forced relocations, category hints
skills/             ← Agent skills for bookmark-reorg and url-review workflows
tests/              ← unittest/pytest test modules for CLI and extension behavior
data/               ← Runtime artifacts: snapshots, plans, jobs (gitignored)
```

**Data flow**: snapshot → review-queue → url-review → enriched-snapshot → draft-plan → reviewed-plan → execution-report. Every intermediate file is readable JSON — editable and reusable.

**Rules** in `config/rules.yaml` are guardrails, not classifiers: protect roots, force known relocations, constrain risky actions, and keep loose bookmarks under protected roots in place by default.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

[MIT + NO CLAUDE (MITNC-1.0)](LICENSE) excludes Anthropic and the other parties defined in Section 2.
