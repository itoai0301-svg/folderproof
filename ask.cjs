'use strict';
const {DatabaseSync} = require('node:sqlite');
const {createHash} = require('node:crypto');
const {parseArgs} = require('node:util');
const {investigate,terms,keys} = require('./lib/board.cjs');
const {modelClient} = require('./lib/client.cjs');
const {verifyIndex} = require('./lib/integrity.cjs');

const {values:v,positionals} = parseArgs({allowPositionals:true,options:{
  db:{type:'string',default:'folderproof.sqlite'},
  provider:{type:'string',default:'openai'},model:{type:'string'},reviewer:{type:'string'},send:{type:'boolean'},
  calls:{type:'string',default:'50'},jobs:{type:'string',default:'3'},
  rounds:{type:'string',default:'4'},context:{type:'string',default:'80000'},
  inventory:{type:'boolean'},dump:{type:'boolean'},help:{type:'boolean'}
}});
const question = positionals.join(' ').trim();
function number(name,max) {
  const n = Number(v[name]);
  if (!Number.isSafeInteger(n) || n < 1 || n > max) throw Error('Invalid --'+name);
  return n;
}
function print(value) { console.log(JSON.stringify(value)); }

async function main() {
  if (v.help || (!question && !v.inventory && !v.dump)) {
    console.log('node ask.cjs [--db index.sqlite] --inventory | --dump | "question" [--send --provider gemini --model gemini-4-carbon --calls 50]');
    return;
  }
  if (!['gemini','openai'].includes(v.provider)) throw Error('Invalid --provider');
  const isGemini = v.provider === 'gemini';
  const apiKey = isGemini ? process.env.GEMINI_API_KEY || process.env.GOOGLE_API_KEY : process.env.OPENAI_API_KEY;
  const model = v.model || (isGemini ? 'gemini-4-carbon' : undefined);
  if (v.send && (!apiKey || !model))
    throw Error(isGemini ? 'Set GEMINI_API_KEY' : 'Set OPENAI_API_KEY and --model');
  if (v.send && (model.startsWith('gemini-') !== isGemini))
    throw Error('Check --provider and --model before sending');
  const db = new DatabaseSync(v.db,{readOnly:true});
  try {
    db.exec('BEGIN');
    if (!db.prepare('select ready from meta where id=1').get()?.ready) throw Error('Incomplete scan');
    if (v.inventory) {
      for (const r of db.prepare('select path,sha,n,files.issues from files left join content using(key) order by path').iterate())
        print({...r,issues:JSON.parse(r.issues)});
      return;
    }
    verifyIndex(db);
    const gaps = db.prepare("select count(*) as n from files where issues!='[]' or key is null").get().n;
    const expected = db.prepare("select coalesce(sum(n),0) as n from files join content using(key)").get().n;
    const source = db.prepare('select f.path,b.loc,b.body as text,b.image from files f cross join blocks b on f.key=b.key order by f.path,b.seq');
    function* rows() {
      let id=0;
      for (const r of source.iterate()) yield {id:++id,...r};
      if (id !== expected) throw Error('Record count mismatch. Audit and rescan.');
    }
    if (v.dump) {
      for (const {image,...record} of rows()) print({...record,hasImage:!!image});
      return;
    }
    const rounds = number('rounds',20);
    if (!v.send) {
      // An offline trace for identifiers and explicit cross-references.
      // Stream results so a broad query cannot exhaust memory.
      const lookup = new Set(terms(question).filter(t=>t.length>1 && !/^(the|for|from|what|when|where|who|which|how|is|in|are|does|and|that|this|with|to|of|an|on|at|by|it|do|can)$/.test(t)));
      if (!lookup.size) throw Error('Include a name, code or other search term');
      let pending = lookup, matches=0, passes=0;
      const emitted = new Set();
      while (pending.size && passes < rounds) {
        const next = new Set();
        passes++;
        for (const {image,...r} of rows()) {
          if (emitted.has(r.id)) continue;
          if (!terms(r.path+' '+r.text).some(t=>pending.has(t))) continue;
          emitted.add(r.id);
          matches++;
          print({...r,pass:passes});
          for (const k of keys(r.text)) if (!lookup.has(k)) {
            lookup.add(k);
            next.add(k);
          }
        }
        pending = next;
      }
      print({mode:'local evidence only',records:expected,matches,gaps,passes,openTerms:pending.size});
      if (gaps || pending.size || !matches) process.exitCode = 2;
      return;
    }
    const cache = new DatabaseSync(v.db);
    try {
      const get = cache.prepare("select value from responses where key=?");
      const put = cache.prepare("insert or replace into responses values(?,?)");
      const client = modelClient({
        provider:v.provider,model,reviewer:v.reviewer,budget:number('calls',1000000),
        apiKey,
        hash:x=>createHash('sha256').update(x).digest('hex'),
        cache:{get:k=>get.get(k)?.value,set:(k,x)=>put.run(k,x)}
      });
      try {
        const result = await investigate({rows,question,call:client.call,jobs:number('jobs',16),
          rounds,limit:number('context',2000000),gaps});
        print({...result,provider:v.provider,model,usage:client.usage});
        if (result.status !== 'supported') process.exitCode = 2;
      } catch(e) {
        console.error(JSON.stringify(client.usage));
        throw e;
      }
    } finally {cache.close();}
  } finally {db.close();}
}
module.exports = main;
if (require.main === module) main().catch(e => {console.error(e.message);process.exitCode=1;});
