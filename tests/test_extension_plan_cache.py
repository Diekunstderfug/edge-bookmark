"""Exercise generation caching without network access or a real bookmark tree."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_node(body):
    setup = r"""
      require('./extension/ai_planner.js');
      const AI = BookmarkAdvisorAI;
      const Cache = BookmarkAdvisor.AI.PlanCache;
      const snapshot = {
        folders: [{id:'f1',path:'/Work'},{id:'f2',path:'/Work/Tools'}],
        bookmarks: Array.from({length:120}, (_,index) => ({
          id:String(index+1),title:'page'+index,url:'https://example.org/hidden/'+index,
          domain:'example.org',folder_path:'/Work',folder_id:'f1',
        })),
      };
      const calls=[];
      const base = {
        snapshot,apiKey:'test-private-key',apiBaseUrl:'https://provider.test/v1',
        model:'test',maxRetries:0,apiStyle:'completions',
      };
      const generate = async options => (await AI.generateReviewedPlan({...base,...options})).reviewed_plan;
      function success(id) {
        return {ok:true,text:async()=>JSON.stringify({choices:[{text:JSON.stringify({
          summary:{overview:'classified'},junk:'discard this',
          activations:[{node_id:id,op:'move_bookmark',target:'/Work/Tools',confidence:0.93,
            reason:'belongs in tools',raw:'discard this'}],
        })}]})};
      }
      const send = async (_,request) => {
        const prompt=JSON.parse(request.body).prompt;
        const id=prompt.match(/^B ([0-9]+)\|/m)[1];
        calls.push(id);
        return success(id);
      };
      global.fetch=send;
    """
    result = subprocess.run(
        ["node", "-e", setup + "(async()=>{" + body + "})().catch(e=>{console.error(e);process.exit(1)})"],
        cwd=ROOT, capture_output=True, text=True, timeout=12,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class PlanCacheTest(unittest.TestCase):
    def test_unchanged_batches_hit_and_cached_activations_still_use_current_threshold(self):
        result = run_node("""
          const first=await generate();
          const warm=await generate({autoApproveThreshold:0.99});
          const reused=calls.length;
          snapshot.bookmarks[51].url += '?changed=1';
          const partial=await generate();
          const after=calls.slice(reused);
          await generate({refreshCache:true});
          const total=calls.length;
          const final=await generate();
          console.log(JSON.stringify({reused,after,total,final:final.summary.cache_hits,
            hits:[first,warm,partial].map(plan=>plan.summary.cache_hits),
            blocked:warm.summary.blocked_actions,ids:partial.actions.map(row=>row.bookmark_locator.id)}));
        """)
        self.assertEqual(result, {
            "reused": 3, "after": ["51"], "total": 7, "final": 3, "hits": [0, 3, 2],
            "blocked": 3, "ids": ["1", "51", "101"],
        })

    def test_scoped_identity_prompt_model_and_account_invalidation_and_revision_bypass(self):
        result = run_node("""
          snapshot.bookmarks.length=1;
          const inputs = [{},{},{model:'m2'},{apiKey:'other'},{apiBaseUrl:'https://other.test/v1'},
            {focusPath:'/Work'},{userInstruction:'archive'},{maxActions:15},
            {preferences:{planningStyle:'conservative'}},{classificationHistory:[{id:'1',edited:true}]}];
          const hits=[];
          for(const item of inputs) hits.push((await generate(item)).summary.cache_hits);
          const revision={...base,existingPlan:{actions:[]},userInstruction:'revise'};
          await AI.reviseReviewedPlan(revision);
          await AI.reviseReviewedPlan(revision);
          console.log(JSON.stringify({hits,calls:calls.length}));
        """)
        self.assertEqual(result["hits"], [0, 1] + [0] * 8)
        self.assertEqual(result["calls"], 11)

    def test_recover_only_valid_batches_after_failure_and_skip_pruned_responses(self):
        result = run_node("""
          global.fetch=async (...args)=>{
            if(JSON.parse(args[1].body).prompt.includes('Part: 3/3')) {
              await new Promise(resolve=>setTimeout(resolve,80));
              return {ok:false,status:403,text:async()=> 'forbidden'};
            }
            return send(...args);
          };
          let error;
          try {await generate()} catch (e) {error=e.message;}
          calls.length=0;
          global.fetch=send;
          const recovered=await generate();
          const retried=calls.slice();
          snapshot.bookmarks.length=1;
          global.fetch=async()=>success('invalid-id');
          const pruned=await generate();
          global.fetch=send;
          const fresh=await generate();
          console.log(JSON.stringify({retried,error,hits:recovered.summary.cache_hits,
            pruned:pruned.actions.length,fresh:fresh.actions.length}));
        """)
        self.assertEqual(result["retried"], ["101"])
        self.assertIn("403", result["error"])
        self.assertEqual((result["hits"], result["pruned"], result["fresh"]), (2, 0, 1))

    def test_failure_stops_remaining_batches_and_aborts_peers(self):
        result = run_node("""
          snapshot.bookmarks=Array.from({length:500},(_,i)=>({...snapshot.bookmarks[0],id:String(i+1)}));
          let stopped=0;
          global.fetch=async (_,request)=>{
            calls.push(1);
            if (calls.length===1) {
              await new Promise(resolve=>setTimeout(resolve,40));
              return {ok:false,status:401,text:async()=> 'bad token'};
            }
            return new Promise((_,reject)=>request.signal.addEventListener('abort',()=>{
              stopped++;
              reject(Object.assign(Error('cancelled'),{name:'AbortError'}));
            }));
          };
          let error;
          try {await generate()} catch(e){error=e.message;}
          await new Promise(resolve=>setTimeout(resolve,10));
          console.log(JSON.stringify({count:calls.length,stopped,error}));
        """)
        self.assertIn("401", result["error"])
        self.assertLessEqual(result["count"], 3)
        self.assertEqual(result["stopped"], result["count"] - 1)

    def test_session_roundtrip_expiration_limits_and_storage_failure(self):
        result = run_node("""
          let now=100;
          snapshot.bookmarks.length=1;
          const planCache=Cache.create({now:()=>now});
          await generate({planCache,userInstruction:'private instructions'});
          const records=planCache.changes();
          const restored=Cache.create({now:()=>now});
          restored.restore(JSON.parse(JSON.stringify(records)));
          const warm=await generate({planCache:restored,userInstruction:'private instructions'});
          now+=15*60*1000;
          const expired=await generate({planCache:restored,userInstruction:'private instructions'});
          const broken={get(){throw Error('get failed')},put(){throw Error('put failed')}};
          const fresh=await generate({planCache:broken});
          for(let i=1;i<=70;i++) restored.put(String(i).padStart(64,'0'),records[0].payload);
          const count=restored.changes().length;
          const oversize='a'.repeat(64);
          restored.put(oversize,{summary:{overview:'x'.repeat(70000)},activations:[]});
          console.log(JSON.stringify({records,warm:warm.summary.cache_hits,expired:expired.summary.cache_hits,
             fresh:fresh.actions.length,count,oversize:restored.get(oversize)}));
        """)
        self.assertEqual(result["count"], 64)
        self.assertIsNone(result["oversize"])
        self.assertEqual((result["warm"], result["expired"], result["fresh"]), (1, 0, 1))
        self.assertRegex(result["records"][0]["key"], r"^[a-f0-9]{64}$")
        for needle in ["test-private-key", "/hidden/", "private instructions", "discard this", "page0"]:
            self.assertNotIn(needle, json.dumps(result["records"]))

    def test_cached_references_revalidated_even_on_key_match(self):
        result = run_node("""
          snapshot.bookmarks.length=1;
          const planCache={
            get:()=>({activations:[{op:'move_bookmark',node_id:'old-id',target:'/Work/Old'}]}),
            put(){},
          };
          const plan=await generate({planCache});
          console.log(JSON.stringify([calls.length,plan.actions[0].bookmark_locator.id]));
        """)
        self.assertEqual(result, [1, "1"])

    def test_offscreen_worker_bridge_survives_document_recreation(self):
        result = run_node("""
          require('./extension/background/offscreen_client.js');
          const listeners = new Set();
          const origin = 'chrome-extension://test/offscreen.html';
          let receive;
          const sw = {
            runtime:{
              getURL:()=>origin, getContexts:async()=>[{}],
              sendMessage:msg=>new Promise(resolve=>receive(msg,{},resolve)),
              onMessage:{addListener:fn=>listeners.add(fn),removeListener:fn=>listeners.delete(fn)},
            },
            offscreen:{createDocument:async()=>{}},
          };
          global.chrome={runtime:{
            onMessage:{addListener:fn=>{receive=fn;}},
            sendMessage:async msg=>{
              let reply;
              for(const fn of listeners) fn(msg,{url:origin},value=>{reply=value;});
              return reply;
            },
          }};
          const client=BookmarkAdvisor.Background.OffscreenClient.create({
            chrome:sw,storage:{get:async()=>null,remove:async()=>{}},
          });
          const planCache=Cache.create();
          const hits=[];
          for (const id of ['first','second']) {
            delete require.cache[require.resolve('./extension/offscreen.js')];
            require('./extension/offscreen.js');
            const reply=await client.run({id},'generate',base,{planCache});
            hits.push(reply.reviewed_plan.summary.cache_hits);
            await new Promise(resolve => setImmediate(resolve));
          }
          console.log(JSON.stringify({calls:calls.length,hits,listeners:listeners.size}));
        """)
        self.assertEqual(result, {"calls": 3, "hits": [0, 3], "listeners": 0})


if __name__ == "__main__":
    unittest.main()
