"""Regroupement des voix : décide combien de personnes parlent vraiment.

La séparation automatique de base a tendance à voir une nouvelle personne dès que la
voix change un peu (émotion, distance au micro, bruit). Ici, on calcule une « empreinte
vocale » par passage de parole, puis on regroupe ces empreintes et on choisit le nombre
de personnes qui sépare le mieux les voix (score de silhouette), en préférant le plus
petit nombre en cas de doute. Les « personnes » qui ne parlent presque pas sont rattachées
à la voix la plus proche.
"""
from __future__ import annotations

import numpy as np

MAX_SPEAKERS = 8
MIN_SHARE = 0.03        # une voix qui parle moins de 3 % du temps est rattachée à la plus proche
MIN_SILHOUETTE = 0.15   # en dessous, une seule personne
FEWER_BONUS = 0.015     # préférence pour moins de personnes à score presque égal


def normalize(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def agglomerate(x: np.ndarray, max_k: int) -> dict[int, np.ndarray]:
    """Regroupement hiérarchique (lien moyen, distance cosinus).
    Renvoie, pour chaque nombre de groupes k (1..max_k), l'étiquette de chaque point."""
    n = len(x)
    dist = 1.0 - x @ x.T
    np.fill_diagonal(dist, np.inf)
    sizes = np.ones(n)
    alive = np.ones(n, dtype=bool)
    parent = np.arange(n)
    merges: list[tuple[int, int]] = []
    for _ in range(n - 1):
        masked = np.where(alive[:, None] & alive[None, :], dist, np.inf)
        i, j = np.unravel_index(np.argmin(masked), masked.shape)
        if i > j:
            i, j = j, i
        merges.append((i, j))
        # Lance-Williams (lien moyen)
        new = (sizes[i] * dist[i] + sizes[j] * dist[j]) / (sizes[i] + sizes[j])
        dist[i, :] = new
        dist[:, i] = new
        dist[i, i] = np.inf
        sizes[i] += sizes[j]
        alive[j] = False
        dist[j, :] = np.inf
        dist[:, j] = np.inf

    partitions: dict[int, np.ndarray] = {}
    owner = np.arange(n)
    clusters = n
    if clusters <= max_k:
        partitions[clusters] = _relabel(owner)
    for i, j in merges:
        owner[owner == j] = i
        clusters -= 1
        if clusters <= max_k:
            partitions[clusters] = _relabel(owner)
    return partitions


def _relabel(owner: np.ndarray) -> np.ndarray:
    _, labels = np.unique(owner, return_inverse=True)
    return labels


def silhouette(dist: np.ndarray, labels: np.ndarray, weights: np.ndarray) -> float:
    ks = np.unique(labels)
    if len(ks) < 2:
        return -1.0
    scores = np.zeros(len(labels))
    for idx in range(len(labels)):
        own = labels == labels[idx]
        own_w = weights * own
        own_w[idx] = 0
        if own_w.sum() == 0:
            scores[idx] = 0.0
            continue
        a = (dist[idx] * own_w).sum() / own_w.sum()
        b = min(
            (dist[idx] * weights * (labels == k)).sum() / (weights * (labels == k)).sum()
            for k in ks if k != labels[idx]
        )
        scores[idx] = (b - a) / max(a, b, 1e-9)
    return float((scores * weights).sum() / weights.sum())


def choose_speakers(embeddings: np.ndarray, durations: np.ndarray, forced: int = 0) -> np.ndarray:
    """Étiquette chaque passage de parole. `forced` > 0 impose le nombre de personnes."""
    x = normalize(embeddings)
    w = np.asarray(durations, dtype=np.float64)
    n = len(x)
    if n == 1:
        return np.zeros(1, dtype=int)
    max_k = min(MAX_SPEAKERS, n)
    partitions = agglomerate(x, min(n, max(max_k, forced + 6)))
    if forced:
        labels = _forced(x, w, partitions, min(forced, n))
    else:
        dist = np.clip(1.0 - x @ x.T, 0.0, 2.0)
        best_k, best_score = 1, MIN_SILHOUETTE
        for k in range(2, max_k + 1):
            if k >= n:
                break
            score = silhouette(dist, partitions[k], w) - FEWER_BONUS * (k - 2)
            if score > best_score:
                best_k, best_score = k, score
        labels = partitions[best_k]
        labels = absorb_small(x, w, labels)
    return labels


def _forced(x: np.ndarray, w: np.ndarray, partitions: dict[int, np.ndarray], k: int) -> np.ndarray:
    """Nombre de personnes imposé. Le simple découpage en k groupes isole souvent un passage
    atypique (rire, toux, voix lointaine) : on obtiendrait une « personne » de deux mots et
    tout le reste pour l'autre. On découpe donc plus finement, on rattache les voix qui ne
    parlent presque pas, puis on garde les k voix principales et on réaffecte chaque
    passage à la plus proche."""
    labels = partitions[k]
    for kk in range(k, max(partitions) + 1):
        if kk not in partitions:
            continue
        cand = absorb_small(x, w, partitions[kk])
        if len(np.unique(cand)) >= k:
            labels = cand
            break
    labels = labels.copy()
    while len(np.unique(labels)) > k:  # trop de groupes : la plus petite voix rejoint la plus proche
        ks = np.unique(labels)
        share = np.array([w[labels == q].sum() for q in ks])
        small = ks[int(np.argmin(share))]
        cents = {q: normalize((x[labels == q] * w[labels == q, None]).sum(0, keepdims=True))[0] for q in ks}
        target = max((q for q in ks if q != small), key=lambda q: float(cents[q] @ cents[small]))
        labels[labels == small] = target
    for _ in range(5):  # chaque passage va à la voix dont il est le plus proche
        ks = np.unique(labels)
        cents = np.vstack([normalize((x[labels == q] * w[labels == q, None]).sum(0, keepdims=True))[0] for q in ks])
        new = ks[np.argmax(x @ cents.T, axis=1)]
        if np.array_equal(new, labels) or len(np.unique(new)) < len(ks):
            break
        labels = new
    return _relabel(labels)


def absorb_small(x: np.ndarray, w: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """Rattache les voix qui parlent très peu à la voix la plus proche."""
    labels = labels.copy()
    while True:
        ks = np.unique(labels)
        if len(ks) <= 1:
            return _relabel(labels)
        share = np.array([w[labels == k].sum() for k in ks]) / w.sum()
        smallest = int(np.argmin(share))
        if share[smallest] >= MIN_SHARE:
            return _relabel(labels)
        cents = {k: normalize((x[labels == k] * w[labels == k, None]).sum(0, keepdims=True))[0] for k in ks}
        k_small = ks[smallest]
        target = max((k for k in ks if k != k_small), key=lambda k: float(cents[k] @ cents[k_small]))
        labels[labels == k_small] = target


def nearest(centroids: np.ndarray, embedding: np.ndarray) -> int:
    e = normalize(embedding[None, :])[0]
    return int(np.argmax(normalize(centroids) @ e))
