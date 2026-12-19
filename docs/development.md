# Legal RAG — document ingestion

Phase 1 of a local statutory-law enquiry system. This Python engine converts original legal PDFs into traceable candidate legal provisions and search passages, without an LLM or any paid API. Later phases will use mimOE and local Qdrant for retrieval and responses.

## Quick start

Requirements: Python 3.11 or later, and optionally Tesseract 5 for scanned PDFs.

Open a terminal in this project folder.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On macOS install OCR with `brew install tesseract`. On Ubuntu install `sudo apt install tesseract-ocr`. Windows users can install Tesseract and add its executable to PATH, then activate the venv with `.venv\Scripts\Activate.ps1`.

Run a small trial first:

```bash
python -m legal_ingest ingest --source "/Users/amitsingh/Documents/selected-legal-documents" --limit 5
```

For the full collection, enable OCR:

```bash
python -m legal_ingest ingest --source "/Users/amitsingh/Documents/selected-legal-documents" --ocr
```

Replace the source path with your own folder on another machine. The engine recursively reads PDFs. It writes to `output/` in the project, with no edits to the PDFs. Press Ctrl+C to stop and repeat the same command to reuse completed page checkpoints. Changing source bytes or OCR configuration invalidates extraction checkpoints. Changing metadata or the parser version rebuilds document structures. Run one ingestion process per output directory.

For non-English scans install the appropriate Tesseract language packs and use e.g. `--lang eng+hin`. For higher quality use official [tessdata_best](https://github.com/tesseract-ocr/tessdata_best) models in a local folder and pass `--tessdata /path/to/models`. Scans use 300 DPI by default. OCR can take substantial CPU time.

## How the engine works

1. Fingerprint each PDF using SHA-256. Store every extracted line with PDF page number, bounding box, font evidence and extraction method. OCR is used for pages with sparse or corrupt native text when enabled.
2. Find the enacting language to distinguish the arrangement of sections from the actual statutory body. Preserve introductory text and preamble.
3. Identify chapters, parts, schedules, orders, and numbered provisions using typography and legal numbering patterns. Detect subsection and clause candidates, explanations, illustrations and provisos. Keep possible footnotes and marginal text available as ancillary records.
4. Store the complete provision as a parent node. Child nodes and bounded search passages point back to their parent. Search passages preserve original extracted lines and have a target of 1,400 characters. No text is paraphrased.
5. Keep page-level text and unassigned material so coverage can be audited. Flag duplicate numbering, unresolved headings, missing contents numbers, uncertain body boundaries, and low-confidence OCR.
6. Validate every node against its line references and check that every extracted source line remains represented.

## Output and verification

Each document gets its own folder under output:

- `document.json` includes source-relative filename, PDF checksum, source URL if supplied, settings, all extracted page lines and the legal nodes.
- `pages/` contains resumable per-page checkpoints.
- `ingest_report.json` at the output root lists document counts, warnings and failures.

Run the independent verification command:

```bash
python -m legal_ingest verify --source "/Users/amitsingh/Documents/selected-legal-documents"
```

It checks the source PDF hash, re-extracts native page lines, verifies text and page references, checks parent containment, and confirms line coverage. Results go to `output/verify_report.json`. OCR lines are checked against the saved extraction and source hash; their transcription accuracy requires visual review.

To inspect a node, copy its ID from document.json and run:

```bash
python -m legal_ingest show --source "/Users/amitsingh/Documents/selected-legal-documents" --id DOCUMENT_ID:123
```

This prints the candidate text, original file and page/coordinate references. Open the PDF at the listed physical page number (one-based). Review the full provision and compare its lines against the document, especially footnotes and amendments. Bounding boxes use PDF points in PyMuPDF page coordinates.

## Document metadata and adding rules

Place additional PDFs in the source folder. Create a JSON file, for example `metadata.json`, keyed by exact relative PDF filename:

```json
{
  "income_tax_rules.pdf": {
    "title": "Income-tax Rules, 1962",
    "kind": "rule",
    "body_start_page": 1,
    "source_url": "REPLACE_WITH_VERIFIED_INDIACODE_DOCUMENT_URL"
  }
}
```

Only add a URL after matching the actual source record. The earlier archive database contains file paths and content URLs, which can be used to resolve these links. The selected PDFs alone do not establish the original URL. Omit unknown fields. Accepted kinds are act, rule and regulation. Use body_start_page after verifying the page where the substantive text starts, particularly for documents without a standard enacting formula.

Run ingestion with `--metadata metadata.json`. Only documents whose content or settings have changed are processed again. You can use a separate source directory and output directory for a new collection.

## Accuracy boundaries and review

The engine is a conservative first implementation, with all documents marked unreviewed. Native PDF extraction can have layout/encoding errors. OCR may misread words and statutory numbers. A successful provenance check proves traceability and internal consistency; it does not certify legal accuracy or completeness.

Complex schedules, tables, renumbered or state-specific provisions, inline and nested subclauses, amendment markers, and regional language layouts require further parser development and manual comparison. Candidate children use visible numbering, with ambiguous roman markers retained as clause labels. Footnote detection is heuristic. Multiple versions must be checked before any document is treated as currently operative. The output is suitable for inspecting and improving the candidate corpus, and should not be published as verified statutory quotations without review.

Later phases will introduce a reviewed canonical store, a labeled evaluation set, local embeddings and Qdrant. The mimOE agent will retrieve verified passages and cite their original PDF locations. This phase has no model downloads or inference dependency.

## GitHub

Generated data, source PDFs and virtual environments are ignored. Review the code, then create your own GitHub repository and push manually.

```bash
git init
git add README.md requirements.txt .gitignore legal_ingest tests metadata.json
git commit -m "Implement legal document ingestion"
git branch -M main
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

### Recover India Code source URLs automatically

When the original downloader manifest is available, run this once to build metadata using exact PDF byte hashes:

```bash
python -m legal_ingest.link_sources --source "/Users/amitsingh/Documents/selected-legal-documents" --manifest "/Volumes/Poojas/indiacode-downloader/indiacode_archive/manifest.jsonl" --output metadata.json
```

Then pass `--metadata metadata.json` to ingestion. The manifest is streamed once and never modified. Multiple archived URLs for identical bytes are retained. If a file does not match, it receives no automatically inferred URL. This proves correspondence to the archived download, while the live URL may serve newer content.

```bash
python -m legal_ingest ingest --source "/Users/amitsingh/Documents/selected-legal-documents" --metadata metadata.json --ocr --lang eng --tessdata "/Volumes/Poojas/indiacode-downloader/ocr_models"
```

### Visual source verification

Generate highlighted images of every original page used by a particular node:

```bash
python -m legal_ingest.inspect --source "/Users/amitsingh/Documents/selected-legal-documents" --id DOCUMENT_ID:123
```

Open the PNGs in `output/inspection/`. The highlighted rectangles identify the exact extracted lines. The original PDF is opened in memory and remains untouched.

## Initial validation results

The initial native-text run on the selected local collection processed 87 PDFs and 4,643 pages, producing 9,286 candidate sections/rules/schedule items and 14,087 bounded passages (70,760 total nodes, including context and ancillary material). All 87 PDFs matched the downloader manifest by SHA-256. Numbering coverage checks on the three criminal-law PDFs found 358 unique BNS section numbers, 531 BNSS numbers and 170 BSA numbers. These counts are checks of detected numbering, not certification of every section's boundaries.

32 documents have document-level structural flags and 115 pages were flagged for sparse or corrupt native extraction. Run with OCR enabled to process those pages. Some sparse pages are covers, tables or illustrations, and OCR cannot reliably turn diagrams into statutory text. The OCR path was tested on a rasterized text fixture and a traffic-sign page from the Motor Vehicles Act. The latter was correctly flagged as low-confidence. Use the inspection command to review uncertain material.

Run regression tests with:

```bash
python -m unittest discover -s tests
```

## Reviewing chunks in your browser

```bash
python -m legal_ingest.review --source "/Users/amitsingh/Documents/selected-legal-documents"
```

This starts a local review server and opens http://127.0.0.1:8765. Choose an Act, search a section number or words, and select a chunk. The left panel lists candidates; the comparison area shows extracted text alongside the original PDF with red rectangles around its source lines. Switch pages for provisions spanning multiple pages. Use **Flagged only** to narrow the list.

**Accept this chunk** records your review decision and **Needs correction** saves a correction note. Decisions are stored locally in output/reviews.json with a fingerprint of source bytes, hierarchy, text and line references. Acceptance records your review; it does not alter source text or automatically publish it. After changes to document text or boundaries, review the affected chunk again. Restart the review server after ingestion to load new results. Ctrl+C stops the server.

The OCR rerun command in the source-link section processes sparse pages with local Tesseract. Two Hindi editions (Food Safety and Standards Act and Hindu Adoptions and Maintenance Act) are deferred with exclude=true in metadata.json. Ingestion, verification and the review browser skip them. Existing intermediate files are retained. Remove the exclusion to resume Hindi processing later. The other documents reuse intact native pages. OCR confidence flags require visual review.

Metadata also contains document-specific heading overrides based on the scanned/extracted heading evidence and source SHA-256. These use a page:line key and the intended section label. They affect labels, while original extracted text and source coordinates remain available. Never reuse overrides for a changed PDF. Schedule tables and state-specific amendments require care when the same section number appears multiple times. Unresolved candidates remain unreviewed.

### English-only processing update

The active collection has 85 PDFs (4,591 pages). 113 pages were processed using OCR, including 106 with at least one line below the confidence threshold. Both Hindi editions are excluded. All active PDF hashes, native page extractions and node-to-line references passed automated verification. The contents comparison has no remaining unresolved missing-number entries after applying the documented metadata corrections. Eleven documents still have flags for repeated numbering or omitted provisions. Those flags are retained, and the corpus remains unreviewed pending visual checks. The results are recorded in output/ingest_report.json and output/verify_report.json.

## Phase 2 — local legal search and chat

The first retrieval release uses the 85 English PDFs. BGE Small v1.5 generates dense embeddings on CPU (384 dimensions); Qdrant BM25 supplies keyword vectors. The English-only model was chosen because the Hindi editions were deferred. A MiniLM cross-encoder reranks the retrieved passages. SQLite stores complete provision text, while Qdrant stores searchable child passages and stable references to their parents.

Documents remain unreviewed. OCR-derived provisions, schedule items, known omitted/historical provisions and ambiguous state variants are excluded from automatic suggestions. The source text is always returned from the stored provision, and the local LLM selects candidate IDs and provides a brief explanation. A no-match means no reliable match in the indexed subset of the collection.

### 1. Install and build the index

```bash
cd ~/dev/legal-rag
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m legal_rag index
```

The index command downloads the embedding models once, converts legal passages to dense and sparse vectors, and writes to persistent local Qdrant storage under data/qdrant. It resumes batches on rerun. Each corpus version gets a separate collection and SQLite store; the active pointer changes only after the count is validated. Stop the chat server before indexing or querying from another process in embedded Qdrant mode.

### 2. Start mimOE

Install mimOE with its AI Foundation addon from the [developer portal](https://developer.mimik.com/). On this Mac, it is already installed under ~/.mimoe.

```bash
~/.mimoe/bin/mimoe start --work-dir ~/.mimoe --bind-localhost-only on
~/.mimoe/bin/mimoe model pull Qwen/Qwen3-4B-GGUF:Q4_K_M --id legal-qwen3-4b
```

The first command starts the local inference runtime. The second downloads and registers the quantized model (approximately 2.5 GB). If it is already registered, skip the second command. Set MIMOE_API_KEY if your installation uses a different inference key. The default endpoint is http://127.0.0.1:8083/mimik-ai/openai/v1. MIMOE_URL and MIMOE_MODEL can override it.

### 3. Test and launch

```bash
python -m legal_rag.evaluate
python -m legal_rag ask "I accidentally jumped a red traffic signal. Which provision is relevant?"
python -m uvicorn legal_rag.web:app --host 127.0.0.1 --port 8000
```

The first command measures whether expected sections appear in retrieval results. The second tests the end-to-end local LLM path. The third launches the chat UI at http://127.0.0.1:8000. Ctrl+C stops the application server.

Use `python -m legal_rag.evaluate --agent` to additionally test model-selected provisions and unrelated questions. The smoke benchmark is a starting point and needs expansion with legally reviewed examples before production use.

### 4. MCP integration with mimOE Studio

To use the legal database from another machine on your trusted private Wi-Fi, start the MCP server on the machine containing this project:

```bash
cd ~/dev/legal-rag
source .venv/bin/activate
python -m legal_rag.tools --host 192.168.1.5
```

Replace the IP if this machine's LAN address changes. This binds the MCP server to the LAN interface; the default command without --host listens only on localhost. Keep the terminal running. The MCP server can work independently of the web UI: it opens Qdrant directly if the local web API is not running, or shares that API if it is already running at startup. In embedded Qdrant mode, start the web API first if you need both services; otherwise stop MCP before starting the web API or rebuilding the index.

In mimOE Studio on the other laptop:

1. Add an MCP server named Legal Statutes.
2. Select Streamable HTTP and enter http://192.168.1.5:8766/mcp. No authentication is required for this private LAN endpoint.
3. Select your Qwen model with tool-calling support and enable the search_statutes tool for the chat/agent. The optional inquire_statutes tool calls a second inference model on the server side; it is unnecessary when Studio is doing the inference.
4. Use the following agent instructions:

> For every legal enquiry call search_statutes with the situation. Select only directly relevant provisions. Give the Act name, section/subsection, exact text from the tool's text field, PDF page numbers and India Code source URL. If no returned provision is relevant, say no relevant match was found in the indexed laws. Do not invent quotations or section numbers. Ask for missing facts where necessary.

5. Describe a situation, such as accidentally jumping a red light.

If connection fails, verify the server log displays 192.168.1.5:8766 rather than 127.0.0.1:8766. On the other Mac, allow Studio local-network access if prompted and ensure the source Mac permits the Python server through its firewall. Use the complete /mcp endpoint, not just the IP and port. If Studio reports HTTP 421 Misdirected Request, ensure you are using the updated server code and restart the existing MCP process. Studio may omit the port in its Host header; the server accepts the configured host both with and without its port while rejecting unrelated hostnames. Do not expose this unauthenticated service outside the trusted LAN.

The MCP tool returns candidate provisions and original extracted text. Studio's own model is responsible for selecting the correct passage and reproducing it accurately. Our web application provides stronger quotation enforcement because it inserts the stored text programmatically.

### 5. Qdrant server and cloud

For larger corpora, start Docker Desktop and run:

```bash
docker compose up -d qdrant
export QDRANT_URL=http://127.0.0.1:6333
python -m legal_rag index
python -m uvicorn legal_rag.web:app --host 127.0.0.1 --port 8000
```

This uses a full Qdrant server with a persistent Docker volume instead of embedded local mode. Rebuilding writes the vectors to that backend. To go back to embedded mode, unset QDRANT_URL and run the index command again to activate that collection. QDRANT_API_KEY configures authenticated server access. For cloud deployment install mimOE and run these services on a VM with persistent storage, then configure authenticated HTTPS ingress. Keep Qdrant and the inference endpoint private.

### 6. Add new statutes

Add PDFs to the selected collection, recover source URLs using the manifest linker, and run ingestion with OCR and metadata as documented above. Run the verification and index commands again. Restart the UI to load the new active index. Keep original PDFs and extraction reports for audit. Generated indexes, models and secrets stay outside Git.

### Using a stronger machine through mimOE Mesh

#### Connect an existing mimOE Studio laptop

1. On the stronger laptop, keep mimOE running with AI Foundation and Mesh Foundation enabled and Qwen 3.5 4B registered and ready. Ensure its runtime accepts connections on the private Wi-Fi network.
2. On this Mac, open http://127.0.0.1:8000 (start the chat server using the command in section 3 if needed).
3. Click **Discover mesh**, select the stronger laptop under **Inference device**, and select its actual registered Qwen model ID under **Model**. Enter the remote inference API key if it differs from the default; changing the key refreshes the model list.
4. Enter a legal question and click **Find relevant law**. The selected laptop performs inference using the question and retrieved excerpts. The PDF collection and Qdrant stay on this Mac.

**If the other laptop does not appear:** check that both devices are on the same private LAN, that link-local discovery (mDNS) is enabled, and that the remote runtime accepts LAN connections on TCP port 8083. A guest Wi-Fi network may isolate devices. If the remote mimOE runtime is bound to localhost only, restart it with LAN access. On macOS/Linux, using its existing work directory:

```bash
mimoe stop
mimoe start --work-dir ~/.mimoe --bind-localhost-only off --local-discovery-type mdns
```

This restarts the remote runtime for local-network discovery and API access. Use the actual runtime directory if different. If Studio manages the process, stop it through Studio before starting the CLI runtime. Confirm its model still appears in `mimoe model list`. Allow access only on a trusted private network.

On the remote laptop, find its LAN IP address. From this Mac, test its model registry (replace REMOTE_IP and use the remote inference key):

```bash
curl -H "Authorization: Bearer 1234" "http://REMOTE_IP:8083/mimik-ai/store/v1/models"
```

This checks that the remote API is reachable and returns registered models. Then repeat Discover mesh. If the API is reachable but the device still does not appear, mesh discovery itself needs troubleshooting. See [mimOE AI Mesh](https://developer.mimik.com/docs/mesh-foundation/ai-mesh).

The application discovers peers using the mimOE Insight API and resolves the selected peer again at request time. The current implementation supports direct link-local mesh connections; account-based cross-network tunneling is a separate deployment extension.

The installed mimOE Metal backend on this Mac currently fails to load models because it was built against macOS 15.1 or newer and the running OS lacks the required Metal symbol. The model download and local model registry succeeded. Mesh discovery and registry endpoints work. Use inference on another compatible mimOE machine or update the local runtime/OS to a compatible combination. The search-only API works independently of generative inference.

#### Configured LAN peer when automatic discovery fails

The MacBook Air at 192.168.1.6 was confirmed reachable from this Mac, including its mimOE registry and Qwen3.5-4B-Q5_K_M inference API. If link-local discovery returns only the current machine, use the configured peer in mesh_peers.json. This file can contain trusted mimOE host URLs:

```json
[{"id":"trusted-macbook","name":"MacBook Air (192.168.1.6)","url":"http://192.168.1.6:8083"}]
```

Click **Discover mesh**, select the configured MacBook, and choose **Qwen3.5-4B-Q5_K_M**. The application includes both LLM and text-capable VLM registry entries. If the laptop's IP changes, edit the URL in the file. This connection uses the same mimOE inference API over the private LAN and works independently of multicast discovery. Do not put API keys in the peer file or commit them to Git.

#### Qwen 3.5 response settings

The application disables reasoning using mimOE’s top-level `enable_thinking: false` field. The previous nested template setting caused the model to exhaust its response budget before emitting its structured response. Both valid matches and explicit no-match responses are checked against retrieved candidate IDs.
