# Build with:
#   uv run pyinstaller pyinstaller.spec --clean --noconfirm

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

block_cipher = None

datas = collect_data_files("presidio_analyzer")
datas += collect_data_files("presidio_anonymizer")
datas += collect_data_files("spacy")
datas += [
    ("app/data", "app/data"),
    ("data", "data"),
    ("skills", "skills"),
]

# spaCy model for Presidio L2 (PERSON / ORG / LOCATION). collect_all pulls the
# model package's data files, binaries, and submodules so spacy.load(
# "en_core_web_lg") resolves inside the frozen exe. Without this the analyzer
# raises OSError [E050] at runtime and L2 silently degrades.
_spacy_model_datas, _spacy_model_binaries, _spacy_model_hidden = collect_all("en_core_web_lg")
datas += _spacy_model_datas

hiddenimports = collect_submodules("app")
hiddenimports += _spacy_model_hidden
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("presidio_analyzer")
hiddenimports += collect_submodules("presidio_anonymizer")
hiddenimports += collect_submodules("gliner")
hiddenimports += collect_submodules("openpyxl")
hiddenimports += collect_submodules("pdfplumber")
hiddenimports += collect_submodules("pymupdf")
hiddenimports += collect_submodules("rapidocr_onnxruntime")
hiddenimports += ["fitz", "pypdf", "docx", "cryptography"]

a = Analysis(
    ["desktop_entry.py"],
    pathex=[],
    binaries=_spacy_model_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="cloak-sidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="cloak-sidecar",
)
