"""Measure answers and noticed dates on made-up household papers hidden among real files.

  python scripts/evaluate_answers.py /tmp/real --model qwen3.5:4b-q4_K_M
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
from datetime import date

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests/eval")]
TODAY = date(2026, 12, 19)      # Fixed, so that the expected dates stay in the future.


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files")
    parser.add_argument("--model", default="auto")
    args = parser.parse_args()
    os.environ["OMNISORT_DATA_DIR"] = tempfile.mkdtemp(prefix="omnisort-answers-")

    from backend.ai.engine import OllamaEngine
    from backend.answers.answers import Answerer
    from backend.config.settings import DEFAULTS
    from backend.database import db
    from backend.watcher.file_watcher import FileWatcher
    from household import PAPERS, QUESTIONS

    engine = OllamaEngine(args.model)
    watcher = FileWatcher({**DEFAULTS, "model": args.model}, engine)

    def store(name, text):
        Answerer.index(name, name, text)
        return db.insert_file({"filename": name, "original_path": name, "destination_path": name, "extension": "",
                               "category": "Papers", "file_size": 1, "file_hash": name, "is_duplicate": 0,
                               "is_sensitive": 0, "sensitive_types": "[]"})

    with open(os.path.join(ROOT, "tests/eval/real_files.json")) as f:
        real = json.load(f)
    started = time.perf_counter()
    for item in real:
        path = os.path.join(args.files, item["id"])
        if os.path.exists(path) and not item["name"].endswith(".jpg"):
            text = watcher._read(path, watcher._get_type(os.path.splitext(path)[1]))[0]
            if text.strip():
                store(item["name"], text)
    indexing = time.perf_counter() - started
    ids = {name: store(name, text) for name, text, _ in PAPERS}
    result = {"model": engine.model, "indexing_seconds": round(indexing), "problems": []}
    try:
        good = 0
        for name, text, expected in PAPERS:
            found = watcher.date_finder.find(name, text, today=TODAY)
            found = found and (found[0], found[1].isoformat())
            good += found == expected
            if found != expected:
                result["problems"].append(f"date: {name}: {found}, expected {expected}")
        result["dates"] = f"{good}/{len(PAPERS)}"
        right = silent = retrieved = 0
        times = []
        for question, words, paper in QUESTIONS:
            start = time.perf_counter()
            reply = watcher.answerer.ask(question, today=TODAY)
            times.append(time.perf_counter() - start)
            answer = (reply["answer"] or "").lower()
            if paper:
                retrieved += any(p["file_id"] == ids[paper] for p in Answerer.find(question))
                ok = reply["file_id"] == ids[paper] and all(re.search(w, answer) for w in words)
                right += ok
            else:
                ok = reply["answer"] is None
                silent += ok
            if not ok:
                result["problems"].append(f"ask: {question} -> {reply['answer']} [{reply['quote']}]")
        answerable = sum(1 for q in QUESTIONS if q[2])
        result.update(right_paper_found=f"{retrieved}/{answerable}", answered=f"{right}/{answerable}",
                      stayed_silent=f"{silent}/{len(QUESTIONS) - answerable}",
                      median_seconds=round(statistics.median(times), 2))
    finally:
        engine.stop()
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
