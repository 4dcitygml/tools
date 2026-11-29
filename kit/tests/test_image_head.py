# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the image reader on JPEG and PNG heads built here (no image library).

    <venv>/bin/python -m pytest -q -p no:cacheprovider
"""
from __future__ import annotations

import binascii
import os
import struct
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from shared import image_head as jq  # noqa: E402


def jpeg(quality: int, width: int, height: int, table=None, app: bytes = b"") -> bytes:
    """The head of a JPEG as an encoder writes it: tables in stored order, then the frame."""
    table = table or jq.scaled_table(quality)
    stored = bytes(table[index] for index in jq._ZIGZAG)
    chroma = bytes([99] * 64)
    dqt = b"\xff\xdb" + struct.pack(">H", 2 + 65 + 65) + b"\x00" + stored + b"\x01" + chroma
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 8 + 9, 8, height, width, 3) + bytes(9)
    extra = b"\xff\xe0" + struct.pack(">H", 2 + len(app)) + app if app else b""
    return b"\xff\xd8" + extra + dqt + sof + SCAN + b"\x00" * 16 + b"\xff\xd9"


SCAN = b"\xff\xda" + struct.pack(">HB", 2 + 1 + 6 + 3, 3) + bytes(6) + b"\x00\x3f\x00"      # a scan header of three components


def chunk(kind: bytes, data: bytes) -> bytes:
    """A part of a PNG as its format lays it down: length, kind, content, and the CRC of kind and content."""
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data))


def test_quality_and_size_are_read_from_the_head():
    for quality in (1, 25, 49, 50, 75, 80, 92, 95, 100):
        got = jq.describe(jpeg(quality, 640, 480, app=b"JFIF\x00" + bytes(9)))
        assert got == {"width": 640, "height": 480, "quality": quality, "exact": True}, got


def test_stored_order_is_the_zigzag_of_the_standard():
    assert jq._ZIGZAG[:10] == [0, 1, 8, 16, 9, 2, 3, 10, 17, 24] and sorted(jq._ZIGZAG) == list(range(64))
    assert jq.scaled_table(50)[:8] == (16, 11, 10, 16, 24, 40, 51, 61)


def test_a_table_of_another_encoder_is_not_exact():
    odd = tuple(value + 1 for value in jq.scaled_table(80))
    got = jq.describe(jpeg(0, 10, 10, table=odd))
    assert got["exact"] is False and 70 <= got["quality"] <= 80


def test_what_an_image_carries_besides_its_picture():
    plain = jpeg(80, 10, 10, app=b"JFIF\x00" + bytes(9))
    assert jq.extras(plain) == [] and jq.extras(jpeg(80, 10, 10)) == []    # as the editors write it
    part = lambda marker, data: bytes([0xFF, marker]) + struct.pack(">H", 2 + len(data)) + data   # noqa: E731
    for marker, data, name in ((0xE1, b"Exif\x00\x00", "Exif or XMP"), (0xFE, b"note", "a comment"), (0xED, b"IPTC", "IPTC"),
                               (0xE2, b"MPF\x00", "a colour profile or a second picture"), (0xEB, b"JUMBF", "a part of kind 0xEB")):
        assert jq.extras(plain[:2] + part(marker, data) + plain[2:]) == [name]            # whatever is not on the short list
        assert jq.describe(plain[:2] + part(marker, data) + plain[2:])["quality"] == 80   # and the picture is still read
    assert jq.extras(plain + b"Exif\x00\x00 after the end") == [jq.AFTER_THE_END]
    scan = plain.index(b"\xff\xda")
    assert jq.extras(plain[:-2] + part(0xFE, b"between two scans") + plain[scan:]) == ["a comment"]
    png = jq.PNG + chunk(b"IHDR", struct.pack(">II", 640, 480) + bytes(5))
    assert jq.extras(png + chunk(b"IDAT", b"x") + chunk(b"IEND", b"")) == []
    assert jq.describe(png + chunk(b"IEND", b"")) == {"width": 640, "height": 480, "quality": None, "exact": True}
    assert jq.extras(png + chunk(b"tEXt", b"Author\x00someone") + chunk(b"tIME", bytes(7)) + chunk(b"IEND", b"")) == ["a time stamp", "text"]
    assert jq.extras(png + chunk(b"prVt", b"x") + chunk(b"IEND", b"") + b"more") == ["a part of kind prVt", jq.AFTER_THE_END]


def test_a_part_a_picture_needs_holds_what_its_format_lays_down_and_no_more():
    jfif = b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00"
    plain = jpeg(80, 10, 10, app=jfif)
    part = lambda marker, data: bytes([0xFF, marker]) + struct.pack(">H", 2 + len(data)) + data   # noqa: E731
    with_part = lambda marker, data, before=b"\xff\xdb": plain[:plain.index(before)] + part(marker, data) + plain[plain.index(before):]   # noqa: E731
    huffman = lambda kind, values=12: bytes([kind]) + bytes([values]) + bytes(15) + bytes(values)   # noqa: E731
    assert jq.extras(plain) == []
    assert jq.extras(with_part(0xC4, huffman(0x00) + huffman(0x10, 162) + huffman(0x01) + huffman(0x11, 162))) == []      # as an encoder writes them
    assert jq.extras(with_part(0xDD, b"\x00\x08")) == []
    assert jq.extras(with_part(0xDB, b"\x12" + bytes(128))) == []            # a third table, of 16-bit values
    progressive = plain[:-2] + part(0xC4, huffman(0x10)) + SCAN + b"\x00" * 4 + b"\xff\xd9"      # new tables before a later scan
    assert jq.extras(progressive) == []
    anything = b"where, when and by whom " * 2000
    for changed, said in (
            (plain[:2] + part(0xE0, b"JFXX\x00\x10" + anything) + plain[2:], [jq.THUMBNAIL]),
            (jpeg(80, 10, 10, app=b"JFXX\x00\x10" + bytes(8)), [jq.THUMBNAIL]),
            (jpeg(80, 10, 10, app=jfif[:12] + b"\x01\x01" + bytes(3)), [jq.NOT_JFIF]),                       # with a thumbnail of one pixel
            (jpeg(80, 10, 10, app=jfif[:12] + b"\x01\x01"), [jq.NOT_JFIF]),
            (jpeg(80, 10, 10, app=b"Exif\x00\x00MM\x00*" + bytes(4)), [jq.NOT_JFIF]),                       # camera data under another part's name
            (jpeg(80, 10, 10, app=jfif + anything), [jq.NOT_JFIF]),
            (plain[:2] + part(0xE0, jfif) + plain[2:], [jq.SECOND_JFIF]),
            (with_part(0xDB, b"\x02" + bytes(64) + anything[:500]), ["a quantisation table that is not of the size its format lays down"]),
            (with_part(0xDB, b"\x02" + bytes(64) + b"\x02" + bytes(64)), ["a quantisation table that is not of the size its format lays down"]),
            (with_part(0xDB, b"\x05" + bytes(64)), ["a quantisation table that is not of the size its format lays down"]),
            (with_part(0xDB, b""), ["a quantisation table that is not of the size its format lays down"]),
            (with_part(0xC4, huffman(0x00) + anything), ["a Huffman table that is not of the size its format lays down"]),
            (with_part(0xC4, bytes([0x00]) + bytes([255] * 16) + bytes(255 * 16)), ["a Huffman table that is not of the size its format lays down"]),
            (with_part(0xDD, b"\x00\x08" + anything), ["a restart interval that is not of the size its format lays down"]),
            (plain.replace(SCAN, part(0xDA, SCAN[4:] + anything)), ["a scan header that is not of the size its format lays down"]),
            (with_part(0xC0, bytes(5) + b"\x03" + bytes(9) + anything, b"\xff\xda"), ["a frame header that is not of the size its format lays down", jq.SECOND_FRAME]),
            (with_part(0xC0, bytes(5) + b"\x03" + bytes(9), b"\xff\xda"), [jq.SECOND_FRAME]),
            (with_part(0xDB, b"\x00" + bytes(64)), [jq.TABLE_TWICE]),                                         # the picture's own comes after it
            (with_part(0xC4, huffman(0x00)) .replace(b"\xff\xdb", part(0xC4, huffman(0x00)) + b"\xff\xdb", 1), [jq.TABLE_TWICE]),
            (plain[:-2] + part(0xC4, huffman(0x10)) + b"\xff\xd9", [jq.TABLE_UNUSED]),
            (plain[:-2] + part(0xDB, b"\x03" + bytes(64)) + b"\xff\xd9", [jq.TABLE_UNUSED])):
        assert jq.extras(changed) == sorted(said), (said, jq.extras(changed))
    # the reviewer's case: two APP0 parts, 125 KB of anything
    assert jq.extras(plain[:2] + part(0xE0, (b"JFXX\x00\x10" + anything)[:65000]) + part(0xE0, b"Exif\x00\x00MM\x00*" + b"z" * 60000) + plain[2:]) \
        == sorted([jq.NOT_JFIF, jq.THUMBNAIL])

    head = lambda colour=2: chunk(b"IHDR", struct.pack(">IIBB", 640, 480, 8, colour) + bytes(3))   # noqa: E731
    png = lambda *parts, colour=2: jq.PNG + head(colour) + b"".join(parts) + chunk(b"IDAT", b"x") + chunk(b"IDAT", b"y") + chunk(b"IEND", b"")   # noqa: E731
    allowed = (chunk(b"gAMA", bytes(4)), chunk(b"cHRM", bytes(32)), chunk(b"sRGB", b"\x00"), chunk(b"pHYs", bytes(9)), chunk(b"sBIT", bytes(3)),
               chunk(b"bKGD", bytes(6)), chunk(b"tRNS", bytes(6)))
    assert jq.extras(png(*allowed)) == [] and jq.extras(png()) == []
    assert jq.extras(png(chunk(b"PLTE", bytes(768)), chunk(b"tRNS", bytes(256)), chunk(b"bKGD", b"\x00"), colour=3)) == []
    for kind, size in ((b"gAMA", 5), (b"gAMA", 3), (b"cHRM", 33), (b"sRGB", 2), (b"pHYs", 10), (b"sBIT", 5), (b"bKGD", 7), (b"tRNS", 7), (b"PLTE", 769),
                       (b"gAMA", 80000)):
        assert jq.extras(png(chunk(kind, anything[:size]))) == [f"a {kind.decode()} part that is not of the size its format lays down"], (kind, size)
    assert jq.extras(png(chunk(b"tRNS", bytes(257)), colour=3)) == ["a tRNS part that is not of the size its format lays down"]
    assert jq.extras(png(chunk(b"gAMA", bytes(4)), chunk(b"gAMA", bytes(4)))) == ["a second gAMA part"]
    assert jq.extras(jq.PNG + chunk(b"IHDR", struct.pack(">II", 640, 480) + bytes(5) + anything) + chunk(b"IEND", b"")) \
        == ["a IHDR part that is not of the size its format lays down"]
    assert jq.extras(jq.PNG + head() + chunk(b"IEND", anything[:40])) == ["a IEND part that is not of the size its format lays down"]


def test_a_png_part_whose_crc_is_not_its_own_is_more_than_the_picture():
    head = chunk(b"IHDR", struct.pack(">IIBB", 640, 480, 8, 2) + bytes(3))
    good = jq.PNG + head + chunk(b"IDAT", b"x") + chunk(b"IEND", b"")
    assert jq.extras(good) == []
    carried = chunk(b"IDAT", b"")[:-4] + b"Mr X"                    # four bytes of anything in place of the check value
    assert jq.extras(jq.PNG + head + carried * 3 + chunk(b"IDAT", b"x") + chunk(b"IEND", b"")) == [jq.BAD_CRC.format(part="a IDAT part")]
    assert jq.describe(good)["width"] == 640


def test_what_cannot_be_followed_to_its_end_is_not_judged():
    plain = jpeg(80, 10, 10)
    exif = plain[:2] + b"\xff\xe1" + struct.pack(">H", 8) + b"Exif\x00\x00" + plain[2:]
    for data in (b"", b"GIF89a", plain[:2] + b"\x00" + exif[2:],        # a stray byte before the camera's data
                 plain[:-2], plain[:20], jq.PNG + b"\x00\x00\x00\x0dIHDR"):
        try:
            jq.extras(data)
        except ValueError:
            continue
        raise AssertionError(f"judged what cannot be read: {data[:12]!r}")
