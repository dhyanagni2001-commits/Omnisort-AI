# OmniSort

OmniSort is a Mac app that sorts your files into topic folders. Lecture slides on machine learning go to `Machine Learning`, an insurance PDF goes to `Insurance`, and a resume goes to `Resumes`. An AI model on your own Mac reads each file and chooses the folder. There is no account, API key or cloud service.

![OmniSort listing recently sorted files, with the topic folders in the sidebar](docs/screenshot.png)

## Install

You need a Mac with Apple Silicon, macOS 14 or later, and about 5 GB of free space.

1. Unzip `OmniSort-<version>-arm64.zip` and move `OmniSort.app` to Applications.
2. Open it. This release is not signed with an Apple Developer ID, so macOS blocks it the first time. Go to **System Settings > Privacy & Security**, find the message about OmniSort, and choose **Open Anyway**.
3. Choose the folders to sort.
4. Download the AI model (3.3 GB, or 1.9 GB on Macs with less than 16 GB of memory). This happens once.
5. Look at where each file would go. Change or untick any, then choose **Move Files**.

After that, new files are sorted as they arrive. Closing the window keeps OmniSort running in the menu bar, where you can pause or quit it.

## What it does

- **Reads** PDF (including scans), Word, PowerPoint, Excel, RTF, HTML, EPUB, text, code, and text in images, including iPhone photos. Old `.ppt`, Keynote, Pages and Numbers files are sorted by filename only.
- **Renames files with unclear names.** `scan_0042.pdf` becomes `Electric Bill Northwind Energy March 2026.pdf`. Clear names are kept, and so are the names of sensitive files and duplicates. You see each new name in the preview, can edit it later, and can turn renaming off in Settings.
- **Follows your instructions.** In Settings, write what you want in plain words, such as "Put machine learning slides in ML Slides". The smaller model misses some of these.
- **Learns from corrections.** Change a file's folder in the app, and similar files are more likely to follow.
- **Keeps sensitive files apart.** Payment cards, PINs, passwords, passports, travel visas, Social Security numbers, Aadhaar, PAN, driving licences, national IDs, IBANs and private keys go to `Sensitive`. An email address or phone number alone does not, so resumes are sorted as resumes.
- **Finds duplicates** by content and puts the extra copies in `Duplicates`.
- **Searches by meaning.** Sensitive files are left out of search.
- **Undoes** any move. It never overwrites or deletes your files.

If the model is unsure, or a file cannot be read, the file stays where it is and appears under **Needs Review**.

## Privacy

File contents are read and processed only on your Mac. The app connects to the internet only to download the model, from `registry.ollama.ai`. Sorting works offline after that. Settings, history and the model are stored in `~/Library/Application Support/OmniSort`; delete that folder to remove them.

## Measured results

Measured with the packaged app on an M5 Pro with 24 GB of memory, sorting 60 files with the larger model and 20 with the smaller one.

| | `qwen3.5:4b-q4_K_M` | `qwen3.5:2b-q4_K_M` |
|---|---|---|
| Used on | Macs with 16 GB or more | Macs with less memory |
| Download | 3.3 GB | 1.9 GB |
| Highest memory while sorting, whole app | 5.6 GB | 3.1 GB |
| Time per document | 1.5 s | 1.0 s |
| Reasonable folder, all 117 test files | 90% | 85% |
| Reasonable folder, the 36 files not used to tune the prompt | 89% | 83% |

The engine stops after a minute without new files. With the window closed, the app then uses 0.1% of one CPU core and about 200 MB of memory.

The test files are short and made up, so expect different results on your own.

Both models are 4-bit versions that run on llama.cpp. Versions that run on MLX, which Ollama uses by default, were tested too:

| Version | Correct of 117 | Highest engine memory |
|---|---|---|
| **4B, 4-bit, llama.cpp** | **105** | **4.7 GB** |
| 4B, 4-bit, MLX | 105 | 19.2 GB |
| 4B, 8-bit, MLX | 98 | 20.5 GB |
| **2B, 4-bit, llama.cpp** | **99** | **2.6 GB** |
| 2B, 8-bit, MLX | 97 | 11.0 GB |
| 2B, 4-bit, MLX | 90 | 10.0 GB |

## Limits

- Sensitive files can be missed, for example when a photo is blurred. Do not treat `Sensitive` as a security feature: it is an ordinary folder.
- Suggested names can be vague or miss a detail. Dates and numbers that do not appear in the file are removed.
- The model sometimes picks a neighbouring topic, such as `Resumes` for a cover letter.
- Only files directly inside a watched folder are sorted, not those in its subfolders.
- iCloud files that have not been downloaded are skipped.
- There is no automatic update.

## How it works

### Parts of the app

Everything inside the box runs on your Mac. The only internet connection is the model download.

```mermaid
flowchart LR
    U([You]) --> UI
    subgraph MAC[Your Mac]
        UI[App window and menu bar<br>Electron] <-->|Local port,<br>secret token| BE[Backend<br>Python, FastAPI]
        WF[(Watched folders)] -->|New files| BE
        BE -->|Moves files| SF[(Topic folders)]
        BE <--> DB[(History and settings<br>SQLite, JSON)]
        BE <-->|Text excerpt in,<br>folder name out| AI[AI engine<br>Ollama, Qwen 3.5]
    end
    REG[registry.ollama.ai] -.->|Model download, once| AI
```

The app starts the backend on a random local port with a new secret token each time. The AI engine runs only while there are files to sort.

### How a file is sorted

Cheap checks come first, so many files never reach the AI model.

```mermaid
flowchart TD
    A[New file] --> B[Wait until it is complete]
    B --> C{Same content as<br>a sorted file?}
    C -->|Yes| D[Duplicates]
    C -->|No| T{Video, audio, archive,<br>installer or font?}
    T -->|Yes| M[Folder for that type]
    T -->|No| E[Read text, with OCR if needed]
    E --> F{Card, ID, PIN<br>or key found?}
    F -->|Yes| G[Sensitive]
    F -->|No| P{Screenshot, or photo<br>with little text?}
    P -->|Yes| Q[Screenshots or Photos]
    P -->|No| H{Nearly identical to<br>several sorted files?}
    H -->|Yes| I[Same folder as those files]
    H -->|No| J[Local model chooses a folder]
    J -->|Finds private data| G
    J -->|Sure| N[Suggest a name,<br>if the name is unclear]
    N --> L[Topic folder]
    J -->|Unsure| K[Needs Review,<br>file stays in place]
```

If the model has not been downloaded yet, files that need it stay in place and wait. Each move is recorded before it happens, so it can be undone, and repaired after a crash.

### Where the code is

| Part | Location |
|---|---|
| Pipeline, preview and user actions | `backend/watcher/file_watcher.py` |
| Prompt and reply checks | `backend/classifier/llm_classifier.py` |
| Folder names, reuse and corrections | `backend/classifier/folder_chooser.py` |
| Names for unclear files | `backend/classifier/file_namer.py` |
| Local AI engine (Ollama) | `backend/ai/engine.py` |
| Sensitive-data checks | `backend/sensitive_detection/sensitive.py` |
| Journaled moves, undo and crash repair | `backend/organizer/file_organizer.py` |
| Local API | `backend/api/api.py` |
| Desktop app | `electron-app/` |

## Develop

You need [uv](https://docs.astral.sh/uv/) and Node.js 22 or later.

```bash
scripts/build_mac.sh                   # tests, then dist/OmniSort-<version>-arm64.zip
.venv/bin/python -m pytest tests       # tests only, after the first build
cd electron-app && npm start           # run from source, after the first build
```

When running from source, set `OMNISORT_DATA_DIR` to a temporary folder to keep your own settings and history untouched.

To repeat the accuracy test with a model the app has downloaded:

```bash
OMNISORT_MODELS_DIR="$HOME/Library/Application Support/OmniSort/models" \
  .venv/bin/python scripts/evaluate_sorting.py --split final
```

**Signing.** To ship without the macOS warning, set `identity` in `electron-app/package.json` to your Developer ID, turn on `hardenedRuntime` and `notarize`, and give `electron-builder` your Apple credentials through environment variables.

**Docker** is for development on Linux. It has no window or preview and starts sorting `WATCH_FOLDER` at once. It uses an Ollama server on the host that has the model:

```bash
WATCH_FOLDER=/path/to/test-files OUTPUT_FOLDER=/path/to/sorted docker compose up --build
```
