"""Extension service worker state persistence tests."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import cast


_REPO_ROOT = Path(__file__).resolve().parent.parent
_SERVICE_WORKER = _REPO_ROOT / "extension" / "service_worker.js"


@unittest.skipUnless(shutil.which("node"), "node is required for extension JS service worker tests")
class ExtensionServiceWorkerStateTest(unittest.TestCase):
    def _node_script(self, body: str) -> object:
        try:
            completed = subprocess.run(
                ["node", "-e", body],
                check=True,
                capture_output=True,
                text=True,
                cwd=_REPO_ROOT,
                timeout=15,
            )
        except subprocess.TimeoutExpired as exc:
            self.fail(
                "Node service-worker test timed out after 15 seconds.\n"
                f"stdout:\n{exc.stdout or ''}\n"
                f"stderr:\n{exc.stderr or ''}"
            )
        except subprocess.CalledProcessError as exc:
            self.fail(
                f"Node service-worker test failed with exit code {exc.returncode}.\n"
                f"stdout:\n{exc.stdout or ''}\n"
                f"stderr:\n{exc.stderr or ''}"
            )
        return cast(object, json.loads(completed.stdout))

    def test_generate_ai_plan_persists_result_outside_popup(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{
            require(path.join(repoRoot, 'extension', file));
          }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{
            local: {{
              set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
              get: (key, callback) => {{ callback({{ [key]: storage[key] }}); }},
              remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
            }}
          }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            getTree: (callback) => callback([{{
              id: '0',
              title: '',
              children: [{{
                id: '1',
                title: '收藏夹栏',
                children: [{{
                  id: '2',
                  title: 'Loose',
                  children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}]
                }}]
              }}]
            }}])
          }}
        }};
        global.fetch = async function (url, options) {{
          if (String(url).startsWith('chrome-extension://')) {{
            return {{ ok: false, json: async () => ({{}}), text: async () => '' }};
          }}
          const payload = {{
            summary: {{ overview: 'generated while popup is closed' }},
            activations: [{{
              op: 'move_bookmark',
              node_id: '10',
              target: '/收藏夹栏/AI',
              duplicate_of_id: '',
              confidence: 0.91,
              reason: 'belongs with AI tools'
            }}]
          }};
          return {{
            ok: true,
            text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify(payload) }}] }})
          }};
        }};
        require(serviceWorkerPath);
        new Promise((resolve, reject) => {{
          listener({{
            type: 'generate-ai-plan',
            options: {{
              apiKey: 'test-key',
              apiBaseUrl: 'https://api.example.com/v1/completions',
              apiStyle: 'completions',
              model: 'test-model'
            }}
          }}, null, (response) => {{
            if (response && response.error) reject(new Error(response.error));
            else resolve(response);
          }});
        }}).then((response) => {{
          const saved = storage.bookmarkAdvisorLastPlan;
          console.log(JSON.stringify({{
            responseActionType: response.reviewed_plan.actions[0].action_type,
            savedActionType: saved.plan.actions[0].action_type,
            savedAtPresent: typeof saved.saved_at === 'string',
            progressMessage: storage.bookmarkAdvisorProgress.message
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["responseActionType"], "move_bookmark")
        self.assertEqual(result["savedActionType"], "move_bookmark")
        self.assertEqual(result["savedAtPresent"], True)
        self.assertEqual(result["progressMessage"], "AI plan generated and saved for popup restore.")

    def test_has_offscreen_document_falls_back_to_offscreen_api(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        global.importScripts = function (...files) {{
          for (const file of files) {{
            require(path.join(repoRoot, 'extension', file));
          }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async () => ({{ ok: true }}),
            onMessage: {{ addListener: () => {{}} }}
          }},
          offscreen: {{
            createDocument: async () => ({{}}),
            hasDocument: async () => true
          }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{ set: () => {{}}, get: (_key, callback) => callback({{}}), remove: () => {{}} }} }}
        }};
        require(serviceWorkerPath);
        Promise.all([
          globalThis.__bookmarkAdvisorTestHooks.hasOffscreenDocument(),
          globalThis.__bookmarkAdvisorTestHooks.supportsOffscreenProtocol(),
        ]).then(([hasDocument, supportsProtocol]) => {{
          console.log(JSON.stringify({{ hasDocument, supportsProtocol }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["hasDocument"], True)
        self.assertEqual(result["supportsProtocol"], True)

    def test_supports_offscreen_protocol_without_get_contexts(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        global.importScripts = function (...files) {{
          for (const file of files) {{
            require(path.join(repoRoot, 'extension', file));
          }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async () => ({{ ok: true }}),
            onMessage: {{ addListener: () => {{}} }}
          }},
          offscreen: {{
            createDocument: async () => ({{}}),
            hasDocument: async () => false
          }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{ set: () => {{}}, get: (_key, callback) => callback({{}}), remove: () => {{}} }} }}
        }};
        require(serviceWorkerPath);
        Promise.resolve(globalThis.__bookmarkAdvisorTestHooks.supportsOffscreenProtocol()).then((supportsProtocol) => {{
          console.log(JSON.stringify({{ supportsProtocol }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["supportsProtocol"], True)

    def test_background_job_returns_immediately_then_persists_result(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{
            require(path.join(repoRoot, 'extension', file));
          }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{ set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }}, get: (key, callback) => {{ callback({{ [key]: storage[key] }}); }}, remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }} }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'Loose', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]) }}
        }};
        global.fetch = async function (url) {{
          if (String(url).startsWith('chrome-extension://')) return {{ ok: false, json: async () => ({{}}), text: async () => '' }};
          await new Promise((resolve) => setTimeout(resolve, 20));
          const payload = {{ summary: {{ overview: 'background job' }}, activations: [{{ op: 'move_bookmark', node_id: '10', target: '/收藏夹栏/AI', duplicate_of_id: '', confidence: 0.91, reason: 'belongs with AI tools' }}] }};
          return {{ ok: true, text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify(payload) }}] }}) }};
        }};
        async function waitForFinalJob() {{
          const deadline = Date.now() + 1000;
          while (Date.now() < deadline) {{
            if (storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status !== 'running') {{
              return storage.bookmarkAdvisorActiveJob;
            }}
            await new Promise((resolve) => setTimeout(resolve, 5));
          }}
          throw new Error('job did not reach a final state');
        }}
        require(serviceWorkerPath);
        new Promise((resolve, reject) => {{
          listener({{ type: 'start-background-job', job_type: 'generate-ai-plan', payload: {{ options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }} }}, null, (response) => response && response.error ? reject(new Error(response.error)) : resolve(response));
        }}).then((response) => {{
          const startedStatus = response.job.status;
          return waitForFinalJob().then((finalJob) => [startedStatus, finalJob]);
        }}).then(([startedStatus, finalJob]) => {{
          console.log(JSON.stringify({{
            startedStatus,
            finalStatus: finalJob.status,
            hasResultInStorage: 'result' in finalJob,
            resultSummaryType: finalJob.result_summary && finalJob.result_summary.type,
            resultSummaryActionCount: finalJob.result_summary && finalJob.result_summary.action_count,
            savedActionType: storage.bookmarkAdvisorLastPlan.plan.actions[0].action_type
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["startedStatus"], "running")
        self.assertEqual(result["finalStatus"], "succeeded")
        self.assertFalse(result["hasResultInStorage"], "active job storage should not contain full result")
        self.assertEqual(result["resultSummaryType"], "plan")
        self.assertEqual(result["resultSummaryActionCount"], 1)
        self.assertEqual(result["savedActionType"], "move_bookmark")

    def test_finish_job_preserves_current_storage_fields_when_stale_job_completes(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        global.importScripts = function (...files) {{
          for (const file of files) {{
            require(path.join(repoRoot, 'extension', file));
          }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{ set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }}, get: (key, callback) => {{ callback({{ [key]: storage[key] }}); }}, remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }} }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'Loose', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]) }}
        }};
        storage.bookmarkAdvisorActiveJob = {{
          id: 'job-1',
          type: 'generate-ai-plan',
          status: 'running',
          stage: 'save',
          progress: 'older progress',
          started_at: '2026-05-06T00:00:00.000Z',
          updated_at: '2026-05-06T00:00:01.000Z',
          cancellation_requested_at: '2026-05-06T00:00:02.000Z',
          preserved_field: 'keep-me'
        }};
        require(serviceWorkerPath);
        Promise.resolve(globalThis.__bookmarkAdvisorTestHooks.finishJob(
          {{
            id: 'job-1',
            type: 'generate-ai-plan',
            status: 'running',
            stage: 'llm',
            progress: 'stale progress',
            updated_at: '2026-05-05T23:59:59.000Z'
          }},
          {{ reviewed_plan: {{ actions: [] }} }},
          'AI plan generated.'
        )).then(() => {{
          const saved = storage.bookmarkAdvisorActiveJob;
          console.log(JSON.stringify({{
            finalStatus: saved.status,
            finalStage: saved.stage,
            finalProgress: saved.progress,
            cancellationRequestedAt: saved.cancellation_requested_at,
            preservedField: saved.preserved_field,
            resultSummaryType: saved.result_summary && saved.result_summary.type
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["finalStatus"], "succeeded")
        self.assertEqual(result["finalStage"], "save")
        self.assertEqual(result["finalProgress"], "AI plan generated.")
        self.assertEqual(result["cancellationRequestedAt"], "2026-05-06T00:00:02.000Z")
        self.assertEqual(result["preservedField"], "keep-me")
        self.assertEqual(result["resultSummaryType"], "plan")

    def test_cancel_active_job_aborts_inflight_ai_job_and_persists_cancelled_state(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let planningSignalAborted = false;
        let planningFetchStarted = false;
        const offscreenMessages = [];
        let closeDocumentCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async (message) => {{ offscreenMessages.push(message); return {{ ok: true }}; }},
            getContexts: async () => [{{ contextType: 'OFFSCREEN_DOCUMENT' }}],
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          offscreen: {{
            closeDocument: async () => {{ closeDocumentCalls += 1; }}
          }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'Loose', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]) }}
        }};
        global.fetch = async function (url, options) {{
          if (String(url).includes('fast_rules.json')) {{
            return {{
              ok: true,
              json: async () => ({{
                defaults: {{ protect_root_loose_bookmarks: true, allow_new_folders_in_advise: true }},
                protected_paths: ['/收藏夹栏', '/其他收藏夹', '/移动收藏夹', '/工作区'],
                category_hints: {{}},
                folder_relocations: [],
                bookmark_relocations: []
              }})
            }};
          }}
          if (!options.signal) {{
            throw new Error('missing signal');
          }}
          planningFetchStarted = true;
          options.signal.addEventListener('abort', () => {{ planningSignalAborted = true; }}, {{ once: true }});
          return await new Promise((resolve, reject) => {{
            if (options.signal.aborted) {{
              const error = new Error('aborted by test');
              error.name = 'AbortError';
              reject(error);
              return;
            }}
            const timeoutId = setTimeout(() => reject(new Error('did not abort')), 250);
            options.signal.addEventListener('abort', () => {{
              clearTimeout(timeoutId);
              const error = new Error('aborted by test');
              error.name = 'AbortError';
              reject(error);
            }}, {{ once: true }});
          }});
        }};
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{
                resolve();
                return;
              }}
              if (Date.now() > deadline) {{
                reject(new Error('timed out waiting for condition'));
                return;
              }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        require(serviceWorkerPath);
        new Promise((resolve, reject) => {{
          listener({{ type: 'start-background-job', job_type: 'generate-ai-plan', payload: {{ options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }} }}, null, (response) => response && response.error ? reject(new Error(response.error)) : resolve(response));
        }}).then((response) => {{
          return waitFor(() => planningFetchStarted).then(() => response);
        }}).then((response) => {{
          return new Promise((resolve, reject) => {{
            listener({{ type: 'cancel-active-job' }}, null, (cancelResponse) => cancelResponse && cancelResponse.error ? reject(new Error(cancelResponse.error)) : resolve({{ response, cancelResponse }}));
          }});
        }}).then((pair) => {{
          return waitFor(() => storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status !== 'running').then(() => pair);
        }}).then((pair) => {{
          console.log(JSON.stringify({{
            startedStatus: pair.response.job.status,
            cancelResponse: pair.cancelResponse,
            finalStatus: storage.bookmarkAdvisorActiveJob.status,
            finalProgress: storage.bookmarkAdvisorActiveJob.progress,
            finalError: storage.bookmarkAdvisorActiveJob.error,
            planningSignalAborted,
            progressCleared: storage.bookmarkAdvisorProgress === null,
            offscreenCancelType: offscreenMessages[0] && offscreenMessages[0].type,
            closeDocumentCalls
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["startedStatus"], "running")
        self.assertEqual(result["cancelResponse"], {"cancelled": True})
        self.assertEqual(result["finalStatus"], "failed")
        self.assertEqual(result["finalProgress"], "Cancelled by user.")
        self.assertEqual(result["finalError"], "Cancelled by user.")
        self.assertEqual(result["planningSignalAborted"], True)
        self.assertEqual(result["progressCleared"], True)
        self.assertEqual(result["offscreenCancelType"], "offscreen-cancel")
        self.assertGreaterEqual(cast(int, result["closeDocumentCalls"]), 1)

    def test_startup_cleanup_fails_stale_running_job_on_load(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-stale', type: 'generate-ai-plan', status: 'running', started_at: new Date().toISOString(), updated_at: 'not-a-date' }} }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('startup cleanup should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          console.log(JSON.stringify({{
            status: storage.bookmarkAdvisorActiveJob.status,
            progress: storage.bookmarkAdvisorActiveJob.progress,
            error: storage.bookmarkAdvisorActiveJob.error,
            startedAt: storage.bookmarkAdvisorActiveJob.started_at,
            finishedAt: storage.bookmarkAdvisorActiveJob.finished_at
          }}));
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["progress"], "Service worker restarted. Background job was interrupted.")
        self.assertEqual(result["error"], "Service worker restarted. Background job was interrupted.")
        self.assertTrue(str(result["startedAt"]))
        self.assertTrue(str(result["finishedAt"]))

    def test_startup_cleanup_fails_fresh_non_llm_running_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const staleStartedAt = new Date(Date.now() - 120000).toISOString();
        const freshUpdatedAt = new Date().toISOString();
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-fresh', type: 'generate-ai-plan', status: 'running', started_at: staleStartedAt, updated_at: freshUpdatedAt }} }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('startup cleanup should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          console.log(JSON.stringify({{
            status: storage.bookmarkAdvisorActiveJob.status,
            progress: storage.bookmarkAdvisorActiveJob.progress,
            error: storage.bookmarkAdvisorActiveJob.error,
            startedAt: storage.bookmarkAdvisorActiveJob.started_at,
            updatedAt: storage.bookmarkAdvisorActiveJob.updated_at
          }}));
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result.get("progress"), "Service worker restarted. Background job was interrupted.")
        self.assertEqual(result.get("error"), "Service worker restarted. Background job was interrupted.")
        self.assertTrue(str(result["startedAt"]))
        self.assertTrue(str(result["updatedAt"]))

    def test_alarm_tick_fails_orphan_job_that_exceeded_stale_threshold(self):
        # P2-#8:alarm 心跳应驱动孤儿任务 stale 回收。
        # 场景:原 SW 死亡(owner_run_id 不匹配),任务 updated_at 超过 stale 阈值,
        # popup 已关闭。alarm 触发时应 failJob,而非永远卡在 running。
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const staleUpdatedAt = new Date(Date.now() - (35 * 60 * 1000)).toISOString();
        const storage = {{ bookmarkAdvisorActiveJob: {{
          id: 'job-orphan', type: 'generate-ai-plan', status: 'running',
          owner_run_id: 'sw-dead-instance-123',
          started_at: staleUpdatedAt, updated_at: staleUpdatedAt
        }} }};
        let alarmListener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: (cb) => {{ alarmListener = cb; }} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('alarm tick should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        (async () => {{
          // 等启动清理完成
          await new Promise((resolve) => setTimeout(resolve, 30));
          // 重置为 running 孤儿状态(启动清理可能已处理,重新设置以测试 alarm 路径)
          storage.bookmarkAdvisorActiveJob = {{
            id: 'job-orphan', type: 'generate-ai-plan', status: 'running',
            owner_run_id: 'sw-dead-instance-123',
            started_at: staleUpdatedAt, updated_at: staleUpdatedAt
          }};
          // 手动触发 alarm 回调,模拟 chrome.alarms 唤醒。
          // 注意:onAlarm 回调内部用 void (async()=>...)() 启动异步 IIFE,不返回 Promise,
          // 所以这里触发后需轮询等待 failJob 异步完成。
          if (alarmListener) {{
            alarmListener({{ name: 'bookmarkAdvisorJobKeepalive' }});
          }}
          // 轮询等待 status 变为 failed(failJob 是异步写入 storage)
          const deadline = Date.now() + 1000;
          while (Date.now() < deadline && storage.bookmarkAdvisorActiveJob.status === 'running') {{
            await new Promise((resolve) => setTimeout(resolve, 10));
          }}
          console.log(JSON.stringify({{
            status: storage.bookmarkAdvisorActiveJob.status,
            error: storage.bookmarkAdvisorActiveJob.error
          }}));
        }})().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "failed", "alarm tick must fail stale orphan job")
        # 错误信息应反映 stale 回收
        error = str(result.get("error", ""))
        self.assertTrue("stale" in error.lower() or "stopped responding" in error.lower(),
                        f"error should mention stale: {error}")

    def test_startup_cleanup_fails_fresh_llm_running_job_when_offscreen_ping_fails(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-llm', type: 'generate-ai-plan', status: 'running', stage: 'llm', started_at: new Date().toISOString(), updated_at: new Date().toISOString(), progress: 'Calling LLM via offscreen document...' }} }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async () => {{ throw new Error('offscreen missing'); }},
            onMessage: {{ addListener: () => {{}} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          console.log(JSON.stringify({{
            status: storage.bookmarkAdvisorActiveJob.status,
            progress: storage.bookmarkAdvisorActiveJob.progress,
            error: storage.bookmarkAdvisorActiveJob.error,
            finishedAt: storage.bookmarkAdvisorActiveJob.finished_at
          }}));
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["progress"], "offscreen missing")
        self.assertEqual(result["error"], "offscreen missing")
        self.assertTrue(str(result["finishedAt"]))

    def test_get_active_job_consumes_late_persisted_offscreen_result(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-late', type: 'generate-ai-plan', status: 'running', started_at: new Date().toISOString(), updated_at: new Date().toISOString(), stage: 'llm' }} }};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async () => ({{ ok: true, busy: true, jobId: 'job-late' }}),
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('late offscreen recovery should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          storage.bookmarkAdvisorOffscreenResult = {{
            jobId: 'job-late',
            ok: true,
            result: {{ reviewed_plan: {{ actions: [{{ action_type: 'move_bookmark' }}] }} }},
            timestamp: Date.now()
          }};
          listener({{ type: 'get-active-job' }}, null, (response) => {{
            console.log(JSON.stringify({{
              status: response.job.status,
              progress: response.job.progress,
              savedActionType: storage.bookmarkAdvisorLastPlan.plan.actions[0].action_type,
              resultCleared: !storage.bookmarkAdvisorOffscreenResult
            }}));
          }});
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["progress"], "Restored from offscreen after popup wake.")
        self.assertEqual(result["savedActionType"], "move_bookmark")
        self.assertEqual(result["resultCleared"], True)

    def test_get_active_job_keeps_running_llm_job_when_offscreen_ping_matches_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-llm-popup', type: 'generate-ai-plan', status: 'running', stage: 'llm', started_at: new Date().toISOString(), updated_at: new Date().toISOString(), progress: 'Calling LLM via offscreen document...' }} }};
        let listener = null;
        const sentMessages = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            sendMessage: async (message) => {{ sentMessages.push(message); return {{ ok: true, busy: true, jobId: 'job-llm-popup' }}; }},
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('popup lookup should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          listener({{ type: 'get-active-job' }}, null, (response) => {{
            console.log(JSON.stringify({{
              status: response.job.status,
              stage: response.job.stage,
              storedStatus: storage.bookmarkAdvisorActiveJob.status,
              pingType: sentMessages[0] && sentMessages[0].type,
              pingCount: sentMessages.length
            }}));
          }});
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "running")
        self.assertEqual(result["stage"], "llm")
        self.assertEqual(result["storedStatus"], "running")
        self.assertEqual(result["pingType"], "offscreen-ping")
        self.assertEqual(result["pingCount"], 2)

    def test_get_active_job_clears_matching_persisted_result_for_non_running_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-failed', type: 'generate-ai-plan', status: 'failed', started_at: new Date().toISOString(), updated_at: new Date().toISOString(), progress: 'Already failed', error: 'Already failed' }} }};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('non-running recovery should not touch bookmarks'); }} }}
        }};
        require(serviceWorkerPath);
        setTimeout(() => {{
          storage.bookmarkAdvisorOffscreenResult = {{
            jobId: 'job-failed',
            ok: true,
            result: {{ reviewed_plan: {{ actions: [{{ action_type: 'move_bookmark' }}] }} }},
            timestamp: Date.now()
          }};
          listener({{ type: 'get-active-job' }}, null, (response) => {{
            console.log(JSON.stringify({{
              status: response.job.status,
              progress: response.job.progress,
              resultCleared: !storage.bookmarkAdvisorOffscreenResult,
              lastPlanSaved: !!storage.bookmarkAdvisorLastPlan
            }}));
          }});
        }}, 25);
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["progress"], "Already failed")
        self.assertEqual(result["resultCleared"], True)
        self.assertEqual(result["lastPlanSaved"], False)

    def test_cancel_requested_stops_reviewed_plan_before_remaining_actions(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let firstMovePending = true;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '10': [{{ id: '10', title: 'Example 1', url: 'https://example.com', parentId: '1' }}],
              '11': [{{ id: '11', title: 'Example 2', url: 'https://example.com', parentId: '1' }}],
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example 1', url: 'https://example.com' }}, {{ id: '11', title: 'Example 2', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (firstMovePending) {{
                firstMovePending = false;
                setTimeout(() => {{ if (callback) callback(); }}, 30);
                return;
              }}
              if (callback) callback();
            }}
          }}
        }};
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{
                resolve();
                return;
              }}
              if (Date.now() > deadline) {{
                reject(new Error('timed out waiting for condition'));
                return;
              }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        require(serviceWorkerPath);
        const startPromise = new Promise((resolve, reject) => {{
          listener({{ type: 'start-background-job', job_type: 'apply-reviewed-plan', payload: {{ plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move one',
            confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'Example 1', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}, {{
            action_id: 'a-2',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move two',
            confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'Example 2', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}] }} }} }}, null, (response) => response && response.error ? reject(new Error(response.error)) : resolve(response));
        }});
        waitFor(() => moveCalls.length === 1).then(() => {{
          return new Promise((resolve, reject) => {{
            listener({{ type: 'cancel-active-job' }}, null, (cancelResponse) => cancelResponse && cancelResponse.error ? reject(new Error(cancelResponse.error)) : resolve(cancelResponse));
          }});
        }}).then((cancelResponse) => {{
          return startPromise.then((response) => ({{ response, cancelResponse }}));
        }}).then((pair) => {{
          return waitFor(() => storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status !== 'running')
            .then(() => pair);
        }}).then((pair) => {{
          console.log(JSON.stringify({{
            responseStatus: pair.response.job.status,
            cancelResponse: pair.cancelResponse,
            finalStatus: storage.bookmarkAdvisorActiveJob.status,
            finalProgress: storage.bookmarkAdvisorActiveJob.progress,
            finalError: storage.bookmarkAdvisorActiveJob.error,
            cancellationRequestedAt: storage.bookmarkAdvisorActiveJob.cancellation_requested_at,
            moveCalls
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["responseStatus"], "running")
        self.assertEqual(result["cancelResponse"], {"cancelled": True})
        self.assertEqual(result["finalStatus"], "failed")
        self.assertEqual(result["finalProgress"], "Cancelled by user.")
        self.assertEqual(result["finalError"], "Cancelled by user.")
        self.assertTrue(str(result["cancellationRequestedAt"]))
        self.assertEqual(len(cast(list[object], result["moveCalls"])), 1)

    def test_undo_is_rejected_while_apply_job_is_running(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let firstMovePending = true;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '10': [{{ id: '10', title: 'Example 1', url: 'https://example.com', parentId: '1' }}],
              '11': [{{ id: '11', title: 'Example 2', url: 'https://example.org', parentId: '1' }}],
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '10', title: 'Example 1', url: 'https://example.com' }},
              {{ id: '11', title: 'Example 2', url: 'https://example.org' }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (firstMovePending) {{
                firstMovePending = false;
                setTimeout(() => {{ if (callback) callback(); }}, 30);
                return;
              }}
              if (callback) callback();
            }}
          }}
        }};
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{ resolve(); return; }}
              if (Date.now() > deadline) {{ reject(new Error('timed out waiting for condition')); return; }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        require(serviceWorkerPath);
        const startPromise = new Promise((resolve, reject) => {{
          listener({{ type: 'start-background-job', job_type: 'apply-reviewed-plan', payload: {{ plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move one',
            confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'Example 1', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}, {{
            action_id: 'a-2',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move two',
            confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'Example 2', url: 'https://example.org', normalized_url: 'https://example.org/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}] }} }} }}, null, (response) => response && response.error ? reject(new Error(response.error)) : resolve(response));
        }});
        waitFor(() => moveCalls.length === 1).then(() => new Promise((resolve) => {{
          listener({{ type: 'undo-last-execution' }}, null, (undoResponse) => resolve(undoResponse));
        }})).then((undoResponse) => {{
          return waitFor(() => storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status === 'succeeded')
            .then(() => startPromise.then((startResponse) => ({{ startResponse, undoResponse }})));
        }}).then((pair) => {{
          console.log(JSON.stringify({{
            startStatus: pair.startResponse.job.status,
            undoError: pair.undoResponse.error,
            finalStatus: storage.bookmarkAdvisorActiveJob.status,
            moveCalls: moveCalls.length
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["startStatus"], "running")
        self.assertIn("already running", str(result["undoError"]))
        self.assertEqual(result["finalStatus"], "succeeded")
        self.assertEqual(result["moveCalls"], 2)

    def test_apply_background_job_ack_returns_before_execution_completion(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveFinished = false;
        let responseSent = false;
        let responseBeforeMoveFinished = false;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '10': [{{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }}],
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (_id, _opts, callback) => {{
              setTimeout(() => {{
                responseBeforeMoveFinished = responseSent;
                moveFinished = true;
                if (callback) callback();
              }}, 30);
            }}
          }}
        }};
        require(serviceWorkerPath);
        const responsePromise = new Promise((resolve, reject) => {{
          listener({{ type: 'start-background-job', job_type: 'apply-reviewed-plan', payload: {{ plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move asynchronously',
            confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}] }} }} }}, null, (response) => {{
            responseSent = true;
            if (response && response.error) reject(new Error(response.error));
            else resolve(response);
          }});
        }});
        setTimeout(() => {{
          if (responseSent && !moveFinished) responseBeforeMoveFinished = true;
        }}, 5);
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{ resolve(); return; }}
              if (Date.now() > deadline) {{ reject(new Error('timed out waiting for condition')); return; }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        responsePromise.then((response) => {{
          const ackStatus = response.job.status;
          const ackBeforeMoveFinished = !moveFinished;
          return waitFor(() => storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status === 'succeeded')
            .then(() => ({{
              ackStatus,
              ackBeforeMoveFinished,
              activeJob: storage.bookmarkAdvisorActiveJob
            }}));
        }}).then((result) => {{
          console.log(JSON.stringify({{
            responseStatus: result.ackStatus,
            resultSucceeded: result.activeJob.result_summary.succeeded_count,
            moveFinished,
            responseBeforeMoveFinished,
            ackBeforeMoveFinished: result.ackBeforeMoveFinished,
            activeJobStatus: result.activeJob.status,
            progressMessage: storage.bookmarkAdvisorProgress.message
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["responseStatus"], "running")
        self.assertEqual(result["resultSucceeded"], 1)
        self.assertEqual(result["moveFinished"], True)
        self.assertEqual(result["responseBeforeMoveFinished"], True)
        self.assertEqual(result["ackBeforeMoveFinished"], True)
        self.assertEqual(result["activeJobStatus"], "succeeded")
        self.assertEqual(result["progressMessage"], "Execution report saved for popup restore.")

    def test_background_job_ack_waits_for_initial_storage_before_executor(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        let listener = null;
        let completeFirstSave;
        let executorStarted = false;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (_value, callback) => {{ completeFirstSave ??= callback; }},
            get: (_key, callback) => callback({{}}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ executorStarted = true; }} }}
        }};
        global.fetch = async () => {{ throw new Error('should not fetch before ack'); }};
        require(serviceWorkerPath);
        let response = null;
        const returnValue = listener({{ type: 'start-background-job', job_type: 'generate-ai-plan', payload: {{ options: {{}} }} }}, null, (value) => {{ response = value; }});
        setImmediate(async () => {{
          const earlyResponse = !!response;
          const earlyExecution = executorStarted;
          completeFirstSave();
          await new Promise(resolve => setImmediate(resolve));
          console.log(JSON.stringify({{
            returnedAsync: returnValue === true,
            earlyResponse,
            earlyExecution,
            hasResponse: !!response,
            jobStatus: response && response.job && response.job.status
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["returnedAsync"], True)
        self.assertEqual(result["earlyResponse"], False)
        self.assertEqual(result["earlyExecution"], False)
        self.assertEqual(result["hasResponse"], True)
        self.assertEqual(result["jobStatus"], "running")

    def test_background_job_rejects_existing_running_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-existing', type: 'generate-ai-plan', status: 'running', updated_at: new Date().toISOString() }} }};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('should not execute while locked'); }} }}
        }};
        global.fetch = async () => {{ throw new Error('should not fetch while locked'); }};
        require(serviceWorkerPath);
        listener({{ type: 'start-background-job', job_type: 'apply-reviewed-plan', payload: {{ plan: {{ actions: [] }} }} }}, null, (response) => {{
          console.log(JSON.stringify({{ error: response.error }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertIn("already running", str(result["error"]))

    def test_concurrent_background_jobs_only_start_one_executor(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let getTreeCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => setTimeout(() => callback({{ [key]: storage[key] }}), 10),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => {{ getTreeCalls += 1; callback([{{ id: '0', title: '', children: [] }}]); }} }}
        }};
        global.fetch = async () => {{
          return {{ ok: true, text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify({{ summary: {{ overview: 'ok' }}, activations: [] }}) }}] }}) }};
        }};
        require(serviceWorkerPath);
        function start() {{
          return new Promise((resolve) => {{
            listener({{ type: 'start-background-job', job_type: 'generate-ai-plan', payload: {{ options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }} }}, null, resolve);
          }});
        }}
        Promise.all([start(), start()]).then((responses) => {{
          setTimeout(() => {{
            console.log(JSON.stringify({{
              started: responses.filter((item) => item && item.job).length,
              rejected: responses.filter((item) => item && item.error).length,
              getTreeCalls
            }}));
          }}, 50);
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["started"], 1)
        self.assertEqual(result["rejected"], 1)

    def test_late_ai_progress_does_not_overwrite_finished_background_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{
              const job = value.bookmarkAdvisorActiveJob;
              const delay = job && job.status === 'running' && String(job.progress || '').includes('Parsing and linting') ? 50 : 0;
              setTimeout(() => {{ Object.assign(storage, value); if (callback) callback(); }}, delay);
            }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [] }}] }}]) }}
        }};
        global.fetch = async () => {{
          return {{ ok: true, text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify({{ summary: {{ overview: 'ok' }}, activations: [] }}) }}] }}) }};
        }};
        require(serviceWorkerPath);
        listener({{ type: 'start-background-job', job_type: 'generate-ai-plan', payload: {{ options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }} }}, null, (response) => {{
          setTimeout(() => {{
            console.log(JSON.stringify({{
              started: !!response.job,
              finalStatus: storage.bookmarkAdvisorActiveJob.status,
              finalProgress: storage.bookmarkAdvisorActiveJob.progress
            }}));
          }}, 100);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["started"], True)
        self.assertEqual(result["finalStatus"], "succeeded")

    def test_direct_mutating_message_respects_active_background_job(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{ bookmarkAdvisorActiveJob: {{ id: 'job-existing', type: 'generate-ai-plan', status: 'running', updated_at: new Date().toISOString() }} }};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: () => {{ throw new Error('should not execute while locked'); }} }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ error: response.failures[0].error }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertIn("already running", str(result["error"]))

    def test_proposed_actions_are_not_executed(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            move: () => {{ moveCalls += 1; throw new Error('proposed should not move'); }},
            getTree: (callback) => callback([])
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'proposed',
          reason: 'draft',
          confidence: 0.3,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
          to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["moveCalls"], 0)

    def test_locator_id_metadata_mismatch_fails_closed(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let removeCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback([{{ id, title: 'Different', url: 'https://other.example/', parentId: '1' }}]),
            remove: () => {{ removeCalls += 1; }},
            getTree: (callback) => callback([{{ id: '0', title: '', children: [] }}])
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ failures: response.failures.length, error: response.failures[0].error, removeCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["removeCalls"], 0)
        self.assertIn("did not match", str(result["error"]))

    def test_stale_bookmark_id_can_fall_back_to_unique_locator_match(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(id === '1' ? [{{ id: '1', title: '收藏夹栏', children: [] }}] : id === '99' ? [{{ id: '99', title: 'Example', url: 'https://example.com', parentId: '1' }}] : []),
            search: (_query, callback) => callback([{{ id: '99', title: 'Example', url: 'https://example.com', parentId: '1' }}]),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '99', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'q1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["moveCalls"], [{"id": "99", "parentId": "q1"}])
    def test_policy_blocks_action_outside_focus_path(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            getTree: (callback) => callback([{{ id: '0', title: '', children: [] }}])
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏/AI', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'move it',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
          from_path: '/收藏夹栏',
          to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            failures: response.failures.length,
            error: response.failures[0].error
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["failures"], 1)
        self.assertIn("outside focus scope", str(result["error"]))

    def test_policy_blocks_forged_bookmark_from_path_outside_actual_focus(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '3' }},
          '3': {{ id: '3', title: 'Personal', parentId: '1' }},
          '2': {{ id: '2', title: 'AI', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'AI', children: [] }},
              {{ id: '3', title: 'Personal', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏/AI', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'move it',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/' }},
          from_path: '/收藏夹栏/AI',
          to_path: '/收藏夹栏/AI/Tools'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            error: response.failures[0].error,
            moveCalls
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertIn("move_bookmark source /收藏夹栏/Personal is outside focus scope", str(result["error"]))
        self.assertEqual(result["moveCalls"], [])

    def test_policy_allows_action_within_focus_path(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '2' }},
          '2': {{ id: '2', title: 'AI', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'AI', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏/AI', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'move it',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏/AI' }},
          from_path: '/收藏夹栏/AI',
          to_path: '/收藏夹栏/AI/Tools'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(len(cast(list[object], result["moveCalls"])), 1)

    def test_policy_allows_all_when_focus_path_is_empty(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'move it',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
          from_path: '/收藏夹栏',
          to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(len(cast(list[object], result["moveCalls"])), 1)

    def test_remove_duplicate_moves_to_quarantine_not_delete(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let removeCalls = 0;
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ removeCalls += 1; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'q1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
        }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/' }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, removeCalls, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["removeCalls"], 0)
        self.assertEqual(result["moveCalls"], [{"id": "10", "parentId": "q1"}])

    def test_remove_duplicate_quarantine_resolves_english_locale_root(self):
        # 回归测试:之前硬编码 /收藏夹栏/_Quarantine,在英文 Edge(Favorites bar)
        # 或 Chrome(Bookmarks bar)上会抛 "Could not resolve root folder"。
        # 现在应动态解析根节点名,无 focusPath 时也能正常 quarantine。
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let createCalls = [];
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }},
          '1': {{ id: '1', title: 'Favorites bar', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: 'Favorites bar', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => {{ createCalls.push({{ title: opts.title, parentId: opts.parentId }}); callback({{ id: 'q1', title: opts.title, parentId: opts.parentId }}); }},
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        // 注意:无 focusPath —— 必须动态解析根节点名,而非依赖硬编码 /收藏夹栏
        listener({{ type: 'apply-reviewed-plan', focusPath: '', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/' }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, createCalls, moveCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1, "should quarantine successfully on non-Chinese locale root")
        self.assertEqual(result["failures"], 0)
        # quarantine 文件夹应被创建,parent 应为根节点 '1'(Favorites bar)
        create_calls = cast(list[dict[str, object]], result["createCalls"])
        self.assertTrue(any(c.get("title") == "_Quarantine" for c in create_calls))
        self.assertEqual(result["moveCalls"], [{"id": "10", "parentId": "q1"}])

    def test_remove_duplicate_outside_focus_path_is_blocked(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let createCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(id === '10' ? [{{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }}] : id === '1' ? [{{ id: '1', title: '收藏夹栏', parentId: '0' }}] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => {{ createCalls += 1; callback({{ id: 'q1', title: opts.title, parentId: opts.parentId }}); }},
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏/AI', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/' }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{ succeeded: response.succeeded.length, failures: response.failures.length, error: response.failures[0].error, moveCalls, createCalls }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertIn("outside focus scope", str(result["error"]))
        self.assertEqual(result["moveCalls"], [])
        self.assertEqual(result["createCalls"], 0)

    def test_remove_duplicate_forged_from_path_uses_actual_source_scope(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        let createCalls = 0;
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '3' }},
          '3': {{ id: '3', title: 'Personal', parentId: '1' }},
          '2': {{ id: '2', title: 'AI', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'AI', children: [] }},
              {{ id: '3', title: 'Personal', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => {{ createCalls += 1; callback({{ id: 'q1', title: opts.title, parentId: opts.parentId }}); }},
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', focusPath: '/收藏夹栏/AI', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'remove_duplicate',
          status: 'approved',
          reason: 'dedupe',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/' }},
          from_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            error: response.failures[0].error,
            moveCalls,
            createCalls
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertIn("remove_duplicate source /收藏夹栏/Personal is outside focus scope", str(result["error"]))
        self.assertEqual(result["moveCalls"], [])
        self.assertEqual(result["createCalls"], 0)

    def test_undo_log_records_before_state_for_move(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (_id, _opts, callback) => {{ if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'move it',
          confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
          from_path: '/收藏夹栏',
          to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          const undoLog = storage.bookmarkAdvisorUndoLog || [];
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            logLength: undoLog.length,
            beforeParentId: undoLog[0] && undoLog[0].before.parentId,
            undoType: undoLog[0] && undoLog[0].undo_action.type,
            undoParentId: undoLog[0] && undoLog[0].undo_action.parentId
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["logLength"], 1)
        self.assertEqual(result["beforeParentId"], "1")
        self.assertEqual(result["undoType"], "move")
        self.assertEqual(result["undoParentId"], "1")

    def test_undo_last_execution_reverses_move(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let undoMoveCalls = [];
        const nodes = {{
          '10': {{ id: '10', title: 'Example', url: 'https://example.com', parentId: '1' }},
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{ undoMoveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        new Promise((resolve) => {{
          listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'move_bookmark',
            status: 'approved',
            reason: 'move it',
            confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com', normalized_url: 'https://example.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏',
            to_path: '/收藏夹栏/AI'
          }}] }} }}, null, () => resolve());
        }}).then(() => new Promise((resolve) => {{
          listener({{ type: 'undo-last-execution' }}, null, (response) => resolve(response));
        }})).then((response) => {{
          console.log(JSON.stringify({{
            undone: response.undone,
            count: response.count,
            undoMoveCalls: undoMoveCalls.length,
            restoredTo: undoMoveCalls[1] && undoMoveCalls[1].parentId
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["undone"], True)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["undoMoveCalls"], 2)
        self.assertEqual(result["restoredTo"], "1")

    def test_create_folder_existing_path_does_not_record_delete_undo(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let createCalls = 0;
        let removeCalls = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'AI', children: [] }}] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (_opts, callback) => {{ createCalls += 1; callback({{ id: 'unexpected' }}); }},
            remove: (_id, callback) => {{ removeCalls += 1; if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'create_folder',
          status: 'approved',
          reason: 'already exists',
          confidence: 0.9,
          target_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            createCalls,
            removeCalls,
            undoLogLength: (storage.bookmarkAdvisorUndoLog || []).length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["createCalls"], 0)
        self.assertEqual(result["removeCalls"], 0)
        self.assertEqual(result["undoLogLength"], 0)

    def test_execution_reuses_folder_path_index_for_repeated_destination_resolution(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let getTreeCalls = 0;
        let createCalls = 0;
        const moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}],
              '2': [{{ id: '2', title: 'AI', parentId: '1' }}],
              '10': [{{ id: '10', title: 'A', url: 'https://a.example/', parentId: '1' }}],
              '11': [{{ id: '11', title: 'B', url: 'https://b.example/', parentId: '1' }}]
            }}[id] || []),
            getTree: (callback) => {{
              getTreeCalls += 1;
              callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
                {{ id: '2', title: 'AI', children: [] }},
                {{ id: '10', title: 'A', url: 'https://a.example/' }},
                {{ id: '11', title: 'B', url: 'https://b.example/' }}
              ] }}] }}]);
            }},
            getChildren: () => {{ throw new Error('folder index should avoid child refresh'); }},
            create: (_opts, callback) => {{ createCalls += 1; callback({{ id: 'unexpected' }}); }},
            move: (id, opts, callback) => {{ moveCalls.push({{ id, parentId: opts.parentId }}); if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'move A', confidence: 0.9,
          bookmark_locator: {{ id: '10', title: 'A', url: 'https://a.example/', normalized_url: 'https://a.example/', folder_path: '/收藏夹栏' }},
          from_path: '/收藏夹栏', to_path: '/收藏夹栏/AI'
        }}, {{
          action_id: 'a-2', action_type: 'move_bookmark', status: 'approved', reason: 'move B', confidence: 0.9,
          bookmark_locator: {{ id: '11', title: 'B', url: 'https://b.example/', normalized_url: 'https://b.example/', folder_path: '/收藏夹栏' }},
          from_path: '/收藏夹栏', to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            getTreeCalls,
            createCalls,
            moveCalls
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 2)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["getTreeCalls"], 1)
        self.assertEqual(result["createCalls"], 0)
        self.assertEqual(result["moveCalls"], [{"id": "10", "parentId": "2"}, {"id": "11", "parentId": "2"}])

    def test_create_folder_nested_records_only_created_folders_for_reverse_undo(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        const removed = [];
        const nodes = {{
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0', children: [] }}
        }};
        let nextId = 2;
        function childrenOf(parentId) {{
          return Object.values(nodes).filter((node) => node.parentId === parentId);
        }}
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ ...nodes['1'], children: childrenOf('1') }}] }}]),
            getChildren: (id, callback) => callback(childrenOf(id)),
            create: (opts, callback) => {{
              const id = `c${{nextId++}}`;
              nodes[id] = {{ id, title: opts.title, parentId: opts.parentId, children: [] }};
              callback(nodes[id]);
            }},
            remove: (id, callback) => {{ removed.push(id); delete nodes[id]; if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        new Promise((resolve) => {{
          listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'create_folder',
            status: 'approved',
            reason: 'create nested path',
            confidence: 0.9,
            target_path: '/收藏夹栏/New/Child'
          }}] }} }}, null, (response) => resolve(response));
        }}).then((response) => new Promise((resolve) => {{
          const undoLog = storage.bookmarkAdvisorUndoLog || [];
          listener({{ type: 'undo-last-execution' }}, null, (undoResponse) => resolve({{ response, undoLog, undoResponse }}));
        }})).then(({{ response, undoLog, undoResponse }}) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            undoLogLength: undoLog.length,
            undoIds: undoLog.map((entry) => entry.undo_action.id),
            undoTypes: undoLog.map((entry) => entry.undo_action.type),
            undoCount: undoResponse.count,
            removed
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["undoLogLength"], 2)
        self.assertEqual(result["undoIds"], ["c2", "c3"])
        self.assertEqual(result["undoTypes"], ["delete_folder", "delete_folder"])
        self.assertEqual(result["undoCount"], 2)
        self.assertEqual(result["removed"], ["c3", "c2"])

    def test_agreed_keep_for_review_executes_as_noop_report_entry(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let bookmarkMutations = 0;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            getTree: (callback) => callback([{{ id: '0', title: '', children: [] }}]),
            create: () => {{ bookmarkMutations += 1; throw new Error('noop should not mutate'); }},
            move: () => {{ bookmarkMutations += 1; throw new Error('noop should not mutate'); }},
            update: () => {{ bookmarkMutations += 1; throw new Error('noop should not mutate'); }},
            remove: () => {{ bookmarkMutations += 1; throw new Error('noop should not mutate'); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'keep_for_review',
          status: 'approved',
          reason: 'reviewed and intentionally left unchanged',
          confidence: 0.3,
          bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com' }},
          details: {{ review_agreed: true }}
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            actionType: response.succeeded[0] && response.succeeded[0].actionType,
            bookmarkMutations,
            undoLogLength: (storage.bookmarkAdvisorUndoLog || []).length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["actionType"], "keep_for_review")
        self.assertEqual(result["bookmarkMutations"], 0)
        self.assertEqual(result["undoLogLength"], 0)

    def test_delete_empty_folder_removes_only_empty_folder_and_records_undo(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        const removed = [];
        const created = [];
        const nodes = {{
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }},
          '20': {{ id: '20', title: 'Empty', parentId: '1' }}
        }};
        function childrenOf(parentId) {{
          return Object.values(nodes).filter((node) => node.parentId === parentId);
        }}
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getChildren: (id, callback) => callback(id === '20' ? [] : childrenOf(id)),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ ...nodes['1'], children: childrenOf('1') }}] }}]),
            create: (opts, callback) => {{
              const id = '30';
              nodes[id] = {{ id, title: opts.title, parentId: opts.parentId }};
              created.push({{ id, title: opts.title, parentId: opts.parentId }});
              callback(nodes[id]);
            }},
            remove: (id, callback) => {{ removed.push(id); delete nodes[id]; if (callback) callback(); }}
          }}
        }};
        require(serviceWorkerPath);
        new Promise((resolve) => {{
          listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
            action_id: 'a-1',
            action_type: 'delete_empty_folder',
            status: 'approved',
            reason: 'empty folder no longer needed',
            confidence: 0.9,
            folder_locator: {{ id: '20', name: 'Empty', path: '/收藏夹栏/Empty' }},
            from_path: '/收藏夹栏/Empty'
          }}] }} }}, null, (response) => resolve(response));
        }}).then((response) => new Promise((resolve) => {{
          const undoLog = storage.bookmarkAdvisorUndoLog || [];
          listener({{ type: 'undo-last-execution' }}, null, (undoResponse) => resolve({{ response, undoLog, undoResponse }}));
        }})).then(({{ response, undoLog, undoResponse }}) => {{
          const restored = Object.values(nodes).find((node) => node.parentId === '1' && node.title === 'Empty');
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            removed,
            created: created.length,
            undoType: undoLog[0] && undoLog[0].undo_action.type,
            undoPath: undoLog[0] && undoLog[0].undo_action.path,
            undoCount: undoResponse.count,
            restoredTitle: restored && restored.title
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["removed"], ["20"])
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["undoType"], "create_folder")
        self.assertEqual(result["undoPath"], "/收藏夹栏/Empty")
        self.assertEqual(result["undoCount"], 1)
        self.assertEqual(result["restoredTitle"], "Empty")

    def test_delete_empty_folder_does_not_record_undo_when_remove_fails(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let removeCalls = 0;
        const nodes = {{
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }},
          '20': {{ id: '20', title: 'Empty', parentId: '1' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback(nodes[id] ? [nodes[id]] : []),
            getChildren: (id, callback) => callback(id === '20' ? [] : [nodes['20']]),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '20', title: 'Empty', children: [] }}] }}] }}]),
            remove: (_id, _callback) => {{ removeCalls += 1; throw new Error('remove failed'); }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'delete_empty_folder',
          status: 'approved',
          reason: 'empty folder no longer needed',
          confidence: 0.9,
          folder_locator: {{ id: '20', name: 'Empty', path: '/收藏夹栏/Empty' }},
          from_path: '/收藏夹栏/Empty'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            removeCalls,
            undoLogLength: (storage.bookmarkAdvisorUndoLog || []).length,
            error: response.failures[0] && response.failures[0].error
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["removeCalls"], 1)
        self.assertEqual(result["undoLogLength"], 0)
        self.assertIn("remove failed", str(result["error"]))

    def test_delete_empty_folder_rejects_non_empty_folder(self):
        # P3-#9:现在用 chrome.bookmarks.remove 作为原子仲裁(消除 TOCTOU 窗口)。
        # mock 的 remove 对非空文件夹应失败(反映真实 chrome.bookmarks 行为),
        # 失败后再 getChildren 校验,给出明确的"非空"提示。
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let removeCalls = 0;
        const nodes = {{
          '1': {{ id: '1', title: '收藏夹栏', parentId: '0' }},
          '20': {{ id: '20', title: 'Not Empty', parentId: '1' }}
        }};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension',
            // remove 对非空文件夹(id='20')设置 lastError,模拟真实 chrome.bookmarks 行为
            lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => {{ global.chrome.runtime.lastError = null; callback(nodes[id] ? [nodes[id]] : []); }},
            getChildren: (id, callback) => {{ global.chrome.runtime.lastError = null; callback(id === '20' ? [{{ id: '30', title: 'Child', url: 'https://example.com' }}] : []); }},
            getTree: (callback) => {{ global.chrome.runtime.lastError = null; callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '20', title: 'Not Empty', children: [{{ id: '30', title: 'Child', url: 'https://example.com' }}] }}] }}] }}]); }},
            remove: (id, callback) => {{
              removeCalls += 1;
              // 真实 chrome.bookmarks.remove 对非空文件夹会失败
              if (id === '20') {{
                global.chrome.runtime.lastError = {{ message: 'Cannot remove non-empty folder' }};
              }} else {{
                global.chrome.runtime.lastError = null;
              }}
              if (callback) callback();
            }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'delete_empty_folder',
          status: 'approved',
          reason: 'try delete',
          confidence: 0.9,
          folder_locator: {{ id: '20', name: 'Not Empty', path: '/收藏夹栏/Not Empty' }},
          from_path: '/收藏夹栏/Not Empty'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            error: response.failures[0] && response.failures[0].error,
            removeCalls
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertIn("requires the folder to be empty", str(result["error"]))
        # remove 被调用一次(作为原子仲裁),但因非空失败
        self.assertEqual(result["removeCalls"], 1)

    def test_missing_bookmark_title_does_not_trigger_broad_search(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        const searchCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (_id, callback) => callback([]),
            search: (query, callback) => {{ searchCalls.push(query); callback([]); }},
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [] }}] }}])
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{ actions: [{{
          action_id: 'a-1',
          action_type: 'move_bookmark',
          status: 'approved',
          reason: 'missing locator title should not broaden search',
          confidence: 0.9,
          bookmark_locator: {{ id: 'missing', folder_path: '/收藏夹栏' }},
          to_path: '/收藏夹栏/AI'
        }}] }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            error: response.failures[0] && response.failures[0].error,
            searchCalls
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertIn("Could not resolve bookmark by locator", str(result["error"]))
        self.assertEqual(result["searchCalls"], [])

    def test_compat_generate_ai_plan_creates_real_background_job(self):
        """Compatibility path generate-ai-plan routes through startBackgroundJob lifecycle."""
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let jobIdsSeen = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension', lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{
              Object.assign(storage, value);
              if (value.bookmarkAdvisorActiveJob) {{
                jobIdsSeen.push(value.bookmarkAdvisorActiveJob.id);
              }}
              if (callback) callback();
            }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'Loose', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]) }}
        }};
        global.fetch = async function (url) {{
          if (String(url).startsWith('chrome-extension://')) return {{ ok: false, json: async () => ({{}}), text: async () => '' }};
          const payload = {{ summary: {{ overview: 'compat bg job' }}, activations: [{{ op: 'move_bookmark', node_id: '10', target: '/收藏夹栏/AI', duplicate_of_id: '', confidence: 0.91, reason: 'test' }}] }};
          return {{ ok: true, text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify(payload) }}] }}) }};
        }};
        require(serviceWorkerPath);
        new Promise((resolve, reject) => {{
          listener({{ type: 'generate-ai-plan', options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }}, null, (response) => {{
            if (response && response.error) reject(new Error(response.error));
            else resolve(response);
          }});
        }}).then((response) => {{
          const activeJob = storage.bookmarkAdvisorActiveJob;
          console.log(JSON.stringify({{
            responseActionType: response.reviewed_plan.actions[0].action_type,
            activeJobStatus: activeJob && activeJob.status,
            activeJobType: activeJob && activeJob.type,
            jobIdStartsWithJob: activeJob && activeJob.id && activeJob.id.startsWith('job-'),
            noFakeJobId: !jobIdsSeen.some((id) => id.startsWith('direct-')),
            savedPlanActionType: storage.bookmarkAdvisorLastPlan.plan.actions[0].action_type,
            progressMessage: storage.bookmarkAdvisorProgress.message
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["responseActionType"], "move_bookmark")
        self.assertEqual(result["activeJobStatus"], "succeeded")
        self.assertEqual(result["activeJobType"], "generate-ai-plan")
        self.assertEqual(result["jobIdStartsWithJob"], True)
        self.assertEqual(result["noFakeJobId"], True)
        self.assertEqual(result["savedPlanActionType"], "move_bookmark")
        self.assertEqual(result["progressMessage"], "AI plan generated and saved for popup restore.")

    def test_compat_revise_ai_plan_creates_real_background_job(self):
        """Compatibility path revise-ai-plan routes through startBackgroundJob lifecycle."""
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let jobIdsSeen = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension', lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{
              Object.assign(storage, value);
              if (value.bookmarkAdvisorActiveJob) {{
                jobIdsSeen.push(value.bookmarkAdvisorActiveJob.id);
              }}
              if (callback) callback();
            }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '2', title: 'Loose', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}] }}]) }}
        }};
        global.fetch = async function (url) {{
          if (String(url).startsWith('chrome-extension://')) return {{ ok: false, json: async () => ({{}}), text: async () => '' }};
          const payload = {{ summary: {{ overview: 'revised plan' }}, activations: [{{ op: 'move_bookmark', node_id: '10', target: '/收藏夹栏/Revised', duplicate_of_id: '', confidence: 0.95, reason: 'revised' }}] }};
          return {{ ok: true, text: async () => JSON.stringify({{ choices: [{{ text: JSON.stringify(payload) }}] }}) }};
        }};
        require(serviceWorkerPath);
        const existingPlan = {{
          actions: [{{ action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'old', confidence: 0.5, bookmark_locator: {{ id: '10', title: 'Example', url: 'https://example.com' }}, from_path: '/收藏夹栏/Loose', to_path: '/收藏夹栏/Old' }}]
        }};
        new Promise((resolve, reject) => {{
          listener({{ type: 'revise-ai-plan', plan: existingPlan, options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model', userInstruction: 'Reorganize into better folders' }} }}, null, (response) => {{
            if (response && response.error) reject(new Error(response.error));
            else resolve(response);
          }});
        }}).then((response) => {{
          const activeJob = storage.bookmarkAdvisorActiveJob;
          console.log(JSON.stringify({{
            responseActionType: response.reviewed_plan.actions[0].action_type,
            responseTarget: response.reviewed_plan.actions[0].destination_path,
            activeJobStatus: activeJob && activeJob.status,
            activeJobType: activeJob && activeJob.type,
            jobIdStartsWithJob: activeJob && activeJob.id && activeJob.id.startsWith('job-'),
            noFakeJobId: !jobIdsSeen.some((id) => id.startsWith('direct-')),
            savedPlanTarget: storage.bookmarkAdvisorLastPlan.plan.actions[0].destination_path
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["responseActionType"], "move_bookmark")
        self.assertEqual(result["activeJobStatus"], "succeeded")
        self.assertEqual(result["activeJobType"], "revise-ai-plan")
        self.assertEqual(result["jobIdStartsWithJob"], True)
        self.assertEqual(result["noFakeJobId"], True)

    def _run_offscreen_notify_failure_test(self, mode: str) -> dict[str, object]:
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const offscreenPath = {json.dumps(str(_REPO_ROOT / 'extension' / 'offscreen.js'))};
        const storage = {{}};
        let listener = null;
        const sentTypes = [];
        console.log = () => {{}};
        console.warn = () => {{}};
        console.error = () => {{}};
        global.chrome = {{
          runtime: {{
            sendMessage: async (message) => {{
              sentTypes.push(message.type);
              if (message.type === 'offscreen-result') {{
                throw new Error('sw unavailable');
              }}
              return {{ ok: true }};
            }},
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }}
        }};
        global.BookmarkAdvisorAI = {{
          generateReviewedPlan: async () => ({{ reviewed_plan: {{ actions: [{{ action_type: 'move_bookmark' }}] }} }}),
          reviseReviewedPlan: async () => ({{ reviewed_plan: {{ actions: [{{ action_type: 'move_bookmark' }}] }} }})
        }};
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{ resolve(); return; }}
              if (Date.now() > deadline) {{ reject(new Error('timed out')); return; }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        require(offscreenPath);
        listener({{ type: 'offscreen-llm', jobId: 'job-offscreen', mode: {json.dumps(mode)}, payload: {{ options: {{}} }} }}, null, () => {{}});
        waitFor(() => storage.bookmarkAdvisorOffscreenResult && storage.bookmarkAdvisorOffscreenResult.ok === true).then(() => {{
          process.stdout.write(JSON.stringify({{
            stored: storage.bookmarkAdvisorOffscreenResult,
            sentTypes
          }}));
        }}).catch((error) => {{
          process.stderr.write(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        return cast(dict[str, object], self._node_script(script))

    def test_offscreen_generate_keeps_success_when_result_notify_fails(self):
        result = self._run_offscreen_notify_failure_test('generate')
        stored = cast(dict[str, object], result["stored"])
        stored_result = cast(dict[str, object], stored["result"])
        reviewed_plan = cast(dict[str, object], stored_result["reviewed_plan"])
        actions = cast(list[object], reviewed_plan["actions"])
        first_action = cast(dict[str, object], actions[0])
        self.assertEqual(stored["ok"], True)
        self.assertEqual(first_action["action_type"], "move_bookmark")
        self.assertIn("offscreen-result", cast(list[str], result["sentTypes"]))

    def test_offscreen_revise_keeps_success_when_result_notify_fails(self):
        result = self._run_offscreen_notify_failure_test('revise')
        stored = cast(dict[str, object], result["stored"])
        stored_result = cast(dict[str, object], stored["result"])
        reviewed_plan = cast(dict[str, object], stored_result["reviewed_plan"])
        actions = cast(list[object], reviewed_plan["actions"])
        first_action = cast(dict[str, object], actions[0])
        self.assertEqual(stored["ok"], True)
        self.assertEqual(first_action["action_type"], "move_bookmark")
        self.assertIn("offscreen-result", cast(list[str], result["sentTypes"]))

    def test_compat_generate_ai_plan_can_be_cancelled(self):
        """Compatibility path generate-ai-plan job is cancellable via cancel-active-job."""
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let planningFetchStarted = false;
        let planningSignalAborted = false;
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension', lastError: null,
            getURL: (file) => `chrome-extension://test/${{file}}`,
            onMessage: {{ addListener: (callback) => {{ listener = callback; }} }}
          }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (key, callback) => {{ delete storage[key]; if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [{{ id: '10', title: 'Example', url: 'https://example.com' }}] }}] }}]) }}
        }};
        global.fetch = async function (url, options) {{
          if (!options.signal) throw new Error('missing signal');
          planningFetchStarted = true;
          options.signal.addEventListener('abort', () => {{ planningSignalAborted = true; }}, {{ once: true }});
          return await new Promise((resolve, reject) => {{
            if (options.signal.aborted) {{
              const error = new Error('aborted');
              error.name = 'AbortError';
              reject(error);
              return;
            }}
            const timeoutId = setTimeout(() => reject(new Error('did not abort')), 250);
            options.signal.addEventListener('abort', () => {{
              clearTimeout(timeoutId);
              const error = new Error('aborted');
              error.name = 'AbortError';
              reject(error);
            }}, {{ once: true }});
          }});
        }};
        function waitFor(predicate, deadlineMs = 1000) {{
          const deadline = Date.now() + deadlineMs;
          return new Promise((resolve, reject) => {{
            function tick() {{
              if (predicate()) {{ resolve(); return; }}
              if (Date.now() > deadline) {{ reject(new Error('timed out')); return; }}
              setTimeout(tick, 5);
            }}
            tick();
          }});
        }}
        require(serviceWorkerPath);
        new Promise((resolve, reject) => {{
          listener({{ type: 'generate-ai-plan', options: {{ apiKey: 'test-key', apiBaseUrl: 'https://api.example.com/v1/completions', apiStyle: 'completions', model: 'test-model' }} }}, null, (response) => {{
            resolve(response);
          }});
        }}).catch(() => {{}});  // response will be sent before cancel completes
        // Wait for the fetch to start, then cancel
        waitFor(() => planningFetchStarted).then(() => {{
          return new Promise((resolve, reject) => {{
            listener({{ type: 'cancel-active-job' }}, null, (cancelResponse) => {{
              resolve(cancelResponse);
            }});
          }});
        }}).then((cancelResponse) => {{
          return waitFor(() => storage.bookmarkAdvisorActiveJob && storage.bookmarkAdvisorActiveJob.status !== 'running').then(() => cancelResponse);
        }}).then((cancelResponse) => {{
          console.log(JSON.stringify({{
            cancelResponse,
            finalStatus: storage.bookmarkAdvisorActiveJob.status,
            finalProgress: storage.bookmarkAdvisorActiveJob.progress,
            planningSignalAborted
          }}));
        }}).catch((error) => {{
          console.error(error && error.stack ? error.stack : String(error));
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["cancelResponse"], {"cancelled": True})
        self.assertEqual(result["finalStatus"], "failed")
        self.assertEqual(result["finalProgress"], "Cancelled by user.")
        self.assertEqual(result["planningSignalAborted"], True)


    def test_stop_on_failure_true_stops_after_first_failure(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}],
              '2': [{{ id: '2', title: 'X', parentId: '1' }}],
              '10': [{{ id: '10', title: 'A', url: 'https://a.com/', parentId: '1' }}],
              '11': [{{ id: '11', title: 'B', url: 'https://b.com/', parentId: '1' }}],
              '12': [{{ id: '12', title: 'C', url: 'https://c.com/', parentId: '1' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'X', children: [] }},
              {{ id: '10', title: 'A', url: 'https://a.com/' }},
              {{ id: '11', title: 'B', url: 'https://b.com/' }},
              {{ id: '12', title: 'C', url: 'https://c.com/' }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (id === '10') {{ throw new Error('simulated move failure'); }}
              if (callback) callback();
            }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{
          summary: {{ stop_on_failure: true }},
          actions: [{{
            action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'A', url: 'https://a.com/', normalized_url: 'https://a.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}, {{
            action_id: 'a-2', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'B', url: 'https://b.com/', normalized_url: 'https://b.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}, {{
            action_id: 'a-3', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '12', title: 'C', url: 'https://c.com/', normalized_url: 'https://c.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}]
        }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            failedId: response.failures[0].actionId,
            moveCalls: moveCalls.length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["failedId"], "a-1")
        self.assertEqual(result["moveCalls"], 1)

    def test_default_continues_after_failure_without_stop_on_failure(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}],
              '2': [{{ id: '2', title: 'X', parentId: '1' }}],
              '10': [{{ id: '10', title: 'A', url: 'https://a.com/', parentId: '1' }}],
              '11': [{{ id: '11', title: 'B', url: 'https://b.com/', parentId: '1' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'X', children: [] }},
              {{ id: '10', title: 'A', url: 'https://a.com/' }},
              {{ id: '11', title: 'B', url: 'https://b.com/' }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (id === '10') {{ throw new Error('simulated move failure'); }}
              if (callback) callback();
            }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{
          actions: [{{
            action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'A', url: 'https://a.com/', normalized_url: 'https://a.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}, {{
            action_id: 'a-2', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'B', url: 'https://b.com/', normalized_url: 'https://b.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}]
        }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            moveCalls: moveCalls.length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["moveCalls"], 2)

    def test_stop_on_failure_in_details_stops_after_first_failure(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}],
              '2': [{{ id: '2', title: 'X', parentId: '1' }}],
              '10': [{{ id: '10', title: 'A', url: 'https://a.com/', parentId: '1' }}],
              '11': [{{ id: '11', title: 'B', url: 'https://b.com/', parentId: '1' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'X', children: [] }},
              {{ id: '10', title: 'A', url: 'https://a.com/' }},
              {{ id: '11', title: 'B', url: 'https://b.com/' }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (id === '10') {{ throw new Error('simulated move failure'); }}
              if (callback) callback();
            }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{
          details: {{ stop_on_failure: true }},
          actions: [{{
            action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'A', url: 'https://a.com/', normalized_url: 'https://a.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}, {{
            action_id: 'a-2', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'B', url: 'https://b.com/', normalized_url: 'https://b.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}]
        }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            moveCalls: moveCalls.length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["moveCalls"], 1)

    def test_truthy_non_boolean_stop_on_failure_continues_after_failure(self):
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const storage = {{}};
        let listener = null;
        let moveCalls = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: (file) => `chrome-extension://test/${{file}}`, onMessage: {{ addListener: (callback) => {{ listener = callback; }} }} }},
          storage: {{ local: {{
            set: (value, callback) => {{ Object.assign(storage, value); if (callback) callback(); }},
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            remove: (_key, callback) => {{ if (callback) callback(); }}
          }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{
            get: (id, callback) => callback({{
              '1': [{{ id: '1', title: '收藏夹栏', parentId: '0' }}],
              '2': [{{ id: '2', title: 'X', parentId: '1' }}],
              '10': [{{ id: '10', title: 'A', url: 'https://a.com/', parentId: '1' }}],
              '11': [{{ id: '11', title: 'B', url: 'https://b.com/', parentId: '1' }}]
            }}[id] || []),
            getTree: (callback) => callback([{{ id: '0', title: '', children: [{{ id: '1', title: '收藏夹栏', children: [
              {{ id: '2', title: 'X', children: [] }},
              {{ id: '10', title: 'A', url: 'https://a.com/' }},
              {{ id: '11', title: 'B', url: 'https://b.com/' }}
            ] }}] }}]),
            getChildren: (_id, callback) => callback([]),
            create: (opts, callback) => callback({{ id: 'c1', title: opts.title, parentId: opts.parentId }}),
            move: (id, opts, callback) => {{
              moveCalls.push({{ id, parentId: opts.parentId }});
              if (id === '10') {{ throw new Error('simulated move failure'); }}
              if (callback) callback();
            }}
          }}
        }};
        require(serviceWorkerPath);
        listener({{ type: 'apply-reviewed-plan', plan: {{
          summary: {{ stop_on_failure: 'false' }},
          actions: [{{
            action_id: 'a-1', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '10', title: 'A', url: 'https://a.com/', normalized_url: 'https://a.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}, {{
            action_id: 'a-2', action_type: 'move_bookmark', status: 'approved', reason: 'r', confidence: 0.9,
            bookmark_locator: {{ id: '11', title: 'B', url: 'https://b.com/', normalized_url: 'https://b.com/', folder_path: '/收藏夹栏' }},
            from_path: '/收藏夹栏', to_path: '/收藏夹栏/X'
          }}]
        }} }}, null, (response) => {{
          console.log(JSON.stringify({{
            succeeded: response.succeeded.length,
            failures: response.failures.length,
            moveCalls: moveCalls.length
          }}));
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["moveCalls"], 2)

    def test_offscreen_hard_timeout_stays_under_stale_threshold(self):
        # 回归测试:offscreenHardTimeoutMs 默认曾 ≈ 61 分钟,超过 ACTIVE_JOB_STALE_MS
        # (30 分钟),导致硬超时永远不可达、被 stale 检测静默吞掉。
        # 现在硬超时必须 < ACTIVE_JOB_STALE_MS(留 1 分钟余量)。
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{ id: 'test-extension', lastError: null, getURL: () => '', onMessage: {{ addListener: () => {{}} }} }},
          storage: {{ local: {{ set: () => {{}}, get: (_k, cb) => cb(Object.create(null)), remove: () => {{}} }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ get: (_id, cb) => cb([]), getTree: (cb) => cb([{{ id: '0', title: '', children: [] }}]), getChildren: (_id, cb) => cb([]) }}
        }};
        require(serviceWorkerPath);
        const hardTimeoutDefault = BookmarkAdvisorSW._offscreenHardTimeoutMs('plan', {{}});
        const hardTimeoutMaxRetries = BookmarkAdvisorSW._offscreenHardTimeoutMs('plan', {{ maxRetries: 3 }});
        const hardTimeoutLongRequest = BookmarkAdvisorSW._offscreenHardTimeoutMs('plan', {{ requestTimeoutMs: 300000, maxRetries: 3 }});
        const staleMs = BookmarkAdvisorSW._ACTIVE_JOB_STALE_MS;
        console.log(JSON.stringify({{ hardTimeoutDefault, hardTimeoutMaxRetries, hardTimeoutLongRequest, staleMs }}));
        """
        result = cast(dict[str, object], self._node_script(script))
        stale_ms = cast(int, result["staleMs"])
        for key in ("hardTimeoutDefault", "hardTimeoutMaxRetries", "hardTimeoutLongRequest"):
            value = cast(int, result[key])
            self.assertLess(
                value, stale_ms,
                f"{key}={value}ms must be < ACTIVE_JOB_STALE_MS={stale_ms}ms so the hard timeout fires before stale detection",
            )
        # 默认参数下硬超时应是合理预算(而非被 stale 封顶后的边缘值)
        self.assertLess(cast(int, result["hardTimeoutDefault"]), stale_ms)

    def test_evict_orphan_offscreen_job_sends_cancel_when_busy_with_different_id(self):
        # P2-#12:SW 崩溃后新实例启动任务,旧 offscreen 仍持有孤儿 jobId。
        # evictOrphanOffscreenJob 应 ping → 发现 busy 且 jobId 不同 → 发 cancel 释放槽位。
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const sentMessages = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension', lastError: null,
            getURL: () => '',
            onMessage: {{ addListener: () => {{}} }},
            sendMessage: (msg) => {{
              sentMessages.push(msg.type);
              if (msg.type === 'offscreen-ping') {{
                return Promise.resolve({{ ok: true, busy: true, jobId: 'orphan-job-dead' }});
              }}
              if (msg.type === 'offscreen-cancel') {{
                return Promise.resolve({{ ok: true }});
              }}
              return Promise.resolve({{ ok: true }});
            }}
          }},
          storage: {{ local: {{ set: () => {{}}, get: (_k, cb) => cb(Object.create(null)), remove: () => {{}} }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ get: (_id, cb) => cb([]), getTree: (cb) => cb([{{ id: '0', title: '', children: [] }}]), getChildren: (_id, cb) => cb([]) }}
        }};
        require(serviceWorkerPath);
        (async () => {{
          await BookmarkAdvisorSW._evictOrphanOffscreenJob('new-job-456');
          console.log(JSON.stringify({{ sentMessages: sentMessages }}));
        }})().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        sent = cast(list[str], result["sentMessages"])
        self.assertEqual(sent[0], "offscreen-ping")
        self.assertIn("offscreen-cancel", sent, "must send cancel to evict orphan job")

    def test_evict_orphan_offscreen_job_skips_cancel_when_idle(self):
        # offscreen 空闲时不需驱逐
        script = f"""
        const path = require('path');
        const repoRoot = {json.dumps(str(_REPO_ROOT))};
        const serviceWorkerPath = {json.dumps(str(_SERVICE_WORKER))};
        const sentMessages = [];
        global.importScripts = function (...files) {{
          for (const file of files) {{ require(path.join(repoRoot, 'extension', file)); }}
        }};
        global.chrome = {{
          runtime: {{
            id: 'test-extension', lastError: null,
            getURL: () => '',
            onMessage: {{ addListener: () => {{}} }},
            sendMessage: (msg) => {{
              sentMessages.push(msg.type);
              if (msg.type === 'offscreen-ping') {{
                return Promise.resolve({{ ok: true, busy: false, jobId: null }});
              }}
              return Promise.resolve({{ ok: true }});
            }}
          }},
          storage: {{ local: {{ set: () => {{}}, get: (_k, cb) => cb(Object.create(null)), remove: () => {{}} }} }},
          alarms: {{ create: () => {{}}, clear: () => {{}}, onAlarm: {{ addListener: () => {{}} }} }},
          bookmarks: {{ get: (_id, cb) => cb([]), getTree: (cb) => cb([{{ id: '0', title: '', children: [] }}]), getChildren: (_id, cb) => cb([]) }}
        }};
        require(serviceWorkerPath);
        (async () => {{
          await BookmarkAdvisorSW._evictOrphanOffscreenJob('new-job-789');
          console.log(JSON.stringify({{ sentMessages: sentMessages }}));
        }})().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        sent = cast(list[str], result["sentMessages"])
        self.assertEqual(sent, ["offscreen-ping"], "must not send cancel when offscreen is idle")


if __name__ == "__main__":
    _ = unittest.main()
