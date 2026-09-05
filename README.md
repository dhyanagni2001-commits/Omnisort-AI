# OmniSort AI

OmniSort is a local-first file organization application that watches configured folders, extracts available file content, applies a sequence of routing rules and classifiers, moves files into category folders, and records processing metadata in SQLite.

The classification pipeline prioritizes local rules and a local zero-shot model before optionally using an external LLM for ambiguous documents. It also includes duplicate detection, OCR, semantic search, a FastAPI service, WebSocket events, and an Electron dashboard.

> **File-safety notice:** OmniSort moves files on disk. Test it with copies in a temporary folder before pointing it at important directories. Keep backups of files that cannot be replaced.

## Motivation

Downloads and document folders accumulate files with unclear names such as `scan_0042.pdf` or `final_v3.docx`. Manually opening, identifying, and moving each file takes time, while sending every document to an external model can expose private content and create unnecessary API usage.

I built OmniSort to explore a staged approach:

- Use file metadata and deterministic rules when possible.
- Extract text locally from supported documents and images.
- Check configured PII patterns before external classification.
- Use a local zero-shot classifier for ambiguous documents.
- Call an external LLM only when enabled and earlier stages remain uncertain.
- Track processed files, duplicates, and embeddings locally.

## Current Scope

- Watches multiple local folders using `watchdog`.
- Processes files with a bounded thread pool.
- Routes common media types using extensions and lightweight heuristics.
- Extracts text from PDF, DOCX, and text-based files.
- Uses OCR for images and scanned PDF pages.
- Applies user-defined keyword rules.
- Supports local zero-shot document classification.
- Supports optional OpenAI-based fallback classification.
- Detects duplicate content using SHA-256 hashes.
- Stores metadata and document embeddings in SQLite.
- Provides a local API and Electron dashboard.

## Processing Pipeline

```mermaid
flowchart TD
    A[Filesystem event] --> B[Wait for file-size stability]
    B --> C[Extract supported content]
    C --> D[Check configured PII patterns]
    D -->|Pattern matched| E[Sensitive folder]
    D -->|No match| F[Custom rules]
    F -->|Matched| G[Configured folder]
    F -->|No match| H[Keyword classifier]
    H -->|Uncertain| I[Local zero-shot classifier]
    I -->|Uncertain and enabled| J[External LLM fallback]
    H --> K[Duplicate check and file move]
    I --> K
    J --> K
    G --> K
    K --> L[SQLite metadata and embedding]
    L --> M[API and WebSocket event]
```

The exact processing order is defined by the implementation. A detected PII pattern routes the file to `Sensitive/` and skips the later classification stages.

## Classification Stages

### 1. File-Type Routing

Images, videos, audio files, archives, and unsupported files can be routed using their extensions and basic metadata.

Screenshot detection also considers filename patterns and common display resolutions. This is a heuristic and may confuse resized screenshots with photographs or photographs with screenshot-like filenames.

### 2. Text Extraction

Supported documents are processed locally:

- PDF text is extracted with PyPDF2.
- Scanned PDF pages can be rendered with PyMuPDF and processed with Tesseract.
- DOCX text is extracted with `python-docx`.
- TXT, CSV, and Markdown files are read as text.
- Images can be processed with Tesseract OCR.

OCR quality depends on image resolution, layout, language, font, and scan quality.

### 3. Pattern-Based Sensitive-Data Check

The filename and extracted text are checked locally for configured patterns such as:

- Email addresses
- US-style phone numbers
- US Social Security number formats

When a pattern matches, the file is routed to `Sensitive/` and the later DistilBERT and external LLM classification stages are skipped.

This is a risk-reduction mechanism, not a complete privacy guarantee. Regex rules can produce both false positives and false negatives, OCR may miss text, and many forms of sensitive information are not covered by the current patterns.

### 4. Custom Rules

Users can define keyword-to-folder mappings in `configs/settings.yaml`:

```yaml
custom_rules:
  - folder: Bank
    keywords:
      - bank statement
      - account number
      - transaction history

  - folder: Tax
    keywords:
      - income tax
      - assessment year
      - tax form

  - folder: ML Notes
    keywords:
      - neural network
      - gradient descent
      - backpropagation
```

Rules are matched against the filename and available extracted text. The first matching rule determines the configured destination folder.

### 5. Keyword Classification

Built-in keywords route common document types such as invoices, resumes, and legal documents. This stage is deterministic and inexpensive, but it depends on explicit vocabulary.

### 6. Local Zero-Shot Classification

When keyword classification remains uncertain, the project can use `typeform/distilbert-base-uncased-mnli` through the Hugging Face zero-shot-classification pipeline.

The model evaluates candidate labels such as medical, financial, and academic documents. It runs locally after its weights are downloaded.

The confidence value is a model score, not a calibrated probability that the category is correct.

### 7. Optional LLM Fallback

If local stages remain uncertain and `OPENAI_API_KEY` is configured, the application can send a limited text excerpt to the configured OpenAI model for classification.

The external request may contain document content. Only use this feature for files you are authorized to send to the provider, and review the provider’s current data-handling terms. Leave the API key unset to disable this fallback.

## Routing Categories

The default output can include:

```text
OmniSort/
├── Photos/
├── Screenshots/
├── Documents/
├── Invoices/
├── Resumes/
├── Legal/
├── Medical/
├── Financial/
├── Academic/
├── Videos/
├── Audio/
├── Archives/
├── Sensitive/
├── Duplicates/
└── Other/
```

Custom rules can create additional folders.

## Duplicate Detection

OmniSort calculates a SHA-256 digest for each processed file. A per-hash lock serializes duplicate checks within one running process so that two identical files handled concurrently do not both pass the initial lookup.

Filesystem moves and SQLite writes cannot be committed as one cross-system transaction. If the move succeeds but the database write fails, the file may be correctly moved without a corresponding database record. The error is logged, but automatic reconciliation is not currently documented.

Hash equality indicates identical bytes. It does not detect visually or semantically similar files with different encodings or metadata.

## Semantic Search

For processed documents with extractable text, `fastembed` generates a 384-dimensional embedding using `BAAI/bge-small-en-v1.5`. The embedding is stored in SQLite and used for cosine-similarity search.

Example:

```bash
curl "http://127.0.0.1:8000/api/search?q=quarterly+revenue+report&limit=5"
```

The endpoint ranks indexed documents by embedding similarity. Similarity does not guarantee that a returned document is relevant, and the current repository does not report a labeled retrieval evaluation.

## Technology

| Area | Technology |
| --- | --- |
| File events | `watchdog` |
| Concurrency | `ThreadPoolExecutor` |
| Image handling | Pillow |
| OCR | Tesseract and `pytesseract` |
| PDF processing | PyPDF2 and PyMuPDF |
| DOCX processing | `python-docx` |
| Local classification | Hugging Face Transformers and DistilBERT NLI |
| Optional external classification | OpenAI API |
| Embeddings | `fastembed` and `BAAI/bge-small-en-v1.5` |
| Storage | SQLite |
| API | FastAPI and Uvicorn |
| Live events | WebSockets |
| Desktop interface | Electron |
| Containerization | Docker and Docker Compose |

## Project Structure

```text
omnisort-ai/
├── backend/
│   ├── main.py
│   ├── watcher/
│   │   └── file_watcher.py
│   ├── classifier/
│   │   ├── image_classifier.py
│   │   ├── ml_classifier.py
│   │   └── llm_classifier.py
│   ├── rules/
│   │   └── rules_engine.py
│   ├── ocr/
│   │   └── ocr_extractor.py
│   ├── processor/
│   │   ├── pdf_process.py
│   │   ├── doc_process.py
│   │   └── text_process.py
│   ├── sensitive_detection/
│   │   └── sensitive.py
│   ├── duplicate_detection/
│   │   └── duplicate_detector.py
│   ├── policy_engine/
│   │   └── policy_engine.py
│   ├── organizer/
│   │   └── file_organizer.py
│   ├── metrics/
│   │   └── metrics.py
│   ├── embeddings/
│   │   └── embedding.py
│   ├── database/
│   │   └── db.py
│   ├── api/
│   │   └── api.py
│   └── logger/
│       └── logger.py
├── electron-app/
│   ├── main.js
│   ├── app.html
│   └── app.js
├── configs/
│   └── settings.yaml
├── tests/
│   ├── test_classifier.py
│   └── test_watcher.py
├── Dockerfile
├── docker-compose.yml
├── DEMO.md
└── backend/requirements.txt
```

## Prerequisites

- Python 3.11 is recommended for the full local classification pipeline.
- Node.js 18 or later is required for the Electron application.
- Tesseract OCR is required for image and scanned-PDF text extraction.

Install Tesseract on macOS:

```bash
brew install tesseract
```

Install it on Ubuntu or Debian:

```bash
sudo apt install tesseract-ocr
```

## Setup

Clone the repository:

```bash
git clone https://github.com/dhyanagni2001-commits/omnisort-ai.git
cd omnisort-ai
```

Create a virtual environment and install Python dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Install Electron dependencies:

```bash
cd electron-app
npm install
cd ..
```

## Configuration

Edit `configs/settings.yaml` before starting the watcher:

```yaml
watch_folders:
  - ~/Downloads/OmniSortInput

output_folder: ~/Downloads/OmniSortOutput

custom_rules:
  - folder: Work
    keywords:
      - sprint
      - project update

tesseract_path: /usr/local/bin/tesseract
api_host: 127.0.0.1
api_port: 8000
log_file: omnisort.log
file_ready_timeout: 30
```

For the first test, use dedicated input and output folders containing disposable copies. Do not set the output directory inside a watched input directory unless the implementation’s output-folder exclusion has been verified for that configuration.

## Optional OpenAI Configuration

Set the key in the current shell only if external fallback classification is needed:

```bash
export OPENAI_API_KEY="your-key"
```

Do not commit API keys to the repository or place them directly in tracked configuration files.

## Running

### Python Backend

From the repository root:

```bash
python -m backend.main
```

The backend starts the configured folder watchers and local API.

### Electron Application

```bash
cd electron-app
npm start
```

The Electron process starts the Python backend and opens the dashboard.

### Docker Compose

Review the volume mappings in `docker-compose.yml` before starting the container. The application can move files within mounted directories.

```bash
docker compose up --build
```

Environment-variable names and volume mappings should match the values defined in the Compose file.

## API

The local API is available at `http://127.0.0.1:8000` with the default configuration.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Return service status |
| `GET` | `/api/stats` | Return file and category counts |
| `GET` | `/api/files` | Return paginated processing history |
| `GET` | `/api/metrics` | Return an in-process metrics snapshot |
| `GET` | `/api/search` | Search indexed document embeddings |
| `WS` | `/ws` | Stream processing events to the dashboard |

Example history request:

```bash
curl "http://127.0.0.1:8000/api/files?limit=50&offset=0"
```

Runtime metrics are reset when the process restarts unless they are separately persisted.

## Dashboard

The Electron dashboard consumes WebSocket events and displays:

- Processed-file count
- Duplicate count
- Pattern-matched sensitive-file count
- Recent activity
- File history

“Sensitive” in the dashboard means that the current detector matched one of its configured patterns. It does not mean the detector has identified every sensitive file.

## Tests

Run the test suite from the repository root:

```bash
python -m pytest tests/ -v
```

The current tests cover classifier behavior, routing, custom rules, duplicate handling, database records, and several watcher scenarios. Tests that mock models or embeddings verify integration behavior without measuring real model accuracy or latency.

## Design Tradeoffs

### Cascading Classification

Deterministic rules and local models can reduce external API usage and make common routing decisions easier to inspect. Each stage also introduces its own thresholds and failure modes, making overall behavior harder to evaluate.

### Automatic File Movement

Moving files provides immediate organization, but an incorrect category changes the filesystem. A production-oriented version should include dry-run mode, undo history, collision tests, and reconciliation after partial failures.

### Regex PII Detection

Regex is fast, local, and understandable. It cannot recognize every sensitive concept, and pattern formats vary across countries and document types.

### Local Zero-Shot Model

Local inference avoids sending content to an external classifier, but it increases installation size, memory use, and startup time. Its labels and threshold require evaluation on representative documents.

### SQLite Embedding Storage

SQLite keeps deployment simple for a personal desktop application. Similarity search implemented over stored vectors may become slow as the number of processed documents grows.

### Filesystem and Database Consistency

The filesystem and SQLite are separate systems, so a move and a database update cannot be committed atomically together. Recovery or reconciliation logic is needed for failures between those operations.

## Limitations

- There is no documented classification benchmark on a labeled file dataset.
- The PII patterns cover only a limited set of formats and can miss sensitive content.
- OCR failures may prevent later classifiers from seeing important text.
- The external LLM fallback can transmit excerpts from files that pass the local pattern checks.
- Model confidence is not documented as calibrated.
- The file-readiness check uses size stability and cannot prove that every writer has closed the file.
- Automatic moves can place a file in the wrong directory after a classification error.
- Filesystem moves and database updates are not one atomic transaction.
- Semantic search does not have a documented relevance benchmark.
- The local API does not document authentication and should not be exposed publicly.
- Runtime behavior has not been benchmarked across large folders or different machines.

## Possible Improvements

- Add a dry-run mode that previews every planned move.
- Add an undo log and a command for restoring moved files.
- Build a labeled evaluation dataset for routing accuracy and per-category errors.
- Measure PII detector precision and recall across supported formats.
- Add stronger local sensitive-content detection before external requests.
- Add an option that disables all network-based classification.
- Move duplicate detection before expensive classification where appropriate.
- Add reconciliation for moved files missing database records.
- Benchmark semantic-search quality and query latency as the index grows.
- Add authentication if the API needs to listen beyond localhost.
- Add continuous integration for the test suite.

## What I Learned

This project helped me combine filesystem events, bounded concurrency, document extraction, OCR, cascading classifiers, duplicate detection, embeddings, SQLite, APIs, and a desktop interface in one application.

It also highlighted that “local-first” is more accurate than claiming complete privacy when an optional external fallback exists. Privacy depends on detector coverage, configuration, error handling, and whether the user enables network-based classification.
