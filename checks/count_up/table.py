"""table.py <rows.jsonl ..>: what is named in each room, before and after the sieve (all its marks also named in a room of the same run that isn't next door)"""
import sys, json, collections, ast
KEY = {"zebetites": (0x75B, 0x763, 0x76B, 0x773, 0x77B), "mother brain": (0x99,), "kraid": (1035,), "ridley": (1035,)}
rows = [json.loads(line) for path in sys.argv[1:] for line in open(path)]
def near(a, b):
    if a == b: return True
    if a[0] != "(" or b[0] != "(": return {a, b} <= {"zebetites", "mother brain"}
    return all(abs(x - y) < 2 for x, y in zip(ast.literal_eval(a)[1:], ast.literal_eval(b)[1:]))
for old in (False, True):
    mine = [r for r in rows if r.get("today", False) == old]
    if not mine: continue
    print("\n## " + ("today's rule" if old else "the hop"))
    where = collections.defaultdict(set)
    for r in mine:
        for n in r["named"]:
            for m in n["marks"]: where[r["source"].replace("tourian", "or3"), r["seed"], tuple(m[1:])].add(r["room"])
    total = collections.Counter()
    for r in sorted(mine, key=lambda r: (r["room"][0] == "(", r["source"], r["room"], r["seed"])):
        own = [n for n in r["named"] if any(all(near(r["room"], o) for o in where[r["source"].replace("tourian", "or3"), r["seed"], tuple(m[1:])]) for m in n["marks"])]
        key = KEY.get(r["room"], ()); say = lambda ns: " ".join(sorted({("*" if n["byte"] in key else "") + hex(n["byte"]) + ("+" if n["rose"] else "-") + ("(" + ",".join(map(str, sorted({m[0] for m in n["marks"]})[:4])) + ")" if not old else "") for n in ns})) or "-"
        total[r["room"][0] == "(", "loud"] += bool(own); total[r["room"][0] == "(", "rooms"] += 1; total[r["room"][0] == "(", "names"] += len({n["byte"] for n in own}); 
        print(f"{r['source']} {r['room']} seed {r['seed']} ({r['frames'] / 1e6:.1f}M, {r['seconds']}s, key moments {r.get('key_moments', '-')}): raw {len(r['named'])}; kept {say(own)}"[:420])
    print("ordinary rooms with a name:", total[True, "loud"], "of", total[True, "rooms"], "names", total[True, "names"])
