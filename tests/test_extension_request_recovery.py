"""Exercise retries and format selection with synthetic provider responses."""

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_node(body):
    script = r"""
      require('./extension/ai_planner.js');
      const generate = (overrides = {}, count = 1) => BookmarkAdvisorAI.generateReviewedPlan({
        apiKey: 'test', apiBaseUrl: 'https://test.example/v1', model: 'test',
        refreshCache: true,
        snapshot: { folders: [], bookmarks: Array.from({length:count}, (_, i) => ({
          id: String(i + 1), title:'Example', url:'https://site.example/' + i, folder_path:'/Work',
        })) },
        ...overrides,
      });
      const failure = (status, after) => ({
        ok: false, status, headers: {'Retry-After':after},
        text: async () => JSON.stringify({error:{message:'Mock error'}}),
      });
      const success = (activations = []) => {
        const content = JSON.stringify({summary:{overview:'ok'},activations});
        return {ok:true,text:async()=>JSON.stringify({choices:[{message:{content}}],output_text:content})};
      };
      async function expectedError(options) {
        try { await generate(options); } catch(error) {return {name:error.name,message:error.message};}
        throw Error('Expected request failure');
      }
    """
    result = subprocess.run(
        ["node", "-e", script + "(async()=>{" + body + "})().catch(e=>{console.error(e);process.exit(1)})"],
        cwd=ROOT, capture_output=True, text=True, timeout=8,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class RequestRecoveryTest(unittest.TestCase):
    def test_validation_reuses_compatible_protocol_and_clamps_retry_count(self):
        result = run_node("""
          const calls=[];
          global.fetch=async (_, options)=>{
            const {messages, response_format:format}=JSON.parse(options.body);
            calls.push([format.type,messages[1].content.includes('Validation errors')]);
            if(format.type==='json_object') return failure(400);
            return success([{op:'move_bookmark',node_id:'unknown',target:'/Work/Code',confidence:1}]);
          };
          let writes=0;
          const result=await generate({maxRetries:99,planCache:{put(){writes+=1;}}});
          console.log(JSON.stringify({calls,rows:result.reviewed_plan.actions.length,writes}));
        """)
        self.assertEqual(result["calls"], [
            ["json_object", False], ["json_schema", False], *[["json_schema", True]] * 3,
        ])
        self.assertEqual(result["rows"], 0)
        self.assertEqual(result["writes"], 0, "A pruned response must not enter the cache")

    def test_all_compatibility_errors_exhaust_chain_only_once(self):
        result = run_node("""
          const statuses = [501,404,405,415,422];
          let count=0;
          global.fetch=async () => failure(statuses[count++ % statuses.length]);
          const error=await expectedError({maxRetries:3});
          console.log(JSON.stringify({count,error}));
        """)
        self.assertEqual(result["count"], 5)
        self.assertIn("422", result["error"]["message"])

    def test_temporary_errors_retry_same_format_once_independent_of_lint(self):
        result = run_node("""
          const calls=[];
          global.fetch=async (_, options)=>{
            calls.push(JSON.parse(options.body).response_format.type);
            if (calls.length===1) throw new TypeError('Network disconnected');
            if (calls.length===2) return success();
            return failure(503,'0');
          };
          await generate({maxRetries:0});
          const error=await expectedError({maxRetries:3});
          console.log(JSON.stringify({calls,error}));
        """)
        self.assertEqual(result["calls"], ["json_object"] * 4)
        self.assertIn("503", result["error"]["message"])

    def test_long_retry_after_and_cancellation_never_resend(self):
        result = run_node("""
          let count=0;
          global.fetch=async () => failure(429, ++count === 1 ? '90' : '9');
          const long=await expectedError({});
          const controller=new AbortController();
          const cancelled=await expectedError({signal:controller.signal,onProgress:message=>{
            if (message.includes('Retrying')) setTimeout(()=>controller.abort(), 5);
          }});
          console.log(JSON.stringify({count,long,cancelled}));
        """)
        self.assertEqual(result["count"], 2)
        self.assertIn("429", result["long"]["message"])
        self.assertIn("retry after 90s", result["long"]["message"])
        self.assertEqual(result["cancelled"]["name"], "AbortError")

    def test_batches_share_retry_after_deadline(self):
        result = run_node("""
          let release;
          const gate=new Promise(resolve=>{release=resolve;});
          const starts=[];
          global.fetch=async ()=>{
            starts.push(Date.now());
            if (starts.length===1) return failure(429,'0.08');
            await gate;
            return success();
          };
          await generate({maxRetries:0,onProgress:message=>{
            if (message.includes('Retrying')) release();
          }}, 250);
          console.log(JSON.stringify(starts.map(time=>time-starts[0])));
        """)
        self.assertEqual(len(result), 6)
        # Up to three workers could already have started when the first 429 arrived.
        self.assertGreaterEqual(result[3], 80)

    def test_successful_format_reused_only_within_the_job(self):
        result = run_node("""
          const calls=[];
          global.fetch=async (_, options)=>{
            const type=JSON.parse(options.body).response_format?.type || 'plain';
            calls.push(type);
            return type==='plain' ? success() : failure(400);
          };
          await generate({},500);
          const first=calls.splice(0);
          await generate();
          console.log(JSON.stringify({first,second:calls}));
        """)
        self.assertEqual(result["first"].count("plain"), 10)
        self.assertLessEqual(result["first"].count("json_object"), 3)
        self.assertLessEqual(result["first"].count("json_schema"), 3)
        self.assertEqual(result["second"], ["json_object", "json_schema", "plain"])

    def test_strict_formats_declare_all_fields_without_changing_local_schema(self):
        result = run_node("""
          const schema=BookmarkAdvisorAI._activationResponseSchema();
          const client=BookmarkAdvisor.AI.ProviderClient.create({fetch:async (_,options)=>{
            const body=JSON.parse(options.body);
            const format=body.response_format?.json_schema || body.text.format;
            const item=format.schema.properties.activations.items;
            return {ok:true,text:async()=>JSON.stringify({keys:Object.keys(item.properties),required:item.required})};
          }});
          const results=[];
          for (const attempt of ['chat_json_schema','responses_json_schema']) {
            results.push(await client.requestCompatibleAttempt({
              attempt,apiBaseUrl:'https://test.example/v1',schema,model:'mock',apiKey:'test',
            }));
          }
          console.log(JSON.stringify({results,local:schema.properties.activations.items.required}));
        """)
        for schema in result["results"]:
            self.assertEqual(schema["required"], schema["keys"])
        self.assertNotIn("target", result["local"])
        self.assertNotIn("duplicate_of_id", result["local"])


if __name__ == "__main__":
    unittest.main()
