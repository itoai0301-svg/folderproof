# FolderProof

[Evaluation report, including failed and incomplete live tests](docs/evaluation.md)

A local command-line workbench for investigating a large mixed folder. Python builds a disk-backed inventory and Node.js runs a question against that snapshot. The optional AI mode reads all extracted records before following cross-file leads. There is no vector index or ranking cutoff.

## Quick start

Use a stable, trusted copy of the source folder. Keep the project, index and outputs outside that folder. The commands assume Linux with Python 3.11+ and Node.js 24.

```sh
sudo apt-get install poppler-utils tesseract-ocr tesseract-ocr-eng
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
node test/board.cjs
node test/client.cjs
node test/gemini.cjs
python test/challenge.py
python test/integration.py -v
```

For a larger local test, run `python test/stress.py` with at least 300 MiB free. It generates 2,001 files and checks the first scan, cache reuse, audit and export.

Run the local example. The customer record leads to an alias, and the alias leads to an exception.

```sh
python scan.py example
python scan.py --audit
node ask.cjs --inventory
node ask.cjs "Acme"
```

The last command prints evidence in discovery order. Check the cap of 9 in the exception against the default of 20. Offline mode traces exact terms and identifiers with digits, hyphens or underscores. It cannot infer arbitrary relationships.

## Investigate your own folder

```sh
python scan.py /data/folder --db case.sqlite --ocr eng --vision --jobs 4
python scan.py --db case.sqlite --audit
node ask.cjs --db case.sqlite --inventory > inventory.jsonl
node ask.cjs --db case.sqlite --dump > records.jsonl
```

The audit walks the current source tree, hashes files again and verifies the ordered extracted records against their stored hashes. Inspect every flagged path. Fix unreadable sources and rescan. Rescan before asking about changed files. --refresh disables extraction reuse. --ocr accepts installed Tesseract languages. --vision stores local PNG previews for image frames and rendered PDF pages. It can require substantial disk space. Both options are off by default.

### Optional AI answer

**Gemini 4 Carbon** is the default for `--provider gemini`. Set `GEMINI_API_KEY` in your environment or use `GOOGLE_API_KEY`. The client calls Google's Interactions API with a JSON schema. Use an account with paid access. The command never falls back to another model.

```sh
node ask.cjs --db case.sqlite --send --provider gemini --calls 50 --jobs 3 --rounds 4 "What cap applies to Acme and which rule overrides the default?" > answer.json
```

For OpenAI, set OPENAI_API_KEY, specify --provider openai and set --model to a compatible Responses API model. The reviewer uses a separate call to the same model unless --reviewer selects another compatible model on the same provider.

**--send transmits the question, relative paths, all extracted content including hidden files, and stored previews to the selected provider.** Both clients set store=false. Provider retention policies still apply. Never include secrets or credentials in the input tree. No shell or tool access is granted to the model. Text can still influence model output.

#### Held-out challenge

Run `python test/challenge.py` to check the local trace across 136 generated files. Run `python test/challenge.py --live` to also send that synthetic case to Gemini 4 Carbon, limited to 12 API attempts. The answer key is calculated in memory outside the scanned folder. Live scoring requires the exact amount, references to the hidden worksheet cell, archived schedule and other relevant files, no citation of the hostile memo, reviewer agreement and an explicit workbook review flag.

The GitHub Actions workflow **Gemini held-out evaluation** reads only the repository secret GEMINI_API_KEY. It runs on main when its workflow file changes or when started manually. Ordinary push and pull request tests use no API key. Missing credentials fail the live check explicitly.

The call limit includes retries. It limits requests, not dollars. An exhaustive read costs at least one pass over the extracted content. Start with a small example. A budget stop returns an error. Rerun with a larger budget to reuse validated responses. Usage reports count tokens returned by the API. The default board and review limit is 80,000 characters each. --context changes those limits. The program stops when either limit is exceeded. There is no automatic context truncation. The provider's context limit also applies.

### Read the result

- **supported** means all record IDs were acknowledged, nonvisual quotes matched, cited IDs were present, and the reviewer found no problem. Still inspect the reasoning. The reviewer can share the reader's mistakes.
- **review** means there are gaps, unsettled leads, exceptions requiring inspection, or an adverse review. Treat any claims as provisional.
- **insufficient** means no usable evidence was found.
- Exit 0 indicates normal completion, 2 means review or insufficient coverage, and 1 means an execution failure. Inventory and dump are exports, not verdicts. Discard partial output after errors.

## Processing and storage

The scanner fingerprints each regular file. It checks small UTF-8 files in memory and creates a private temporary snapshot for larger or complex inputs. It runs a bounded process pool, streams text into 6,000-character blocks and spools extracted records to disk. A single writer imports them into SQLite with WAL. Complete files can be reused after interruption. A second directory walk checks file metadata before publication. An interrupted run leaves the index marked incomplete. Use one scanner per database and wait for it to finish before asking questions.

The model reads batches of up to 128 records or about 24,000 characters. Every record needs an explicit result, including empty findings. Later passes revisit batches containing new literal leads and all previews. A separate review checks the draft against original text from records with findings. References use per-snapshot record IDs, paths and source locations. A matching quote proves the string exists. It cannot establish the truth of the model's interpretation.

The SQLite index contains sensitive text, images, old versions and past model results in plaintext. Protect it like the originals. Use a new index to start fresh. Allow disk space for the index, cached results and concurrent temporary copies. Original files are never deliberately modified. This is a single-machine tool. Its local checksums detect accidental changes and do not protect against a malicious writer.

## Coverage limits

| Input | Handling and limitations |
| --- | --- |
| Plain text, JSON, CSV, code | Exact UTF-8 and BOM-marked UTF-16/32 round trip. Chunks can split a rule. No code execution or language-level analysis. |
| PDF | Poppler metadata and per-page text. Optional rendered previews and OCR. Graphics, attachments and reading order need review. |
| Images | Pillow frames, optional OCR and previews. Downsampling can hide detail. Arrows and labels need human verification. |
| XLSX, DOCX, PPTX | Workbook rows with formulas, cached values and hidden sheets. Also reads Office XML text and embedded files. Styles, links, charts, XML attributes and macros are not faithfully reconstructed. |
| SQLite | Read-only schema, table rows, count checks and base64 blobs. Use a consistent standalone backup. Live WAL state and virtual table content are outside scope. |
| ZIP | Up to five levels, 50,000 entries and 512 MiB cumulative declared expansion per outer file. Set --archive-mb to adjust the byte limit. |
| Other | Unknown binary, corrupt or encrypted items can require user action. Byte sequences that decode as plain text may still be semantically unsupported. Symlinks and special files are flagged. |

This tool cannot guarantee zero omissions. It does not check every empty model finding independently. Use an independently labeled evaluation set before relying on results. Run parsers inside a restricted environment with CPU, RAM and disk limits for untrusted data. Some libraries materialize shared strings, large cells, database rows or images in memory. The program does not provide OS-level isolation.

## Repeat an evaluation

The following commands run three generated cases. Each command with `--live` can incur provider charges. Remove that flag to check fixture extraction locally.

```sh
python test/challenge.py --session trial1 --model gemini-3.8-flash --live
python test/adversarial.py --session trial1 --case conflict --model gemini-3.8-flash --live
python test/adversarial.py --session trial1 --case diagram --model gemini-3.8-flash --live
```

A session saves synthetic files, the local index, checked responses, and a separate answer key in the ignored `.cases/` directory. Reusing the name checks source hashes and reuses validated calls with the same input and model. Use a new session name for an independent draw. Never put private documents in these directories. The default without a session uses disposable storage. Request limits apply per invocation. A cached rerun is not a fresh model test.

The conflict case checks two incompatible signed directives and an instruction embedded in a memo. The image case encodes a price mapping exclusively in a diagram, with the quantity and prices stored separately. A correct answer for that case still needs visual review. Before displaying blocks or sending them to a provider, the question command verifies each active document against its stored proof. Run the separate audit to compare the index with the current source files.
