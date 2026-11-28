# Native build: Windows produces the Windows executable. Linux is verification only.
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

root = Path(SPECPATH).parent
extra = collect_submodules("sklearn", filter=lambda name: ".tests" not in name and ".externals._packaging" not in name)
extra += [".".join(file.relative_to(root / "backend").with_suffix("").parts).removesuffix(".__init__") for file in (root / "backend/ghostshift").rglob("*.py")]
extra += ["generate_production_history", "uvicorn.logging", "uvicorn.loops.asyncio", "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on"]
data = [
    (str(root / "frontend/dist"), "frontend/dist"),
    (str(root / "backend/ghostshift/persistence/schema"), "ghostshift/persistence/schema"),
    (str(root / "build/review/review-build.json"), "."),
    (str(root / "build/review/THIRD_PARTY_LICENSES.txt"), "."),
    (str(root / "LICENSE"), "."),
]
for package in ("scikit-learn", "numpy", "scipy", "fastapi", "pydantic", "uvicorn"):
    data += copy_metadata(package)
a = Analysis(
    [str(root / "packaging/windows_launcher.py")],
    pathex=[str(root / "backend"), str(root / "scripts")],
    binaries=[], datas=data, hiddenimports=extra,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["pytest", "hypothesis", "IPython", "tkinter", "matplotlib", "pandas", "torch", "tensorflow"],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="GhostShift", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, console=True, disable_windowed_traceback=False,
)
