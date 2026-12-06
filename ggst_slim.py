"""
GGST-Slim - shrink Guilty Gear -Strive- (Steam) for online/versus play.

Base paks are UE4 pak v9 (UE 4.25). The index is AES-256-ECB encrypted, while
99.99% of file payloads are unencrypted. Entries can be copied byte-for-byte
with updated offsets and a re-encrypted index.

Usage:
    python ggst_slim.py verify
    python ggst_slim.py scan   [--tiers 1,2,3,4,5] [--keep-lang jpn]
    python ggst_slim.py apply  [--tiers 1,2,3,4]   [--keep-lang jpn] [--backup] [--yes]
"""
import argparse
import os
import re
import sys
import time
from typing import Dict, List, Optional, Set, Tuple

import ggst_pak
import texlib

FROZEN = getattr(sys, "frozen", False)
HERE = getattr(
    sys,
    "_ggst_slim_home",
    os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__)),
)
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
if os.path.isdir(os.path.join(HERE, "RED", "Content", "Paks")):
    GAME = HERE
else:
    GAME = os.path.abspath(os.path.join(HERE, ".."))
PAK_PATH = os.path.join(GAME, "RED", "Content", "Paks", "pakchunk0-WindowsNoEditor.pak")
KEY_PATH = os.path.join(HERE, "aes_key.txt")
if not os.path.isfile(KEY_PATH):
    _alt_key = os.path.join(GAME, "GGST-Slim", "aes_key.txt")
    if os.path.isfile(_alt_key):
        KEY_PATH = _alt_key
STUB_MP4 = os.path.join(RES, "stub", "stub.mp4")

VOICE_LANGS = ("jpn", "eng", "kor")

# Tier definitions (matched case-insensitively against virtual pak path)
# Keep small Blueprints/Scripts/Text/Data/UI assets so menus & startup never hit null pointers.
TIERS: Dict[int, tuple] = {
    1: (
        "Story Mode media (Adv BG, Avatar, Voice, Effects, Meshes, SE)",
        [r"^red/content/adv/(?!avatar/subchara/s_eagl01/|bg/wh_exterior/(?:mat/m_sky|tex/wh_sky))(bg|avatar|voice|adv_effect|staticmesh|se|lipsync)/"],
    ),
    2: (
        "Movies (stubbed with 1.5 KB black clip; keeps loading/CharaSelect bird)",
        [r"^red/content/movies/(?!charaselect/)"],
    ),
    3: (
        "Digital Figure Mode media (BG, Character, Effect, Objects)",
        [r"^red/content/digitalfigure/(bg|character|effect|objects)/"],
    ),
    4: (
        "Arcade Mode voices",
        [r"^red/content/audio/arcademode/"],
    ),
    5: (
        "Background Music (BGM)",
        [r"^red/content/audio/bgm/"],
    ),
}


def compile_tier_patterns(tier_ids: List[int]) -> Dict[int, List[re.Pattern]]:
    return {
        tid: [re.compile(p, re.IGNORECASE) for p in TIERS[tid][1]]
        for tid in tier_ids
        if tid in TIERS
    }


def compile_lang_patterns(keep_lang: str) -> List[re.Pattern]:
    keep = keep_lang.lower().strip()
    if keep in ("", "all"):
        return []
    drop_langs = [l for l in VOICE_LANGS if l != keep]
    if not drop_langs:
        return []
    alt = "|".join(drop_langs)
    return [
        re.compile(rf"^red/content/chara/[^/]+/common/audio/voice/({alt})/", re.IGNORECASE),
        re.compile(rf"^red/content/audio/narration/({alt})/", re.IGNORECASE),
    ]


def match_tier(name: str, compiled: Dict[int, List[re.Pattern]]) -> int:
    for tid, pats in compiled.items():
        for pat in pats:
            if pat.search(name):
                return tid
    return 0


def load_stub_mp4() -> bytes:
    if not os.path.isfile(STUB_MP4):
        raise FileNotFoundError(f"Missing stub movie: {STUB_MP4}")
    with open(STUB_MP4, "rb") as f:
        return f.read()


def compute_plan(
    entries: List[ggst_pak.PakEntry],
    tier_ids: List[int],
    keep_lang: str = "all",
    pattern_override: str = "",
) -> Tuple[Set[str], Dict[str, bytes], Dict[int, Tuple[int, int]], Tuple[int, int]]:
    """
    Compute which entries to drop or replace with stub.mp4.
    Returns (drop_names, replace_map, tier_stats, lang_stats).
      tier_stats[tid] = (count, saved_bytes)
      lang_stats = (count, saved_bytes)
    """
    drop_names: Set[str] = set()
    replace_map: Dict[str, bytes] = {}
    tier_stats: Dict[int, List[int]] = {tid: [0, 0] for tid in tier_ids}
    lang_stats = [0, 0]

    if pattern_override:
        pat = re.compile(pattern_override, re.IGNORECASE)
        for e in entries:
            if pat.search(e.name):
                drop_names.add(e.name)
        return drop_names, replace_map, {}, (0, 0)

    stub_bytes = load_stub_mp4() if 2 in tier_ids else b""
    stub_len = len(stub_bytes)
    compiled = compile_tier_patterns(tier_ids)
    lang_pats = compile_lang_patterns(keep_lang)

    for e in entries:
        tid = match_tier(e.name, compiled)
        if tid == 2 and e.name.lower().endswith(".mp4"):
            if e.size > stub_len:
                replace_map[e.name] = stub_bytes
                tier_stats[tid][0] += 1
                tier_stats[tid][1] += max(0, e.total_span - (53 + stub_len))
            continue
        if tid:
            drop_names.add(e.name)
            tier_stats[tid][0] += 1
            tier_stats[tid][1] += e.total_span
            continue
        if lang_pats and any(p.search(e.name) for p in lang_pats):
            drop_names.add(e.name)
            lang_stats[0] += 1
            lang_stats[1] += e.total_span

    return (
        drop_names,
        replace_map,
        {k: (v[0], v[1]) for k, v in tier_stats.items()},
        (lang_stats[0], lang_stats[1]),
    )


def compute_texture_plan(
    pak_path: str,
    entries: List[ggst_pak.PakEntry],
    stage_cap: int = 0,
    chara_cap: int = 0,
) -> Tuple[Dict[str, bytes], Set[str], Tuple[int, int], Tuple[int, int]]:
    """
    Cap Texture2D .ubulk mips for stages and/or characters.
    Returns (replace_map, compress_names, stage_stats, chara_stats).
    """
    if stage_cap <= 0 and chara_cap <= 0:
        return {}, set(), (0, 0), (0, 0)

    by_name = {e.name: e for e in entries}
    tex_replace: Dict[str, bytes] = {}
    compress_names: Set[str] = set()
    st_cnt = st_saved = 0
    ch_cnt = ch_saved = 0

    with open(pak_path, "rb") as f:
        for e in entries:
            low = e.name.lower()
            if not low.endswith(".ubulk") or "builtdata" in low:
                continue
            if low.startswith("red/content/map/battle/") and stage_cap > 0:
                cap, is_stage = stage_cap, True
            elif low.startswith("red/content/chara/") and chara_cap > 0:
                cap, is_stage = chara_cap, False
            else:
                continue

            base = e.name[:-6]
            ua_e = by_name.get(base + ".uasset")
            ue_e = by_name.get(base + ".uexp")
            if ua_e is None or ue_e is None:
                continue

            ua = ggst_pak.read_entry_data(f, ua_e)
            ue = ggst_pak.read_entry_data(f, ue_e)
            ub = ggst_pak.read_entry_data(f, e)
            res = texlib.cap_texture_mips(ua, ue, ub, cap)
            if res is None:
                continue

            nua, nue, nub, drop_u = res
            tex_replace[base + ".uasset"] = nua
            tex_replace[base + ".uexp"] = nue
            tex_replace[e.name] = nub
            compress_names.update((base + ".uasset", base + ".uexp", e.name))

            est_comp = int(drop_u * (e.size / e.uncomp_size)) if e.uncomp_size else drop_u
            if is_stage:
                st_cnt += 1
                st_saved += est_comp
            else:
                ch_cnt += 1
                ch_saved += est_comp

    return tex_replace, compress_names, (st_cnt, st_saved), (ch_cnt, ch_saved)


def cmd_verify() -> int:
    key = ggst_pak.load_aes_key(KEY_PATH)
    t0 = time.time()
    footer, _, entries = ggst_pak.parse_pak(PAK_PATH, key, verify_hash=True)
    dt = time.time() - t0
    sz_gb = os.path.getsize(PAK_PATH) / 1e9
    print(f"OK: {os.path.basename(PAK_PATH)} ({sz_gb:.2f} GB, {len(entries):,} entries, v{footer.version}) verified in {dt:.2f}s")
    return 0


def cmd_scan(tier_ids: List[int], keep_lang: str) -> int:
    key = ggst_pak.load_aes_key(KEY_PATH)
    _, _, entries = ggst_pak.parse_pak(PAK_PATH, key, verify_hash=True)
    _, _, tier_stats, lang_stats = compute_plan(entries, tier_ids, keep_lang=keep_lang)

    total_size = sum(e.total_span for e in entries)
    print(f"Total pak payload: {total_size / 1e9:.2f} GB ({len(entries):,} entries)\n")

    drop_total = 0
    for tid in tier_ids:
        label = TIERS[tid][0]
        cnt, saved = tier_stats.get(tid, (0, 0))
        drop_total += saved
        print(f"  Tier {tid}: {saved / 1e9:6.2f} GB | {cnt:7,d} files | {label}")

    if keep_lang.lower() != "all":
        cnt, saved = lang_stats
        drop_total += saved
        print(f"  Voices: {saved / 1e9:6.2f} GB | {cnt:7,d} files | Drop non-{keep_lang.upper()} voice/narration")

    print(f"\nEstimated savings: {drop_total / 1e9:.2f} GB -> {(total_size - drop_total) / 1e9:.2f} GB remaining")
    return 0


def cmd_apply(
    tier_ids: List[int],
    keep_lang: str,
    keep_backup: bool,
    auto_yes: bool,
    pattern_override: str = "",
    stage_tex: int = 0,
    chara_tex: int = 0,
) -> int:
    key = ggst_pak.load_aes_key(KEY_PATH)
    _, _, entries = ggst_pak.parse_pak(PAK_PATH, key, verify_hash=True)
    drop_names, replace_map, tier_stats, lang_stats = compute_plan(
        entries, tier_ids, keep_lang=keep_lang, pattern_override=pattern_override
    )

    tex_replace: Dict[str, bytes] = {}
    compress_names: Set[str] = set()
    st_stats = (0, 0)
    ch_stats = (0, 0)
    if (stage_tex > 0 or chara_tex > 0) and not pattern_override:
        print("Scanning Texture2D assets for mip-capping...")
        tex_replace, compress_names, st_stats, ch_stats = compute_texture_plan(
            PAK_PATH, entries, stage_cap=stage_tex, chara_cap=chara_tex
        )
        replace_map.update(tex_replace)

    if not drop_names and not replace_map:
        print("Nothing matched to change. Pak is already slimmed for those options.")
        return 0

    orig_gb = os.path.getsize(PAK_PATH) / 1e9
    save_bytes = sum(s for _, s in tier_stats.values()) + lang_stats[1] + st_stats[1] + ch_stats[1]
    if pattern_override:
        save_bytes = sum(e.total_span for e in entries if e.name in drop_names)

    print(
        f"Will drop {len(drop_names):,} entries, stub {len(replace_map) - len(tex_replace):,} movies, "
        f"and cap {st_stats[0] + ch_stats[0]:,} textures (~{save_bytes / 1e9:.2f} GB saved) in {os.path.basename(PAK_PATH)} ({orig_gb:.2f} GB)."
    )
    if not auto_yes:
        ans = input("Proceed? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("Cancelled.")
            return 1

    tmp_path = PAK_PATH + ".new"
    bak_path = PAK_PATH + ".bak"

    t0 = time.time()
    last_pct = -1

    def on_progress(idx: int, total: int) -> None:
        nonlocal last_pct
        pct = (idx * 100) // total
        if pct >= last_pct + 10:
            last_pct = pct
            print(f"  Rewriting... {pct}% ({time.time() - t0:.1f}s)", flush=True)

    kept, dropped, replaced = ggst_pak.rewrite_pak(
        PAK_PATH,
        tmp_path,
        key,
        drop_names=drop_names,
        replace_map=replace_map,
        compress_names=compress_names,
        progress_cb=on_progress,
    )
    print(f"Rewrote pak in {time.time() - t0:.1f}s (kept={kept:,}, dropped={dropped:,}, stubbed={replaced:,}).")

    print("Verifying new pak integrity...")
    ggst_pak.parse_pak(tmp_path, key, verify_hash=True)

    if keep_backup and not os.path.exists(bak_path):
        os.replace(PAK_PATH, bak_path)
        os.replace(tmp_path, PAK_PATH)
        print(f"Backup saved to: {bak_path}")
    else:
        os.replace(tmp_path, PAK_PATH)

    new_gb = os.path.getsize(PAK_PATH) / 1e9
    print(f"Done! {orig_gb:.2f} GB -> {new_gb:.2f} GB (saved {orig_gb - new_gb:.2f} GB).")
    return 0


def parse_tiers(s: str) -> List[int]:
    return [int(x.strip()) for x in s.split(",") if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description="GGST-Slim: shrink Guilty Gear Strive for online play.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("verify", help="Verify pakchunk0 index & SHA-1 hash")

    p_scan = sub.add_parser("scan", help="Dry-run scan of removable tiers")
    p_scan.add_argument("--tiers", default="1,2,3,4,5", help="Comma-separated tier IDs")
    p_scan.add_argument("--keep-lang", default="all", choices=["all", "jpn", "eng", "kor"], help="Voice language to keep")

    p_apply = sub.add_parser("apply", help="Rewrite pakchunk0 removing selected tiers")
    p_apply.add_argument("--tiers", default="1,2,3,4", help="Comma-separated tier IDs")
    p_apply.add_argument("--keep-lang", default="all", choices=["all", "jpn", "eng", "kor"], help="Voice language to keep")
    p_apply.add_argument("--stage-tex", type=int, default=0, choices=[0, 512, 1024], help="Cap stage textures (512 or 1024)")
    p_apply.add_argument("--chara-tex", type=int, default=0, choices=[0, 512, 1024], help="Cap character textures (512 or 1024)")
    p_apply.add_argument("--backup", action="store_true", help="Keep pakchunk0-WindowsNoEditor.pak.bak")
    p_apply.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    p_apply.add_argument("--pattern", default="", help="Custom regex override (for PoC testing)")

    args = ap.parse_args()
    if args.cmd == "verify":
        return cmd_verify()
    if args.cmd == "scan":
        return cmd_scan(parse_tiers(args.tiers), args.keep_lang)
    if args.cmd == "apply":
        return cmd_apply(
            parse_tiers(args.tiers),
            args.keep_lang,
            args.backup,
            args.yes,
            args.pattern,
            args.stage_tex,
            args.chara_tex,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
