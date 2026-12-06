"""Interactive wizard for GGST-Slim."""
import os
import sys
import time

import ggst_pak
import ggst_slim


def ask_yn(prompt: str, default: bool = True) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        try:
            ans = input(f"{prompt} {hint}: ").strip().lower()
        except EOFError:
            return default
        if not ans:
            return default
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print("  Please enter y or n.")


def ask_choice(prompt: str, choices: dict, default: str) -> str:
    while True:
        try:
            ans = input(f"{prompt} [{default}]: ").strip()
        except EOFError:
            return default
        if not ans:
            return default
        if ans in choices:
            return ans
        print(f"  Please choose one of: {', '.join(choices.keys())}")


def main() -> int:
    print("============================================================")
    print("  GGST-Slim  |  Guilty Gear -Strive- Online-Only Shrinker")
    print("============================================================\n")

    if not os.path.isfile(ggst_slim.PAK_PATH):
        print(f"ERROR: Could not find pakchunk0 at:\n  {ggst_slim.PAK_PATH}")
        return 1

    key = ggst_pak.load_aes_key(ggst_slim.KEY_PATH)
    print("Scanning pakchunk0-WindowsNoEditor.pak...")
    _, _, entries = ggst_pak.parse_pak(ggst_slim.PAK_PATH, key, verify_hash=True)
    orig_gb = os.path.getsize(ggst_slim.PAK_PATH) / 1e9

    _, _, all_tiers, _ = ggst_slim.compute_plan(entries, [1, 2, 3, 4, 5], keep_lang="all")
    print(f"Current size: {orig_gb:.2f} GB ({len(entries):,} entries)\n")

    chosen_tiers = []
    if all_tiers[1][0] > 0 and ask_yn(f"1) Remove Story Mode (Adv)? ({all_tiers[1][1]/1e9:.2f} GB)", default=True):
        chosen_tiers.append(1)
    if all_tiers[2][0] > 0 and ask_yn(f"2) Replace Movies with 1.5 KB black stub? ({all_tiers[2][1]/1e9:.2f} GB)", default=True):
        chosen_tiers.append(2)
    if all_tiers[3][0] > 0 and ask_yn(f"3) Remove Digital Figure Mode? ({all_tiers[3][1]/1e9:.2f} GB)", default=True):
        chosen_tiers.append(3)
    if all_tiers[4][0] > 0 and ask_yn(f"4) Remove Arcade Mode voices? ({all_tiers[4][1]/1e9:.2f} GB)", default=True):
        chosen_tiers.append(4)
    if all_tiers[5][0] > 0 and ask_yn(f"5) Remove Background Music (BGM)? ({all_tiers[5][1]/1e9:.2f} GB)", default=False):
        chosen_tiers.append(5)

    print("\n6) Voice language to keep (Chara voices + Narration):")
    print("   1 = Japanese only (JPN)")
    print("   2 = English only  (ENG)")
    print("   3 = Korean only   (KOR)")
    print("   4 = Keep all languages")
    lang_map = {"1": "jpn", "2": "eng", "3": "kor", "4": "all"}
    lang_choice = ask_choice("   Select", lang_map, default="4")
    keep_lang = lang_map[lang_choice]

    print("\n7) Stage texture quality (drops top .ubulk mip levels):")
    print("   1 = 512  (recommended, saves ~1.24 GB)")
    print("   2 = 1024 (saves ~0.69 GB)")
    print("   3 = Leave alone")
    tex_map = {"1": 512, "2": 1024, "3": 0}
    stage_tex = tex_map[ask_choice("   Select", tex_map, default="1")]

    print("\n8) Character texture quality (drops top .ubulk mip levels):")
    print("   1 = 1024 (recommended, saves ~0.83 GB)")
    print("   2 = 512  (smallest, saves ~1.17 GB)")
    print("   3 = Leave alone")
    ch_map = {"1": 1024, "2": 512, "3": 0}
    chara_tex = ch_map[ask_choice("   Select", ch_map, default="3")]

    drop_names, replace_map, tier_stats, lang_stats = ggst_slim.compute_plan(
        entries, chosen_tiers, keep_lang=keep_lang
    )

    tex_replace = {}
    compress_names = set()
    st_stats = (0, 0)
    ch_stats = (0, 0)
    if stage_tex > 0 or chara_tex > 0:
        print("\nScanning Texture2D assets for mip-capping...")
        tex_replace, compress_names, st_stats, ch_stats = ggst_slim.compute_texture_plan(
            ggst_slim.PAK_PATH, entries, stage_cap=stage_tex, chara_cap=chara_tex
        )
        replace_map.update(tex_replace)

    if not drop_names and not replace_map:
        print("\nNothing to change — pakchunk0 is already slimmed for your selections.")
        return 0

    save_bytes = sum(s for _, s in tier_stats.values()) + lang_stats[1] + st_stats[1] + ch_stats[1]
    print("\n------------------------------------------------------------")
    print("Summary:")
    for tid in chosen_tiers:
        cnt, saved = tier_stats[tid]
        if cnt:
            print(f"  - {ggst_slim.TIERS[tid][0]}: {cnt:,} files ({saved/1e9:.2f} GB)")
    if keep_lang != "all" and lang_stats[0]:
        print(f"  - Drop non-{keep_lang.upper()} voices: {lang_stats[0]:,} files ({lang_stats[1]/1e9:.2f} GB)")
    if st_stats[0]:
        print(f"  - Stage textures @ {stage_tex}: {st_stats[0]:,} textures (~{st_stats[1]/1e9:.2f} GB)")
    if ch_stats[0]:
        print(f"  - Character textures @ {chara_tex}: {ch_stats[0]:,} textures (~{ch_stats[1]/1e9:.2f} GB)")
    print(f"\nEstimated result: {orig_gb:.2f} GB -> {max(0.0, orig_gb - save_bytes/1e9):.2f} GB (save ~{save_bytes/1e9:.2f} GB)")
    print("------------------------------------------------------------")

    bak_path = ggst_slim.PAK_PATH + ".bak"
    keep_backup = False
    if os.path.exists(bak_path):
        print(f"(Existing backup found at {os.path.basename(bak_path)}; leaving it untouched.)")
    else:
        keep_backup = ask_yn("Keep a .bak backup of the current pak?", default=False)

    if not ask_yn("\nProceed with rewrite?", default=True):
        print("Cancelled.")
        return 0

    tmp_path = ggst_slim.PAK_PATH + ".new"
    t0 = time.time()
    last_pct = -1

    def on_progress(idx: int, total: int) -> None:
        nonlocal last_pct
        pct = (idx * 100) // total
        if pct >= last_pct + 10:
            last_pct = pct
            print(f"  Rewriting... {pct}% ({time.time() - t0:.1f}s)", flush=True)

    kept, dropped, replaced = ggst_pak.rewrite_pak(
        ggst_slim.PAK_PATH,
        tmp_path,
        key,
        drop_names=drop_names,
        replace_map=replace_map,
        compress_names=compress_names,
        progress_cb=on_progress,
    )
    print(f"\nRewrote pak in {time.time() - t0:.1f}s (kept={kept:,}, dropped={dropped:,}, stubbed={replaced:,}).")
    print("Verifying new pak integrity...")
    ggst_pak.parse_pak(tmp_path, key, verify_hash=True)

    if keep_backup and not os.path.exists(bak_path):
        os.replace(ggst_slim.PAK_PATH, bak_path)
    os.replace(tmp_path, ggst_slim.PAK_PATH)

    new_gb = os.path.getsize(ggst_slim.PAK_PATH) / 1e9
    print(f"Done! {orig_gb:.2f} GB -> {new_gb:.2f} GB (saved {orig_gb - new_gb:.2f} GB).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
