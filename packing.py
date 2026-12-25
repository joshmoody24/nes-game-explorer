"""
Save states made small with zstd and a dictionary trained on save states: 21 KB raw, 0.6-0.9 KB packed (zlib, before: 7 KB), 25 us to pack
and 6 us to unpack (zlib: 200 and 60), and each one unpacks alone. A packed state names its dictionary in its zstd frame header; whoever packs or
unpacks says where dictionaries come from: the facts (states.py), or the tasks a worker is sent (explorers.worker). States from before
(zlib: older stores and checkpoints) still unpack.
"""
import threading
import zlib

import zstandard as zstd

LEVEL = 3  # level 6: a sixth smaller, half as long again to pack
MAGIC = b"\x28\xb5\x2f\xfd"


def dictionary_of(packed):
    """The number of the dictionary a state is packed with, 0: none."""
    return zstd.get_frame_parameters(packed).dict_id if packed[:4] == MAGIC else 0


class Packer:
    """Packs with one dictionary, given as bytes, or with none."""
    def __init__(self, dictionary=None):
        trained = zstd.ZstdCompressionDict(dictionary) if dictionary else None
        self.number = trained.dict_id() if trained else 0
        self._compressor = zstd.ZstdCompressor(level=LEVEL, dict_data=trained) if trained else zstd.ZstdCompressor(level=LEVEL)

    def pack(self, raw):
        """Copied: the compressor's result keeps its whole worst-case buffer (the raw state's ~21 KB for ~0.6 KB packed), so a chunk's
        unwritten states took most of the main process's memory per row."""
        return bytes(memoryview(self._compressor.compress(raw)))


class Decompressors(threading.local):
    """Each thread's own: one decompressor shared by the viewer's threads crashed it (zstd contexts aren't thread-safe)."""
    def __init__(self):
        self.by_dictionary = {0: zstd.ZstdDecompressor()}

    def unpack(self, packed, dictionary):
        """dictionary: its number -> its bytes, asked once in each thread."""
        if packed[:4] != MAGIC:
            return zlib.decompress(packed)
        number, mine = dictionary_of(packed), self.by_dictionary
        if number not in mine:
            mine[number] = zstd.ZstdDecompressor(dict_data=zstd.ZstdCompressionDict(dictionary(number)))
        return mine[number].decompress(packed)
