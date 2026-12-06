"""Build the self-contained single-file GGST-Slim.bat in the game root."""
import base64
import io
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_BAT = os.path.abspath(os.path.join(HERE, "..", "GGST-Slim.bat"))
FILES = [
    "wizard.py",
    "ggst_slim.py",
    "ggst_pak.py",
    "texlib.py",
    os.path.join("stub", "stub.mp4"),
]

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for rel in FILES:
        zf.write(os.path.join(HERE, rel), rel.replace("\\", "/"))

b64 = base64.b64encode(buf.getvalue()).decode("ascii")

bat = f"""@echo off
setlocal
where py >nul 2>nul
if not errorlevel 1 (
    set "GGST_PYTHON=py -3"
) else (
    set "GGST_PYTHON=python"
)
%GGST_PYTHON% -c "import pathlib,sys; p=pathlib.Path(sys.argv[1]); exec(compile(p.read_text(encoding='utf-8').split(chr(10)+'# GGST_PYTHON_START'+chr(10),1)[1],str(p),'exec'))" "%~f0"
set "GGST_RESULT=%errorlevel%"
if not "%GGST_RESULT%"=="0" echo GGST-Slim could not finish. Check the error above. Python 3 is required.
pause
exit /b %GGST_RESULT%
# GGST_PYTHON_START
import base64
import io
import pathlib
import runpy
import subprocess
import sys
import tempfile
import zipfile

check = subprocess.run([sys.executable, "-c", "import Crypto.Cipher.AES"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if check.returncode:
    print("GGST-Slim needs: pycryptodome")
    print("Installation downloads pycryptodome from PyPI using your Python's pip.")
    try:
        install = input("Install pycryptodome now? [Y/n]: ").strip().lower()
    except EOFError:
        install = "n"
    if install in ("", "y", "yes"):
        command = [sys.executable, "-m", "pip", "install"]
        if sys.prefix == sys.base_prefix:
            command.append("--user")
        result = subprocess.run(command + ["pycryptodome"])
        if result.returncode:
            print("Installation failed.")
            sys.exit(1)
    else:
        print("Cannot continue without pycryptodome.")
        sys.exit(1)

sys._ggst_slim_home = str(pathlib.Path(sys.argv[1]).resolve().parent)
with tempfile.TemporaryDirectory(prefix="ggst-slim-") as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode('{b64}'))) as archive:
        archive.extractall(folder)
    sys.path.insert(0, folder)
    runpy.run_path(str(pathlib.Path(folder) / "wizard.py"), run_name="__main__")
"""

with open(OUT_BAT, "w", encoding="utf-8", newline="\r\n") as f:
    f.write(bat)

print(f"Built {OUT_BAT} ({os.path.getsize(OUT_BAT):,} bytes)")
