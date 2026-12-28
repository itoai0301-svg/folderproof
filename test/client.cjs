'use strict';
const {modelClient} = require('../lib/client.cjs');
async function run() {
  let checks = 0, sent = [], delay = 0;
  function ok(x){if(!x) throw Error('client check '+(checks+1)); checks++;}
  const cache = new Map();
  const transport = async (url,r) => {
    sent.push(JSON.parse(r.body));
    if (sent.length===1) return {ok:false,status:429,headers:{get:()=>'2'}};
    return {ok:true,json:async()=>({
      status:'completed',usage:{input_tokens:10,output_tokens:20},
      output:[{content:[{type:'output_text',text:sent.length===2?'{}':'{"x":7}'}]}]
    })};
  };
  const {call,usage} = modelClient({model:'read',reviewer:'check',budget:4,apiKey:'dummy',
    hash:s=>s,cache,transport,pause:async n=>{delay=n;}});
  const validate = x=>{if(!x.x)throw Error('missing');return x.x;};
  ok(await call('json',{records:[]},'AAA',validate)===7);
  ok(delay===2000);
  ok(sent[0].input[0].content[1].image_url.endsWith(',AAA'));
  ok(!sent[0].store && sent[0].model==='read');
  ok(usage.requests===3 && usage.inputTokens===20);
  ok(await call('json',{records:[]},'AAA',validate)===7);
  ok(usage.hits===1 && sent.length===3);
  await call('json',{answer:{}},null,validate);
  ok(sent[3].model==='check');
  let failed = false;
  try {await call('json',{records:[1]},null,validate);} catch(e) {failed = /budget/.test(e.message);}
  ok(failed && sent.length===4);
  return {checks};
}
module.exports = run;
if (require.main === module) run().then(console.log).catch(e=>{console.error(e);process.exitCode=1;});
