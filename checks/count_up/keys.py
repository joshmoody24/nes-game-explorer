"""keys.py <rows.jsonl>: the key bytes' moments, one line each"""
import json, sys
for l in open(sys.argv[1]):
    r = json.loads(l)
    if "today" in r: continue
    K = {"zebetites": (0x75B, 0x763), "mother brain": (0x99,), "kraid": (1035,), "ridley": (1035,)}.get(r["room"], ())
    for x in r["log"]:
        if x["k"][0] in K: print(r["room"], r["seed"], hex(x["k"][0]), "up" if x["k"][1] else "down", "at", x["at"], "way", x["way"], "ways", x["ways"], "best", x["best"], "values", x["values"][:5], round(x["frames"] / 1e6, 2))
