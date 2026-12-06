"""Parse and mip-cap UE 4.25 cooked Texture2D (.uasset + .uexp + .ubulk) assets."""
import struct
from typing import List, Optional, Tuple

UASSET_MAGIC = 0x9E2A83C1
PF_NAMES = (
    b"PF_DXT1",
    b"PF_DXT5",
    b"PF_BC5",
    b"PF_BC4",
    b"PF_BC7",
    b"PF_B8G8R8A8",
    b"PF_G8",
    b"PF_FloatRGBA",
)


def cap_texture_mips(
    ua: bytes, ue: bytes, ub: bytes, max_dim: int
) -> Optional[Tuple[bytes, bytes, bytes, int]]:
    """
    Drop top .ubulk mip levels whose max(width, height) > max_dim, keeping at least
    one .ubulk mip so the .ubulk file remains valid.

    Returns (new_ua, new_ue, new_ub, dropped_ubulk_bytes) or None if unchanged/unsupported.
    """
    if len(ua) < 0x80 or struct.unpack_from("<I", ua, 0)[0] != UASSET_MAGIC:
        return None

    p = 0x18
    total_hdr = struct.unpack_from("<i", ua, p)[0]
    p += 4
    fn_len = struct.unpack_from("<i", ua, p)[0]
    p += 4 + (fn_len if fn_len > 0 else (-fn_len) * 2)
    _, _, n_off, _, _, exp_cnt, exp_off = struct.unpack_from("<7i", ua, p)
    if exp_cnt != 1 or total_hdr != len(ua):
        return None

    serial_sz, serial_off = struct.unpack_from("<qq", ua, exp_off + 28)
    if serial_sz != len(ue) - 4 or serial_off != len(ua):
        return None

    bds_val = struct.pack("<q", len(ua) + len(ue) - 4)
    bds_idx = ua.find(bds_val, 0x18, n_off)
    if bds_idx == -1:
        return None

    pf_pos = -1
    pf_name = b""
    for pf in PF_NAMES:
        idx = ue.find(pf)
        if idx != -1:
            pf_pos = idx
            pf_name = pf
            break
    if pf_pos < 24:
        return None

    pf_len = struct.unpack_from("<i", ue, pf_pos - 4)[0]
    if pf_len != len(pf_name) + 1:
        return None

    sx, sy, slices = struct.unpack_from("<iii", ue, pf_pos - 16)
    if slices != 1 or sx <= 0 or sy <= 0:
        return None

    skip_at = pf_pos - 24
    skip_off = struct.unpack_from("<q", ue, skip_at)[0]
    first_at = pf_pos + pf_len
    first_mip, nmips = struct.unpack_from("<ii", ue, first_at)
    if nmips <= 1 or nmips > 16:
        return None

    pos = first_at + 8
    mips: List[Tuple[str, int, int, int, int, int, int, int]] = []
    ub_end = 0
    for _ in range(nmips):
        if pos + 36 > len(ue):
            return None
        cooked, flags, cnt, disk, off = struct.unpack_from("<iiiiq", ue, pos)
        if cooked != 1 or cnt != disk:
            return None
        if flags & 0x100:
            mx, my, mz = struct.unpack_from("<iii", ue, pos + 24)
            mips.append(("ubulk", pos, flags, cnt, off, mx, my, mz))
            ub_end = max(ub_end, off + cnt)
            pos += 36
        else:
            if pos + 24 + cnt + 12 > len(ue):
                return None
            mx, my, mz = struct.unpack_from("<iii", ue, pos + 24 + cnt)
            mips.append(("inline", pos, flags, cnt, off, mx, my, mz))
            pos += 24 + cnt + 12

    if ub_end != len(ub):
        return None

    ubulk_count = sum(1 for m in mips if m[0] == "ubulk")
    if ubulk_count <= 1:
        return None

    # Drop top .ubulk mips > max_dim, always keeping at least 1 .ubulk mip
    k = 0
    drop_ub_bytes = 0
    while k < ubulk_count - 1 and max(mips[k][5], mips[k][6]) > max_dim:
        drop_ub_bytes += mips[k][3]
        k += 1

    if k == 0 or drop_ub_bytes == 0:
        return None

    delta_ue = k * 36
    # Update .uasset (BulkDataStartOffset and Export[0].SerialSize)
    new_ua = bytearray(ua)
    struct.pack_into("<q", new_ua, bds_idx, (len(ua) + len(ue) - 4) - delta_ue)
    struct.pack_into("<q", new_ua, exp_off + 28, serial_sz - delta_ue)

    # Update .uexp
    # Layout: ue[:first_at+8] + updated kept mips + ue[pos:]
    # First update SkipOffset, FirstMipToSerialize, NumMips in header
    ue_hdr = bytearray(ue[: first_at + 8])
    struct.pack_into("<q", ue_hdr, skip_at, skip_off - delta_ue)
    struct.pack_into("<ii", ue_hdr, first_at, first_mip + k, nmips - k)

    # Rebuild kept mips region, adjusting offsets
    kept_parts = []
    for kind, mpos, flags, cnt, off, mx, my, mz in mips[k:]:
        if kind == "ubulk":
            kept_parts.append(
                struct.pack("<iiiiqiii", 1, flags, cnt, cnt, off - drop_ub_bytes, mx, my, mz)
            )
        else:
            inline_data = ue[mpos + 24 : mpos + 24 + cnt]
            kept_parts.append(
                struct.pack("<iiiiq", 1, flags, cnt, cnt, off - delta_ue)
                + inline_data
                + struct.pack("<iii", mx, my, mz)
            )

    new_ue = bytes(ue_hdr) + b"".join(kept_parts) + ue[pos:]
    new_ub = ub[drop_ub_bytes:]
    return bytes(new_ua), new_ue, new_ub, drop_ub_bytes
