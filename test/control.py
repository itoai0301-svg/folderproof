"""One-request model baseline. Scores all three cases without the iterative reviewer."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from adversarial import diagram, conflict
from challenge import fixture, session, ROOT, QUESTION, REQUIRED, require, run


def control(name, model, live):
    # Give the model only the extracted evidence, including all distractors.
    cases = []
    expected = []
    preview = None
    locations = {}
    for label, make in (("reimbursement",fixture), ("conflict",conflict), ("diagram",diagram)):
        with session(name,make,label) as (folder,db,oracle):
            question, amount = (QUESTION,oracle) if label=="reimbursement" else oracle
            expected.append(amount)
            run(sys.executable,ROOT/"scan.py",folder,"--db",db,*(
                ["--vision"] if make is not fixture else []))
            records = run("node",ROOT/"ask.cjs","--db",db,"--dump")
            for row in records:
                row["id"] = len(locations)+1
                locations[row["id"]] = (row["path"],row["loc"])
            if make is diagram:
                with sqlite3.connect(db) as conn:
                    preview = conn.execute("select image from blocks join files using(key) where image is not null").fetchone()[0]
            cases.append({"name":label,"question":question,"records":records})
    require(preview and len(locations)==158,"missing input")
    print("Baseline input",len(locations),"records, 1 image",flush=True)
    if not live:
        return
    import subprocess
    proc = subprocess.run(["node",ROOT/"test/control.cjs",model],text=True,
                          input=json.dumps({"cases":cases,"preview":preview}),
                          capture_output=True,timeout=220)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-500:])
    response = json.loads(proc.stdout)
    print(json.dumps(response),flush=True)
    answer = response["answer"]
    claims = answer["claims"]
    require(len(claims)==3,"wrong number of answers")
    cited = [[locations[i] for i in claim["ids"]] for claim in claims]
    for index,paths in enumerate([REQUIRED,{"north.txt","south.txt","authority.txt"},
                                  {"tariffs.txt","order.json","routing.png"}]):
        require({path for path,_ in cited[index]} == paths,"wrong citations "+str(index))
    require(any("Amendment!D23" in loc for _,loc in cited[0]),"no hidden-cell reference")
    require(any("schedule.txt" in loc for _,loc in cited[0]),"no ZIP schedule reference")
    require(all(claims[i]["text"]==str(expected[i]) for i in [0,2]),"incorrect amount")
    require(claims[1]["text"]=="CONFLICT" and answer["conflicts"],"missed conflict")
    print("PASS single-request control, cents:",expected[0],expected[2])


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--session",required=True)
    parser.add_argument("--model",required=True)
    parser.add_argument("--live",action="store_true")
    args = parser.parse_args()
    control(args.session,args.model,args.live)
