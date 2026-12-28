'use strict';

const {createHash} = require('node:crypto');

// Mirror json.dumps([location, text, image], ensure_ascii=True) + LF in
// scan.py. Escape UTF-16 code units separately, including surrogate pairs.
function canonical(loc, body, image) {
  return ('[' + [loc, body, image].map(v=>JSON.stringify(v)).join(', ') + ']\n')
    .replace(/[\x7f-\uffff]/g, c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
}

// Use the same SQLite read transaction for verification and all subsequent
// reads. Finish checking every active document before the first output or call.
function verifyIndex(db) {
  const docs = db.prepare(
    'select distinct f.key,c.n,c.proof from files f left join content c using(key) where f.key is not null'
  );
  const blocks = db.prepare('select seq,loc,body,image from blocks where key=? order by seq');
  for (const {key,n,proof} of docs.iterate()) {
    const hash = createHash('sha256');
    let count = 0;
    for (const {seq,loc,body,image} of blocks.iterate(key)) {
      if (seq !== ++count) throw Error('Index sequence mismatch. Audit and rescan.');
      hash.update(canonical(loc,body,image));
    }
    if (count !== n || hash.digest('hex') !== proof)
      throw Error('Index integrity check failed. Audit and rescan.');
  }
}

module.exports = {verifyIndex};
