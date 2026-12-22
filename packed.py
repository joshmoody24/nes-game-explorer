"""
One column of many rows, compressed: F4's history (saves, tries, retirements, labels) takes a tenth of its SQLite rows'
size, since a column's neighbours are alike and rows aren't. Lossless; values are ints, or bytes, or strings, or None.
"""
import struct

import numpy as np
import zstandard as zstd

LEVEL = 3  # level 9 took half as long again for the same size
HEADER = struct.Struct("<ccBBIq")  # kind, integer type, stored as differences, holds None, values, the number standing for None
LENGTH = struct.Struct("<I")
NUMBERS, BYTES, TEXT = b"n", b"b", b"t"
TYPES = {b"1": np.int8, b"2": np.int16, b"4": np.int32, b"8": np.int64}


def pack(values):
    kind = next((type(v) for v in values if v is not None), int)
    return _pack_distinct(values, kind) if kind in (bytes, str) else pack_numbers(values)


def pack_numbers(values):
    """The numbers in the smallest integer type they or their differences fit, bytes of the same weight together."""
    nulls = [i for i, v in enumerate(values) if v is None]
    if nulls:
        lowest = min((v for v in values if v is not None), default=0)
        if lowest == np.iinfo(np.int64).min:
            raise OverflowError("no number is left to stand for None")
        values = [lowest - 1 if v is None else v for v in values]
    if len(values) and np.array(values).dtype.kind not in "ib":
        raise TypeError("a column of numbers holds something that isn't a whole number of 64 bits")
    numbers = np.array(values, np.int64)
    header = lambda type_, differences: HEADER.pack(NUMBERS, type_, differences, bool(nulls), len(numbers), numbers[nulls[0]] if nulls else 0)
    return min((header(type_, differences) + body for differences, candidate in enumerate((numbers, np.diff(numbers, prepend=0)))
                for type_, body in [_shuffled(candidate)]), key=len)


def _shuffled(numbers):
    low, high = (int(numbers.min()), int(numbers.max())) if len(numbers) else (0, 0)
    name, type_ = next((n, t) for n, t in TYPES.items() if np.iinfo(t).min <= low and high <= np.iinfo(t).max)
    return name, _compressed(numbers.astype(type_).view(np.uint8).reshape(len(numbers), np.dtype(type_).itemsize).T.tobytes())


def _pack_distinct(values, kind):
    """Each distinct value once, and which one each row holds."""
    codes = {}
    held = [None if v is None else codes.setdefault(v, len(codes)) for v in values]
    distinct = [v.encode() for v in codes] if kind is str else list(codes)
    parts = [pack_numbers(held), pack_numbers([len(v) for v in distinct]), _compressed(b"".join(distinct))]
    return (TEXT if kind is str else BYTES) + b"".join(LENGTH.pack(len(p)) + p for p in parts)


def unpack(blob):
    """The values, as a list."""
    if blob[:1] == NUMBERS:
        numbers, nulls = _numbers(blob)
        values = numbers.tolist()
        for i in np.flatnonzero(nulls).tolist():
            values[i] = None
        return values
    held, lengths, contents = _parts(blob)
    contents = zstd.decompress(contents)
    ends = np.cumsum(_numbers(lengths)[0]).tolist()
    distinct = [contents[a:b] for a, b in zip([0] + ends, ends)]
    if blob[:1] == TEXT:
        distinct = [v.decode() for v in distinct]
    return [None if code is None else distinct[code] for code in unpack(held)]


def unpack_numbers(blob, none):
    """A column of ints as an array, none standing for None."""
    numbers, nulls = _numbers(blob)
    return np.where(nulls, none, numbers)


def _numbers(blob):
    """(the numbers, which of them are None)."""
    kind, type_, differences, holds_none, count, null = HEADER.unpack_from(blob)
    assert kind == NUMBERS, f"a column of {kind}, read as numbers"
    shuffled = np.frombuffer(zstd.decompress(blob[HEADER.size:]), np.uint8)
    numbers = shuffled.reshape(np.dtype(TYPES[type_]).itemsize, count).T.copy().view(TYPES[type_]).reshape(count).astype(np.int64)
    if differences:
        numbers = np.cumsum(numbers)
    return numbers, (numbers == null) if holds_none else np.zeros(count, bool)


def _parts(blob):
    at, parts = 1, []
    while at < len(blob):
        size, = LENGTH.unpack_from(blob, at)
        parts.append(blob[at + LENGTH.size:at + LENGTH.size + size])
        at += LENGTH.size + size
    return parts


def _compressed(data):
    return zstd.ZstdCompressor(level=LEVEL).compress(data)
