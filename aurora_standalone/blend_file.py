# SPDX-License-Identifier: GPL-2.0-or-later
"""Safe Blender-free `.blend` container inspector prototype.

This reads file headers and block tables only. It does not execute embedded
scripts, resolve libraries, or reconstruct scene objects.
"""

from __future__ import annotations

from dataclasses import dataclass
import gzip
from pathlib import Path
import struct
from typing import BinaryIO


ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
GZIP_MAGIC = b"\x1f\x8b"
MAX_BLOCKS = 2_000_000
MAX_DECOMPRESSED_BYTES = 16 * 1024 * 1024 * 1024


class BlendFileError(ValueError):
    """The `.blend` file is unsupported, malformed, or exceeds safe limits."""


@dataclass(frozen=True)
class BlendHeader:
    version: str
    pointer_size: int
    byte_order: str
    file_format_version: int
    compression: str


@dataclass(frozen=True)
class BlendBlock:
    code: str
    size: int
    old_address: int
    sdna_index: int
    count: int


@dataclass(frozen=True)
class BlendInspection:
    header: BlendHeader
    blocks: tuple[BlendBlock, ...]
    total_uncompressed_bytes: int


def _read_exact(stream: BinaryIO, count: int, label: str) -> bytes:
    data = stream.read(count)
    if len(data) != count:
        raise BlendFileError(f"Truncated .blend file while reading {label}")
    return data


def _skip_exact(stream: BinaryIO, count: int, label: str) -> None:
    remaining = count
    while remaining:
        chunk = stream.read(min(1024 * 1024, remaining))
        if not chunk:
            raise BlendFileError(f"Truncated .blend file while skipping {label}")
        remaining -= len(chunk)


def _open_payload(path: Path):
    source = path.open("rb")
    prefix = source.read(4)
    source.seek(0)
    if prefix.startswith(GZIP_MAGIC):
        source.close()
        return gzip.open(path, "rb"), "gzip"
    if prefix == ZSTD_MAGIC:
        try:
            import zstandard
        except ImportError as exc:
            source.close()
            raise BlendFileError(
                "This .blend file uses Zstandard compression. Standalone import needs a bundled "
                "Zstandard decoder; Blender is never launched as a fallback."
            ) from exc
        reader = zstandard.ZstdDecompressor().stream_reader(source)
        return reader, "zstandard"
    return source, "none"


def inspect_blend_file(
    path: str | Path,
    *,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
    max_blocks: int = MAX_BLOCKS,
) -> BlendInspection:
    """Inspect a modern `.blend` header and block table without Blender.

    Supports uncompressed and gzip files using the Python standard library.
    Zstandard-compressed files require the separately bundled `zstandard`
    decoder; its absence is reported directly.
    """
    if type(max_decompressed_bytes) is not int or max_decompressed_bytes < 17:
        raise BlendFileError("The decompressed size limit must be at least 17 bytes")
    if type(max_blocks) is not int or max_blocks < 1:
        raise BlendFileError("The block-count limit must be a positive integer")
    source_path = Path(path)
    try:
        stream, compression = _open_payload(source_path)
    except OSError as exc:
        raise BlendFileError(f"Could not open .blend file {source_path}: {exc}") from exc
    try:
        first_header_bytes = _read_exact(stream, 12, "header")
        if not first_header_bytes.startswith(b"BLENDER"):
            raise BlendFileError("Unsupported legacy .blend header")

        legacy_marker = first_header_bytes[7:8]
        if legacy_marker in (b"-", b"_"):
            # Blender's historic 12-byte header: '-' means 64-bit pointers,
            # '_' means 32-bit pointers. This is the reverse of many guesses
            # based on the glyph shape, so keep the mapping explicit.
            pointer_size = {b"-": 8, b"_": 4}[legacy_marker]
            byte_order = {b"v": "little", b"V": "big"}.get(first_header_bytes[8:9])
            version_bytes = first_header_bytes[9:12]
            if byte_order is None or not version_bytes.isdigit():
                raise BlendFileError("Invalid historic .blend header fields")
            file_format_version = 0
            header_size = 12
            endian = "<" if byte_order == "little" else ">"
            address_format = "I" if pointer_size == 4 else "Q"
            block_header = struct.Struct(endian + "4sI" + address_format + "II")
        elif first_header_bytes[7:9].isdigit():
            # Blender 5's versioned 17-byte header uses a larger BHead with
            # signed 64-bit lengths and counts, always little-endian/64-bit.
            header_size = int(first_header_bytes[7:9])
            if header_size != 17:
                raise BlendFileError(f"Unsupported .blend header size: {header_size}")
            remaining = _read_exact(stream, header_size - 12, "versioned header")
            header_bytes = first_header_bytes + remaining
            if header_bytes[9:10] != b"-" or header_bytes[10:12] != b"01" or header_bytes[12:13] != b"v":
                raise BlendFileError("Unsupported .blend file format version")
            version_bytes = header_bytes[13:17]
            if not version_bytes.isdigit():
                raise BlendFileError("Invalid version in .blend header")
            pointer_size = 8
            byte_order = "little"
            file_format_version = 1
            endian = "<"
            block_header = struct.Struct(endian + "4sIQqq")
        else:
            raise BlendFileError("Unknown .blend file header format")

        offset = header_size
        if offset > max_decompressed_bytes:
            raise BlendFileError(".blend file exceeds the decompressed size limit")
        blocks: list[BlendBlock] = []
        has_sdna = False
        found_end = False

        for _ in range(max_blocks):
            if offset > max_decompressed_bytes - block_header.size:
                raise BlendFileError(".blend file exceeds the decompressed size limit")
            raw = stream.read(block_header.size)
            if not raw:
                break
            if len(raw) != block_header.size:
                raise BlendFileError("Truncated .blend block header")
            values = block_header.unpack(raw)
            if file_format_version == 0:
                code_bytes, size, old_address, sdna_index, count = values
            else:
                code_bytes, sdna_index, old_address, size, count = values
            offset += block_header.size
            if size < 0 or count < 0:
                raise BlendFileError("Negative block size/count in .blend file")
            if offset > max_decompressed_bytes or size > max_decompressed_bytes - offset:
                raise BlendFileError(".blend file exceeds the decompressed size limit")
            try:
                code = code_bytes.decode("ascii")
            except UnicodeDecodeError as exc:
                raise BlendFileError("Invalid block code in .blend file") from exc

            if code == "ENDB":
                if size:
                    raise BlendFileError("Invalid non-empty ENDB block")
                found_end = True
                break

            if code == "DNA1":
                has_sdna = True
            blocks.append(BlendBlock(code, size, old_address, sdna_index, count))
            _skip_exact(stream, size, f"{code} block")
            offset += size
        else:
            raise BlendFileError(".blend file exceeds the block-count limit")

        if not found_end:
            raise BlendFileError(".blend file has no ENDB terminator")
        if not has_sdna:
            raise BlendFileError(".blend file has no DNA1 schema block")

        return BlendInspection(
            BlendHeader(version_bytes.decode("ascii"), pointer_size, byte_order, file_format_version, compression),
            tuple(blocks),
            offset,
        )
    except BlendFileError:
        raise
    except Exception as exc:
        raise BlendFileError(f"Could not read .blend file {source_path}: {exc}") from exc
    finally:
        stream.close()
