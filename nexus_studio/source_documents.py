# SPDX-License-Identifier: GPL-2.0-or-later
"""Validated references to original files retained with `.nexus` projects."""

from __future__ import annotations

from dataclasses import dataclass
import re


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SOURCE_ASSET = re.compile(r"^source:([0-9a-f]{64})$")
MAX_SOURCE_DOCUMENT_BYTES = 512 * 1024 * 1024


@dataclass(frozen=True)
class SourceDocument:
    """Describes an embedded original import file; it does not imply conversion parity."""

    asset_id: str
    filename: str
    format: str
    sha256: str
    size: int

    def validate(self) -> None:
        match = _SOURCE_ASSET.fullmatch(self.asset_id) if isinstance(self.asset_id, str) else None
        if (not match or not isinstance(self.sha256, str) or match.group(1) != self.sha256
                or not _SHA256.fullmatch(self.sha256)):
            raise ValueError("Source document asset ID and SHA-256 do not agree")
        if (not isinstance(self.filename, str) or not self.filename or len(self.filename) > 512
                or self.filename in {".", ".."} or "/" in self.filename or "\\" in self.filename
                or any(ord(char) < 32 for char in self.filename)):
            raise ValueError("Source document filename is invalid")
        if (not isinstance(self.format, str) or not re.fullmatch(r"\.[a-z0-9]{1,12}", self.format)):
            raise ValueError("Source document format must be a lowercase file extension")
        if type(self.size) is not int or not 0 < self.size <= MAX_SOURCE_DOCUMENT_BYTES:
            raise ValueError("Source document is empty or exceeds the 512 MiB preservation limit")

    def to_dict(self) -> dict[str, str | int]:
        self.validate()
        return {
            "asset_id": self.asset_id,
            "filename": self.filename,
            "format": self.format,
            "sha256": self.sha256,
            "size": self.size,
        }

    @classmethod
    def from_dict(cls, data: object) -> "SourceDocument":
        if not isinstance(data, dict) or set(data) != {"asset_id", "filename", "format", "sha256", "size"}:
            raise ValueError("Source document record is malformed")
        result = cls(data["asset_id"], data["filename"], data["format"], data["sha256"], data["size"])
        result.validate()
        return result
