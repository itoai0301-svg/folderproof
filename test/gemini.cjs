'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {modelClient} = require('../lib/client.cjs');
const {investigate} = require('../lib/board.cjs');
const {request,output} = require('../lib/gemini.cjs');

const reply = body => ({
  ok:true,
  json:async()=>({status:'completed',usage:{total_input_tokens:12,total_output_tokens:7},
    steps:[{type:'thought',text:'not a result'},
      {type:'model_output',content:[{type:'text',text:JSON.stringify(body)}]}]})
});
const opts = {provider:'gemini',model:'gemini-4-carbon',budget:6,apiKey:'test-credential',
  hash:s=>s,pause:async()=>{}};

test('Gemini header, schema, image and response selection',()=>{
  const {url,body,headers}=request(opts.model,'system',{records:[]},'png',opts.apiKey);
  assert.equal(url,'https://generativelanguage.googleapis.com/v1beta/interactions');
  assert.equal(headers['x-goog-api-key'],opts.apiKey);
  assert.ok(!body.includes(opts.apiKey));
  const payload = JSON.parse(body);
  assert.equal(payload.store,false);
  assert.deepEqual(payload.input[1],{type:'image',mime_type:'image/png',data:'png'});
  assert.deepEqual(payload.response_format.schema.required,['readings']);
  assert.throws(()=>output({steps:[{type:'thought'}]}));
});

test('discard invented quotes, require citations, cache checked results and count retries',async()=>{
  const cache = new Map();
  let attempts=0;
  const transport=async(url,options)=>{
    const payload=JSON.parse(options.body);
    const data=JSON.parse(payload.input[0].text);
    assert.equal(payload.model,opts.model);
    assert.equal(options.redirect,'error');
    if (data.records) {
      attempts++;
      return reply({readings:[{id:1,facts:[{kind:'fact',quote:attempts===1?'fake':'cap 9',
        claim:'cap 9',follow:[]}]}]});
    }
    if (data.answer) {
      assert.equal(data.sources[0].text,'cap 9');
      return reply({pass:true,issues:[]});
    }
    return reply({claims:[{text:'9',ids:[1]}],conflicts:[],unknowns:[]});
  };
  const c=modelClient({...opts,transport,cache});
  const input={question:'cap?',call:c.call,rows:()=>[{id:1,text:'cap 9',path:'x',loc:'1'}]};
  assert.equal((await investigate(input)).status,'supported');
  assert.equal(c.usage.requests,4);
  assert.equal(c.usage.inputTokens,48);
  assert.equal((await investigate(input)).status,'supported');
  assert.equal(c.usage.hits,3);
  assert.ok(![...cache.keys()].some(k=>k.includes(opts.apiKey)));
});

test('authentication failure stops immediately, no credential in error',async()=>{
  const c=modelClient({...opts,cache:new Map(),transport:async()=>({status:401,ok:false})});
  await assert.rejects(c.call('system',{},null,x=>x),{message:'Model API HTTP 401'});
  assert.equal(c.usage.requests,1);
});

test('hard quota or excessive Retry-After stops without leaking response data',async()=>{
  for (const [seconds,reason,pattern] of [
    ['51743','Rate limit exceeded (limit: 0 input tokens per minute)','no model quota'],
    ['120','try again','retry window exceeds'],
    [new Date(Date.now()+240000).toUTCString(),'try again','retry window exceeds']
  ]) {
    const c=modelClient({...opts,cache:new Map(),transport:async()=>({
      status:429,ok:false,headers:{get:()=>seconds},
      json:async()=>({error:{message:reason+' '+opts.apiKey}})
    })});
    await assert.rejects(c.call('system',{},null,x=>x),e=>
      e.message.includes(pattern) && !e.message.includes(opts.apiKey));
    assert.equal(c.usage.requests,1);
  }
});

test('track provider routing separately from the requested model, even on resume',async()=>{
  const cache = new Map();
  const transport = async()=> {
    const r = reply({pass:true,issues:[]});
    return {ok:true,json:async()=>({...await r.json(),model:'gemini-3.6-flash'})};
  };
  for (const cached of [false,true]) {
    const c = modelClient({...opts,model:'gemini-3.5-flash',cache,transport});
    await c.call('system',{answer:{}},null,x=>x);
    assert.deepEqual(c.usage.models,[{requested:'gemini-3.5-flash',reported:'gemini-3.6-flash',
      responses:cached?0:1,cacheHits:cached?1:0}]);
  }
});
