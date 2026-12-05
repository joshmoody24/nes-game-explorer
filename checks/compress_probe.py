"""How small can save states get? A sample of gen9's live states (with their parents), several ways."""
import random, sqlite3, sys, zlib
import zstandard as zstd


def main():
    db = sqlite3.connect("file:runs/explorer.sqlite?mode=ro", uri=True)
    rows = db.execute("select s.row, s.parent, st.state from saves s join states st on st.run=s.run and st.row=s.row "
                      "where s.run=44 and s.parent is not null limit 200000").fetchall()
    by_row = {r: zlib.decompress(st) for r, _, st in random.Random(0).sample(rows, min(len(rows), 4000))}
    pairs = [(r, p) for r, p, _ in rows if r in by_row]
    parents = {}
    for r, p in pairs:
        got = db.execute("select state from states where run=44 and row=?", (p,)).fetchone()
        if got:
            parents[r] = zlib.decompress(got[0])
    raw = list(by_row.values())
    n = len(raw)
    print(f"{n} states, raw {sum(map(len, raw)) / n / 1e3:.1f} KB each")
    print(f"  zlib-1 (today):     {sum(len(zlib.compress(s, 1)) for s in raw) / n / 1e3:.2f} KB")
    print(f"  zlib-9:             {sum(len(zlib.compress(s, 9)) for s in raw) / n / 1e3:.2f} KB")
    for level in (3, 19):
        c = zstd.ZstdCompressor(level=level)
        print(f"  zstd-{level}:            {sum(len(c.compress(s)) for s in raw) / n / 1e3:.2f} KB")
    train = raw[: n // 2]
    d = zstd.train_dictionary(112_000, train)
    c = zstd.ZstdCompressor(level=19, dict_data=d)
    test = raw[n // 2:]
    print(f"  zstd-19 + dictionary (trained on half, tested on the other): {sum(len(c.compress(s)) for s in test) / len(test) / 1e3:.2f} KB")
    with_parent = [(by_row[r], parents[r]) for r, _ in pairs if r in parents]
    if with_parent:
        xor = [bytes(a ^ b for a, b in zip(s, p)) + s[len(p):] for s, p in with_parent]
        c3 = zstd.ZstdCompressor(level=3)
        print(f"  difference from parent (xor) + zstd-3, {len(xor)} pairs: {sum(len(c3.compress(x)) for x in xor) / len(xor) / 1e3:.2f} KB")
        same = sum(sum(a == b for a, b in zip(s, p)) / len(s) for s, p in with_parent) / len(with_parent)
        print(f"  share of bytes identical to the parent: {same:.1%}")


if __name__ == "__main__":
    main()
