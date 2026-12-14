"""Unit tests for the extracted reviewed-plan executor."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension"


class ExtensionPlanExecutorModuleTest(unittest.TestCase):
    def _node_eval(self, body: str) -> Any:
        script = f"""
          require({json.dumps(str(EXTENSION / 'shared' / 'plan_schema.js'))});
          require({json.dumps(str(EXTENSION / 'shared' / 'path_utils.js'))});
          require({json.dumps(str(EXTENSION / 'background' / 'execution_policy.js'))});
          require({json.dumps(str(EXTENSION / 'background' / 'plan_executor.js'))});
          (async () => {{
            {body}
          }})().catch((error) => {{
            console.log(JSON.stringify({{ uncaught: error.message, name: error.name }}));
          }});
        """
        completed = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(completed.stdout.strip().splitlines()[-1])

    def test_live_read_once_per_move_and_only_verified_replays_are_unchanged(self) -> None:
        result = self._node_eval(
            """
            require('./extension/background/bookmark_tree.js');
            require('./extension/background/action_handlers.js');
            const bg = BookmarkAdvisor.Background;
            const page = {id:'b', title:'Docs', url:'https://example.org/docs', parentId:'Inbox'};
            const calls = [];
            const checkpoints = [];
            const api = {
              getTree: async () => [{id:'0', children:[{id:'1', title:'Work',
                children:['Inbox','Code','Other'].map(id=>({id,title:id}))}]}],
              get: async id => { calls.push('get:' + id); return [{...page}]; },
              move: async (id, {parentId}) => { calls.push('move:' + parentId); page.parentId=parentId; },
            };
            const bookmarkTree = bg.BookmarkTree.create({api, normalizeUrl: url=>url});
            const undoLog = {recordMovedNode: async (_exec, _action, before) => {
              calls.push('undo:' + before.parentId); return 'undo-1';
            }};
            const executor = bg.PlanExecutor.create({
              bookmarkApi:api, bookmarkTree,
              actionHandlers:bg.ActionHandlers.create({
                bookmarkApi:api, bookmarkTree, undoLog, executionPolicy:bg.ExecutionPolicy,
              }),
              confirmClassifications:async rows => calls.push('history:' + rows.size),
              checkpointStore:{save:async cp=>checkpoints.push(cp.done), clear:async()=>{}},
              saveReport:async()=>{},
            });
            const action={action_type:'move_bookmark', status:'approved',
              bookmark_locator:{id:page.id,title:page.title,url:page.url,folder_path:'/Work/Inbox'},
              from_path:'/Work/Inbox',to_path:'/Work/Code'};
            const run = actions=>executor.execute({actions},{focusPath:'/Work'});
            const first=await run([action,action]);
            const replay=await run([action]);
            page.parentId='Other';
            const changedParent=await run([action]);
            page.parentId='Code'; page.url+='-changed';
            const changedUrl=await run([action]);
            console.log(JSON.stringify({
              calls, checkpoints, first:first.succeeded.map(row=>!!row.unchanged),
              replay:replay.succeeded[0].unchanged,
              errors:[changedParent, changedUrl].map(report=>report.failures[0].error),
            }));
            """
        )
        self.assertEqual(result["calls"], [
            "get:b", "undo:Inbox", "move:Code", "get:b", "history:1", "get:b", "get:b", "get:b",
        ])
        self.assertEqual(result["checkpoints"], [0, 1, 2, 0, 1, 0, 1, 0, 1])
        self.assertEqual(result["first"], [False, True])
        self.assertTrue(result["replay"])
        self.assertTrue(all("did not match" in error for error in result["errors"]))

    def test_review_only_avoids_tree_and_cancellation_still_checks_each_boundary(self) -> None:
        result = self._node_eval(
            """
            require('./extension/background/action_handlers.js');
            const bg=BookmarkAdvisor.Background;
            const bookmarkApi={getTree:async()=>{throw new Error('unexpected tree read')}};
            const bookmarkTree={};
            const executor=bg.PlanExecutor.create({
              bookmarkApi,bookmarkTree,
              actionHandlers:bg.ActionHandlers.create({
                bookmarkApi,bookmarkTree,undoLog:{},executionPolicy:bg.ExecutionPolicy,
              }),
              checkpointStore:{save:async()=>{},clear:async()=>{}},saveReport:async()=>{},
            });
            const action={action_type:'keep_for_review',status:'approved',details:{review_agreed:true}};
            const plan={actions:[action,action,action]};
            let checks=0;
            const report=await executor.execute(plan,{shouldCancel:async()=>{checks++;return false}});
            const cancellations=[];
            for(const stopAfter of [1,3]) {
              let done=0;
              try {
                await executor.execute(plan,{
                  onProgress:async text=>{if(text.startsWith('Executing action')) done++;},
                  shouldCancel:async()=>done>=stopAfter,
                });
              } catch(error) { cancellations.push([done,error.name]); }
            }
            console.log(JSON.stringify({
              checks,unchanged:report.succeeded.map(row=>row.unchanged),cancellations,
            }));
            """
        )
        self.assertEqual(result, {
            "checks": 5, "unchanged": [True] * 3,
            "cancellations": [[1, "AbortError"], [3, "AbortError"]],
        })

    def test_executor_applies_only_executable_actions_in_contract_order(self) -> None:
        result = self._node_eval(
            """
            const calls = [];
            const checkpoints = [];
            const progress = [];
            let report = null;
            const executor = BookmarkAdvisor.Background.PlanExecutor.create({
              actionHandlers: { apply: async (action) => calls.push(action.action_type) },
              bookmarkApi: { getTree: async () => [{ id: '0', title: '', children: [] }] },
              bookmarkTree: { buildFolderPathIndex: () => ({ pathToId: new Map(), idToPath: new Map() }) },
              checkpointStore: {
                save: async (value) => checkpoints.push(JSON.parse(JSON.stringify(value))),
                clear: async () => checkpoints.push('cleared'),
              },
              saveReport: async (value) => { report = value; },
              createExecutionId: () => 'exec-fixed',
              now: (() => { let value = 0; return () => new Date(1000 + value++ * 1000); })(),
            });
            const plan = {
              plan_version: '2', plan_kind: 'reviewed',
              actions: [
                { action_id: 'move', action_type: 'move_bookmark', status: 'approved', reason: 'x', confidence: 1,
                  bookmark_locator: { id: 'b1' }, to_path: '/收藏夹栏/B' },
                { action_id: 'rename', action_type: 'rename_folder', status: 'edited', reason: 'x', confidence: 1,
                  folder_locator: { id: 'f1' }, to_name: 'New' },
                { action_id: 'skip', action_type: 'create_folder', status: 'proposed', reason: 'x', confidence: 1,
                  target_path: '/收藏夹栏/Skipped' },
                { action_id: 'review', action_type: 'keep_for_review', status: 'approved', reason: 'x', confidence: 1,
                  details: { review_agreed: true } },
              ],
            };
            const returned = await executor.execute(plan, {
              onProgress: async (message) => progress.push(message),
            });
            console.log(JSON.stringify({ calls, checkpoints, progress, report, returned }));
            """
        )
        self.assertEqual(result["calls"], ["rename_folder", "move_bookmark", "keep_for_review"])
        self.assertEqual(result["checkpoints"][0]["totalActions"], 3)
        self.assertEqual(result["checkpoints"][-1], "cleared")
        self.assertEqual(len(result["returned"]["succeeded"]), 3)
        self.assertEqual(result["report"], result["returned"])
        self.assertEqual(result["progress"][0], "Starting plan execution...")
        self.assertEqual(result["progress"][-1], "Execution report saved for popup restore.")

    def test_stop_on_failure_requires_literal_true_and_preserves_current_behavior(self) -> None:
        result = self._node_eval(
            """
            async function run(stopValue) {
              const calls = [];
              const executor = BookmarkAdvisor.Background.PlanExecutor.create({
                actionHandlers: { apply: async (action) => {
                  calls.push(action.action_id);
                  if (action.action_id === 'first') throw new Error('boom');
                } },
                bookmarkApi: { getTree: async () => [{ id: '0', title: '', children: [] }] },
                bookmarkTree: { buildFolderPathIndex: () => ({ pathToId: new Map(), idToPath: new Map() }) },
                checkpointStore: { save: async () => {}, clear: async () => {} },
                saveReport: async () => {}, createExecutionId: () => 'exec-fixed',
              });
              const report = await executor.execute({
                plan_version: '2', summary: { stop_on_failure: stopValue }, actions: [
                  { action_id: 'first', action_type: 'move_bookmark', status: 'approved', bookmark_locator: { id: '1' } },
                  { action_id: 'second', action_type: 'move_bookmark', status: 'approved', bookmark_locator: { id: '2' } },
                ],
              });
              return { calls, succeeded: report.succeeded.length, failures: report.failures.length };
            }
            console.log(JSON.stringify({ literal: await run(true), truthy: await run('true'), absent: await run(undefined) }));
            """
        )
        self.assertEqual(result["literal"], {"calls": ["first"], "succeeded": 0, "failures": 1})
        self.assertEqual(result["truthy"]["calls"], ["first", "second"])
        self.assertEqual(result["absent"]["calls"], ["first", "second"])

    def test_executor_uses_injected_cancellation_boundary(self) -> None:
        result = self._node_eval(
            """
            let checks = 0;
            const executor = BookmarkAdvisor.Background.PlanExecutor.create({
              actionHandlers: { apply: async () => {} },
              bookmarkApi: { getTree: async () => [{ id: '0', title: '', children: [] }] },
              bookmarkTree: { buildFolderPathIndex: () => ({ pathToId: new Map(), idToPath: new Map() }) },
              checkpointStore: { save: async () => {}, clear: async () => {} },
              saveReport: async () => {}, createExecutionId: () => 'exec-fixed',
            });
            try {
              await executor.execute({ plan_version: '2', actions: [] }, {
                shouldCancel: async () => ++checks === 1,
              });
            } catch (error) {
              console.log(JSON.stringify({ name: error.name, message: error.message, checks }));
            }
            """
        )
        self.assertEqual(
            result,
            {"name": "AbortError", "message": "Cancelled by user.", "checks": 1},
        )

    def test_post_execution_deterministic_sort_preserves_subfolders_and_records_undo(self) -> None:
        result = self._node_eval(
            """
            require('./extension/background/bookmark_tree.js');
            require('./extension/background/action_handlers.js');
            const bg = BookmarkAdvisor.Background;
            const children = [
              { id: 'f-sub', title: 'Subfolder' },
              { id: 'b-z', title: 'Zeta', url: 'https://z.example' },
              { id: 'b-a', title: 'Alpha', url: 'https://a.example' },
              { id: 'b-m', title: 'Middle', url: 'https://m.example' },
            ];
            const moveCalls = [];
            const reorderRecords = [];
            const api = {
              getTree: async () => [{ id: '0', children: [{ id: '1', title: 'Work', children: [{ id: 'f-dest', title: 'Dest', children }] }] }],
              getChildren: async (id) => (id === 'f-dest' ? children.slice() : []),
              move: async (id, dest) => { moveCalls.push([id, dest]); },
            };
            const bookmarkTree = bg.BookmarkTree.create({ api, normalizeUrl: (u) => u });
            const executor = bg.PlanExecutor.create({
              bookmarkApi: api,
              bookmarkTree,
              actionHandlers: { apply: async () => ({ folderId: 'f-dest' }) },
              recordReorderedFolder: async (execId, action, before) => reorderRecords.push({ execId, action, before }),
              checkpointStore: { save: async () => {}, clear: async () => {} },
              saveReport: async () => {},
              createExecutionId: () => 'exec-sort',
            });
            const plan = {
              plan_version: '2',
              actions: [{
                action_id: 'm1', action_type: 'move_bookmark', status: 'approved',
                bookmark_locator: { id: 'b-a' }, to_path: '/Work/Dest',
              }],
            };
            const report = await executor.execute(plan, { focusPath: '/Work', sortOrder: 'alpha-asc' });
            console.log(JSON.stringify({
              sortedFolders: report.sorted_folders,
              moveCalls,
              reorderRecords,
            }));
            """
        )
        self.assertEqual(result["sortedFolders"], 1)
        self.assertEqual(
            result["moveCalls"],
            [
                ["f-sub", {"parentId": "f-dest", "index": 0}],
                ["b-a", {"parentId": "f-dest", "index": 1}],
                ["b-m", {"parentId": "f-dest", "index": 2}],
                ["b-z", {"parentId": "f-dest", "index": 3}],
            ],
        )
        self.assertEqual(
            result["reorderRecords"][0]["before"],
            {"id": "f-dest", "childIds": ["f-sub", "b-z", "b-a", "b-m"]},
        )


if __name__ == "__main__":
    unittest.main()
