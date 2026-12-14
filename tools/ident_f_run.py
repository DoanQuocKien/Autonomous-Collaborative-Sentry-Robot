"""Agent F: run the variant grid of ident_f_exp.py and write reports/.../ident_f/results_grid.json. PYTHONPATH=. python tools/ident_f_run.py"""
import json, time
from tools.ident_f_exp import *

S5 = [("s640", 0.5)]
V = []
def add(name, models, gal, fp=False, fg=False, pool="max", sn=False, chain=S5, fixed=None): V.append(dict(name=name, chain=chain, models=models, gal_kind=gal, flip_probe=fp, flip_gal=fg, pool=pool, snorm=sn, thr_fixed=fixed))
for m in ("mbf", "ir50", "r50"):
    add(m + "|E5", [m], "E5", fixed=0.38)
    add(m + "|E5 flip", [m], "E5", True, True)
for m in ("mbf", "ir50"):
    for g in ("E5+flip", "E5+photo", "E5+geom", "E5+aug", "E5_proto", "E5_mean", "E5_kmed"):
        add("%s|%s" % (m, g), [m], g, True if g != "E5+flip" else False, False)
    add(m + "|E5+aug top3", [m], "E5+aug", True, False, pool="top3")
    add(m + "|Eall_straight", [m], "Eall_straight", True, True); add(m + "|Eall", [m], "Eall", True, True)
    add(m + "|E5 snorm", [m], "E5", True, True, sn=True); add(m + "|E5+aug snorm", [m], "E5+aug", True, False, sn=True)
add("mbf+ir50|E5 flip", ["mbf", "ir50"], "E5", True, True); add("mbf+ir50|E5+aug", ["mbf", "ir50"], "E5+aug", True, False)
add("mbf+ir50|E5+photo", ["mbf", "ir50"], "E5+photo", True, False); add("mbf+ir50|E5+geom", ["mbf", "ir50"], "E5+geom", True, False)
add("mbf+ir50|E5 snorm", ["mbf", "ir50"], "E5", True, True, sn=True)
add("mbf+ir50+r50|E5 flip", ["mbf", "ir50", "r50"], "E5", True, True)
for nm, ch in (("+l640", S5 + [("l640", 0.5)]), ("+l640+up2", S5 + [("l640", 0.5), ("s640up2", 0.5)]), ("+lowthr", S5 + [("l640", 0.5), ("s640up2", 0.5), ("s640", 0.2)])):
    add("mbf|E5+aug det" + nm, ["mbf"], "E5+aug", True, False, chain=ch); add("ir50|E5+aug det" + nm, ["ir50"], "E5+aug", True, False, chain=ch)
res = []
for v in V:
    t = time.time(); r = run_variant(**v); res.append(r); f = r["frame_team"]; w = r["windows"]
    print("%-34s tau %.3f | frame HO TAR_all %.3f det %.3f FARteam %.4f FARpub %.5f | win max HO %.2f top3 %.2f qw %.2f sprt %.2f | %.0fs" % (
        v["name"], f["tau"], f["heldout_tar_all"]["rate"], f["heldout_tar_det"]["rate"], f["heldout_far_team"]["rate"], f["far_public"]["rate"],
        w["max"]["team"]["heldout_tar_win"]["rate"], w["top3"]["team"]["heldout_tar_win"]["rate"], w["qw"]["team"]["heldout_tar_win"]["rate"], w["sprt"]["team"]["heldout_tar_win"]["rate"], time.time() - t), flush=True)
json.dump(res, open(os.path.join(REP, "results_grid.json"), "w"), indent=1)
