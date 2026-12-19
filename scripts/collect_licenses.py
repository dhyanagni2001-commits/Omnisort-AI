"""Gather the licence texts of everything shipped in the app into build/licenses."""
import os
import re
import shutil
import sys
from importlib import metadata

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "build", "licenses")
BUILD_ONLY = {"pillow_heif", "pyinstaller", "pyinstaller-hooks-contrib", "pytest", "reportlab", "httpx", "altgraph", "macholib",
              "iniconfig", "pluggy", "setuptools", "pip", "xlsxwriter_dev"}


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    summary = []
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() in BUILD_ONLY:
            continue
        info = dist.metadata
        label = info.get("License-Expression") or next(
            (c.split("::")[-1].strip() for c in info.get_all("Classifier") or [] if c.startswith("License")),
            (info.get("License") or "see file").splitlines()[0][:80])
        summary.append(f"{name} {dist.version}: {label}")
        for item in dist.files or []:
            if re.search(r"(licen[cs]e|copying|notice)", item.name, re.I) and not item.name.endswith(".py"):
                source = dist.locate_file(item)
                if os.path.isfile(source):
                    shutil.copyfile(source, os.path.join(OUT, f"{name}-{item.name}.txt".replace(".txt.txt", ".txt")))
    engine = os.path.join(ROOT, "build", "engine")
    for name in os.listdir(engine):
        if re.search(r"(LICENSE|NOTICE)$", name):
            shutil.copyfile(os.path.join(engine, name), os.path.join(OUT, f"engine-{name}.txt"))
    summary += ["", "Ollama engine: MIT, with the engine-* components listed here",
                "bge-small-en-v1.5 embedding model: MIT",
                "Qwen3.5 model (downloaded by the user): see https://ollama.com/library/qwen3.5",
                "Electron and Chromium: see LICENSES.chromium.html in the Electron distribution"]
    with open(os.path.join(OUT, "THIRD-PARTY.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")
    copyleft = [s for s in summary if re.search(r"\bA?GPL", s) and "LGPL" not in s]
    print("\n".join(summary))
    if copyleft:
        sys.exit("Copyleft packages would be shipped: " + "; ".join(copyleft))


if __name__ == "__main__":
    main()
