"""dice.py <table's text>: ordinary rooms that keep a name, by dice, for each rule"""
import sys, re, collections
rule, loud, askings = None, collections.Counter(), collections.Counter()
for line in open(sys.argv[1]):
    if line.startswith("## "): rule = line[3:].strip()
    if m := re.match(r"(\w+) \('room'.*? seed (\d+) .*kept (.*)", line):
        askings[rule, m[2]] += 1; loud[rule, m[2]] += m[3].strip() != "-"
for key in sorted(askings): print(*key, ":", loud[key], "of", askings[key])
