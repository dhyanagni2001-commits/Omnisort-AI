"""Download the real public files used to measure sorting accuracy.

  python scripts/fetch_real_files.py OUT_FOLDER           files listed in tests/eval/real_files.json
  python scripts/fetch_real_files.py OUT_FOLDER --build   find files again and rewrite that list

Topics come from the publisher (an arXiv subject, an IRS form, a drug label and so on), not from
OmniSort or its authors. Only the list is kept in the repository; the files belong to their publishers.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

MANIFEST = os.path.join(os.path.dirname(__file__), "../tests/eval/real_files.json")
AGENT = "Mozilla/5.0 (compatible; file-sorting-benchmark/1.0)"
MAX_BYTES = 15_000_000
RVL = "nielsr/rvl_cdip_10_examples_per_class"
HF_ROWS = "https://datasets-server.huggingface.co/rows?"

ARXIV = {"cs.LG": "machine learning", "q-bio.GN": "biology", "astro-ph.GA": "astronomy", "econ.GN": "economics",
         "quant-ph": "quantum physics", "math.NT": "mathematics", "cs.CR": "security"}
ZENODO = {"machine learning": "machine learning", "climate change": "climate", "astronomy": "astronomy",
          "genomics": "biology", "cybersecurity": "security"}
IRS = ("fw4 f1040 fw9 f1040sc f1040sa f1040sse f4868 f2848 f8822 f1099msc f941 fss4 f8863 f2441 f8889 "
       "p17 p501 p502 p503 p525 p590a p970 p463 p587 p946").split()
PYTHON = ("argparse ast bisect calendar csv dataclasses difflib fractions heapq inspect ipaddress queue sched "
          "textwrap zipfile").split()
PLACES = ("Lisbon Oslo Kyoto Marrakech Cusco Hanoi Tallinn Reykjavik Cartagena_(Colombia) Dubrovnik Jaipur Porto "
          "Wellington Seville Krakow Zanzibar Edinburgh Havana Petra Luang_Prabang").split()


def get(url, tries=3):
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=90) as response:
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("too large")
            return data
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(4 * (attempt + 1))


def get_json(url, **params):
    return json.loads(get(url + urllib.parse.urlencode(params)))


# ── finding files ────────────────────────────────────────────────────────────

def arxiv():
    for category, topic in ARXIV.items():
        feed = get("https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
            {"search_query": f"cat:{category}", "max_results": 40, "sortBy": "submittedDate"})).decode()
        time.sleep(3)
        found = 0
        for entry in feed.split("<entry>")[1:]:
            primary = re.search(r'primary_category[^>]*term="([^"]+)"', entry)
            paper = re.search(r"<id>https?://arxiv.org/abs/([^<]+)</id>", entry)
            if primary and paper and primary[1] == category and found < 12:
                found += 1
                yield topic, f"{paper[1]}.pdf", f"https://export.arxiv.org/pdf/{paper[1]}"


def zenodo():
    for words, topic in ZENODO.items():
        hits = get_json("https://zenodo.org/api/records?", q=f'title:"{words}" AND files.entries.ext:pptx',
                        type="presentation", size=25)["hits"]["hits"]
        found = 0
        for hit in hits:
            file = next((f for f in hit["files"] if f["key"].lower().endswith(".pptx") and f["size"] < MAX_BYTES), None)
            if file and found < 8:
                found += 1
                yield topic, file["key"], file["links"]["self"]


def others():
    for name in IRS:
        yield "tax", f"{name}.pdf", f"https://www.irs.gov/pub/irs-pdf/{name}.pdf"
    page = get("https://www.supremecourt.gov/opinions/slipopinion/23").decode("utf-8", "replace")
    for path in list(dict.fromkeys(re.findall(r"/opinions/\d+pdf/[\w.-]+\.pdf", page)))[:20]:
        yield "law", path.split("/")[-1], "https://www.supremecourt.gov" + path
    for label in get_json("https://dailymed.nlm.nih.gov/dailymed/services/v2/spls.json?", pagesize=25)["data"]:
        yield "medicine", f"{label['setid']}.pdf", \
            f"https://dailymed.nlm.nih.gov/dailymed/getFile.cfm?setid={label['setid']}&type=pdf"
    for name in PYTHON:
        yield "programming", f"{name}.py", f"https://raw.githubusercontent.com/python/cpython/v3.12.0/Lib/{name}.py"
    recipes = get_json("https://en.wikibooks.org/w/api.php?", action="query", list="categorymembers", format="json",
                       cmtitle="Category:Soup_recipes", cmlimit=100)["query"]["categorymembers"]
    for title in [r["title"] for r in recipes if r["title"].startswith("Cookbook:")][:25]:
        yield "recipes", title.split(":", 1)[1].replace("/", " ") + ".html", \
            "https://en.wikibooks.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    for place in PLACES:
        yield "travel", place.replace("_", " ") + ".html", "https://en.wikivoyage.org/wiki/" + urllib.parse.quote(place)
    names = get_json(HF_ROWS, dataset=RVL, config="default", split="train", offset=0, length=1)["features"][1]["type"]["names"]
    for offset in (0, 100):
        for row in get_json(HF_ROWS, dataset=RVL, config="default", split="train", offset=offset, length=100)["rows"]:
            topic = {"invoice": "invoices", "resume": "resumes", "budget": "finance"}.get(names[row["row"]["label"]])
            if topic:
                yield topic, f"scan_{row['row_idx']:04}.jpg", f"hf:{RVL}:{row['row_idx']}"


# ── downloading ──────────────────────────────────────────────────────────────

def download(item, out):
    """Return the manifest entry, or None when the file is gone or has changed."""
    path = os.path.join(out, item["id"])
    try:
        if not os.path.exists(path):
            url = item["url"]
            if url.startswith("hf:"):     # Image links expire, so they are looked up each time.
                _, dataset, row = url.split(":")
                url = get_json(HF_ROWS, dataset=dataset, config="default", split="train",
                               offset=row, length=1)["rows"][0]["row"]["image"]["src"]
            data = get(url)
            if item["name"].endswith(".pdf") and not data.startswith(b"%PDF"):
                raise ValueError("not a PDF")
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)
            if "arxiv.org" in url:
                time.sleep(3)             # arXiv asks for this pause.
        with open(path, "rb") as f:
            return {**item, "sha256": hashlib.sha256(f.read()).hexdigest()}
    except (OSError, ValueError, KeyError, IndexError) as e:
        print(f"skipped {item['name']}: {e}", file=sys.stderr)
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    if args.build:
        items = []
        for source in (arxiv, zenodo, others):
            for topic, name, url in source():
                extension = os.path.splitext(name)[1].lower()
                items.append({"id": f"{len(items):03}{extension}", "topic": topic, "name": name, "url": url})
    else:
        with open(MANIFEST) as f:
            items = json.load(f)
    # One connection per site, sites side by side.
    sites = {}
    for item in items:
        sites.setdefault(item["url"].split("/")[2] if "//" in item["url"] else "hf", []).append(item)
    with ThreadPoolExecutor(len(sites)) as pool:
        groups = pool.map(lambda group: [download(i, args.out) for i in group], sites.values())
        done = sorted((d for group in groups for d in group if d), key=lambda d: d["id"])
    if args.build:
        unique = list({d["sha256"]: d for d in reversed(done)}.values())[::-1]
        with open(MANIFEST, "w") as f:
            json.dump(sorted(unique, key=lambda d: d["id"]), f, indent=0, ensure_ascii=False)
            f.write("\n")
    else:
        expected = {i["id"]: i["sha256"] for i in items}
        changed = [d["name"] for d in done if d["sha256"] != expected[d["id"]]]
        if changed:
            print(f"changed since the list was made: {', '.join(changed)}", file=sys.stderr)
    print(f"{len(done)} of {len(items)} files in {args.out}")


if __name__ == "__main__":
    main()
