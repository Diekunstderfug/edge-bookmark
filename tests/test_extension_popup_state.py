"""Extension popup UI state persistence tests."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import cast


_REPO_ROOT = Path(__file__).resolve().parent.parent
_POPUP = _REPO_ROOT / "extension" / "popup.js"
_STORAGE_HELPERS = _REPO_ROOT / "extension" / "storage_helpers.js"
_ACTION_CONSTANTS = _REPO_ROOT / "extension" / "action_constants.js"


@unittest.skipUnless(shutil.which("node"), "node is required for extension JS popup tests")
class ExtensionPopupStateTest(unittest.TestCase):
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
                "Node popup test timed out after 15 seconds.\n"
                f"stdout:\n{exc.stdout or ''}\n"
                f"stderr:\n{exc.stderr or ''}"
            )
        except subprocess.CalledProcessError as exc:
            self.fail(
                f"Node popup test failed with exit code {exc.returncode}.\n"
                f"stdout:\n{exc.stdout or ''}\n"
                f"stderr:\n{exc.stderr or ''}"
            )
        try:
            return cast(object, json.loads(completed.stdout))
        except json.JSONDecodeError as exc:
            self.fail(
                f"Node popup test did not emit valid JSON: {exc}\n"
                f"stdout:\n{completed.stdout}\n"
                f"stderr:\n{completed.stderr}"
            )

    def _popup_prefix(
        self,
        *,
        lang: str,
        active_job: dict[str, object] | None,
        ui_draft: dict[str, object] | None = None,
        delay_first_set_callback: bool = False,
        include_session_storage: bool = True,
    ) -> str:
        storage_seed: dict[str, object] = {"bookmarkAdvisorPreferences": {"lang": lang}}
        if active_job is not None:
            storage_seed["bookmarkAdvisorActiveJob"] = active_job
        if ui_draft is not None:
            storage_seed["bookmarkAdvisorPopupDraft"] = ui_draft
        active_job_json = "null" if active_job is None else json.dumps(active_job)
        session_storage_js = "" if not include_session_storage else """, session: {
            get: (key, callback) => callback({ [key]: sessionStorage[key] }),
            set: (value, callback) => { Object.assign(sessionStorage, value); if (callback) callback(); },
            remove: (key, callback) => {
              if (Array.isArray(key)) {
                key.forEach((item) => delete sessionStorage[item]);
              } else {
                delete sessionStorage[key];
              }
              if (callback) callback();
            }
          }"""
        return f"""
        const popupPath = {json.dumps(str(_POPUP))};
        const storageHelpersPath = {json.dumps(str(_STORAGE_HELPERS))};
        const actionConstantsPath = {json.dumps(str(_ACTION_CONSTANTS))};
        const storage = {json.dumps(storage_seed)};
        const sessionStorage = {{}};
        const elements = new Map();
        let focusedElement = null;
        class Element {{
          constructor(id) {{
            this.id = id;
            this.value = '';
            this.hidden = false;
            this.disabled = false;
            this._textContent = '';
            this.className = '';
            this.children = [];
            this.attributes = {{}};
            this.style = {{}};
            this.listeners = {{}};
            this.classList = {{
              add: (...names) => names.forEach((name) => this._setClass(name, true)),
              remove: (...names) => names.forEach((name) => this._setClass(name, false)),
              contains: (name) => this.className.split(/\\s+/).includes(name),
              toggle: (name, force) => {{
                const shouldAdd = force === undefined ? !this.classList.contains(name) : Boolean(force);
                this._setClass(name, shouldAdd);
                return shouldAdd;
              }},
            }};
          }}
          get textContent() {{
            return [this._textContent, ...this.children.map((child) => child.textContent)].join('');
          }}
          set textContent(value) {{ this._textContent = String(value); }}
          set innerHTML(_value) {{ this.children = []; this._textContent = ''; }}
          get innerHTML() {{ return this.textContent; }}
          _setClass(name, shouldAdd) {{
            const classes = new Set(this.className.split(/\\s+/).filter(Boolean));
            if (shouldAdd) classes.add(name); else classes.delete(name);
            this.className = Array.from(classes).join(' ');
          }}
          addEventListener(type, callback) {{ this.listeners[type] = callback; }}
          setAttribute(name, value) {{ this.attributes[name] = String(value); }}
          getAttribute(name) {{ return this.attributes[name]; }}
          appendChild(child) {{ this.children.push(child); return child; }}
          click() {{ if (this.listeners.click) this.listeners.click({{ target: this, stopPropagation() {{}}, preventDefault() {{}} }}); }}
          focus() {{ focusedElement = this; }}
          blur() {{ if (this.listeners.blur) this.listeners.blur(); }}
        }}
        function element(id) {{
          if (!elements.has(id)) elements.set(id, new Element(id));
          return elements.get(id);
        }}
        const ids = [
          'plan-file', 'api-key', 'api-base-url', 'api-style', 'endpoint-preview',
          'key-storage-status', 'model', 'request-timeout', 'max-retries', 'max-actions', 'focus-path', 'user-instruction',
          'status', 'stats', 'total-count', 'executable-count', 'review-count',
          'error-count', 'warning-count', 'preview-list', 'execute-btn',
          'export-snapshot-btn', 'generate-ai-btn', 'revise-ai-btn', 'save-credentials-btn',
          'forget-key-btn', 'download-report-btn', 'undo-btn', 'continue-btn', 'spinner',
          'organize-tab-btn', 'ai-service-tab-btn', 'strategy-tab-btn',
          'diagnostics-tab-btn', 'organize-tab', 'ai-service-tab', 'strategy-tab',
          'diagnostics-tab', 'pref-protect-root', 'pref-sort-order',
          'pref-planning-style', 'pref-folder-depth', 'pref-auto-dedup',
          'pref-classification-history', 'pref-lang', 'cancel-job-btn', 'preview-filter'
        ];
        ids.forEach(element);
        element('api-base-url').value = 'https://api.openai.com/v1';
        element('api-style').value = 'auto';
        element('model').value = 'gpt-5.4-mini';
        element('max-actions').value = '40';
        element('focus-path').value = '/收藏夹栏/奇妙小工具';
        element('ai-service-tab').hidden = true;
        element('strategy-tab').hidden = true;
        element('diagnostics-tab').hidden = true;
        let setCalls = 0;
        let removeCalls = 0;
        let onChangedListener = null;
        global.BookmarkPlanLint = {{ parsePlanText: () => ({{}}), lintPlan: () => ({{ ok: true, errors: [], warnings: [], executableActions: [], reviewActions: [], totalActions: 0 }}), formatDiagnostic: () => '', resolveActionStatus: () => 'approved' }};
        global.window = {{ addEventListener: () => {{}} }};
        global.document = {{
          documentElement: {{ lang: '' }},
          visibilityState: 'visible',
          addEventListener: () => {{}},
          createElement: () => new Element('created'),
          getElementById: element,
          querySelectorAll: () => []
        }};
        global.URL = URL;
        global.Blob = function () {{}};
        function waitFor(predicate, deadlineMs = 1000) {{
          const startedAt = Date.now();
          return new Promise((resolve, reject) => {{
            const tick = () => {{
              try {{
                if (predicate()) {{
                  resolve();
                  return;
                }}
              }} catch (error) {{
                reject(error);
                return;
              }}
              if (Date.now() - startedAt >= deadlineMs) {{
                reject(new Error('waitFor deadline exceeded'));
                return;
              }}
              setTimeout(tick, 1);
            }};
            tick();
          }});
        }}
        global.chrome = {{
          runtime: {{
            id: 'popup-test',
            lastError: null,
            sendMessage: (payload, callback) => {{
              if (payload.type === 'get-active-job') {{
                callback({{ job: {active_job_json} }});
                return;
              }}
              if (payload.type === 'cancel-active-job') {{
                callback({{ ok: true }});
                return;
              }}
              callback({{}});
            }}
          }},
          storage: {{ local: {{
            get: (key, callback) => callback({{ [key]: storage[key] }}),
            set: (value, callback) => {{
              setCalls += 1;
              Object.assign(storage, value);
              const shouldDelay = {json.dumps(delay_first_set_callback)} && setCalls === 1;
              if (callback) {{
                if (shouldDelay) {{
                  setTimeout(() => callback(), 0);
                }} else {{
                  callback();
                }}
              }}
            }},
            remove: (key, callback) => {{
              removeCalls += 1;
              if (Array.isArray(key)) {{
                key.forEach((item) => delete storage[item]);
              }} else {{
                delete storage[key];
              }}
              if (callback) callback();
            }}
          }}{session_storage_js}, onChanged: {{ addListener: (callback) => {{ onChangedListener = callback; }}, removeListener: () => {{}} }} }},
          permissions: {{ contains: (_value, callback) => callback(true), request: (_value, callback) => callback(true) }}
        }};
        require(storageHelpersPath);
        require(actionConstantsPath);
        require(popupPath);
        """

    def test_folder_change_is_local_scoped_and_notes_distinguish_identical_titles(self):
        script = self._popup_prefix(lang="zh", active_job=None) + """
        require('./extension/plan_lint.js');
        const paths = ['/Work', '/Work/Inbox', '/Work/AI', '/Work/ML', '/Work/Other',
                       '/Work/Other', '/Work2/ML'];
        const requests = [];
        chrome.runtime.sendMessage = (payload, callback) => {
          if (payload.type === 'list-folders') {
            callback({folders: paths.map(path => ({path}))});
          } else if (payload.type === 'get-active-job') callback({job: null});
          else {
            requests.push(payload);
            callback({error: 'mock'});
          }
        };
        function findAll(cls, node = element('preview-list')) {
          return node.classList.contains(cls) ? [node] :
            node.children.flatMap(child => findAll(cls, child));
        }
        (async () => {
          const focus = element('focus-path');
          await waitFor(() => focus.children.length > 1);
          focus.value = '/Work';
          const actions = ['approved', 'approved', 'blocked', 'rejected', 'approved', 'proposed']
            .map((status, i) => ({
              action_type: 'move_bookmark', status, confidence: 0.95, reason: 'AI',
              bookmark_locator: { id: String(i + 1), title: 'Docs' },
              from_path: '/Work/Inbox', to_path: '/Work/AI',
              details: i === 4 ? {rule_override: 'forced-bookmark-relocation'} : {},
            }));
          await element('plan-file').listeners.change({
            target: { files: [{ text: async () => JSON.stringify({ actions }) }] }
          });
          const pickers = findAll('action-destination');
          const picker = pickers[0];
          const initial = picker.children.length;
          picker.listeners.focus();
          const choices = picker.children.map(option => option.value);
          const note = findAll('action-revise-input')[1];
          note.value = 'Put into ML';
          note.blur();
          const saved = () => storage.bookmarkAdvisorLastPlan.plan.actions;
          for (const target of ['/Work2/ML', '/Work/Missing', '/Work/Other']) {
            picker.value = target;
            picker.listeners.change();
          }
          const before = saved()[0].to_path;
          picker.value = '/Work/ML';
          picker.listeners.change();
          const localCalls = requests.length;
          const notes = findAll('action-revise-input').filter(input => input.value).length;
          element('api-key').value = 'test-key';
          await element('revise-ai-btn').listeners.click();
          console.log(JSON.stringify({
            pickers: pickers.length, initial, choices, before, localCalls, notes,
            label: picker.attributes['aria-label'],
            result: saved().slice(0, 2).map(row => [row.status, row.to_path]),
            edited: element('preview-list').textContent.includes('已手动改分类'),
            instruction: requests[0].payload.options.userInstruction,
          }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["pickers"], 2)
        self.assertEqual(result["label"], "改分类 · Docs · #1")
        self.assertEqual(result["initial"], 1)
        self.assertEqual(result["choices"], ["", "/Work", "/Work/ML"])
        self.assertEqual(result["before"], "/Work/AI")
        self.assertEqual(result["localCalls"], 0)
        self.assertEqual(result["notes"], 1)
        self.assertEqual(result["result"], [["edited", "/Work/ML"], ["approved", "/Work/AI"]])
        self.assertTrue(result["edited"])
        self.assertIn("[move_bookmark node_id=2]: Put into ML", str(result["instruction"]))
        self.assertIn("[move_bookmark node_id=4]", str(result["instruction"]))

    def test_open_popup_receives_completed_plan_and_defers_collapsed_actions(self):
        script = self._popup_prefix(lang="zh", active_job=None) + """
        require('./extension/plan_lint.js');
        (async () => {
          await waitFor(() => onChangedListener);
          const actions = Array.from({length:100}, (_,i) => ({
            action_type:'move_bookmark',status:'approved',confidence:0.9,reason:'Example',
            bookmark_locator:{id:String(i+1),title:'Example '+i},from_path:'/A/B',to_path:'/A/C',
          }));
          storage[LAST_PLAN_STORAGE_NAME]={plan:{actions}};
          onChangedListener({[ACTIVE_JOB_STORAGE_NAME]:{newValue:{
            status:'succeeded',result_summary:{type:'plan', action_count:100},
          }}},'local');
          await waitFor(() => element('total-count').textContent === '100');
          const category = () => element('preview-list').children[0].children[0];
          const count = () => category().children[1].children.length;
          const lazy = count();
          category().children[0].click();
          const shown = count();
          const item=category().children[1].children[0];
          const controls=item.children[1].children.find(child=>child.className==='action-controls');
          controls.children.find(child=>child.className==='action-reject').click();
          const remaining = count();
          storage[LAST_REPORT_STORAGE_NAME]={succeeded:[{target:'/A/C'}],failures:[]};
          onChangedListener({[ACTIVE_JOB_STORAGE_NAME]:{newValue:{
            status:'succeeded',result_summary:{type:'report', succeeded_count:1},
          }}},'local');
          await waitFor(() => element('preview-list').children[0].children[0].textContent.includes('1'));
          console.log(JSON.stringify({lazy,shown,remaining,report:element('preview-list').textContent}));
        })().catch(error => {console.error(error); process.exit(1);});
        """
        result = self._node_script(script)
        self.assertEqual(result["lazy"], 0)
        self.assertEqual(result["shown"], 100)
        self.assertEqual(result["remaining"], 99)
        self.assertIn("/A/C", result["report"])

    def test_keyboard_tabs_wrap_and_keep_one_tab_stop(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => storage.bookmarkAdvisorPopupDraft, 1000);
          const states = [];
          const keys = ['ArrowLeft', 'Home', 'ArrowRight', 'End', 'ArrowRight'];
          let current = element('organize-tab-btn');
          let prevented = 0;
          for (const key of keys) {
            current.listeners.keydown({ key, preventDefault() { prevented++; } });
            current = focusedElement;
            const buttons = ['organize', 'ai-service', 'strategy', 'diagnostics']
              .map((name) => element(name + '-tab-btn'));
            states.push({
              focused: current.id,
              selected: current.attributes['aria-selected'],
              tabStops: buttons.filter((button) => button.attributes.tabindex === '0').length,
            });
          }
          await waitFor(() => storage.bookmarkAdvisorPopupDraft.activeTab === 'organize', 1000);
          console.log(JSON.stringify({ states, prevented }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["prevented"], 5)
        self.assertEqual(result["states"], [
            {"focused": name + "-tab-btn", "selected": "true", "tabStops": 1}
            for name in ["diagnostics", "organize", "ai-service", "diagnostics", "organize"]
        ])

    def test_language_change_updates_document_language(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('pref-lang').listeners.change, 1000);
          const initial = document.documentElement.lang;
          element('pref-lang').value = 'zh';
          element('pref-lang').listeners.change();
          console.log(JSON.stringify({ initial, changed: document.documentElement.lang }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        result = self._node_script(script)
        self.assertEqual(result, {"initial": "en", "changed": "zh-CN"})

    def test_revision_note_has_explicit_control_and_survives_request_error(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('pref-lang').listeners.change, 1000);
          const plan = { actions: [{
            action_id: 'review-note', action_type: 'keep_for_review',
            status: 'proposed', reason: 'Check this bookmark', confidence: 0.5,
          }] };
          BookmarkPlanLint.parsePlanText = JSON.parse;
          BookmarkPlanLint.lintPlan = (plan) => ({
            ok: true, errors: [], warnings: [], executableActions: [],
            reviewActions: plan.actions, totalActions: plan.actions.length,
          });
          await element('plan-file').listeners.change({
            target: { files: [{ text: async () => JSON.stringify(plan) }] }
          });
          const preview = element('preview-list').children[0];
          const item = preview.children[0].children[1].children[0];
          const controls = item.children.find((child) => child.className === 'action-meta')
            .children.find((child) => child.className === 'action-controls');
          const edit = controls.children.find((child) => child.className === 'action-edit');
          const input = item.children.find((child) => child.className === 'action-revise-input');
          const before = edit.attributes['aria-expanded'];
          edit.click();
          const after = edit.attributes['aria-expanded'];
          const focused = focusedElement === input;
          input.value = 'Please keep this in Work';
          input.blur();
          // A configuration error must leave the reviewed plan and its note visible.
          element('model').value = '';
          await element('generate-ai-btn').listeners.click();
          const errorBeforeLanguageChange = element('status').textContent;
          element('pref-lang').value = 'zh';
          element('pref-lang').listeners.change();
          console.log(JSON.stringify({
            before, after, focused,
            targetMatches: edit.attributes['aria-controls'] === input.id,
            accessibleName: Boolean(input.attributes['aria-label']),
            noteKept: input.value,
            previewKept: element('preview-list').textContent.includes('Check this bookmark'),
            statsVisible: !element('stats').hidden,
            errorVisible: element('status').className === 'error',
            errorKept: element('status').textContent === errorBeforeLanguageChange,
            settingsVisible: !element('ai-service-tab').hidden,
          }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        result = self._node_script(script)
        self.assertEqual(result, {
            "before": "false", "after": "true", "focused": True,
            "targetMatches": True, "accessibleName": True,
            "noteKept": "Please keep this in Work", "previewKept": True,
            "statsVisible": True, "errorVisible": True, "errorKept": True, "settingsVisible": True,
        })

    def test_generation_failure_restores_execution_of_the_loaded_plan(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('pref-lang').listeners.change, 1000);
          const action = {
            action_id: 'create-folder', action_type: 'create_folder', status: 'approved',
            target_path: '/Work', reason: 'Group work bookmarks', confidence: 0.9,
          };
          BookmarkPlanLint.parsePlanText = JSON.parse;
          BookmarkPlanLint.lintPlan = () => ({
            ok: true, errors: [], warnings: [], executableActions: [action],
            reviewActions: [], totalActions: 1,
          });
          await element('plan-file').listeners.change({
            target: { files: [{ text: async () => JSON.stringify({ actions: [action] }) }] }
          });
          element('api-key').value = 'test-key';
          chrome.runtime.sendMessage = (_payload, callback) => callback({ error: 'Provider unavailable' });
          await element('generate-ai-btn').listeners.click();
          console.log(JSON.stringify({
            status: element('status').textContent,
            executeEnabled: !element('execute-btn').disabled,
            reviseEnabled: !element('revise-ai-btn').disabled,
            previewKept: element('preview-list').textContent.includes('Group work bookmarks'),
          }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        self.assertEqual(self._node_script(script), {
            "status": "Provider unavailable", "executeEnabled": True,
            "reviseEnabled": True, "previewKept": True,
        })

    def test_tab_change_persists_even_while_draft_write_is_in_flight(self):
        script = self._popup_prefix(lang="zh", active_job=None, delay_first_set_callback=True) + """
        (async () => {
          await waitFor(() => storage.bookmarkAdvisorPopupDraft, 1000);
          element('ai-service-tab-btn').click();
          await waitFor(() => storage.bookmarkAdvisorPopupDraft.activeTab === 'ai-service', 1000);
          console.log(JSON.stringify({
            activeTab: storage.bookmarkAdvisorPopupDraft.activeTab,
            organizeHidden: element('organize-tab').hidden,
            aiServiceHidden: element('ai-service-tab').hidden,
            strategyHidden: element('strategy-tab').hidden,
            diagnosticsHidden: element('diagnostics-tab').hidden,
            setCalls,
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result["activeTab"], "ai-service")
        self.assertEqual(result["organizeHidden"], True)
        self.assertEqual(result["aiServiceHidden"], False)
        self.assertEqual(result["strategyHidden"], True)
        self.assertEqual(result["diagnosticsHidden"], True)
        self.assertGreaterEqual(cast(int, result["setCalls"]), 2)

    def test_old_active_tab_values_restore_new_sections(self):
        cases = [
            ("plan", "organize"),
            ("settings", "ai-service"),
            ("preferences", "strategy"),
        ]
        for old_tab, expected_tab in cases:
            with self.subTest(old_tab=old_tab):
                script = self._popup_prefix(
                    lang="en",
                    active_job=None,
                    ui_draft={
                        "version": 2,
                        "activeTab": old_tab,
                        "apiBaseUrl": "https://api.openai.com/v1",
                        "apiStyle": "auto",
                        "model": "gpt-5.4-mini",
                        "requestTimeout": "180",
                        "focusPath": "",
                        "maxActions": "40",
                        "maxRetries": "1",
                        "userInstruction": "",
                        "updated_at": "2026-06-21T00:00:00.000Z",
                    },
                ) + """
                (async () => {
                  await waitFor(() => element('pref-lang').value === 'en', 1000);
                  console.log(JSON.stringify({
                    organizeHidden: element('organize-tab').hidden,
                    aiServiceHidden: element('ai-service-tab').hidden,
                    strategyHidden: element('strategy-tab').hidden,
                    diagnosticsHidden: element('diagnostics-tab').hidden,
                    organizeSelected: element('organize-tab-btn').attributes['aria-selected'],
                    aiServiceSelected: element('ai-service-tab-btn').attributes['aria-selected'],
                    strategySelected: element('strategy-tab-btn').attributes['aria-selected'],
                    diagnosticsSelected: element('diagnostics-tab-btn').attributes['aria-selected']
                  }));
                })().catch((error) => {
                  console.error(error && error.stack ? error.stack : error);
                  process.exit(1);
                });
                """
                result = cast(dict[str, object], self._node_script(script))
                self.assertEqual(result["organizeHidden"], expected_tab != "organize")
                self.assertEqual(result["aiServiceHidden"], expected_tab != "ai-service")
                self.assertEqual(result["strategyHidden"], expected_tab != "strategy")
                self.assertEqual(result["diagnosticsHidden"], expected_tab != "diagnostics")
                self.assertEqual(result["organizeSelected"], str(expected_tab == "organize").lower())
                self.assertEqual(result["aiServiceSelected"], str(expected_tab == "ai-service").lower())
                self.assertEqual(result["strategySelected"], str(expected_tab == "strategy").lower())
                self.assertEqual(result["diagnosticsSelected"], str(expected_tab == "diagnostics").lower())

    def test_four_config_tabs_switch_and_persist(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => storage.bookmarkAdvisorPopupDraft, 1000);
          element('diagnostics-tab-btn').click();
          await waitFor(() => storage.bookmarkAdvisorPopupDraft.activeTab === 'diagnostics', 1000);
          console.log(JSON.stringify({
            activeTab: storage.bookmarkAdvisorPopupDraft.activeTab,
            organizeHidden: element('organize-tab').hidden,
            aiServiceHidden: element('ai-service-tab').hidden,
            strategyHidden: element('strategy-tab').hidden,
            diagnosticsHidden: element('diagnostics-tab').hidden,
            diagnosticsSelected: element('diagnostics-tab-btn').attributes['aria-selected']
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(
            result,
            {
                "activeTab": "diagnostics",
                "organizeHidden": True,
                "aiServiceHidden": True,
                "strategyHidden": True,
                "diagnosticsHidden": False,
                "diagnosticsSelected": "true",
            },
        )

    def test_api_key_draft_is_stored_in_session_not_local(self):
        # API key 草稿仅在失焦时加密落盘(P1-3:不再在每次按键时持久化)
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('api-key').listeners.blur && element('pref-lang').value === 'en', 1000);
          element('api-key').value = 'draft-key';
          element('api-key').blur();
          await waitFor(() => sessionStorage.bookmarkAdvisorOpenAIKeyDraft, 1000);
          console.log(JSON.stringify({
            hasSessionDraft: Boolean(sessionStorage.bookmarkAdvisorOpenAIKeyDraft),
            hasLocalDraft: Boolean(storage.bookmarkAdvisorOpenAIKeyDraft)
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result, {"hasSessionDraft": True, "hasLocalDraft": False})

    def test_api_key_draft_local_fallback_is_preserved_without_session_storage(self):
        script = self._popup_prefix(lang="en", active_job=None, include_session_storage=False) + """
        (async () => {
          await waitFor(() => element('api-key').listeners.blur && element('pref-lang').value === 'en', 1000);
          element('api-key').value = 'draft-key';
          element('api-key').blur();
          await waitFor(() => storage.bookmarkAdvisorOpenAIKeyDraft, 1000);
          console.log(JSON.stringify({
            hasLocalDraft: Boolean(storage.bookmarkAdvisorOpenAIKeyDraft)
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result, {"hasLocalDraft": True})

    def test_api_key_not_persisted_on_keystroke_only_on_blur(self):
        # P1-3 回归:输入 key 但未失焦时,草稿不应落盘(避免"粘贴后未保存即落盘"的语义混淆)
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('api-key').listeners.blur && element('pref-lang').value === 'en', 1000);
          element('api-key').value = 'draft-key';
          // 仅触发 input 监听(若有),不触发 blur
          if (element('api-key').listeners.input) {
            element('api-key').listeners.input({ target: element('api-key') });
          }
          // 给异步写入一点时间,确认 key 草稿确实未落盘
          await new Promise((resolve) => setTimeout(resolve, 100));
          console.log(JSON.stringify({
            hasSessionDraft: Boolean(sessionStorage.bookmarkAdvisorOpenAIKeyDraft),
            hasLocalDraft: Boolean(storage.bookmarkAdvisorOpenAIKeyDraft)
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertEqual(result, {"hasSessionDraft": False, "hasLocalDraft": False})

    def test_endpoint_preview_matches_actual_auto_fallback_order(self):
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('endpoint-preview').textContent.includes('/chat/completions'), 1000);
          console.log(JSON.stringify({
            preview: element('endpoint-preview').textContent
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        preview = cast(str, result["preview"])
        self.assertIn("/chat/completions, then https://api.openai.com/v1/completions, then https://api.openai.com/v1/responses", preview)
        self.assertNotIn("/responses, https://api.openai.com/v1/chat/completions", preview)

    def test_save_warns_when_endpoint_is_third_party(self):
        # P0-3:apiBaseUrl 非 api.openai.com 时,保存凭证应附加安全警告(不阻断保存)。
        # 走无 key 的 else 分支,避免依赖 crypto.subtle。
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('save-credentials-btn').listeners.click && element('pref-lang').value === 'en', 1000);
          element('api-base-url').value = 'https://evil.example.com/v1';
          element('api-key').value = '';
          element('save-credentials-btn').click();
          await waitFor(() => element('key-storage-status').textContent.includes('evil.example.com'), 1000);
          console.log(JSON.stringify({
            status: element('key-storage-status').textContent,
            className: element('key-storage-status').className,
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        status = cast(str, result["status"])
        self.assertIn("evil.example.com", status)
        self.assertIn("Only trust endpoints", status)
        # 第三方端点应显示为 warning 而非 ok
        self.assertIn("warning", cast(str, result["className"]))

    def test_save_no_warning_for_official_endpoint(self):
        # 对照:api.openai.com 不应触发第三方警告
        script = self._popup_prefix(lang="en", active_job=None) + """
        (async () => {
          await waitFor(() => element('save-credentials-btn').listeners.click && element('pref-lang').value === 'en', 1000);
          element('api-base-url').value = 'https://api.openai.com/v1';
          element('api-key').value = '';
          element('save-credentials-btn').click();
          await waitFor(() => element('key-storage-status').textContent.includes('Paste an API key'), 1000);
          console.log(JSON.stringify({
            status: element('key-storage-status').textContent,
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        status = cast(str, result["status"])
        self.assertNotIn("Only trust endpoints", status)
        self.assertNotIn("Heads-up", status)

    def test_cancel_click_stays_transient_and_failed_job_shows_localized_cancel_message_en(self):
        script = self._popup_prefix(
            lang="en",
            active_job={"status": "running", "progress": "Working...", "recoverable": True},
        ) + """
        (async () => {
          await waitFor(() =>
            element('pref-lang').value === 'en' &&
            element('cancel-job-btn').listeners.click,
            1000
          );
          const removeCallsBeforeClick = removeCalls;
          element('cancel-job-btn').click();
          await waitFor(() => element('status').textContent === 'Cancelling...', 1000);
          const afterClick = {
            status: element('status').textContent,
            cancelHidden: element('cancel-job-btn').hidden,
            removeCallsDelta: removeCalls - removeCallsBeforeClick,
            storedActiveJob: Boolean(storage[ACTIVE_JOB_STORAGE_NAME]),
          };
          if (onChangedListener) {
            onChangedListener({
              [ACTIVE_JOB_STORAGE_NAME]: {
                newValue: {
                  status: 'failed',
                  recoverable: true,
                  error: 'Cancelled by user.',
                  progress: 'Cancelled by user.'
                }
              }
            }, 'local');
          }
          await waitFor(() => element('status').textContent === 'Background job was cancelled by user.', 1000);
          console.log(JSON.stringify({
            afterClick,
              finalStatus: element('status').textContent,
              finalClass: element('status').className,
              finalCancelHidden: element('cancel-job-btn').hidden,
              removeCallsDelta: removeCalls - removeCallsBeforeClick,
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        after_click = cast(dict[str, object], result["afterClick"])
        self.assertEqual(after_click["status"], "Cancelling...")
        self.assertEqual(after_click["cancelHidden"], True)
        self.assertEqual(after_click["removeCallsDelta"], 0)
        self.assertEqual(after_click["storedActiveJob"], True)
        self.assertEqual(result["finalStatus"], "Background job was cancelled by user.")
        self.assertEqual(result["finalClass"], "error")
        self.assertEqual(result["finalCancelHidden"], True)
        self.assertEqual(result["removeCallsDelta"], 0)

    def test_keep_for_review_preview_uses_human_title_not_raw_action_type(self):
        plan = {
            "actions": [
                {
                    "action_id": "review-1",
                    "action_type": "keep_for_review",
                    "status": "pending",
                    "confidence": 0.25,
                }
            ]
        }
        script = self._popup_prefix(lang="en", active_job=None) + f"""
        (async () => {{
          await waitFor(() => element('plan-file').listeners.change && element('pref-lang').value === 'en', 1000);
          const plan = {json.dumps(plan)};
          BookmarkPlanLint.parsePlanText = (text) => JSON.parse(text);
          BookmarkPlanLint.lintPlan = (loadedPlan) => ({{
            ok: true,
            errors: [],
            warnings: [],
            executableActions: [],
            reviewActions: loadedPlan.actions,
            totalActions: loadedPlan.actions.length,
          }});
          await element('plan-file').listeners.change({{
            target: {{ files: [{{ text: async () => JSON.stringify(plan) }}] }}
          }});
          console.log(JSON.stringify({{
            previewText: element('preview-list').textContent,
            reviewCount: element('review-count').textContent,
          }}));
        }})().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
        result = cast(dict[str, object], self._node_script(script))
        preview_text = cast(str, result["previewText"])
        self.assertIn("Needs review", preview_text)
        self.assertIn("Review item", preview_text)
        self.assertNotIn("keep_for_review", preview_text)
        self.assertEqual(result["reviewCount"], "1")

    def test_cancel_click_stays_transient_and_failed_job_shows_localized_cancel_message_zh(self):
        script = self._popup_prefix(
            lang="zh",
            active_job={"status": "running", "progress": "Working...", "recoverable": True},
        ) + """
        (async () => {
          await waitFor(() =>
            element('pref-lang').value === 'zh' &&
            element('cancel-job-btn').listeners.click,
            1000
          );
          const removeCallsBeforeClick = removeCalls;
          element('cancel-job-btn').click();
          await waitFor(() => element('status').textContent === '正在终止...', 1000);
          const afterClick = {
            status: element('status').textContent,
            cancelHidden: element('cancel-job-btn').hidden,
            removeCallsDelta: removeCalls - removeCallsBeforeClick,
            storedActiveJob: Boolean(storage[ACTIVE_JOB_STORAGE_NAME]),
          };
          if (onChangedListener) {
            onChangedListener({
              [ACTIVE_JOB_STORAGE_NAME]: {
                newValue: {
                  status: 'failed',
                  recoverable: true,
                  error: 'Cancelled by user.',
                  progress: 'Cancelled by user.'
                }
              }
            }, 'local');
          }
          await waitFor(() => element('status').textContent === '后台任务已被用户取消。', 1000);
          console.log(JSON.stringify({
            afterClick,
              finalStatus: element('status').textContent,
              finalClass: element('status').className,
              finalCancelHidden: element('cancel-job-btn').hidden,
              removeCallsDelta: removeCalls - removeCallsBeforeClick,
          }));
        })().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        result = cast(dict[str, object], self._node_script(script))
        after_click = cast(dict[str, object], result["afterClick"])
        self.assertEqual(after_click["status"], "正在终止...")
        self.assertEqual(after_click["cancelHidden"], True)
        self.assertEqual(after_click["removeCallsDelta"], 0)
        self.assertEqual(after_click["storedActiveJob"], True)
        self.assertEqual(result["finalStatus"], "后台任务已被用户取消。")
        self.assertEqual(result["finalClass"], "error")
        self.assertEqual(result["finalCancelHidden"], True)
        self.assertEqual(result["removeCallsDelta"], 0)

    def test_chinese_localization_bulk_category_actions_and_preview_filter(self):
        script = self._popup_prefix(
            lang="zh",
            active_job={
                "status": "running",
                "stage": "llm",
                "progress": "Planning part 1/2 (50 bookmarks)...",
                "recoverable": True,
                "updated_at": "2099-01-01T00:00:00.000Z",
            },
        ) + """
        require('./extension/plan_lint.js');
        (async () => {
          await waitFor(() => element('status').textContent.includes('正在规划第 1/2 批'), 1000);
          const runningStatus = element('status').textContent;
          const endpointZh = element('endpoint-preview').textContent;
          onChangedListener({
            [ACTIVE_JOB_STORAGE_NAME]: { newValue: { status: 'succeeded', progress: 'AI plan generated.' } }
          }, 'local');
          await waitFor(() => element('status').textContent.includes('AI 整理计划已生成'), 1000);
          const doneStatus = element('status').textContent;
          const actions = [
            {
              action_type: 'move_bookmark', status: 'approved', confidence: 0.92,
              reason: 'React docs',
              bookmark_locator: { id: '1', title: 'React Guide', url: 'https://www.react.dev/learn' },
              from_path: '/Work/Inbox', to_path: '/Work/Frontend',
            },
            {
              action_type: 'move_bookmark', status: 'approved', confidence: 0.91,
              reason: 'Vite docs',
              bookmark_locator: { id: '2', title: 'Vite Guide', url: 'https://vitejs.dev/guide' },
              from_path: '/Work/Inbox', to_path: '/Work/Frontend',
            },
            {
              action_type: 'keep_for_review', status: 'blocked', confidence: 0.3,
              reason: 'Uncertain [Blocked by protected root loose-bookmark rule.]',
              bookmark_locator: { id: '3', title: 'Mystery', url: 'https://example.org/x' },
              from_path: '/收藏夹栏',
            },
            {
              action_type: 'create_folder', status: 'blocked', confidence: 0.9,
              reason: 'Deep folder [Exceeds folder depth limit.]',
              target_path: '/Work/A/B/C',
              details: { finalize_reason: 'depth-limit-exceeded' },
            },
          ];
          await element('plan-file').listeners.change({
            target: { files: [{ text: async () => JSON.stringify({ actions }) }] }
          });
          const previewText = element('preview-list').textContent;
          const filterVisible = !element('preview-filter').hidden;
          // Filter down to react.dev only (does not mutate loaded plan)
          element('preview-filter').value = 'react.dev';
          element('preview-filter').listeners.input();
          const filteredCount = element('preview-list').children[0].children.length;
          element('preview-filter').value = '';
          element('preview-filter').listeners.input();
          // Bulk reject the entire Frontend category (2 items)
          const frontendGroup = element('preview-list').children[0].children[0];
          const bulkBar = frontendGroup.children[2];
          bulkBar.children[0].click();
          const statusesAfterBulkReject = storage.bookmarkAdvisorLastPlan.plan.actions.slice(0, 2).map(a => a.status);
          console.log(JSON.stringify({
            runningStatus, doneStatus, endpointZh, filterVisible, filteredCount,
            hasDomain: previewText.includes('react.dev'),
            localizedGuardrail: previewText.includes('受顶层散书签保护规则拦截'),
            localizedDepth: previewText.includes('超出目录层级深度限制'),
            statusesAfterBulkReject,
          }));
        })().catch((error) => { console.error(error); process.exit(1); });
        """
        result = cast(dict[str, object], self._node_script(script))
        self.assertIn("正在规划第 1/2 批", str(result["runningStatus"]))
        self.assertIn("AI 整理计划已生成", str(result["doneStatus"]))
        self.assertIn("将依次尝试", str(result["endpointZh"]))
        self.assertTrue(result["filterVisible"])
        self.assertEqual(result["filteredCount"], 1)
        self.assertTrue(result["hasDomain"])
        self.assertTrue(result["localizedGuardrail"])
        self.assertTrue(result["localizedDepth"])
        self.assertEqual(result["statusesAfterBulkReject"], ["rejected", "rejected"])


if __name__ == "__main__":
    _ = unittest.main()
