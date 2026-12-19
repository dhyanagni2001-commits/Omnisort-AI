# PyInstaller recipe for the backend. Run through scripts/build_mac.sh.
import os
from PyInstaller.utils.hooks import collect_data_files

root = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(root, "backend", "main.py")],
    pathex=[root],
    datas=[
        (os.path.join(root, "configs", "settings.yaml"), "configs"),
        *collect_data_files("docx"), *collect_data_files("pptx"),
    ],
    hiddenimports=[
        "docx", "pptx", "openpyxl", "ocrmac.ocrmac", "fastembed", "Vision", "Quartz",
        "uvicorn.lifespan.on", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto", "watchdog.observers.fsevents",
    ],
    excludes=["tkinter", "matplotlib", "pytest", "reportlab", "IPython", "torch", "transformers"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="omnisort-backend", console=True, target_arch="arm64")
coll = COLLECT(exe, a.binaries, a.datas, name="omnisort-backend")
