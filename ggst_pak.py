"""UE4 Pak v9 reader, verifier, and stream-rewriter for Guilty Gear Strive."""
import hashlib
import os
import struct
import zlib
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from Crypto.Cipher import AES

PAK_MAGIC = 0x5A6F12E1
PAK_VERSION = 9
FOOTER_AFTER_INDEX_SIZE = 222  # 16 (GUID) + 1 (bEncryptedIndex) + 44 (core) + 161 (comp methods)
DEFAULT_AES_KEY_HEX = "3D96F3E41ED4B90B6C96CA3B2393F8911A5F6A48FE71F54B495E8F1AFD94CD73"


def load_aes_key(key_path: Optional[str] = None) -> bytes:
    """Load 32-byte AES key from key_path if it exists, else use the built-in key."""
    if key_path and os.path.isfile(key_path):
        raw = open(key_path, "r", encoding="utf-8").read().strip()
        if raw.lower().startswith("0x"):
            raw = raw[2:]
    else:
        raw = DEFAULT_AES_KEY_HEX
    key = bytes.fromhex(raw)
    if len(key) != 32:
        raise ValueError(f"Expected 32-byte AES-256 key, got {len(key)} bytes")
    return key


def read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    """Read a UE4 FString from buf at pos, returning (string, new_pos)."""
    (strlen,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if strlen == 0:
        return "", pos
    if strlen > 0:
        s = buf[pos : pos + strlen - 1].decode("utf-8", errors="replace")
        return s, pos + strlen
    nbytes = (-strlen) * 2
    s = buf[pos : pos + nbytes - 2].decode("utf-16-le", errors="replace")
    return s, pos + nbytes


def pack_fstring(s: str) -> bytes:
    """Encode a Python str as a UE4 FString."""
    if not s:
        return struct.pack("<i", 0)
    try:
        raw = s.encode("ascii") + b"\x00"
        return struct.pack("<i", len(raw)) + raw
    except UnicodeEncodeError:
        raw = s.encode("utf-16-le") + b"\x00\x00"
        return struct.pack("<i", -(len(raw) // 2)) + raw


@dataclass
class PakEntry:
    name: str
    offset: int
    size: int
    uncomp_size: int
    comp_method: int
    sha1: bytes
    blocks: List[Tuple[int, int]]
    flags: int
    comp_block_size: int

    @property
    def inline_header_size(self) -> int:
        return 53 + (4 + len(self.blocks) * 16 if self.comp_method != 0 else 0)

    @property
    def payload_size(self) -> int:
        return ((self.size + 15) & ~15) if (self.flags & 1) else self.size

    @property
    def total_span(self) -> int:
        return self.inline_header_size + self.payload_size


@dataclass
class PakFooter:
    enc_guid: bytes
    encrypted_index: int
    magic: int
    version: int
    index_offset: int
    index_size: int
    index_hash: bytes
    trailing: bytes


def read_footer(f, file_size: int) -> PakFooter:
    """Read and validate the UE4 Pak v9 footer."""
    f.seek(file_size - FOOTER_AFTER_INDEX_SIZE)
    raw = f.read(FOOTER_AFTER_INDEX_SIZE)
    enc_guid = raw[0:16]
    encrypted_index = raw[16]
    magic, version, index_offset, index_size = struct.unpack_from("<IIQQ", raw, 17)
    if magic != PAK_MAGIC:
        raise ValueError(f"Invalid pak magic: 0x{magic:08X} (expected 0x{PAK_MAGIC:08X})")
    if version != PAK_VERSION:
        raise ValueError(f"Unsupported pak version: {version} (expected {PAK_VERSION})")
    index_hash = raw[41:61]
    trailing = raw[61:]
    return PakFooter(
        enc_guid=enc_guid,
        encrypted_index=encrypted_index,
        magic=magic,
        version=version,
        index_offset=index_offset,
        index_size=index_size,
        index_hash=index_hash,
        trailing=trailing,
    )


def parse_pak(pak_path: str, key: bytes, verify_hash: bool = True) -> Tuple[PakFooter, str, List[PakEntry]]:
    """Parse a UE4 Pak v9 file and return (footer, mount_point, entries)."""
    file_size = os.path.getsize(pak_path)
    with open(pak_path, "rb") as f:
        footer = read_footer(f, file_size)
        f.seek(footer.index_offset)
        idx_raw = f.read(footer.index_size)

    if footer.encrypted_index:
        idx_dec = AES.new(key, AES.MODE_ECB).decrypt(idx_raw)
    else:
        idx_dec = idx_raw

    if verify_hash:
        actual_hash = hashlib.sha1(idx_dec).digest()
        if actual_hash != footer.index_hash:
            raise ValueError(
                f"Index SHA-1 mismatch: got {actual_hash.hex()}, expected {footer.index_hash.hex()}"
            )

    pos = 0
    mount_point, pos = read_fstring(idx_dec, pos)
    (count,) = struct.unpack_from("<I", idx_dec, pos)
    pos += 4

    entries: List[PakEntry] = []
    append = entries.append
    unpack_meta = struct.Struct("<QQQI20s").unpack_from
    unpack_u32 = struct.Struct("<I").unpack_from
    unpack_blk = struct.Struct("<QQ").unpack_from
    unpack_tail = struct.Struct("<BI").unpack_from

    for _ in range(count):
        name, pos = read_fstring(idx_dec, pos)
        offset, size, uncomp_size, comp_method, sha1 = unpack_meta(idx_dec, pos)
        pos += 48
        blocks: List[Tuple[int, int]] = []
        if comp_method != 0:
            (nb,) = unpack_u32(idx_dec, pos)
            pos += 4
            for _ in range(nb):
                blocks.append(unpack_blk(idx_dec, pos))
                pos += 16
        flags, comp_block_size = unpack_tail(idx_dec, pos)
        pos += 5
        append(PakEntry(name, offset, size, uncomp_size, comp_method, sha1, blocks, flags, comp_block_size))

    return footer, mount_point, entries


def build_index_bytes(mount_point: str, entries: List[PakEntry]) -> bytes:
    """Serialize mount_point and entries into a 16-byte-aligned index buffer."""
    parts = [pack_fstring(mount_point), struct.pack("<I", len(entries))]
    pack_meta = struct.Struct("<QQQI20s").pack
    pack_u32 = struct.Struct("<I").pack
    pack_blk = struct.Struct("<QQ").pack
    pack_tail = struct.Struct("<BI").pack

    for e in entries:
        parts.append(pack_fstring(e.name))
        parts.append(pack_meta(e.offset, e.size, e.uncomp_size, e.comp_method, e.sha1))
        if e.comp_method != 0:
            parts.append(pack_u32(len(e.blocks)))
            for b0, b1 in e.blocks:
                parts.append(pack_blk(b0, b1))
        parts.append(pack_tail(e.flags, e.comp_block_size))

    raw = b"".join(parts)
    rem = len(raw) % 16
    if rem:
        raw += b"\x00" * (16 - rem)
    return raw


def read_entry_data(f, e: PakEntry) -> bytes:
    """Read and decompress (if Zlib) a single entry's raw payload from an open pak file."""
    if e.flags & 1:
        raise ValueError(f"Encrypted entry not supported for read_entry_data: {e.name}")
    if e.comp_method == 0:
        f.seek(e.offset + e.inline_header_size)
        return f.read(e.size)
    if e.comp_method != 1:
        raise ValueError(f"Unsupported compression method {e.comp_method} in {e.name}")
    out = bytearray()
    for b0, b1 in e.blocks:
        f.seek(e.offset + b0)
        out.extend(zlib.decompress(f.read(b1 - b0)))
    return bytes(out)


def _pack_replaced_entry(
    name: str, new_offset: int, data: bytes, compress: bool
) -> Tuple[bytes, PakEntry]:
    """Build inline header + payload bytes and PakEntry for a replaced file."""
    uncomp_size = len(data)
    if compress and uncomp_size > 128:
        blk_sz = min(65536, uncomp_size)
        z_chunks = [
            zlib.compress(data[i : i + blk_sz], 6)
            for i in range(0, uncomp_size, blk_sz)
        ]
        comp_total = sum(len(c) for c in z_chunks)
        if comp_total < uncomp_size:
            hdr_sz = 53 + 4 + 16 * len(z_chunks)
            blocks: List[Tuple[int, int]] = []
            cur = hdr_sz
            for c in z_chunks:
                blocks.append((cur, cur + len(c)))
                cur += len(c)
            payload = b"".join(z_chunks)
            sha1 = hashlib.sha1(payload).digest()
            inline_hdr = (
                struct.pack("<QQQI20sI", 0, comp_total, uncomp_size, 1, sha1, len(blocks))
                + b"".join(struct.pack("<QQ", a, b) for a, b in blocks)
                + struct.pack("<BI", 0, blk_sz)
            )
            return inline_hdr + payload, PakEntry(
                name, new_offset, comp_total, uncomp_size, 1, sha1, blocks, 0, blk_sz
            )

    sha1 = hashlib.sha1(data).digest()
    inline_hdr = struct.pack("<QQQI20sBI", 0, uncomp_size, uncomp_size, 0, sha1, 0, 0)
    return inline_hdr + data, PakEntry(
        name, new_offset, uncomp_size, uncomp_size, 0, sha1, [], 0, 0
    )


def rewrite_pak(
    src_path: str,
    dst_path: str,
    key: bytes,
    drop_names: Optional[set] = None,
    replace_map: Optional[Dict[str, bytes]] = None,
    compress_names: Optional[Set[str]] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Tuple[int, int, int]:
    """
    Stream-rewrite src_path -> dst_path:
      - Entries in drop_names are omitted.
      - Entries in replace_map are replaced (Zlib-compressed if in compress_names).
      - All other entries are copied byte-for-byte (inline header + payload).
    Returns (kept_count, dropped_count, replaced_count).
    """
    drop_names = drop_names or set()
    replace_map = replace_map or {}
    compress_names = compress_names or set()

    footer, mount_point, entries = parse_pak(src_path, key, verify_hash=True)
    # Sort by original offset for sequential read performance
    entries.sort(key=lambda e: e.offset)

    new_entries: List[PakEntry] = []
    dropped = 0
    replaced = 0
    total = len(entries)
    buf_size = 4 * 1024 * 1024

    with open(src_path, "rb") as src, open(dst_path, "wb") as dst:
        for idx, e in enumerate(entries):
            if e.name in drop_names:
                dropped += 1
                continue

            new_offset = dst.tell()
            if e.name in replace_map:
                blob, new_entry = _pack_replaced_entry(
                    e.name, new_offset, replace_map[e.name], e.name in compress_names
                )
                dst.write(blob)
                new_entries.append(new_entry)
                replaced += 1
            else:
                src.seek(e.offset)
                remaining = e.total_span
                while remaining > 0:
                    chunk = src.read(min(buf_size, remaining))
                    if not chunk:
                        raise EOFError(f"Unexpected EOF reading {e.name} at {e.offset}")
                    dst.write(chunk)
                    remaining -= len(chunk)
                new_entries.append(
                    PakEntry(
                        e.name,
                        new_offset,
                        e.size,
                        e.uncomp_size,
                        e.comp_method,
                        e.sha1,
                        e.blocks,
                        e.flags,
                        e.comp_block_size,
                    )
                )

            if progress_cb and (idx & 0x3FFF) == 0:
                progress_cb(idx, total)

        index_offset = dst.tell()
        idx_dec = build_index_bytes(mount_point, new_entries)
        index_hash = hashlib.sha1(idx_dec).digest()
        index_size = len(idx_dec)
        if footer.encrypted_index:
            idx_out = AES.new(key, AES.MODE_ECB).encrypt(idx_dec)
        else:
            idx_out = idx_dec
        dst.write(idx_out)

        footer_bytes = (
            footer.enc_guid
            + struct.pack("<BIIQQ20s", footer.encrypted_index, footer.magic, footer.version, index_offset, index_size, index_hash)
            + footer.trailing
        )
        dst.write(footer_bytes)

    return len(new_entries), dropped, replaced
