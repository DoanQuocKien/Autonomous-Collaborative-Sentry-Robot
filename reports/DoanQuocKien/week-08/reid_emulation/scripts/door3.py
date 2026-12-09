import sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
import eval_matrix_lib as L
from tools.evaluate_reid import read_manifest, retrieval_scores, evaluate_vectors
rows = read_manifest(REPO / 'data' / 'reid_existing_1127' / 'manifest.csv')
crops = [cv2.imread(str(r['_path'])) for r in rows]
def auc(g, i):
    g, i = np.asarray(g), np.asarray(i)
    return float(((g[:, None] > i[None]).mean() + 0.5 * (g[:, None] == i[None]).mean()))
print('crops', len(rows), 'median crop h', int(np.median([c.shape[0] for c in crops])))
for e, (arch, w) in L.ENC.items():
    try:
        v = L.embed(arch, w, crops)
    except Exception as ex:
        print('%-14s ERR %s' % (e, str(ex)[:60])); continue
    r = evaluate_vectors(rows, v, L.settings)
    cal, te = retrieval_scores(rows, v, 'calibration'), retrieval_scores(rows, v, 'test')
    t = r['test_at_frozen_threshold']; s = r['threshold_selected_on_calibration']
    print('%-14s cal r1 %.3f test r1 %.3f | AUC cal %.3f test %.3f | thr %.3f test TAR %.3f FAR %.3f | gen med %.2f imp med %.2f'
          % (e, r['calibration']['rank1'], r['test']['rank1'], auc(cal['genuine'], cal['impostor']), auc(te['genuine'], te['impostor']),
             s['threshold'], t['tar'], t['far'], np.median(te['genuine']), np.median(te['impostor'])))
