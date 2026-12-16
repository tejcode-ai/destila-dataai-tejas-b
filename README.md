# Relay
A source-linked factory planning assistant for the Destila take-home. Python 3.11+ with SQLite FTS5. Validated locally on Python 3.12.14. No graph service required.

## Setup
Point DESTILA_DATA at the private data folder containing tables, knowledge and messages. Run from this directory.

```powershell
$env:DESTILA_DATA = 'C:\path\to\data'
python setup_relay.py
python ask.py "Which import parts are holding up SO-179?" --offline
python -m unittest -v
```

The setup command installs the pinned PDF reader and indexes the files. A preconfigured environment can run python ingest.py directly. The first question also builds a missing graph. Never commit data, caches, transcripts, evaluation outputs or keys.

## Model runs
Configure OLLAMA_HOST (for example https://ollama.com), OLLAMA_API_KEY via your secret manager and DESTILA_MODEL using the evaluator's exact tag. With a host or key configured, questions send selected evidence to that endpoint. Use only an authorized endpoint. No credentials or endpoint are required for --offline. Without either, the program returns numbered evidence in offline mode. This is a retrieval diagnostic, not a generated answer.

```powershell
$env:OLLAMA_HOST = 'https://ollama.com'
$env:DESTILA_MODEL = 'deepseek-v4.1-flash'
python ask.py "How many POs approved in November received nothing?"
python evaluate.py --live
$env:DESTILA_MODEL = 'gemma4'
python evaluate.py --live
```

Each live evaluation may make many API calls. The private sibling folder 03_evals supplies questions.tsv. Set --folder PATH if it lives elsewhere. python evaluate.py runs the offline version. --baseline on ask.py retrieves plain text without traversal. Each CLI result includes answer, sources, tool_calls, seconds, tokens and mode. Timing includes automatic initialization if needed. The list of tool names records invocations. Token totals use server counts. Model transport failures produce JSON with error and nonzero status. No live model accuracy is claimed.

## Updating data
Run python ingest.py "path/to/incoming" to add text, Markdown, RST, PDFs or CSVs with the original headers. Use unique folder names and stable filenames. Unchanged content hashes are skipped. Changed files replace their own observations in a transaction. Run python ingest.py to rescan the base pack. Removed files are not automatically purged. For a fully clean build set DESTILA_DB to an unused path. Default caches are under .cache keyed by absolute data path.

CSV inputs are append-oriented. Keep IDs stable. Identical lines with IDs collapse and are logged in duplicates. Production actuals have no event ID so identical build events remain separate. Conflicting versions of an ID can produce multiple join paths. Reconcile before aggregating revisions. If deleting a formerly duplicated row from one of several source files, rebuild from the complete current input set. New columns and OCR are outside scope.

## Why SQLite
The factory has a few tens of thousands of observations. Indexed joins, a typed property graph, FTS5 and transactional updates fit one embedded database. This avoids starting a service for every evaluator process. See ONTOLOGY.md for keys, scope and risk assumptions. CREDITS.md identifies the reference works. Original content stays in the private pack.

## How the tools work
1. The router loads evidence for common record, planning, message, portfolio, reference and statistics questions.
2. The small model gets numbered evidence plus schema. JSON requests can trace an ID, search evidence or run a limited read-only SELECT. The authorizer restricts tables and functions. The query budget limits rows, time and length. The final answer can cite only numbered items. Up to four chat calls are allowed.
3. The text baseline uses the same endpoint, question and answer instructions with ten BM25-ranked passages and no graph tools. SQLite indexes the original rows as searchable text too.
4. Sources from cited items expand to file and CSV record number including header, one-based PDF page, or line range. Absence checks describe the table filter. A reference maps to evidence but does not prove an answer follows from it. Review model output before making commitments.

## Known limitations
The current development set overlaps the design examples. Date phrases, name matching, Hinglish and conflict detection use heuristics. The fallback SQL path depends on a model producing valid queries. Searches can miss paraphrases. An evidence window of 15,000 characters can omit long lists. Model-generated statements and SQL aggregates still need review. Database integrity and a mocked protocol test cannot establish cloud availability or answer quality.
