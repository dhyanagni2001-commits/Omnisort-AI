"""Measure folder choice on real public files, reading each one as the app does.

  python scripts/fetch_real_files.py /tmp/real
  python scripts/evaluate_real_files.py /tmp/real --model qwen3.5:4b-q4_K_M

A folder counts as correct when its name contains one of the words listed for the file's topic.
The words were fixed before the first run. Nothing is moved.
"""
import argparse
import collections
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

ACCEPTED = {
    "machine learning": "machine learning|artificial intelligence|\\bai\\b|\\bml\\b|deep learning|data science",
    "biology": "biolog|genom|genetic|bioinformatic|life science|neuroscience",
    "astronomy": "astronom|astrophysic|space|cosmolog|physics",
    "economics": "econom|finance",
    "quantum physics": "quantum|physics",
    "mathematics": "math|number theory|algebra",
    "security": "security|cyber|cryptograph|privacy",
    "climate": "climate|environment|sustainab|energy|weather|meteorolog",
    "tax": "tax|irs",
    "law": "law|legal|court|judicial|case",
    "medicine": "medic|pharma|drug|health|prescription",
    "programming": "program|python|code|coding|software|develop|library",
    "recipes": "recipe|cook|food|soup|culinary",
    "travel": "travel|trip|destination|tourism|guide|places|cities",
    "invoices": "invoice|billing|bills|accounting|receipt|financ|purchase|payment",
    "resumes": "resume|\\bcv|career|curriculum|job|employment",
    "finance": "budget|financ|accounting",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files")
    parser.add_argument("--model", default="auto")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--details", help="write every decision to this file")
    args = parser.parse_args()
    data = tempfile.mkdtemp(prefix="omnisort-real-")
    os.environ["OMNISORT_DATA_DIR"] = data

    from backend.ai.engine import OllamaEngine
    from backend.config.settings import DEFAULTS
    from backend.database import db
    from backend.watcher.file_watcher import FileWatcher

    with open(os.path.join(ROOT, "tests/eval/real_files.json")) as f:
        items = [i for i in json.load(f) if os.path.exists(os.path.join(args.files, i["id"]))]
    random.Random(args.seed).shuffle(items)
    engine = OllamaEngine(args.model)
    watcher = FileWatcher({**DEFAULTS, "output_folder": os.path.join(data, "out"), "model": args.model}, engine)
    names = os.path.join(data, "in")
    os.mkdir(names)
    counts, per_topic, rows, times = collections.Counter(), collections.defaultdict(collections.Counter), [], []
    try:
        for number, item in enumerate(items):
            # The app sees the publisher's file name, not our numbering.
            folder = os.path.join(names, str(number))
            os.mkdir(folder)
            path = os.path.join(folder, item["name"].replace("/", " "))
            os.symlink(os.path.abspath(os.path.join(args.files, item["id"])), path)
            start = time.perf_counter()
            result = watcher.analyse(path)
            times.append(time.perf_counter() - start)
            folder = result["folder"]
            if result["is_sensitive"]:
                outcome = "sensitive"
            elif result["state"] != "ready" or not folder:
                outcome = "review"
            else:
                outcome = "correct" if re.search(ACCEPTED[item["topic"]], folder, re.I) else "wrong"
                db.insert_file({"filename": item["name"], "original_path": path, "destination_path": path,
                                "extension": result["extension"], "category": folder, "file_size": result["file_size"],
                                "file_hash": result["file_hash"], "is_duplicate": 0, "is_sensitive": 0,
                                "sensitive_types": "[]", "embedding": result["embedding"]})
            counts[outcome] += 1
            per_topic[item["topic"]][outcome] += 1
            rows.append({"topic": item["topic"], "name": item["name"], "outcome": outcome, "folder": folder,
                         "reason": result["reason"], "types": result["sensitive_types"], "new_name": result["new_name"],
                         "reminder": result["reminder"], "seconds": round(times[-1], 2)})
    finally:
        engine.stop()
    if args.details:
        with open(args.details, "w") as f:
            json.dump(rows, f, indent=0, ensure_ascii=False)
    print(json.dumps({
        "model": engine.model, "files": len(rows), **{k: counts[k] for k in ("correct", "wrong", "review", "sensitive")},
        "accuracy": round(counts["correct"] / len(rows), 3), "median_seconds": round(statistics.median(times), 2),
        "folders": len({r["folder"] for r in rows if r["outcome"] in ("correct", "wrong")}),
        "topics": {t: f"{c['correct']}/{sum(c.values())}" for t, c in sorted(per_topic.items())}}, indent=1))


if __name__ == "__main__":
    main()
