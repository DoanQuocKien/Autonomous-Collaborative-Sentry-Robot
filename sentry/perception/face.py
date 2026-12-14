"""Face verification for Week 3 (HNHL)."""
from pathlib import Path
from collections import Counter
import math
import numpy as np

from sentry.config import load


def normalize_embedding(embedding):
    """Normalize a 512D face embedding to unit length."""
    vector = np.asarray(embedding, dtype=np.float32).reshape(-1)

    if vector.size != 512:
        raise ValueError("Face embedding must have 512 dimensions")

    if not np.all(np.isfinite(vector)):
        raise ValueError("Face embedding contains non-finite values")

    norm = np.linalg.norm(vector)
    if norm < 1e-12:
        raise ValueError("Face embedding cannot be zero")

    return vector / norm


class FaceVerifier:
    """Verify a face against all enrolled reference embeddings."""

    def __init__(self, whitelist=None, threshold=None):
        self.threshold = (
            float(load()["thresholds"]["whitelist_cosine"])
            if threshold is None else float(threshold)
        )

        if not -1.0 <= self.threshold <= 1.0:
            raise ValueError("Invalid cosine threshold")

        self.whitelist = {}

        for person_id, embeddings in (whitelist or {}).items():
            vectors = [normalize_embedding(e) for e in embeddings]
            if vectors:
                self.whitelist[person_id] = vectors

    def verify(self, embedding):
        query = normalize_embedding(embedding)

        best_id = None
        best_score = -1.0

        for person_id, references in self.whitelist.items():
            for reference in references:
                score = float(np.dot(query, reference))

                if score > best_score:
                    best_score = score
                    best_id = person_id

        if best_id is None:
            return None, None, False

        authorized = best_score >= self.threshold

        return (
            best_id if authorized else None,
            best_score,
            authorized,
        )

    def person_scores(self, embedding):
        """{person: max cosine over that person's gallery} for one face."""
        query = normalize_embedding(embedding)
        return {pid: float(np.max(np.stack(refs) @ query)) for pid, refs in self.whitelist.items()}

    def verify_many(self, embeddings, minimum_votes):
        """Require a strict majority for the same enrolled identity."""
        samples = list(embeddings)
        if (not samples or type(minimum_votes) is not int
                or not len(samples) / 2 < minimum_votes <= len(samples)):
            raise ValueError("a strict majority of nonempty face samples is required")
        results = [self.verify(sample) for sample in samples]
        votes = Counter(identity for identity, _, accepted in results if accepted)
        winners = [identity for identity, count in votes.items() if count >= minimum_votes]
        identity = winners[0] if winners else None
        scores = [score for _, score, _ in results if score is not None]
        return identity, max(scores, default=-1.0), identity is not None


def face_threshold(model="buffalo_s", synthetic=False, cfg=None):
    """Cosine threshold for a (model, enrolment) pair: 0.38 was measured on buffalo_s with 5 real crops only."""
    t = (cfg or load())["thresholds"]
    if model == "adaface_ir50":
        return float(t["whitelist_cosine_ir50"])
    return float(t["whitelist_cosine_mbf_aug" if synthetic else "whitelist_cosine"])


class EntryDecider:
    """One decision per entry from the first n detected faces (agent F 2026-12-14): per enrolled person the mean of the topk best
    frame scores (frame score = max cosine over that person's gallery). Faces after the n-th are ignored: a max over a long walk-in
    accepted an impostor entry offline."""

    def __init__(self, n=6, topk=3):
        if type(n) is not int or type(topk) is not int or not 1 <= topk <= n:
            raise ValueError("integers with 1 <= topk <= n required")
        self.n, self.topk, self.frames = n, topk, []

    @property
    def full(self):
        return len(self.frames) >= self.n

    def add(self, person_scores):
        """person_scores: {person: best cosine} of one face (FaceVerifier.person_scores). True once n faces are in."""
        if not self.full:
            self.frames.append(dict(person_scores))
        return self.full

    def scores(self):
        people = {p for f in self.frames for p in f}
        return {p: float(np.mean(sorted(f[p] for f in self.frames if p in f)[-self.topk:])) for p in people}

    def result(self, threshold):
        """(identity or None, best top-k mean score, accepted); (None, -1.0, False) without evidence."""
        agg = self.scores()
        if not agg:
            return None, -1.0, False
        best = max(agg, key=agg.get)
        ok = agg[best] >= threshold
        return (best if ok else None), agg[best], ok


def face_yaw_ratio(kps):
    """Nose offset from the eye midpoint, in eye distances; None if unavailable."""
    if kps is None:
        return None
    points = np.asarray(kps, dtype=float)
    if points.shape != (5, 2) or not np.isfinite(points).all():
        return None
    left, right, nose = points[:3, 0]
    distance = abs(right - left)
    return None if distance < 1e-6 else float((nose - (left + right) / 2) / distance)


def face_sharpness(image, box):
    """Variance of a 112x112 grayscale face crop, shared by live and D2."""
    import cv2
    if len(box) != 4 or not all(math.isfinite(v) for v in box):
        raise ValueError("finite face box required")
    x1, y1, x2, y2 = map(int, box)
    h, w = image.shape[:2]
    crop = image[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
    if crop.size == 0:
        return 0.0
    gray = cv2.cvtColor(cv2.resize(crop, (112, 112)), cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())
class InsightFaceEncoder:
    """Detect faces and extract normalized 512D embeddings."""

    def __init__(self, app=None, device="cuda", model_root=None, model=None):
        if app is None:
            if model is None:
                from sentry.config import load
                model = load()["face"]["model"]
            if device not in ("cuda", "cpu"):
                raise ValueError("device must be cuda or cpu")

            import torch  # Load CUDA libraries before ONNX Runtime on Windows.
            from insightface.app import FaceAnalysis

            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if device == "cuda"
                else ["CPUExecutionProvider"]
            )

            app = FaceAnalysis(
                name=model,
                **({"root": str(model_root)} if model_root is not None else {}),
                allowed_modules=["detection", "recognition"],
                providers=providers,
            )

            app.prepare(
                ctx_id=0 if device == "cuda" else -1,
                det_size=(640, 640),
            )

            if device == "cuda":
                for name in ("detection", "recognition"):
                    session = app.models[name].session
                    if session.get_providers()[0] != "CUDAExecutionProvider":
                        raise RuntimeError(
                            f"{name} is not using CUDAExecutionProvider"
                        )

        self.app = app

    def embed_aligned(self, crops, flip=False):
        """(N, 512) unit embeddings of aligned 112x112 BGR crops (enrolment variants)."""
        rec = self.app.models["recognition"]
        e = np.stack([normalize_embedding(v) for v in rec.get_feat(list(crops))])
        if flip:
            f = np.stack([normalize_embedding(v) for v in rec.get_feat([c[:, ::-1].copy() for c in crops])])
            e = np.stack([normalize_embedding(v) for v in e + f])
        return e

    def extract(self, image_bgr):
        """Return face boxes, confidence scores and 512D embeddings."""
        if (
            not isinstance(image_bgr, np.ndarray)
            or image_bgr.ndim != 3
            or image_bgr.shape[2] != 3
            or image_bgr.dtype != np.uint8
        ):
            raise ValueError("Expected uint8 BGR image with shape HxWx3")

        results = []

        for face in self.app.get(image_bgr):
            if getattr(face, "embedding", None) is None:
                raise RuntimeError("Face recognition embedding is missing")

            results.append({
                "bbox": tuple(float(v) for v in face.bbox),
                "confidence": float(face.det_score),
                "kps": None if getattr(face, "kps", None) is None else np.asarray(face.kps, dtype=float),
                "embedding": normalize_embedding(face.embedding),
            })

        return results
class AdaFaceEncoder:
    """AdaFace IR50 embeddings (flip TTA) on the faces the buffalo_s detector finds and aligns. Same extract() contract as
    InsightFaceEncoder; a face without landmarks is dropped (it cannot be aligned)."""
    model_name = "adaface_ir50"

    def __init__(self, base):
        from tools.ident_models import load  # laptop-side loader, weights under data/public/models
        self.base, self.app = base, base.app
        self._embed = load("adaface_ir50")

    def embed_aligned(self, crops, flip=False):
        return self._embed(list(crops), flip=flip)

    def extract(self, image_bgr):
        from insightface.utils.face_align import norm_crop
        faces = [f for f in self.base.extract(image_bgr) if f["kps"] is not None]
        if faces:
            e = self.embed_aligned([norm_crop(image_bgr, f["kps"]) for f in faces], flip=True)
            for f, v in zip(faces, e):
                f["embedding"] = normalize_embedding(v)
        return faces


def make_face_encoder(model="buffalo_s", **kw):
    """(encoder, effective model name). adaface_ir50 needs its weights; otherwise print why and fall back to buffalo_s
    (the caller must then use buffalo_s thresholds and a buffalo_s whitelist)."""
    base = InsightFaceEncoder(model="buffalo_s", **kw)
    if model == "buffalo_s":
        return base, model
    if model != "adaface_ir50":
        raise ValueError("face model must be buffalo_s or adaface_ir50")
    try:
        return AdaFaceEncoder(base), model
    except Exception as exc:  # missing weights, no CUDA, torch import: never leave the door without a face model
        print("WARNING: adaface_ir50 unavailable (%s: %s); FALLING BACK to buffalo_s" % (type(exc).__name__, str(exc)[:120]), flush=True)
        return base, "buffalo_s"


def read_whitelist_meta(directory):
    """{'model', 'synthetic'} of a whitelist folder (_model.json); a folder without it is the legacy buffalo_s 5-crop kind."""
    import json
    path = Path(directory) / "_model.json"
    meta = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return dict(model=meta.get("model", "buffalo_s"), synthetic=bool(meta.get("synthetic", False)))


def write_whitelist_meta(directory, model, synthetic):
    """Record which embedder (and enrolment kind) a folder holds; refuse to mix with different vectors already there."""
    import json
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    want = dict(model=model, synthetic=bool(synthetic))
    if (folder / "_model.json").is_file() or any(folder.glob("*.npz")):
        if read_whitelist_meta(folder) != want:
            raise ValueError("%s holds %s enrolments; use a new --out-dir for %s" % (folder, read_whitelist_meta(folder), want))
    (folder / "_model.json").write_text(json.dumps(want), encoding="utf-8")


def load_whitelist(directory, *, many=False):
    """Load enrolled face embeddings without allowing pickle. many=True (synthetic enrolment, ~165 vectors per person)
    lifts the 3..5 limit; the default keeps the legacy check."""
    folder = Path(directory)

    if not folder.is_dir():
        raise FileNotFoundError(f"Whitelist directory not found: {folder}")

    whitelist = {}

    for path in sorted(folder.glob("*.npz")):
        with np.load(path, allow_pickle=False) as data:
            if set(data.files) != {"embeddings"}:
                raise ValueError(f"Invalid enrollment format: {path}")

            embeddings = data["embeddings"]

        if (
            embeddings.ndim != 2
            or embeddings.shape[1] != 512
            or not 3 <= embeddings.shape[0] <= (1000 if many else 5)
        ):
            raise ValueError(f"Invalid embedding shape: {path}")

        whitelist[path.stem] = [
            normalize_embedding(embedding)
            for embedding in embeddings
        ]

    if not whitelist:
        raise ValueError(f"No enrolled identities found in {folder}")

    return whitelist
