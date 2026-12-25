# SPDX-License-Identifier: GPL-2.0-or-later
"""The FBX file itself: a tree of named nodes, read from both kinds of FBX and written as binary.

What the nodes mean is in ``fbx_import.py`` and ``fbx_export.py``.
"""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
import re
import struct
import zlib

import numpy as np

from .task_control import check_cancelled, report_progress

MAX_FBX_BYTES = 512 * 1024 * 1024
MAX_TEXT_BYTES = 192 * 1024 * 1024
MAX_NODES = 3_000_000
MAX_DEPTH = 64
MAX_ARRAY_BYTES = 1024 * 1024 * 1024
MAX_TOTAL_ARRAY_BYTES = 2 * 1024 * 1024 * 1024
OLDEST_VERSION = 7000
WRITTEN_VERSION = 7400  # FBX 2014: read by 3ds Max 2014 and newer, Maya, Blender, Unity and Unreal

_MAGIC = b"Kaydara FBX Binary  \x00\x1a\x00"
_ARRAYS = {"f": np.dtype("<f4"), "d": np.dtype("<f8"), "l": np.dtype("<i8"), "i": np.dtype("<i4"),
           "b": np.dtype("u1"), "c": np.dtype("u1")}
_SINGLES = {"Y": struct.Struct("<h"), "I": struct.Struct("<i"), "F": struct.Struct("<f"),
            "D": struct.Struct("<d"), "L": struct.Struct("<q")}
# These three belong together: Autodesk's programs check them against each other.
_CREATION_TIME = "1970-01-01 10:00:00:000"
_FILE_ID = bytes.fromhex("28b32aebb624ccc2bfc8b02aa92bfcf1")
_FOOT_ID = bytes.fromhex("fabcab09d0c8d466b176fb831cf7267e")
_FOOT_END = bytes.fromhex("f85a8c6adef5d97eece90ce3758f290b")


class FbxError(ValueError):
    """An FBX file is damaged, too old, or cannot be written."""


class Long(int):
    """A number that has to be stored with 64 bits, such as an ID or a time."""


class Node:
    __slots__ = ("name", "values", "children")

    def __init__(self, name: str, *values):
        self.name = name
        self.values = list(values)
        self.children: list[Node] = []

    def add(self, name: str, *values) -> Node:
        child = Node(name, *values)
        self.children.append(child)
        return child

    def first(self, name: str) -> Node | None:
        return next((child for child in self.children if child.name == name), None)

    def all(self, name: str) -> list[Node]:
        return [child for child in self.children if child.name == name]

    def value(self, name: str, default=None):
        """The first value of a child node."""
        child = self.first(name)
        return child.values[0] if child is not None and child.values else default

    def array(self, name: str, kind=np.float64) -> np.ndarray | None:
        child = self.first(name)
        if child is None or not child.values:
            return None
        values = child.values[0] if isinstance(child.values[0], np.ndarray) else child.values
        try:
            return np.asarray(values, dtype=kind).reshape(-1)
        except (TypeError, ValueError, OverflowError) as exc:
            raise FbxError(f"The FBX list {name} holds something that is not a number") from exc


def _text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:  # older programs wrote names in the Windows code page
        return raw.decode("cp1252", "replace")


# Reading -----------------------------------------------------------------------------------

class _BinaryReader:
    def __init__(self, data: bytes, cancel_event, progress):
        self.data, self.cancel_event, self.progress = data, cancel_event, progress
        self.version = struct.unpack_from("<I", data, 23)[0]
        self.head = struct.Struct("<QQQ" if self.version >= 7500 else "<III")
        self.nodes = self.array_bytes = 0

    def root(self) -> Node:
        root = Node("")
        self._children(root, 27, len(self.data), 0)
        return root

    def _children(self, parent: Node, spot: int, end: int, depth: int) -> int:
        if depth > MAX_DEPTH:
            raise FbxError("The FBX file is nested too deeply")
        size = self.head.size + 1
        while spot < end:
            if spot + size > end:
                raise FbxError("The FBX file ends in the middle")
            stop, count, length = self.head.unpack_from(self.data, spot)
            name_length = self.data[spot + size - 1]
            spot += size
            if stop == 0:
                return spot
            values_at = spot + name_length
            if not values_at + length <= stop <= end:
                raise FbxError("The FBX file is damaged")
            self.nodes += 1
            if self.nodes > MAX_NODES:
                raise FbxError(f"The FBX file has more than {MAX_NODES:,} entries")
            if self.nodes % 2048 == 0:
                check_cancelled(self.cancel_event)
                report_progress(self.progress, spot, len(self.data), "Reading the FBX file")
            node = Node(_text(self.data[spot:values_at]))
            spot = values_at
            for _ in range(count):
                value, spot = self._value(spot, values_at + length)
                node.values.append(value)
            if spot != values_at + length:
                raise FbxError("The FBX file is damaged")
            if spot < stop:
                self._children(node, spot, stop, depth + 1)
            parent.children.append(node)
            spot = stop
        return spot

    def _value(self, spot: int, end: int):
        kind = chr(self.data[spot]) if spot < end else ""
        spot += 1
        if kind in _SINGLES:
            shape = _SINGLES[kind]
            if spot + shape.size <= end:
                return shape.unpack_from(self.data, spot)[0], spot + shape.size
        elif kind in ("C", "B", "Z") and spot < end:
            return self.data[spot], spot + 1
        elif kind in ("S", "R") and spot + 4 <= end:
            length = struct.unpack_from("<I", self.data, spot)[0]
            if spot + 4 + length <= end:
                raw = self.data[spot + 4:spot + 4 + length]
                return (_text(raw) if kind == "S" else raw), spot + 4 + length
        elif kind in _ARRAYS and spot + 12 <= end:
            return self._array(_ARRAYS[kind], spot, end)
        raise FbxError("The FBX file is damaged")

    def _array(self, kind, spot: int, end: int):
        count, packed, stored = struct.unpack_from("<III", self.data, spot)
        spot += 12
        size = count * kind.itemsize
        length = stored if packed else size
        self.array_bytes += size
        if packed not in (0, 1) or spot + length > end:
            raise FbxError("The FBX file is damaged")
        if size > MAX_ARRAY_BYTES or self.array_bytes > MAX_TOTAL_ARRAY_BYTES:
            raise FbxError("The FBX file unpacks to more data than Nexus accepts")
        check_cancelled(self.cancel_event)
        raw = self.data[spot:spot + length]
        if packed:
            try:
                unpacker = zlib.decompressobj()
                raw = unpacker.decompress(raw, size) if size else b""
            except zlib.error as exc:
                raise FbxError("The FBX file is damaged") from exc
        if len(raw) != size:
            raise FbxError("The FBX file is damaged")
        return np.frombuffer(raw, dtype=kind), spot + length


_SPACE = re.compile(r"(?:[\s,]+|;[^\n]*)*")
_NAME = re.compile(r"([A-Za-z_][\w|]*)\s*:")
_WORD = re.compile(r'"([^"]*)"|([-+]?(?:\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?|(?:nan|inf)\b))'
                   r"|\*(\d+)\s*\{\s*(?:a\s*:)?([^}]*)\}|([A-Za-z]\w*)\b(?!\s*:)")


def _read_text(text: str, cancel_event, progress) -> Node:
    root = Node("")
    stack, spot, count = [root], 0, 0
    while True:
        spot = _SPACE.match(text, spot).end()
        if spot >= len(text):
            break
        if text[spot] == "}":
            if len(stack) == 1:
                raise FbxError("The FBX file has a bracket too many")
            stack.pop()
            spot += 1
            continue
        found = _NAME.match(text, spot)
        if found is None:
            raise FbxError(f"The FBX file cannot be read near line {text.count(chr(10), 0, spot) + 1}")
        count += 1
        if count > MAX_NODES:
            raise FbxError(f"The FBX file has more than {MAX_NODES:,} entries")
        if count % 2048 == 0:
            check_cancelled(cancel_event)
            report_progress(progress, spot, len(text), "Reading the FBX file")
        node = stack[-1].add(found[1])
        spot = found.end()
        while True:
            spot = _SPACE.match(text, spot).end()
            word = _WORD.match(text, spot)
            if word is None:
                break
            spot = word.end()
            string, number, size, listed, letter = word.groups()
            if string is not None:
                node.values.append(string.replace("&quot;", '"').replace("&cr;", "\r").replace("&lf;", "\n"))
            elif number is not None:
                node.values.append(int(number) if number.lstrip("+-").isdigit() else float(number))
            elif size is not None:
                node.values.append(_listed(listed, int(size)))
            else:
                node.values.append({"T": 1, "Y": 1, "F": 0, "N": 0}.get(letter, letter))
        if text.startswith("{", spot):
            if len(stack) > MAX_DEPTH:
                raise FbxError("The FBX file is nested too deeply")
            stack.append(node)
            spot += 1
    if len(stack) != 1:
        raise FbxError("The FBX file ends in the middle")
    return root


def _listed(text: str, count: int) -> np.ndarray:
    words = text.replace(",", " ").split()
    if len(words) != count:
        raise FbxError("The FBX file is damaged")
    try:
        return np.array(words, dtype=np.int64 if all(map(_whole, words[:64])) else np.float64)
    except (ValueError, OverflowError):
        try:
            return np.array(words, dtype=np.float64)
        except ValueError as exc:
            raise FbxError("The FBX file is damaged") from exc


def _whole(word: str) -> bool:
    return word.lstrip("+-").isdigit()


def read(data: bytes, *, cancel_event=None, progress=None) -> tuple[Node, int]:
    """Return the tree of an FBX file, binary or text, and its version (7400 is FBX 2014)."""
    if data.startswith(b"Kaydara FBX Binary"):
        if len(data) < 27 or not data.startswith(_MAGIC):
            raise FbxError("The FBX file is damaged")
        reader = _BinaryReader(data, cancel_event, progress)
        _check_version(reader.version)
        return reader.root(), reader.version
    if b"FBXHeaderExtension" not in data[:65536]:
        raise FbxError("This is not an FBX file")
    if len(data) > MAX_TEXT_BYTES:
        raise FbxError("Text FBX files can be at most 192 MiB. Export it again as binary FBX")
    text = _text(data)
    found = re.search(r"FBXVersion\s*:\s*(\d+)", text)
    version = int(found[1]) if found else 0
    _check_version(version)
    return _read_text(text, cancel_event, progress), version


def _check_version(version: int) -> None:
    if version < OLDEST_VERSION:
        raise FbxError(f"This FBX file has an old version ({version / 1000:g}). Open it in the program it came from, "
                       "or in the free Autodesk FBX Converter, and save it as FBX 2013 or newer")


def raw_content(node: Node | None) -> bytes:
    """The bytes of a picture stored in the file; text files hold them as base64."""
    if node is None:
        return b""
    if any(isinstance(value, bytes) for value in node.values):
        return b"".join(value for value in node.values if isinstance(value, bytes))
    try:
        return b"".join(base64.b64decode(value) for value in node.values if isinstance(value, str))
    except (binascii.Error, ValueError):
        return b""


def properties(node: Node | None) -> dict[str, list]:
    """The settings in a ``Properties70`` block, by name."""
    block = node.first("Properties70") if node is not None else None
    if block is None:
        return {}
    return {item.values[0]: item.values[4:] for item in block.children
            if item.name == "P" and len(item.values) > 4 and isinstance(item.values[0], str)}


def label(value) -> str:
    """The name of an object without its class: ``Box\\0\\1Model`` or ``Model::Box``."""
    if not isinstance(value, str):
        return ""
    if "\x00\x01" in value:
        return value.split("\x00\x01", 1)[0]
    return value.split("::", 1)[1] if "::" in value else value


# Writing -----------------------------------------------------------------------------------

def _packed_value(value) -> bytes:
    if isinstance(value, np.ndarray):
        kind = {"f8": "d", "f4": "f", "i4": "i", "i8": "l"}.get(value.dtype.str[1:])
        if kind is None:
            raise FbxError(f"FBX has no lists of {value.dtype}")
        raw = value.astype(_ARRAYS[kind], copy=False).tobytes()
        packed = zlib.compress(raw, 1) if len(raw) > 128 else raw
        encoded = len(raw) > 128 and len(packed) < len(raw)
        body = packed if encoded else raw
        return kind.encode() + struct.pack("<III", value.size, encoded, len(body)) + body
    if isinstance(value, bool):
        return b"C" + bytes((value,))
    if isinstance(value, Long):
        return b"L" + struct.pack("<q", value)
    if isinstance(value, (int, np.integer)):
        return b"I" + struct.pack("<i", value)
    if isinstance(value, (float, np.floating)):
        return b"D" + struct.pack("<d", value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return b"S" + struct.pack("<I", len(raw)) + raw
    if isinstance(value, bytes):
        return b"R" + struct.pack("<I", len(value)) + value
    raise FbxError(f"FBX cannot store {type(value).__name__}")


_EMPTY = b"\x00" * 13
_ALWAYS_OPEN = {"AnimationStack", "AnimationLayer"}  # Autodesk's reader skips these without an end mark


def _write_node(stream, node: Node, cancel_event) -> None:
    check_cancelled(cancel_event)
    start = stream.tell()
    name = node.name.encode("ascii")
    stream.write(_EMPTY + name)
    before = stream.tell()
    for value in node.values:
        stream.write(_packed_value(value))
    length = stream.tell() - before
    for child in node.children:
        _write_node(stream, child, cancel_event)
    if node.children or not node.values or node.name in _ALWAYS_OPEN:
        stream.write(_EMPTY)
    end = stream.tell()
    if end > 0xFFFFFFFF:
        raise FbxError("The model is too large for one FBX file")
    stream.seek(start)
    stream.write(struct.pack("<IIIB", end, len(node.values), length, len(name)))
    stream.seek(end)


def write(stream, sections: list[Node], creator: str, *, cancel_event=None) -> None:
    """Write a binary FBX file. ``sections`` are the parts after the header."""
    header = Node("FBXHeaderExtension")
    header.add("FBXHeaderVersion", 1003)
    header.add("FBXVersion", WRITTEN_VERSION)
    header.add("EncryptionType", 0)
    now, stamp = datetime.now(), header.add("CreationTimeStamp")
    stamp.add("Version", 1000)
    for name in ("Year", "Month", "Day", "Hour", "Minute", "Second"):
        stamp.add(name, getattr(now, name.lower()))
    stamp.add("Millisecond", now.microsecond // 1000)
    header.add("Creator", creator)
    stream.write(_MAGIC + struct.pack("<I", WRITTEN_VERSION))
    for node in (header, Node("FileId", _FILE_ID), Node("CreationTime", _CREATION_TIME), Node("Creator", creator),
                 *sections):
        _write_node(stream, node, cancel_event)
    stream.write(_EMPTY + _FOOT_ID + b"\x00" * 4)
    stream.write(b"\x00" * (16 - stream.tell() % 16))
    stream.write(struct.pack("<I", WRITTEN_VERSION) + b"\x00" * 120 + _FOOT_END)
