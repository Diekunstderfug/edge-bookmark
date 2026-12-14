"""Regression cases for AI classifications that must remain reviewable."""

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def evaluate(body):
    script = r"""
        require('./extension/ai/plan_compiler.js');
        const compiler = BookmarkAdvisor.AI.PlanCompiler.create({
          getFastRules: () => ({protected_paths: [], folder_relocations: [], bookmark_relocations: []}),
          log: () => {},
        });
        const snapshot = {
          focus_path: '/Work',
          folders: [{id:'f1', name:'Code', path:'/Work/Code'}],
          bookmarks: ['a','b'].map(id => ({
            id, title: 'Page ' + id, folder_path: '/Work',
            url: 'https://example.org/', normalized_url: 'https://example.org/',
          })),
        };
        const compile = activations => compiler.compileActivationPlan({activations}, snapshot);
        const finalize = draft => compiler.finalizeDraftPlan({draft, snapshot, autoApproveThreshold: 0});
        const move = {op:'move_bookmark', node_id:'a', target:'/Work/Code', confidence:0.95};
        const duplicate = {op:'remove_duplicate', node_id:'a', duplicate_of_id:'b', confidence:0.99};
    """
    return json.loads(subprocess.check_output(
        ["node", "-e", script + body], cwd=ROOT, text=True, timeout=15,
    ))


class ActivationAccuracyTest(unittest.TestCase):
    def test_review_replaces_old_moves_and_keeps_each_locator(self):
        actions = evaluate("""
            const previous = finalize(compile([
              move, {op:'rename_folder', node_id:'f1', target:'Other', confidence:0.98},
            ]));
            const review = compile(['a','b','f1'].map(node_id => ({
              op:'keep_for_review', node_id, confidence:0.3,
            })));
            const plan = finalize(compiler.mergeRevisionDraft(previous, review));
            console.log(JSON.stringify(plan.actions));
        """)
        self.assertEqual([a['action_type'] for a in actions], ['keep_for_review'] * 3)
        self.assertEqual([a['bookmark_locator']['title'] for a in actions[:2]], ['Page a', 'Page b'])
        self.assertEqual(actions[2]['folder_locator']['id'], 'f1')
        self.assertEqual([a['from_path'] for a in actions], ['/Work', '/Work', '/Work/Code'])
        self.assertTrue(all(a['status'] == 'blocked' for a in actions))

    def test_invalid_confidence_cannot_pass_even_at_zero_threshold(self):
        actions = evaluate("""
            const values = [undefined, null, '', true, [1], -0.01, 95, '95%', NaN, Infinity];
            console.log(JSON.stringify(values.map(confidence =>
              finalize(compile([{...move, confidence}])).actions[0])));
        """)
        for action in actions:
            self.assertEqual(action['action_type'], 'keep_for_review')
            self.assertEqual(action['status'], 'blocked')
            self.assertEqual(action['bookmark_locator']['id'], 'a')

    def test_duplicate_needs_distinct_retained_copy_with_matching_url(self):
        results = evaluate("""
            const classify = (...rows) => finalize(compile(rows)).actions.map(a => a.action_type);
            const cases = [
              classify(duplicate),
              classify({...duplicate, duplicate_of_id:'a'}),
              classify(duplicate, {...duplicate, node_id:'b', duplicate_of_id:'a'}),
            ];
            snapshot.bookmarks[0].url += '#/first';
            snapshot.bookmarks[1].url += '#/second';
            cases.push(classify(duplicate));
            for (const b of snapshot.bookmarks) b.url = b.normalized_url = '';
            cases.push(classify(duplicate));
            console.log(JSON.stringify(cases));
        """)
        review = 'keep_for_review'
        self.assertEqual(results, [['remove_duplicate'], [review], [review, review], [review], [review]])

    def test_revision_keeps_rejections_and_accepted_review_rows(self):
        actions = evaluate("""
            const previous = compile([move, {op:'keep_for_review', node_id:'b', confidence:0.1}]);
            previous.actions[0].status = 'rejected';
            previous.actions[0].details.rejection_reason = 'Different project';
            previous.actions[1].status = 'approved';
            previous.actions[1].details.review_agreed = true;
            const repeated = compile([move]);
            console.log(JSON.stringify(finalize(compiler.mergeRevisionDraft(previous, repeated)).actions));
        """)
        self.assertEqual([a['status'] for a in actions], ['rejected', 'approved'])
        self.assertEqual(actions[0]['details']['rejection_reason'], 'Different project')
        self.assertTrue(actions[1]['details']['review_agreed'])

    def test_conflicting_moves_and_internal_urls_are_not_approved(self):
        results = evaluate("""
            require('./extension/ai/batching.js');
            const rows = [move, {...move, target:'/Work/Other', confidence:0.99}];
            const merged = BookmarkAdvisor.AI.Batching.mergeActivationPayloads(
              rows.map(row => ({activations:[row]})));
            const cases = [finalize(compile(rows)), finalize(compile(merged.activations)),
              finalize(compile([move, {op:'keep_for_review',node_id:'a',confidence:0.2}]))];
            snapshot.bookmarks[0].review_status = 'skipped_internal';
            cases.push(finalize(compile([move])));
            console.log(JSON.stringify(cases.map(plan=>plan.actions)));
        """)
        for actions in results:
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0]["status"], "blocked")
            self.assertEqual(actions[0]["action_type"], "keep_for_review")
            self.assertEqual(actions[0]["bookmark_locator"]["id"], "a")

    def test_destination_requires_an_existing_or_approved_new_folder(self):
        results = evaluate("""
            const newMove={...move,target:'/Work/New'};
            const create={op:'create_folder',target:'/Work/New',confidence:0.98};
            const cases = [compile([move]), compile([newMove]), compile([newMove,create]),
              compile([newMove,{...create, confidence:0.2}])];
            console.log(JSON.stringify(cases.map(draft=>compiler.finalizeDraftPlan({
              draft,snapshot,autoApproveThreshold:0.85,
            }).actions[0])));
        """)
        self.assertEqual([row["status"] for row in results], ["approved", "blocked", "approved", "blocked"])
        self.assertEqual(results[1]["details"]["finalize_reason"], "unconfirmed-destination")

    def test_protected_roots_need_opt_in_and_duplicate_folder_paths_are_ambiguous(self):
        results = evaluate("""
            const guarded = BookmarkAdvisor.AI.PlanCompiler.create({
              getFastRules:()=>({protected_paths:['/Work'],folder_relocations:[],bookmark_relocations:[]}),
              log:()=>{},
            });
            const run = preferences => guarded.finalizeDraftPlan({
              draft:compile([move]),snapshot,autoApproveThreshold:0.85,preferences,
            }).actions[0];
            const allowed={protectRootLooseBookmarks:'no'};
            const cases=[run(),run(allowed)];
            snapshot.folders.push({id:'f2',path:'/Work/Code',name:'Code'});
            cases.push(run(allowed));
            console.log(JSON.stringify(cases));
        """)
        self.assertEqual([row["status"] for row in results], ["blocked", "approved", "blocked"])
        self.assertIn("Multiple folders", results[2]["reason"])

    def test_single_forced_destination_conflict_and_explicit_rejection(self):
        results = evaluate("""
            const rules = {protected_paths:[], folder_relocations:[], bookmark_relocations:[]};
            const guarded = BookmarkAdvisor.AI.PlanCompiler.create({getFastRules:()=>rules,log:()=>{}});
            const run = draft => guarded.finalizeDraftPlan({draft,snapshot,autoApproveThreshold:0.85}).actions;
            rules.bookmark_relocations.push({match:{title_equals:'Page a'},to:'/Work/Required'});
            const one = run(compile([move]));
            const rejected = compile([move]);
            rejected.actions[0].status = 'rejected';
            const two = run(rejected);
            rules.bookmark_relocations.push({match:{title_equals:'Page a'},to:'/Work/Elsewhere'});
            const three = run(compile([move]));
            console.log(JSON.stringify([one,two,three]));
        """)
        self.assertEqual([len(rows) for rows in results], [1, 1, 1])
        self.assertEqual(results[0][0]["to_path"], "/Work/Required")
        self.assertEqual(results[1][0]["status"], "rejected")
        self.assertEqual(results[2][0]["action_type"], "keep_for_review")


if __name__ == "__main__":
    unittest.main()
