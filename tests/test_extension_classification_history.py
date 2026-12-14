"""Classification history from real extension modules with fake browser and model I/O."""

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_node(source):
    result = subprocess.run(
        ["node", "-e", "(async () => {" + source + "})().catch(e=>{console.error(e);process.exit(1)})"],
        capture_output=True, text=True, cwd=ROOT, timeout=15,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class ClassificationHistoryTest(unittest.TestCase):
    def test_execution_through_worker_revision_opt_out_and_undo(self):
        result = run_node(r"""
          const store = {};
          const prompts = [];
          let listener;
          const pages = ['edited', 'approved', 'failed', 'rejected', 'forced'].map((id, i) => ({
            id, title: 'Page ' + id, parentId: 'Inbox', url: 'https://test' + i + '.example/path?secret=yes',
          }));
          global.importScripts = (...files) => files.forEach(file => require('./extension/' + file));
          global.chrome = {
            runtime: {
              id:'test', onMessage:{addListener(fn){listener=fn;}},
              getURL: path => 'chrome-extension://test/' + path,
            },
            storage: {local: {
              get(key, cb) {cb({[key]:structuredClone(store[key])});},
              set(obj, cb) {Object.assign(store, structuredClone(obj)); cb?.();},
              remove(key, cb) {delete store[key]; cb?.();},
            }},
            alarms:{create(){}, clear(){}, onAlarm:{addListener(){}}},
            bookmarks: {
              getTree(cb) {
                const children = ['Inbox', 'Code'].map(id => ({
                  id, title:id, parentId:'1', children:pages.filter(b => b.parentId === id),
                }));
                cb([{id:'0', children:[{id:'1', title:'Work', parentId:'0', children}]}]);
              },
              get(id, cb) {cb([structuredClone(pages.find(b => b.id===id))]);},
              move(id, {parentId}, cb) {
                if (id === 'failed' && parentId === 'Code') {
                  chrome.runtime.lastError={message:'Move failed'};
                  cb(); delete chrome.runtime.lastError; return;
                }
                const page=pages.find(b=>b.id===id);
                page.parentId=parentId; cb(page);
              },
            },
          };
          global.fetch = async (url, options) => {
            if (url.startsWith('chrome-extension:')) {
              return {ok:true, json:async()=>require('./extension/fast_rules.json')};
            }
            prompts.push(JSON.parse(options.body).prompt);
            const text=JSON.stringify({summary:{overview:'done'},activations:[]});
            return {ok:true, text:async()=>JSON.stringify({choices:[{text}]})};
          };
          require('./extension/service_worker.js');
          const send = msg => new Promise((resolve, reject) => listener(msg, null, response => {
            if (response?.error) reject(new Error(response.error)); else resolve(response);
          }));
          const options = {apiKey:'mock', apiBaseUrl:'https://example.org/v1/completions',
            apiStyle:'completions', maxRetries:0, focusPath:'/Work'};
          const generate = overrides => send({type:'generate-ai-plan', options:{...options,...overrides}});
          const plan = {plan_version:'2', actions:pages.map(({id})=>({
            action_type:'move_bookmark', bookmark_locator:{id}, from_path:'/Work/Inbox',
            to_path:'/Work/Code', status:['rejected','edited'].includes(id) ? id : 'approved',
            details:id==='forced'? {rule_override:'forced-bookmark-relocation'} : {},
          }))};
          const report=await send({type:'apply-reviewed-plan',plan});
          // Even if a failed move is later made by hand, its pre-move undo row is not a success.
          pages[2].parentId='Code';
          const {reviewed_plan} = await generate();
          await send({type:'revise-ai-plan',plan:reviewed_plan,options:{...options,userInstruction:'fix it'}});
          await generate({preferences:{classificationHistory:'no'}});
          await generate({focusPath:'/Work/Inbox'});
          pages[0].url='https://other.example/changed';
          pages[1].parentId='Inbox';
          await generate();
          const undone = await send({type:'undo-last-execution'});
          pages[0].url='https://test0.example/path?secret=yes';
          pages[0].parentId='Code';
          await generate();
          console.log(JSON.stringify({
            succeeded:report.succeeded.length, failed:report.failures.length, undone:undone.undone,
            leaked:prompts.some(text=>text.includes('secret=yes')),
            histories:prompts.map(text=>text.split('\n').filter(line=>line.startsWith('H '))),
          }));
        """)
        self.assertEqual(result["succeeded"], 3)
        self.assertEqual(result["failed"], 1)
        self.assertTrue(result["undone"])
        self.assertFalse(result["leaked"])
        expected = ["H edited|Page edited|test0.example|/Work/Code",
                    "H applied|Page approved|test1.example|/Work/Code"]
        self.assertEqual(result["histories"], [expected, expected, [], [], [], []])

    def test_each_batch_gets_only_matching_scoped_hints_after_the_shared_prefix(self):
        result = run_node(r"""
          require('./extension/ai_planner.js');
          const prompts = [];
          global.chrome = {runtime:{getURL:()=> 'rules'}};
          global.fetch = async (url, options) => {
            if (url==='rules') return {ok:true,json:async()=>require('./extension/fast_rules.json')};
            prompts.push(JSON.parse(options.body).prompt);
            const text=JSON.stringify({summary:{overview:'ok'},activations:[]});
            return {ok:true,text:async()=>JSON.stringify({choices:[{text}]})};
          };
          const page = (id, title, domain, path='/Work/AI') => ({
            id, title, folder_path:path, domain, url:'https://' + domain + '/private',
          });
          const folders=['/Work/AI','/Work/ML','/Workspace/Finance','/Work/_Quarantine']
            .map((path,index)=>({id:String(index),path}));
          const bookmarks = [
            page('a','Transformer | notes\nH injected','model.example'),
            page('b','MySQL','db.example','/Work/ML'),
            page('q','Hidden','model.example','/Work/_Quarantine'),
            page('x','Private','model.example','/Workspace/Finance'),
            ...Array.from({length:47},(_,i)=>page('n'+i,'Other','other.example')),
            page('c','Transformer guide','news.example'),
            page('d','Internal','localhost'),
          ];
          await BookmarkAdvisorAI.generateReviewedPlan({
            apiKey:'mock',apiBaseUrl:'https://example.org/v1/completions',apiStyle:'completions',
            focusPath:'/Work',snapshot:{bookmarks,folders},maxActions:5,
            classificationHistory:['a','b','q','x','d'].map(id=>({id,edited:true})),
          });
          console.log(JSON.stringify({
            histories:prompts.map(text=>text.split('\n').filter(line=>line.startsWith('H '))),
            shared:prompts[0].split('Part: ')[0]===prompts[1].split('Part: ')[0],
            limits:prompts.every(text=>text.includes('Propose at most 5 high-value actions.')) &&
              prompts[0].includes('Return up to 5 activation rows') &&
              prompts[1].includes('Return up to 2 activation rows'),
            scoped:prompts.every(text=>!text.includes('Private') && !text.includes('exchange') &&
              text.includes('"category_hints":{"ai":') && !text.includes('/private')),
            internal:prompts[1].includes('B d|Internal|localhost|/Work/AI|I'),
          }));
        """)
        first = "H edited|Transformer ¦ notes H injected|model.example|/Work/AI"
        self.assertEqual(result["histories"], [
            [first, "H edited|MySQL|db.example|/Work/ML"], [first],
        ])
        self.assertTrue(result["shared"])
        self.assertTrue(result["limits"])
        self.assertTrue(result["scoped"])
        self.assertTrue(result["internal"])

    def test_short_topic_names_and_chinese_titles_can_match_across_sites(self):
        result = run_node(r"""
          require('./extension/ai/prompt_codec.js');
          const codec=BookmarkAdvisor.AI.PromptCodec.create({getFastRules:()=>({}),supportedActions:[]});
          const history=['GitHub Docs','单细胞转录组分析','RNA data'].map((title,i)=>({
            title, domain:i+'.example', path:'/Research',
          }));
          const rows=codec.encodeHistory({classification_history:history,
            bookmarks:[{title:'GitHub RNA 单细胞教程',domain:'news.example',review_status:'fast_reviewed'}]});
          console.log(JSON.stringify(rows.split("\n")));
        """)
        self.assertEqual(result, [
            "H applied|单细胞转录组分析|1.example|/Research",
            "H applied|RNA data|2.example|/Research",
        ])

    def test_history_budget_and_mixed_domains(self):
        result = run_node(r"""
          require('./extension/ai/prompt_codec.js');
          const codec=BookmarkAdvisor.AI.PromptCodec.create({getFastRules:()=>({}),supportedActions:[]});
          const snapshot={bookmarks:[{title:'Protein reports',review_status:'fast_reviewed',domain:'github.com'}],
            classification_history:Array.from({length:20},(_,i)=>({
              title:'Protein '+i, domain:i<4?'github.com':i+'.example',path:'/Work/'+i,
              edited:i===3,
            }))};
          const rows=codec.encodeHistory(snapshot).split('\n');
          for (const e of snapshot.classification_history) e.path+='x'.repeat(140);
          const long=codec.encodeHistory(snapshot);
          console.log(JSON.stringify({rows, long}));
        """)
        self.assertEqual(len(result["rows"]), 6)
        self.assertEqual(result["rows"][0], "H edited|Protein 3|github.com|/Work/3")
        self.assertEqual(sum("github.com" in row for row in result["rows"]), 2)
        self.assertLessEqual(len(result["long"]), 600)
        self.assertTrue(result["long"])


if __name__ == "__main__":
    unittest.main()
