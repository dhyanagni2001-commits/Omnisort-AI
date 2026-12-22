# OmniSort

OmniSort is a Mac app that sorts your files into topic folders. Lecture slides on machine learning go to `Machine Learning`, an insurance PDF goes to `Insurance`, and a resume goes to `Resumes`. An AI model on your own Mac reads each file and chooses the folder. There is no account, API key or cloud service.

![OmniSort answering "When does my car insurance end?" with a quotation from the policy and a link to the file](docs/screenshot.png)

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
- **Can encrypt the Sensitive folder.** Turn it on in Settings, and those files open only after Touch ID or your Mac password. See [Encryption](#encryption).
- **Answers questions.** Type "When does my car insurance end?" in the search field. The answer comes with a quotation and a link to the file, and is shown only if the quotation really is in the file.
- **Reminds you of dates.** Expiry, renewal and payment dates are listed under **Dates**, and you get a notification as they come close.

  ![The Dates view listing a bill, a gym renewal, a lease, an insurance policy, a vaccination and a passport with their dates](docs/dates.png)

- **Searches by meaning.** Sensitive files are left out of search and answers.
- **Undoes** any move. It never overwrites or deletes your files.

If the model is unsure, or a file cannot be read, the file stays where it is and appears under **Needs Review**.

## Privacy

File contents are read and processed only on your Mac. The app connects to the internet only to download the model, from `registry.ollama.ai`. Sorting works offline after that. Settings, history and the model are stored in `~/Library/Application Support/OmniSort`. To answer questions, the app also keeps the text of sorted files there, except sensitive ones; a switch in Settings turns this off and deletes the text.

If you use encryption, do not delete that folder unless you have your recovery key. Turn encryption off first.

## Encryption

Encryption is off until you turn it on. The app then shows a **recovery key** and asks you to save it before anything is encrypted.

- Files in `Sensitive` are stored in the open [age](https://age-encryption.org) format, with `.age` added to their names. New files are encrypted as they arrive, even while the folder is locked.
- The key is held by the Mac's Secure Enclave and is released only after Touch ID or your Mac password. The folder locks again after five minutes without use, when the screen locks, and when the Mac sleeps.
- Opening a file makes a temporary read-only copy, which is deleted when the folder locks. To change a file, take it out with **Undo** or move it to another folder.
- The original is removed only after the encrypted copy has been read back and compared with it.

**Keep the recovery key somewhere other than this Mac.** If the Mac is lost, erased or replaced, it is the only way to read these files, and nobody can recover it for you. It works without OmniSort:

```bash
age -d -i "OmniSort Recovery Key.txt" "passport.pdf.age" > passport.pdf
```

What encryption does not do: it does not hide file names, the kind of data found, or the dates listed under **Dates**. It does not protect files while the folder is unlocked, and traces of the original can stay on the disk or in backups made earlier. Turn on FileVault as well.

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

The test files above are short and made up. Real files are harder, so there is a second test.

### Real files

272 public files on 17 topics: research papers, tax forms, court opinions, medicine labels, slides, recipes, travel guides, code and old scanned letters. The list of files and the folder names counted as correct were fixed before the first run.

| | 4B | 2B |
|---|---|---|
| Reasonable folder | 225 of 272 (83%) | 200 of 272 (74%) |
| Ordinary file wrongly put in `Sensitive` | 1 | 3 |
| Time per file | 2.7 s | 1.3 s |

- The 4B model puts many research papers under the method instead of the subject: 22 of the 47 biology, quantum physics and security files went to `Machine Learning`.
- The 2B model put 21 of 25 tax files in `Finance`, which counts as wrong here.
- Old scanned resumes, invoices and financial papers are hard: 20 of 30 correct with 4B, 12 of 30 with 2B.
- After the first run (223 correct with 4B), two checks for sensitive files were corrected because of mistakes seen in it. Changes to the prompt were tried too, did not help, and were dropped.

### Questions and dates

12 made-up household papers were mixed in with the real files.

| | 4B | 2B |
|---|---|---|
| Questions answered correctly | 19 of 20 | 19 of 20 |
| Gave no answer when the files do not say | 10 of 10 | 10 of 10 |
| Correct date, or correctly no date | 11 of 12 | 9 of 12 |
| Time per question | 2.5 s | 0.7 s |

Both models gave a fridge warranty an end date three years too early. The 2B model also took a date from an article about passports as a real expiry date.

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

- Sensitive files can be missed, for example when a photo is blurred, and such files are then neither kept apart nor encrypted. Without encryption, `Sensitive` is an ordinary folder.
- Answers and dates can be wrong or missing. Open the file before you rely on one. Answers come from about the first 90,000 characters of each file.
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
        BE <-->|Unlock with<br>Touch ID| KH[Key helper<br>Secure Enclave]
        BE -->|Encrypts, if turned on| SF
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
    F -->|Yes| G[Sensitive,<br>encrypted if turned on]
    F -->|No| P{Screenshot, or photo<br>with little text?}
    P -->|Yes| Q[Screenshots or Photos]
    P -->|No| H{Nearly identical to<br>several sorted files?}
    H -->|Yes| I[Same folder as those files]
    H -->|No| J[Local model chooses a folder]
    J -->|Finds private data| G
    J -->|Sure| N[Suggest a name,<br>if the name is unclear]
    N --> X[Note dates and text<br>for reminders and answers]
    X --> L[Topic folder]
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
| Encryption and the Touch ID helper | `backend/vault/vault.py`, `keyhelper/main.swift` |
| Answers from files | `backend/answers/answers.py` |
| Expiry and payment dates | `backend/reminders/dates.py` |
| Local AI engine (Ollama) | `backend/ai/engine.py` |
| Sensitive-data checks | `backend/sensitive_detection/sensitive.py` |
| Journaled moves, undo and crash repair | `backend/organizer/file_organizer.py` |
| Local API | `backend/api/api.py` |
| Desktop app | `electron-app/` |

## Develop

You need [uv](https://docs.astral.sh/uv/), Node.js 22 or later, and the Xcode command line tools (`xcode-select --install`).

```bash
scripts/build_mac.sh                   # tests, then dist/OmniSort-<version>-arm64.zip
.venv/bin/python -m pytest tests       # tests only, after the first build
cd electron-app && npm start           # run from source, after the first build
```

When running from source, set `OMNISORT_DATA_DIR` to a temporary folder to keep your own settings and history untouched.

To repeat the accuracy tests with a model the app has downloaded:

```bash
export OMNISORT_MODELS_DIR="$HOME/Library/Application Support/OmniSort/models"
.venv/bin/python scripts/evaluate_sorting.py --split final      # made-up files
.venv/bin/python scripts/fetch_real_files.py /tmp/real          # about 270 public files
.venv/bin/python scripts/evaluate_real_files.py /tmp/real       # folder choice on real files
.venv/bin/python scripts/evaluate_answers.py /tmp/real          # questions and dates
```

**Signing.** To ship without the macOS warning, set `identity` in `electron-app/package.json` to your Developer ID, turn on `hardenedRuntime` and `notarize`, and give `electron-builder` your Apple credentials through environment variables.

**Docker** is for development on Linux. It has no window or preview and starts sorting `WATCH_FOLDER` at once. It uses an Ollama server on the host that has the model:

```bash
WATCH_FOLDER=/path/to/test-files OUTPUT_FOLDER=/path/to/sorted docker compose up --build
```
