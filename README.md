# Legal RAG

Query Indian statutory law locally. The project uses Qdrant for hybrid search, SQLite for source text, and mimOE for local or networked LLM inference. It includes an MCP server for mimOE Studio and other MCP clients.

**Current release:** 85 English PDFs, 7,959 stored candidate provisions, 11,510 vectors. The two Hindi editions are deferred. Original PDFs and full extraction outputs are not needed for querying a downloaded database release.

## Quick start

1. Install Python 3.11 or 3.12 and [mimOE Studio](https://developer.mimik.com/). Register a tool-capable Qwen model in mimOE.
2. Clone the GitHub repository and download the separately distributed `legal-corpus-v1.zip` from the repository maintainer. The ZIP contains the vectors, text store, extraction metadata and source identifiers. It does not contain the Python environment or LLM.
3. Open a terminal in the cloned folder and run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m legal_rag.release install /path/to/legal-corpus-v1.zip
```

This installs dependencies, verifies the downloaded data, and activates the saved Qdrant collection. The first query/server startup downloads the small embedding and reranking models. No document chunking or embedding rebuild is needed. Subsequent use is local with these cached models. Windows virtual environment activation is `.venv\Scripts\Activate.ps1`.

## Use with mimOE Studio (recommended)

On the computer containing this project:

```bash
python -m legal_rag.tools
```

This starts the MCP retrieval service and opens the database. In Studio on the same machine add a Streamable HTTP MCP server using `http://127.0.0.1:8766/mcp`.

For Studio running on another machine, use the database machine's actual private Wi-Fi IP:

```bash
python -m legal_rag.tools --host 192.168.1.5
```

This exposes the retrieval tools to the trusted local network. In remote Studio, add **Legal Statutes**, transport **Streamable HTTP**, URL `http://192.168.1.5:8766/mcp`, authentication **None**. Replace the IP with your database computer's address. Keep the terminal running. The endpoint is unauthenticated and intended for a trusted LAN only.

Select a tool-capable Qwen model on the Studio machine, enable the legal tools, and use [the agent skill](skills/legal-enquiry/SKILL.md) as its instructions (copy the Markdown body for Studio). In Codex-compatible agents, install the skill folder in the agent's skills directory and connect the same MCP endpoint.

Ask a situation, a specific provision, or what documents are available. The model runs on the Studio machine while retrieval runs on the database machine.

### Available tools

| Tool | Purpose |
|---|---|
| list_documents | Current active inventory, including document IDs, types, provision counts and source URLs |
| lookup_provision | Exact named statute and optional numbered provision; returns terminal not_in_corpus if absent |
| search_statutes | One bounded hybrid search for a situation; accepts optional document and provision for exact lookup |
| inquire_statutes | Optional server-generated answer using a configured mimOE node |

For named statute questions, prefer lookup_provision. If the status is not_in_corpus or no_match, the agent must stop and report that the information is unavailable in the corpus. A clarify status asks for the missing document edition or facts. For situations, search_statutes returns candidates; the agent should choose only relevant evidence and stop after one search. No model can be guaranteed never to hallucinate. The skill constrains its behavior, and the exact text store and direct lookup avoid generated statutory text. External chat models can still misquote or ignore instructions. The web UI provides stronger quote fidelity because the application inserts the stored text.

## Use the built-in browser application

Start mimOE locally or on a compatible peer, with a registered LLM. See [mimOE setup and mesh details](docs/development.md#using-a-stronger-machine-through-mimoe-mesh).

```bash
python -m uvicorn legal_rag.web:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Select a device and model. Search-only mode works without a generative model.

For a directly reachable mimOE peer that is missing from discovery, create mesh_peers.json using this example:

```json
[{"id":"trusted-peer","name":"My MacBook","url":"http://192.168.1.6:8083"}]
```

Click Discover mesh and choose the device and model. If the local mimOE cannot load a model due to OS/backend compatibility, use a compatible remote peer. The full mesh and model configuration is in [development.md](docs/development.md).

Embedded Qdrant allows one process at a time. To run both web UI and MCP, start the web UI first and then MCP in a second terminal. Otherwise run either separately. Stop both before indexing. Ctrl+C stops each service.

## Add new Acts, Rules, Regulations or Orders

1. Put the new official PDFs in a separate folder, for example `new-documents/`. Use distinct filenames for different editions. Keep the PDFs for future audits.
2. Create `new-metadata.json` with the document type, title and verified India Code source link. Replace the example URL with the actual source of the downloaded bytes.

```json
{
  "income_tax_rules.pdf": {
    "title": "Income-tax Rules, 1962",
    "kind": "rule",
    "source_url": "https://indiacode.gov.in/REPLACE_WITH_ACTUAL_DOCUMENT_URL"
  }
}
```

Supported kinds: act, rule, regulation, order. For unusual layouts, specify body_start_page and review the extraction. An order may need document-specific numbering rules before indexing. Install Tesseract for scanned pages (macOS: `brew install tesseract`; Ubuntu: `sudo apt install tesseract-ocr`). Optional `--tessdata` points to installed tessdata_best models.

3. Stop the running MCP/web processes and run:

```bash
python -m legal_rag.update --source ./new-documents --metadata ./new-metadata.json
```

This merges metadata, extracts new PDFs without an LLM, verifies source-line references, and builds a new corpus version. Unchanged vectors are reused where possible. The previous collection remains available and the active pointer changes only after indexing completes. The earlier extraction bundles included in the release make this possible without downloading the original 85 PDFs again.

4. Review output/ingest_report.json and use the [review interface](docs/development.md#reviewing-chunks-in-your-browser) on new source PDFs. OCR, ambiguous state variants, schedules and omitted provisions are conservatively excluded from automated retrieval. The inventory includes documents with indexed provisions only. Restart services and ask what documents are available. The new inventory is read from the active database.

## Publish a downloadable database release

After an update, stop indexing and run:

```bash
python -m legal_rag.release export releases/legal-corpus-v2.zip
```

This creates a versioned ZIP with checksums and validates its Qdrant point count. It contains the embedded Qdrant collection, matching canonical text database and extracted document bundles. Upload the ZIP and its printed SHA-256 to your chosen file storage and share its download link with the repository. A Qdrant server uses different storage from embedded Qdrant; use this bundle with the Python app's embedded mode. For a full Docker/server deployment see [development.md](docs/development.md#5-qdrant-server-and-cloud).

Users install each release in a fresh clone using the quick-start command. Existing active databases are protected from accidental overwrite.

## Accuracy and verification

All original corpus PDFs were matched to archived India Code URLs by SHA-256. Automated extraction provenance was verified across 85 English PDFs. The corpus is unreviewed for legal interpretation, transcription accuracy and current applicability. It omits certain uncertain OCR and jurisdiction variants. A missing lookup means the information is absent from the indexed corpus, not that it is absent from Indian law.

The original extraction/chunking engine, OCR setup, visual review commands, Qdrant configuration and implementation details are documented in [development.md](docs/development.md). Run tests with `python -m unittest discover -s tests`. Run the retrieval smoke benchmark with `python -m legal_rag.evaluate` while the servers are stopped.

## Publish the code on GitHub

Review the project locally and create an empty repository under your GitHub account. Then run:

```bash
git init
git add .
git commit -m "Initial legal RAG release"
git branch -M main
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

Generated databases, release ZIPs, models, source PDFs, local peer settings and virtual environments are excluded by .gitignore. Link the external database download in this README before publishing.

## Troubleshooting

- Connection failed: confirm the MCP server is listening on its LAN address and that Studio uses the complete /mcp URL. Allow the Python process through the local firewall if needed.
- HTTP 421: use the current server code. It accepts the configured IP Host header with and without the port.
- Database already in use: stop the previous MCP/web process with Ctrl+C. Start the web API first when using both.
- Missing model or invalid response: select a compatible mimOE node and a registered tool-capable model. The app uses mimOE's top-level enable_thinking setting.
