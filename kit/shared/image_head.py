# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What an image file is, read from its structure: pixel size, JPEG quality,
and what it carries besides its picture. Standard library only; no pixel is decoded.

"Besides its picture" is everything that is not on a short list of the parts a picture
needs. A file whose structure cannot be followed to its end is not judged: it is
unreadable, and whoever asks has to turn it away.

Quality is the libjpeg (IJG) scale of the luminance quantization table: the value
whose scaled standard table is the file's table. An encoder with tables of its own
has no such value; then the nearest one is given and `exact` is False.

The rule for textures (design, 2026-11-26) is checked on the pull request, where the
replaced image is known: a replacement keeps the JPEG quality and the pixel size of
the image it replaces; a new texture is at most the city's quality (default 80) and
at most 2048 pixels on its long side. Size in bytes is not limited.
"""
from __future__ import annotations

import binascii
import struct


NEW_LONG_SIDE = 2048    # a new texture's pixels on its long side, at most
NEW_QUALITY = 80        # a new texture's quality, at most: the city's (no declaration entry names one yet)


_STANDARD_LUMINANCE = (     # ITU-T T.81 table K.1, row by row
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99)


def _zigzag() -> list:
    """Row-by-row index of each coefficient in the order a file stores them."""
    order = sorted(((r + c, r if (r + c) % 2 else c, r * 8 + c) for r in range(8) for c in range(8)))
    return [index for _, _, index in order]


_ZIGZAG = _zigzag()


def scaled_table(quality: int) -> tuple:
    """libjpeg's luminance table for a quality of 1 to 100, row by row."""
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    return tuple(min(255, max(1, (base * scale + 50) // 100)) for base in _STANDARD_LUMINANCE)


_TABLES = {quality: scaled_table(quality) for quality in range(1, 101)}


PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"
BEGINS = {".jpg": JPEG, ".jpeg": JPEG, ".png": PNG}      # by its name's ending, how an image file begins


def suffix(path: str) -> str:
    """The ending by which a path names an image, or "" for what is no image by its name."""
    return next((ending for ending in BEGINS if path.lower().endswith(ending)), "")


_JPEG_PICTURE = {0xE0, 0xDB, 0xC4, 0xC0, 0xC1, 0xC2, 0xDD, 0xDA}      # JFIF, tables, frame, restart interval, scan
_JPEG_NAMES = {0xE1: "Exif or XMP", 0xE2: "a colour profile or a second picture", 0xED: "IPTC", 0xFE: "a comment"}
_PNG_PICTURE = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"sBIT", b"bKGD", b"pHYs"}
_PNG_NAMES = {b"tEXt": "text", b"zTXt": "text", b"iTXt": "text", b"eXIf": "Exif", b"tIME": "a time stamp",
              b"iCCP": "a colour profile"}
AFTER_THE_END = "data after the end of the picture"
# A part a picture needs holds what its format lays down and no more: otherwise anything could travel in it.
# JPEG (ITU-T T.81, JFIF 1.02): the one JFIF header, without a thumbnail; tables, frame and scan header of their exact
# form (a quantisation table of 64 values, at most four in a part; a Huffman table of at most 256 values, at most
# eight; a frame and a scan of one to four components); a table given once before the picture's data that uses it,
# and none after the last. PNG: the sizes the standard defines, each part once (the picture's data, IDAT, may come
# in several).
_JFIF, _JFXX, JFIF_SIZE = b"JFIF\0", b"JFXX\0", 14
NOT_JFIF, THUMBNAIL, SECOND_JFIF = "an APP0 part that is not a plain JFIF header", "a JFXX part (a thumbnail)", "a second JFIF header"
_JPEG_PARTS = {0xDB: "a quantisation table", 0xC4: "a Huffman table", 0xC0: "a frame header", 0xC1: "a frame header",
               0xC2: "a frame header", 0xDD: "a restart interval", 0xDA: "a scan header"}
NOT_ITS_FORM = "{part} that is not of the size its format lays down"
SECOND_FRAME, TABLE_TWICE = "a second frame header", "a table given twice before the picture's data uses it"
TABLE_UNUSED = "a table after the picture's data, which nothing uses"
_PNG_EXACT = {b"IHDR": 13, b"IEND": 0, b"gAMA": 4, b"cHRM": 32, b"sRGB": 1, b"pHYs": 9}
_PNG_AT_MOST = {b"PLTE": 768, b"sBIT": 4, b"bKGD": 6}
_PNG_TRNS = {True: 256, False: 6}             # for a picture with a palette, and for any other
PNG_TWICE = "a second {kind} part"
BAD_CRC = "{part} whose CRC is not its own"          # four bytes a part that could hold anything


def _segments(data: bytes):
    """(marker, content) of every segment of a JPEG, from its start to its end, those
    between the scans of a progressive picture included; last (None, what follows the
    end) when anything does. ValueError when the structure cannot be followed."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    pos = 2
    while pos + 1 < len(data):
        if data[pos] != 0xFF:
            raise ValueError("broken JPEG segment")
        marker = data[pos + 1]
        if marker == 0xFF:                      # fill byte
            pos += 1
        elif marker == 0x01 or 0xD0 <= marker <= 0xD8:
            pos += 2
        elif marker == 0xD9:                    # end of image
            if data[pos + 2:]:
                yield None, data[pos + 2:]
            return
        else:
            length = struct.unpack(">H", data[pos + 2:pos + 4].ljust(2, b"\0"))[0]
            if length < 2 or pos + 2 + length > len(data):
                raise ValueError("broken JPEG segment")
            yield marker, data[pos + 4:pos + 2 + length]
            pos += 2 + length
            while marker == 0xDA:               # the picture's data runs to the next marker that is not part of it
                pos = data.find(b"\xff", pos)
                if pos < 0 or pos + 1 >= len(data):
                    raise ValueError("a JPEG without an end")
                if data[pos + 1] == 0x00 or 0xD0 <= data[pos + 1] <= 0xD7:
                    pos += 2
                else:
                    break
    raise ValueError("a JPEG without an end")


def _chunks(data: bytes):
    """(kind, content, whether its CRC is its own) of every chunk of a PNG; last (None, what
    follows the end, True) when anything does. ValueError when the structure cannot be followed."""
    pos = len(PNG)
    while pos + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        if pos + 12 + length > len(data):
            break
        body, crc = data[pos + 8:pos + 8 + length], data[pos + 8 + length:pos + 12 + length]
        yield kind, body, binascii.crc32(kind + body) == struct.unpack(">I", crc)[0]
        pos += 12 + length
        if kind == b"IEND":
            if data[pos:]:
                yield None, data[pos:], True
            return
    raise ValueError("a PNG without an end")


def read_head(data: bytes) -> dict:
    """{"width", "height", "table"} of a JPEG: the pixel size and the luminance table (row
    by row). ValueError when the bytes are not a JPEG with both."""
    out: dict = {}
    for marker, body in _segments(data):
        if marker == 0xDB:
            at = 0
            while at < len(body):
                wide, table_id = body[at] >> 4, body[at] & 15
                size = 128 if wide else 64
                raw = body[at + 1:at + 1 + size]
                if len(raw) != size:
                    raise ValueError("broken quantization table")
                values = struct.unpack(">64H" if wide else "64B", raw)
                if table_id == 0:
                    table = [0] * 64
                    for stored, index in enumerate(_ZIGZAG):
                        table[index] = values[stored]
                    out["table"] = tuple(table)
                at += 1 + size
        elif marker in (0xC0, 0xC1, 0xC2) and len(body) >= 5:
            out["height"], out["width"] = struct.unpack(">HH", body[1:5])
        if "table" in out and "width" in out:
            return out
    raise ValueError("no quantization table or no frame header")


def quality(table: tuple) -> "tuple[int, bool]":
    """(quality, exact) of a luminance table."""
    for value, known in _TABLES.items():
        if known == table:
            return value, True
    nearest = min(_TABLES, key=lambda q: sum(abs(a - b) for a, b in zip(_TABLES[q], table)))
    return nearest, False


def describe(data: bytes) -> dict:
    """{"width", "height", "quality", "exact"} of a JPEG or a PNG; a PNG has no quality (None)."""
    if data[:len(PNG)] == PNG:
        kind, body, _crc = next(_chunks(data))
        if kind != b"IHDR" or len(body) < 8:
            raise ValueError("a PNG without a header")
        width, height = struct.unpack(">II", body[:8])
        return {"width": width, "height": height, "quality": None, "exact": True}
    head = read_head(data)
    value, exact = quality(head["table"])
    return {"width": head["width"], "height": head["height"], "quality": value, "exact": exact}


def _tables(marker: int, body: bytes) -> "list | None":
    """The tables a quantisation or Huffman part gives, as [(kind, id)]; None when the part is
    not exactly tables of its format (so it holds nothing else)."""
    found, at = [], 0
    while at < len(body):
        high, low = body[at] >> 4, body[at] & 15
        size = 1 + (64 << high) if marker == 0xDB else 17 + sum(body[at + 1:at + 17])
        if high > 1 or low > 3 or (marker, body[at]) in found or at + size > len(body) or (marker == 0xC4 and size > 17 + 256):
            return None
        found.append((marker, body[at]))
        at += size
    return found or None


def _jpeg_extras(data: bytes) -> set:
    said, jfif, frames, pending = set(), 0, 0, set()       # pending: the tables given since the last scan
    for marker, body in _segments(data):
        if marker is None:
            said.add(AFTER_THE_END)
        elif marker not in _JPEG_PICTURE:
            said.add(_JPEG_NAMES.get(marker) or f"a part of kind 0x{marker:02X}")
        elif marker == 0xE0:
            if body[:5] == _JFIF and len(body) == JFIF_SIZE and body[12:14] == b"\0\0":      # thumbnail: 0 x 0
                jfif += 1
            else:
                said.add(THUMBNAIL if body[:5] == _JFXX else NOT_JFIF)
        elif marker in (0xDB, 0xC4):
            given = _tables(marker, body)
            if given is None:
                said.add(NOT_ITS_FORM.format(part=_JPEG_PARTS[marker]))
            elif pending & set(given):
                said.add(TABLE_TWICE)
            pending |= set(given or ())
        else:
            if marker == 0xDA:
                fits, pending = len(body) >= 1 and 1 <= body[0] <= 4 and len(body) == 4 + 2 * body[0], set()
            elif marker == 0xDD:
                fits = len(body) == 2
            else:
                frames, fits = frames + 1, len(body) >= 6 and 1 <= body[5] <= 4 and len(body) == 6 + 3 * body[5]
            if not fits:
                said.add(NOT_ITS_FORM.format(part=_JPEG_PARTS[marker]))
    return said | {word for word, so in ((SECOND_JFIF, jfif > 1), (SECOND_FRAME, frames > 1), (TABLE_UNUSED, pending)) if so}


def _png_extras(data: bytes) -> set:
    said, seen, palette = set(), set(), False
    for kind, body, own_crc in _chunks(data):
        if kind is None:
            said.add(AFTER_THE_END)
            continue
        name = kind.decode("ascii", "replace")
        if not own_crc:
            said.add(BAD_CRC.format(part=f"a {name} part"))
        if kind not in _PNG_PICTURE:
            said.add(_PNG_NAMES.get(kind) or f"a part of kind {name}")
            continue
        if kind == b"IHDR" and len(body) == _PNG_EXACT[kind]:
            palette = body[9] == 3
        most = _PNG_TRNS[palette] if kind == b"tRNS" else _PNG_AT_MOST.get(kind, len(body))
        if len(body) > most or len(body) != _PNG_EXACT.get(kind, len(body)):
            said.add(NOT_ITS_FORM.format(part=f"a {name} part"))
        if kind in seen and kind != b"IDAT":
            said.add(PNG_TWICE.format(kind=name))
        seen.add(kind)
    return said


def extras(data: bytes) -> list:
    """What an image file carries besides its picture, by name: every part that is not one
    a picture needs, anything after the picture's end, and a part a picture needs that is
    not of its format's form or size (a thumbnail, a table too many or too large, a PNG part whose CRC is not its own): a camera
    or a program writes there where, when, with what and by whom, and anything else can be
    put there. [] for a file as the editors write it. ValueError when the bytes are neither
    a JPEG nor a PNG, or cannot be followed to the end.

    The limit: what stands inside a part of the right form is not looked into. The picture's
    own data is not decoded, so bytes put after it and before the end mark of a JPEG, in a
    scan that draws nothing, or behind the compressed data of a PNG, are not found; nor is a
    little hidden in the values of a table or a header."""
    return sorted(_png_extras(data) if data[:len(PNG)] == PNG else _jpeg_extras(data))
