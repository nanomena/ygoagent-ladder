"""Read the decks recorded in a .yrp file, to compare them with the registered ones."""

import lzma
import struct

LIMIT = 16 * 1024 * 1024
FOLDER = 1000  # matches whose replays share a folder


def folder(match):
    """The name of the folder a match's replays are kept in."""
    return f"{match // FOLDER:04d}"


def decks(payload):
    """[(main, extra), (main, extra)] in engine seat order: the first is the player who went first."""
    if not 32 <= len(payload) <= LIMIT or payload[:4] not in (b"yrp1", b"yrp2"):
        raise ValueError("not a yrp file")
    flags, size = struct.unpack_from("<I", payload, 8)[0], struct.unpack_from("<I", payload, 16)[0]
    raw = payload[32 if payload[:4] == b"yrp1" else 80:]
    if flags & 1:
        if size > LIMIT:
            raise ValueError("replay is too large")
        prop = payload[24]
        lc, lp, pb = prop % 9, prop // 9 % 5, prop // 45
        dictionary = struct.unpack_from("<I", payload, 25)[0]
        if pb > 4 or lc + lp > 4 or not 4096 <= dictionary <= 64 * 1024 * 1024:
            raise ValueError("bad compression header")
        decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
            {"id": lzma.FILTER_LZMA1, "dict_size": dictionary, "lc": lc, "lp": lp, "pb": pb}])
        raw = decoder.decompress(raw, max_length=size)
        if len(raw) != size:
            raise ValueError("replay is cut short")
    if flags & 2:
        raise ValueError("tag duels are not supported")
    position = 40 * 2 + 16  # two names, then start LP, hand, draw and options

    def cards():
        nonlocal position
        count = struct.unpack_from("<I", raw, position)[0]
        if count > 200:
            raise ValueError("implausible deck size")
        found = struct.unpack_from(f"<{count}I", raw, position + 4)
        position += 4 + 4 * count
        return list(found)

    try:
        return [(cards(), cards()) for _ in range(2)]
    except struct.error as error:
        raise ValueError("replay is cut short") from error
