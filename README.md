# GGST-Slim

Shrinks a Steam install of **Guilty Gear -Strive-** for online and versus play. Every character and stage stays; single-player bloat, movies, and oversized streaming texture mips are removed or trimmed.

A typical result is about **32.1 GB → 9.9 GB** (or **~11.9 GB** without texture capping).

This tool contains no game files. It rewrites your own install.

## Use

1. Download `GGST-Slim.exe` from [Releases](../../releases) (no Python needed), or `GGST-Slim.bat` if you already have Python 3.
2. Drop it directly into your `GUILTY GEAR STRIVE` game folder (beside `GGST.exe`). A subfolder also works; its name does not matter.
3. Close the game and run `GGST-Slim.exe` (or `GGST-Slim.bat`). It asks a few questions, shows a summary, and changes nothing until you confirm.

Windows may say it "protected your PC", because the exe isn't signed. Click **More info → Run anyway**.

If using `GGST-Slim.bat`, install Python 3 first. The BAT checks for `pycryptodome` and asks to install it if missing (`py -3 -m pip install --user pycryptodome`).

## What it asks

- **Remove Story Mode media?** (`Adv/`, ~10.3 GB) Keeps the VS loading eagle and sky (`S_EAGL01` and `WH_Sky`).
- **Replace Movies with a 1.5 KB black stub?** (`Movies/`, ~6.5 GB) Keeps the `CharaSelect` loading clip (`16.5 MB`).
- **Remove Digital Figure Mode?** (`DigitalFigure/`, ~2.15 GB)
- **Remove Arcade Mode voices?** (`Audio/ArcadeMode/`, ~0.31 GB)
- **Remove Background Music?** (`Audio/BGM/`, ~0.92 GB)
- **Voice language to keep:** Japanese (`JPN`), English (`ENG`), Korean (`KOR`), or keep all.
- **Stage texture quality:** `512` (recommended, saves ~1.24 GB), `1024` (saves ~0.69 GB), or leave alone.
- **Character texture quality:** `1024` (saves ~0.83 GB), `512` (saves ~1.17 GB), or leave alone.

## Future game updates

Re-run `GGST-Slim.bat` after Steam patches the game. Anything already stripped or stubbed is skipped, and newly added content is cleaned up automatically.

## Undo

Steam → Guilty Gear -Strive- → Properties → Installed Files → **Verify integrity of game files**.

## Run from source

The pak AES key is built into the scripts (an optional `aes_key.txt` next to the script overrides it if needed).

- `GGST-Slim.bat`: single-file Python launcher with all scripts and `stub.mp4` embedded. Unpacks to a temp folder while running and cleans up on exit.
- `GGST-Slim-python.zip` (or clone the repo): extract into the game folder and run `python wizard.py`. `python build_bat.py` rebuilds `GGST-Slim.bat`. `build_exe.bat` builds a standalone `.exe` (requires `pyinstaller`).
