"""Print markdown tables from face_bench.json / body_bench.json / enrol_bench.json (helper for ident_s.md)."""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
f = json.load(open(os.path.join(D, "face_bench.json")))
keys = [k for k in next(iter(f.values())) if not k.startswith("_")]
print("### Face TAR@FAR1%% (flip TTA) | acc plain in brackets\n\n| model | " + " | ".join(keys) + " |\n|" + "---|" * (len(keys) + 1))
for m, r in f.items():
    print("| %s | " % m + " | ".join("%.3f (%.3f)" % (r[k]["flip"]["tar@1%"], r[k]["plain"]["acc"]) for k in keys) + " |")
b = json.load(open(os.path.join(D, "body_bench.json")))
bk = [k for k in next(iter(b.values())) if not k.startswith("_")]
print("\n### Body rank-1 / mAP (flip)\n\n| model | " + " | ".join(bk) + " |\n|" + "---|" * (len(bk) + 1))
for m, r in b.items():
    print("| %s | " % m + " | ".join(("%.3f/%.3f" % tuple(r[k]["flip"])) if k in r else "-" for k in bk) + " |")
