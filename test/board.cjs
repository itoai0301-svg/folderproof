'use strict';
const {investigate,checkReading,validateAnswer,batches,parallel} = require('../lib/board.cjs');
async function run(total = 10000) {
  let count = 0;
  function assert(value,label) {
    if (!value) throw Error(label);
    count++;
  }
  async function rejects(fn,msg) {
    try { await fn(); } catch(e) { assert(e.message.includes(msg), e.message); return; }
    throw Error('Expected failure: '+msg);
  }
  const row = (id,text) => ({id,text,loc:'line 1',path:'item-'+id});
  const facts = (id,quote,follow = [],kind = 'fact') =>
    ({id,facts:[{kind,claim:quote,quote,follow}]});
  const sample = [row(1,'Plan A'),row(2,'Limit 20')];
  const read = (...readings) => checkReading(sample,{readings});
  const one = facts(1,'Plan A'), two = facts(2,'Limit 20');
  assert(read(one,two).length === 2,'valid');
  await rejects(() => read(one),'Skipped');
  await rejects(() => read(one,one),'repeated');
  await rejects(() => read(two,facts(1,'Plan B')),'Quote');
  await rejects(() => read(one,facts(2,'','', 'visual')),'Malformed');
  await rejects(() => read(one,facts(2,'arrow',[], 'visual')),'visual');
  await rejects(() => validateAnswer({claims:[{ids:[9],text:'x'}],conflicts:[],unknowns:[]},new Set([1])),'citation');
  assert([...batches([{...sample[0],image:'abc'},...sample])].length === 2,'image isolation');
  let max = 0, active = 0;
  await parallel([1,2,3,4,5],2,async () => {
    active++; max = Math.max(active,max); await Promise.resolve(); active--;
  }, () => {});
  assert(max === 2,'bounded concurrency');
  // The exception is in the first file. The alias is in the last.
  function* rows() {
    yield row(1,'E-77 overrides all caps to 9');
    yield row(2,'Plan B is E-77');
    for (let i=3;i<total;i++) yield row(i,'unrelated note');
    yield row(total,'Customer X uses Plan B');
  }
  let fail = false;
  const call = async (_,data,image,validate) => {
    if (data.records) {
      return validate({readings:data.records.map(r => {
        if (!data.leads.length && r.id === total) return facts(r.id,r.text,['Plan B']);
        if (data.leads.includes('plan b') && r.id === 2) return facts(2,r.text,['E-77']);
        if (data.leads.includes('e-77') && r.id === 1) return facts(1,r.text,['Plan B'],'exception');
        return {id:r.id,facts:[]};
      })});
    }
    if (data.answer) return validate({pass:!fail,issues:fail?['conflict']:[]});
    return validate({claims:[{text:'9',ids:data.evidence.map(f=>f.id)}],unknowns:[],conflicts:[]});
  };
  const opts = {rows,question:'What is the cap for Customer X?',call};
  const result = await investigate(opts);
  assert(result.scanned === total,'coverage');
  assert(result.passes === 3,'convergence');
  assert(result.evidence.map(x=>x.id).join(',') === [total,2,1].join(','),'chain');
  assert(result.status === 'supported','supported');
  assert((await investigate({...opts,gaps:1})).status === 'review','gap');
  assert((await investigate({...opts,rounds:1})).status === 'review','lead limit');
  assert((await investigate({...opts,rows:()=>[]})).status === 'insufficient','empty');
  await rejects(() => investigate({...opts,limit:5}),'context');
  fail = true;
  assert((await investigate(opts)).status === 'review','independent veto');
  return {checks:count,records:total};
}
module.exports = run;
if (require.main === module) run().then(console.log).catch(e => {console.error(e);process.exitCode=1;});
