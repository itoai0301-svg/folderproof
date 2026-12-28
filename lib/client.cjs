'use strict';

const gemini = require('./gemini.cjs');

function openaiRequest(model,system,data,image,key) {
  const content = [{type:'input_text',text:JSON.stringify(data)}];
  if (image) content.push({type:'input_image',image_url:'data:image/png;base64,'+image,detail:'high'});
  return {
    url:'https://api.openai.com/v1/responses',
    headers:{Authorization:'Bearer '+key},
    body:JSON.stringify({model,store:false,instructions:system,input:[{role:'user',content}],
      text:{format:{type:'json_object'}}})
  };
}

// Never include provider errors in logs. They may echo credentials or content.
async function backoff(res, attempt) {
  const header = res.headers?.get('retry-after');
  const seconds = Number(header);
  const delay = Number.isFinite(seconds) ? seconds*1000 : Date.parse(header)-Date.now();
  if (res.status === 429 && res.json) {
    const payload = await res.json().catch(()=>null);
    const reason = payload?.error?.message || '';
    if (/\blimit\s*:\s*0\b|zero quota/i.test(reason) ||
        payload?.error?.code === 'insufficient_quota') {
      throw Error('Model API HTTP 429: no model quota. Check provider tier and limits.');
    }
  }
  if (delay > 60000)
    throw Error('Model API HTTP '+res.status+': retry window exceeds 60s. Retry later.');
  return Math.max(1000 * 2**attempt, delay || 0);
}

function modelClient({provider='openai',model,reviewer,budget,apiKey,hash,cache,transport=fetch,
    pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))}) {
  if (!['gemini','openai'].includes(provider)) throw Error('Unsupported provider');
  const usage = {requests:0,hits:0,inputTokens:0,outputTokens:0,models:[]};
  function track(requested,reported,cached) {
    const actual = typeof reported === 'string' ? reported : null;
    const existing = usage.models.find(m=>m.requested===requested && m.reported===actual);
    const entry = existing || {requested,reported:actual,responses:0,cacheHits:0};
    if (!existing) usage.models.push(entry);
    if (cached) entry.cacheHits++;
    else entry.responses++;
  }
  async function call(system,data,image,validate) {
    const build = provider==='gemini' ? gemini.request : openaiRequest;
    const selected = data.answer && reviewer ? reviewer : model;
    const {url,headers,body} = build(selected,system,data,image,apiKey);
    const key = hash(url+'\n'+body);
    const hit = cache.get(key);
    if (hit) {
      try {
        const data = JSON.parse(hit);
        const tagged = data.cacheVersion === 1;
        const result = validate(tagged ? data.output : data);
        track(selected, tagged ? data.reported : null, true);
        usage.hits++;
        return result;
      } catch { /* regenerate invalid cache entries */ }
    }
    for (let attempt=0;attempt<3;attempt++) {
      if (usage.requests >= budget) throw Error('Call budget reached. Validated calls cached. No answer released.');
      usage.requests++;
      let res;
      try {
        res = await transport(url,{
          method:'POST',redirect:'error',body,signal:typeof AbortSignal === 'undefined' ? undefined : AbortSignal.timeout(150000),
          headers:{...headers,'Content-Type':'application/json'}
        });
      } catch {
        if (attempt === 2) throw Error('Model connection failed');
        await pause(1000 * 2**attempt);
        continue;
      }
      if (!res.ok) {
        if ((res.status === 429 || res.status >= 500) && attempt < 2) {
          await pause(await backoff(res,attempt));
          continue;
        }
        throw Error('Model API HTTP '+res.status);
      }
      const payload = await res.json();
      track(selected,payload.model,false);
      usage.inputTokens += payload.usage?.input_tokens ?? payload.usage?.total_input_tokens ?? 0;
      usage.outputTokens += payload.usage?.output_tokens ?? payload.usage?.total_output_tokens ?? 0;
      try {
        if (payload.status !== 'completed') throw Error('Incomplete response');
        const value = provider==='gemini' ? gemini.output(payload) : payload.output.flatMap(o=>o.content||[]).filter(c=>c.type==='output_text').map(c=>c.text).join('');
        const output = JSON.parse(value);
        const result = validate(output);
        cache.set(key,JSON.stringify({cacheVersion:1,reported:payload.model,output}));
        return result;
      } catch(e) {
        if (attempt === 2) throw Error('Model failed validation: '+(e instanceof SyntaxError ? 'invalid JSON' : e.message));
      }
    }
  }
  return {call,usage};
}
module.exports = {modelClient};
