# Agentic Claims OS — v0.1

A runnable local prototype of a virtual property-claims estimate reconciliation department. The first production line processes two synthetic text-based estimates, identifies differences, preserves evidence, tests mechanical correctness and routes findings to a human reviewer. It does **not** pay claims or make coverage decisions.

## Quick start (macOS, Linux, Windows)

Requires Python 3.11+ and Node.js 24 LTS for the frontend build. No API key, Verisk access, Docker or external database is required.

1. Clone the repository or extract the ZIP and open the `agentic-claims` folder.
2. In Terminal, run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

On Windows PowerShell use `py -m venv .venv` and `.venv\Scripts\Activate.ps1` instead of the first two commands.

3. Open **http://127.0.0.1:8000** in a browser.
4. Click **Load sample** → **Mixed reconciliation** (case 20) → **Create sample claim** → **Run comparison**.
5. Review the source-linked findings, record decisions and approve the report. Download CSV or JSON.
6. Open **Evaluations** and click **Run 20 cases**. This executes the actual PDF comparison engine, not a precomputed score.
7. Try **New claim** with the two downloadable CSV examples or a matching pair of PDFs from `samples/`.

Your claims, original file bytes, review decisions, audit events, worker status and latest evaluation results persist in `data/claims.sqlite3`. To reset the local demo, stop the server and delete that file. Audit events are stored in an append-only, hash-chained `audit_events` table (`GET /api/claims/{id}/audit/verify` checks a claim's chain). Set `AUDIT_HMAC_KEY` outside the database to key the chain; without it the chain only detects naive edits. Saves are version-checked, so a stale writer gets 409 instead of overwriting a newer save. Databases from v0.1 are upgraded in place on first start; back up `data/claims.sqlite3` before upgrading. `GET /api/claims?summary=true` lists claims without parsing their stored state. The interface is unauthenticated: keep it local and only use synthetic data.

### For active React development

In one terminal run the FastAPI command above; in a separate terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite (normally http://localhost:5173). The API proxy points to port 8000. To rebuild the bundled frontend, run `npm run build` from `frontend/`, then restart FastAPI.

### Test and regenerate fixtures

From the project root:

```bash
python -m unittest discover -s tests -v
python -m backend.fixtures
```

The benchmark gold labels are explicit expected numbers, group counts and discrepancy kinds in `backend/fixtures.py`. They are not calculated by the matching algorithm. The PDF generation uses the same cents utility as extraction; independent real-world gold labels are still needed.

## What actually runs

| Worker | Input | Output | Execution |
|---|---|---|---|
| Extraction | Two estimate files | Normalized rows + file hash/page/raw line | PDF and table parsers |
| Matching | Rows | Groups by section, unit, code/curated alias | Deterministic matcher |
| Scope | Groups | Unmatched scope, quantities | Deterministic |
| Pricing | Groups | Quantity/rate/scope attribution | Decimal arithmetic and cents |
| Verification | Rows and findings | Conservation, evidence, arithmetic checks | Independent mechanical checks |
| Reporting | Verified findings | Persistent report and CSV/JSON | Deterministic |
| Human review | Report | Accept/reject/escalate and approval | Actual local user control |

### Optional AI match suggestions

Set `OPENAI_API_KEY` in the server environment before starting FastAPI. Keep the key out of the frontend and Git. Load sample 19, run comparison and click **Suggest matches**. The deterministic engine keeps the two special flashing entries separate because their codes differ. Check whether the model identifies this possible match. Sample 16 contains distinct items and should yield no suggestion.

For semantic matching, an explicit request to `POST /api/claims/{id}/suggest` invokes OpenAI GPT-4.1 mini. API charges may apply. Use synthetic data only. The server pairs unmatched groups with identical normalized sections and units and sends descriptions, units, pair numbers and finding IDs. The model has no tools. The server caps requests at 40 pairs and 24,000 serialized characters, uses a 25-second HTTP timeout and performs no automatic retries. Failed calls leave prior suggestions intact.

The latest validated suggestions and explanations persist in claim state with model, timestamp and candidate count. The audit log records successful runs. Verify each suggestion against the source PDFs. Suggestions never change calculations, findings or decisions. The automated tests simulate provider responses. The 20-case benchmark measures only deterministic work. Evaluate live suggestions separately by tracking correct pairs, false positives and missed matches against independent labels.

### Workflow supervisor

Load sample 20 and select **Run supervisor locally**. The supervisor runs the comparison if needed, screens for matching and scope candidates, then rechecks all findings against the PDFs in one pass. Inspect each referral, record a decision and approve the report. **Continue to local draft** prepares a supplement only for a positive accepted balance. Edit and approve it separately. No worker can approve either document.

**Run supervisor with AI** or **Continue with AI** additionally requests applicable matching, scope and per-finding explanations. With a configured server key this sends the inputs described below to OpenAI. Each click allows up to eight sequential requests with potential charges. Evidence questions and AI supplement wording have separate opt-in controls. Local mode never calls a model.

The API is `POST /api/claims/{cid}/supervise` with optional `?ai=true`. It checkpoints jobs, attempts, screening counts and referrals under `supervisor` in SQLite. Completed outputs are reused. Failed checks route to manual review and independent tasks continue. Retry explicitly with **Continue with AI**. Less frequently attempted jobs run first. Unverified sources pause supervisor AI calls. New referral reasons require another review even when a prior decision exists.

Run a single server process. Work runs during the request. After interruption, reopen the claim and resume locally or with AI. A request interrupted before its output was saved may incur another charge on retry. There is no background queue or automatic recovery. Tests check referral IDs, review gates, retry isolation and the final draft amount using synthetic estimates and simulated model responses.

### Draft a supplement request

In sample 20, accept the three flagged differences and approve the report. **Draft locally** creates a letter from the accepted increases and credits. The $90 and $155 increases less the $80 credit produce a $165 request. Rejected and zero-dollar findings are omitted. A positive accepted balance is required. The server reruns the comparison on the stored PDFs and blocks drafting on a mismatch.

Edit the request text, save it, and check the fixed schedule of amounts and PDF citations. Enter an approver name and select **Approve supplement** to lock the text and enable the plain-text download. Approval is separate from report approval. No request is sent. The latest version is stored in claim state and included in JSON exports, including during drafting. Audit entries record changes. This local demo has no identity verification or prior-version recovery.

**Draft with AI** uses the server key to request only the introductory paragraph from GPT-4.1 mini. It receives accepted descriptions, units, difference types and adjustment directions. No tools or separate price fields are supplied. The input limit is 24,000 serialized characters with a 25-second HTTP timeout and no automatic retries. A failed request leaves the local template available. Verify generated wording against the estimates before approval. Tests simulate AI responses and check credits, rejected findings, evidence mismatches, stale edits and locked downloads. Live writing quality remains unmeasured.

### Check source evidence

Run sample 11, open a finding and click **Check evidence**. The local check identifies the same shingle code under different units and cites both estimates. Sample 18 highlights conflicting descriptions. Each citation identifies the PDF, page and extracted text line. Click the PDF link to download the original.

During review, `POST /api/claims/{cid}/findings/{fid}/evidence` reruns the existing comparison on the saved PDFs and compares the selected finding, including source hashes and locations, excluding reviewer decisions. A mismatch or parse failure returns an unverified result. It then re-reads both PDFs with a second, independent extractor (pdfminer.six and a separate row parser in `backend/crosscheck.py`) and marks the finding unverified if that reading disagrees with the stored rows. It cannot detect all extraction errors, authenticate documents, establish actual damage or verify completed work. A one-sided finding may reflect bundled work.

**Suggest verification question** adds `?ai=true`. GPT-4.1 mini receives row references, sides, descriptions, units, related-row indicators and local assessment notes and status. Use synthetic data only. No tools, PDF files or separate pricing fields are provided. The server rejects duplicate or unknown references and requires citations from each available side. Check the question yourself. Citation validation cannot establish relevance. Requests have a 24,000-character input limit, a 25-second HTTP timeout and no automatic retries. Provider failures preserve the previous review.

Successful checks update `evidence_reviews[fid]` in claim state and JSON exports and append audit events. They never change totals or decisions. Automated tests cover status labels, changed citations, decision preservation and simulated AI responses. Evaluate live questions separately for relevance and citation accuracy.

### Explain a difference

Run sample 4 and open **Review**. The calculated breakdown works offline. Ten squares at $100 versus twelve at $110 yields a $320 increase, with $200 attributed to quantity and $120 to pricing.

With the server key configured, click **Explain difference** to request a short explanation and verification guidance per flag. This calls `POST /api/claims/{cid}/findings/{fid}/explain` during review. GPT-4.1 mini receives item descriptions, unit, flags, scope and relative quantity and unit price directions. It has no tools. The request omits separate price, quantity, decision and PDF fields. Descriptions may contain sensitive text, so use synthetic data only.

The server checks driver coverage, length and duplicate entries, rejects digits and common currency symbols in generated text, and attaches amounts from the engine. Verify the wording against the source rows because a valid response can still misinterpret them. Each successful call updates `explanations[fid]` and appends an audit event. Errors preserve prior explanations. The input limit is 24,000 serialized characters with a 25-second HTTP timeout and no automatic retries. Tests simulate the provider and check attribution and rejection behavior. Evaluate live explanations separately for factual accuracy and usefulness.

### Optional AI roofing scope review

With the same server key, run sample 5 and choose **Check roofing scope**. This separate action calls `POST /api/claims/{id}/scope` during review. The carrier lists shingles and the contractor lists shingles and drip edge. A useful check is whether edge metal is included elsewhere on the carrier side. The model may abstain.

The server sends grouped item descriptions, codes, units, section numbers and finding IDs for sections containing recognized shingle installation or removal. GPT-4.1 mini has no tools and may suggest up to eight checks for installation, removal, starter course, underlayment, ridge caps or drip edge. For each check the server identifies sides with shingle work and no corresponding canonical code in that section. Expand **Source evidence** to inspect the related rows and download the PDFs. Different terminology, bundles or other sections may account for an apparent gap.

The latest successful output persists under `scope_review` with an audit event. No automatic retries. The 24,000-character input limit and 25-second HTTP timeout apply. Failed requests preserve earlier results. Suggestions never modify findings, prices, reviewer decisions or approval status. Test coverage includes simulated responses for one-sided and two-sided gaps, duplicate checks, invalid sections, unsupported activities and abstention. Live model quality remains unmeasured. Evaluate separately against expert-labeled section, side and activity triples using precision and recall.

**Core workflow.** the six workers represent future specialized AI agents. They are real functional code modules, not live model-powered agents; the six stages make no LLM calls, token consumption, semantic embeddings, autonomous agent negotiation or cloud swarms. The application has a synchronous sequential workflow with persistent stages, timing and audit events, not a parallel/distributed task queue. The verification worker tests internal consistency, not the correctness of coverage or physical damage.

### Import estimates without vendor access

In **New claim**, choose a file for each side. You can combine a text PDF, a UTF-8 delimited CSV and an Excel .xlsx workbook. Select **Run comparison** after creating the claim. Both sources are retained unchanged. Use synthetic data only.

The [carrier CSV](frontend/public/carrier-example.csv) and [contractor CSV](frontend/public/contractor-example.csv) give $1,063.00 and $1,391.50 respectively, a difference of $328.50. These files are also available in the upload dialog.

| Column | Examples |
|---|---|
| Description | Description, Item Description, Service |
| Quantity | Qty, Quantity, Count |
| Unit | Unit, UOM |
| Unit price | Rate, Unit Cost, Unit Price |
| Extended amount | Amount, Line Total, Extended Price |
| Optional | ID, Section or Area, Code or SKU |

Use one header with unique, recognized columns in any order and one item per row. End with a row containing only **Subtotal** or **Total** and the sum of all item amounts. Omit taxes and adjustments. Use US decimal formatting, positive quantities and nonnegative prices. Amounts must match quantity times rate rounded half up to cents. Missing IDs use row order. Without a section, all items share General. Without codes, matching uses descriptions and the existing curated aliases.

- CSV accepts comma, semicolon, tab and pipe delimiters. CSV and Excel tables can have up to ten single-cell, nonnumeric title lines before the header and exact repeated headers between rows. Export one visible worksheet as values without formulas, hidden rows or hidden columns. The file limit is 10 MB, with up to 5,000 table lines and 64 columns. Workbook contents must fit within 25 MB unpacked.
- Text PDF tables can use pipes or at least two spaces between columns. A compact single-space layout supports Description, Qty, Unit, Rate and Amount in that order. Keep descriptions on one line. For image-only files use the separate OCR workflow below. Encrypted files and arbitrary layouts remain unsupported.
- An independent row check uses Calamine for Excel and a second CSV tokenizer for CSV. Any mismatch in row fields or declared totals stops comparison. The separate finding-level PDF reader covers only the original PDF layout below. For table imports, **Check evidence** and supervisor screening return unverified and the supervisor pauses AI analysis. Verify both originals manually before approving. Spreadsheet references use row numbers. Table PDF line numbers refer to extracted text.

### Map unfamiliar columns

1. In **New claim**, use the carrier CSV and [mapping example](frontend/public/mapping-example.csv) as the contractor file. Create the claim and choose **Map contractor columns** before comparison. Mapping is optional for recognized layouts.
2. Check the examples for each heading. The editor suggests recognized names such as Work performed and Measure. For this sample assign Volume to Quantity, Each USD to Unit price, Extension to Amount and Memo to Ignore text. Check the assignments carefully. Swapping quantity and unit price can preserve the total.
3. Choose **Validate all rows**. The server re-reads the source bytes, checks every item and verifies the final subtotal. Expect $1,391.50. Check the normalized preview and choose **Save mapping**. Reopen the editor to change it before comparison. The mapping is saved only for that side of this claim.
4. Run comparison. The sample net increase is $328.50. The mapping is locked once comparison succeeds and is reused for evidence review, supervisor runs and supplement drafting.

The mapping editor supports CSV, single-sheet XLSX and header-based text PDF tables. For an image-only PDF choose **Map scan columns** inside OCR review. Confirming the transcription validates and saves those assignments. Editing scan text resets column choices. Original fixed LINE records use their built-in schema.

Each required field must appear once. Ignore text is intended for nonfinancial annotations. Keep all monetary and quantity columns, and review unmapped data before saving. This workflow cannot reconstruct absent headers or arbitrary merged, nested or multiline tables. For manual mappings, both spreadsheet readers use the chosen positions. Agreement verifies the values under those assignments, not the meaning of an unfamiliar column. Only saved mappings are retained.

### Document Intelligence v3 with OpenAI

The default comparison stays local. For the optional tools, set `OPENAI_API_KEY` in the FastAPI server environment before startup. Keep it out of Git, the browser and Vite variables. Set `OPENAI_DOCUMENT_MODEL` to override `gpt-4.1-mini` with a Chat Completions model supporting image input and strict structured outputs. The scanned example in **New claim** works with both local OCR and the optional vision workflow. Use a new claim to try each.

- **Preview documents & review scans → Allow OpenAI → Read with AI fallback** tries local extraction first. If a supported PDF parses, it reports the row count without calling OpenAI. Image-only pages, unfamiliar headers or unsupported table shapes can trigger one vision request. Hidden text, malformed fixed records and recognized subtotal or arithmetic failures remain local review issues. Install Poppler as described below. Up to five pages and 14 MB of rendered PNGs are supported.
- **Privacy** — Vision sends full unredacted page images including headers and footers. Use synthetic files only. Uploading a document, opening a preview or running the supervisor does not authorize vision. The model receives no tools. Requests use `store=false`, which does not guarantee zero provider retention.
- **Check the draft** — Confidence is a model label, not a measured probability. Compare every page and the printed subtotal with the original. Correct transcription errors before confirming. Confirmed pages must pass row and subtotal validation. The engine records the original hash, raw proposal and confirmed text. The separate evidence reader cannot confirm image-derived rows. An unconfirmed vision draft can be discarded. Keep in mind that agreement on totals cannot establish completeness.
- **Map columns → Suggest fields with AI** sends headings and value types from up to four example rows. The server masks simple email and long number patterns in headings. Keep sensitive data out of files. Suggestions and uncertain column numbers are advisory. Choose **Use suggestions in editor**, check the positions, validate the full file and save the mapping.
- **Document AI** displays provider token counts for successful saved proposals. To estimate USD charges, set both `DOCUMENT_INPUT_USD_PER_MILLION` and `DOCUMENT_OUTPUT_USD_PER_MILLION` using current model pricing. Estimates exclude other agents, failed calls and discounts. Check OpenAI billing for actual charges. Requests have a 90-second HTTP timeout and no automatic retries.

For an offline integration check, build the frontend and run `PYTHONPATH=. .venv/bin/python tests/document_smoke.py` from the project root. In a second terminal run `cd frontend && TEST_OCR=1 MOCK_DOCUMENT_API=1 node smoke.mjs`. Use this flag only with the disposable test server, which substitutes synthetic responses for OpenAI. This checks request structure, rendering, draft review and data flow. It does not measure live model quality.

### Document intelligence and local OCR

Install the Python requirements, plus Poppler (`pdftoppm`) for page previews and Tesseract 5 with English data for OCR. Both executables must be on the server PATH. On Debian or Ubuntu install `poppler-utils tesseract-ocr tesseract-ocr-eng`. On macOS use `brew install poppler tesseract`. The original text comparison still works without these executables.

1. In **New claim**, download the scanned carrier PDF and contractor CSV examples. Upload them to their respective sides and create the claim.
2. Open **Preview documents & review scans**. Navigate and zoom the originals. Two PDFs appear side by side where space permits. Choose **Read carrier scan**.
3. Check every page. Tesseract groups words by line. Large horizontal gaps suggest column boundaries, and the table importer maps known header aliases. Page confidence averages raw word scores. Lines with any word scoring below 80 are highlighted. Scores are review cues and cannot establish accuracy.
4. Correct transcription mistakes and column labels against the image. Use pipe delimiters, one item per line and one final total across all pages. Enter a reviewer name and confirm before leaving. The app checks row arithmetic and the subtotal. Edits can be reconfirmed until comparison starts.
5. Run comparison. The example compares two vents at $35 each with three at $35, giving a $35 increase. OCR transcriptions require manual evidence review. Reproducing the confirmed text cannot independently verify it against the image.

OCR accepts up to five image-only pages per file and English printed tables. Use a separate text export for mixed text/image PDFs. The server retains source bytes, original OCR text and scores, latest confirmed page text, reviewer and audit events. Line references for scans point into the confirmed transcription. Each external tool has a 25-second timeout per page. OCR runs locally, without an AI key or remote OCR provider. This unauthenticated demo is for synthetic documents only.

After building the frontend and starting a disposable API on port 8766, run `TEST_OCR=1 node smoke.mjs` in frontend to include the scan workflow. The real OCR unit test skips when the executables are absent.

### Original PDF format

The prototype deliberately supports text PDFs with machine-readable rows and an explicit line-item total. See included examples. Each line is:

```
LINE | 1 | Main roof | SHINGLE | Laminated composition shingles | 10 | SQ | 100 | 1000.00
LINE ITEM TOTAL | 1000.00
```

Use positive quantities, nonnegative rates/amounts, unique line IDs, and a subtotal equal to the exact computed sum of rows. Max 50 pages and 10 MB per PDF. This text parser excludes encrypted files, scans, arbitrary carrier layouts, item taxes, O&P, depreciation, or net claim settlement totals. The sample codes are fictional. The parser fails closed if declared totals are absent/inconsistent; it cannot detect every valid-looking omission where totals are also changed. Only the documented layouts are supported.

### Matching and financial semantics

- Groups never combine different sections or units. Exact codes and a small curated alias dictionary are used; uncertain equivalences become separate scope findings or description/group review flags.
- A one-to-many group combines quantity and value within the same key. This is not a bundle decomposition engine and cannot identify duplicates reliably.
- Signed differences are contractor subtotal minus carrier subtotal.
- For comparable matched groups, quantity contribution uses carrier weighted rate, and price contribution receives the remainder. Scope-only groups assign the whole difference to scope. Rounding is to cents.
- Review decisions annotate the original reconciliation without changing any amounts. Rejected findings require a note, remain visible, and must be considered by the reader. Approving a report is not approving an estimate or a payment.

## Architecture

```
React UI -> FastAPI -> SQLite (claim record and original estimates)
                  -> extraction -> matching -> scope -> pricing
                  -> verification -> report -> human review
                  -> synthetic eval runner -> persisted evaluation results
```

`backend/engine.py` contains separately callable worker functions. `backend/app.py` provides the state store, API and workflow runner. `backend/fixtures.py` contains 20 synthetic cases/expected outcomes and PDF creation. `tests/test_system.py` exercises the API and engine. `frontend/src/` contains the React app; `frontend/dist/` is its compiled bundle. OpenAPI explorer: http://127.0.0.1:8000/docs.

## Continue development in Codex

Create a fresh private GitHub repo, initialize this folder, and push only after reviewing the files:

```bash
git init
git add .
git commit -m "Working synthetic estimate reconciliation department"
```

Set up the repository in Codex. Read `AGENTS.md` for constraints, workflow and next steps. Ask Codex to begin with a more robust parser and independent gold labels rather than adding a swarm first.

## Production readiness gaps

Authentication/authorization, secure storage and access logs, retention controls, segmentation, real-world performance, PDF sandboxing, request/resource limits at server edge, error recovery across worker crashes, safe distributed execution, independently validated gold data, and carrier-specific requirements are not implemented. This software is a local demonstration, not an insurance decision system. Do not upload employer or customer information. No employer claims data or proprietary software integration is included.

### Frontend smoke test (optional)

With the built bundle present, start a disposable backend in one terminal:

```bash
CLAIMS_DB=/tmp/claims-smoke.sqlite3 python -m uvicorn backend.app:app --host 127.0.0.1 --port 8766
```

Then run `cd frontend && npm ci && node smoke.mjs` in another terminal. The smoke test drives the React DOM using jsdom with the actual FastAPI API (not a rendered graphical browser). Use a clean test database; it creates a sample claim, runs the reconciliation, reviews three flagged findings, approves the report and runs evals. The full visual browser check could not run in the build environment because the Chromium executable was missing.
