"""Measure folder choice with the real model on made-up files.

  python scripts/evaluate_sorting.py --split final --model qwen3.5:2b-q4_K_M
"""
import argparse
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../tests/eval"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["tune", "test", "final"], default="final")
    parser.add_argument("--model", default="auto")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--related", type=float, help="try another RELATED_SIMILARITY")
    args = parser.parse_args()
    os.environ["OMNISORT_DATA_DIR"] = tempfile.mkdtemp(prefix="omnisort-eval-")

    from backend.ai.engine import EngineError, OllamaEngine
    from backend.classifier import folder_chooser
    from backend.classifier.folder_chooser import FolderChooser
    from backend.classifier.llm_classifier import LLMClassifier
    from backend.database import db
    from backend.embeddings.embedding import embed_text
    from backend.watcher.file_watcher import FileWatcher
    from dataset import TOPICS

    if args.related:
        folder_chooser.RELATED_SIMILARITY = args.related
    db.init_db()
    engine = OllamaEngine(args.model)
    chooser = FolderChooser(LLMClassifier(engine), tempfile.mkdtemp())
    files = [(topic, words, name, text) for topic, words, items in TOPICS[args.split] for name, text in items]
    random.Random(args.seed).shuffle(files)
    folders, correct, review, flagged, times, wrong = {}, 0, 0, 0, [], []
    try:
        for topic, words, name, text in files:
            kind = FileWatcher._get_type(os.path.splitext(name)[1])
            vector = embed_text(f"{name} {text}")
            start = time.perf_counter()
            try:
                answer = chooser.choose(name, kind, "", text, vector)
            except EngineError:  # The app sends these to "Needs review".
                answer = {"folder": None, "unsure": True, "sensitive": False}
            times.append(time.perf_counter() - start)
            folder = answer["folder"]
            if answer["sensitive"]:
                flagged += 1
            elif answer["unsure"] or not folder:
                review += 1
            else:
                folders.setdefault(topic, set()).add(folder)
                db.insert_file({"filename": name, "original_path": "", "destination_path": "", "extension": "",
                                "category": folder, "file_size": 1, "file_hash": name, "is_duplicate": 0,
                                "is_sensitive": 0, "sensitive_types": "[]", "embedding": db.pack_embedding(vector)})
                if any(re.search(r"\b" + re.escape(w), folder.lower()) for w in words):
                    correct += 1
                    continue
            wrong.append(f"{topic}/{name} -> {folder} (unsure={answer['unsure']}, sensitive={answer['sensitive']})")
    finally:
        engine.stop()
    print(json.dumps({
        "model": engine.model, "split": args.split, "seed": args.seed, "files": len(files), "correct": correct,
        "accuracy": round(correct / len(files), 3), "review": review, "wrongly_sensitive": flagged,
        "folders_created": len({f for s in folders.values() for f in s}), "topics": len(TOPICS[args.split]),
        "topics_split_over_folders": {t: sorted(s) for t, s in folders.items() if len(s) > 1},
        "median_seconds": round(statistics.median(times), 2), "wrong": wrong}, indent=1))


if __name__ == "__main__":
    main()
