import numpy as np

from verbatim.speakers import choose_speakers


def make_voices(n_speakers, per_speaker=30, spread=0.55, dim=192, seed=0):
    """Voix simulées : un centre par personne + beaucoup de variations (micro, émotion)."""
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(n_speakers, dim))
    x, y = [], []
    for s in range(n_speakers):
        for _ in range(per_speaker):
            x.append(centers[s] + spread * np.linalg.norm(centers[s]) / np.sqrt(dim) * rng.normal(size=dim) * 1.0)
            y.append(s)
    durations = rng.uniform(1, 12, size=len(x))
    return np.array(x), np.array(y), durations


def purity(pred, truth):
    total = 0
    for k in np.unique(pred):
        total += np.bincount(truth[pred == k]).max()
    return total / len(truth)


def test_two_people_found_despite_variation():
    for seed in range(5):
        x, y, d = make_voices(2, spread=0.9, seed=seed)
        labels = choose_speakers(x, d)
        assert len(np.unique(labels)) == 2, seed
        assert purity(labels, y) > 0.95


def test_three_people():
    x, y, d = make_voices(3, spread=0.8, seed=3)
    labels = choose_speakers(x, d)
    assert len(np.unique(labels)) == 3 and purity(labels, y) > 0.95


def test_single_person():
    x, _, d = make_voices(1, spread=0.9, seed=1)
    assert len(np.unique(choose_speakers(x, d))) == 1


def test_tiny_voice_absorbed():
    x, y, d = make_voices(2, spread=0.8, seed=2)
    d[0] = 0.01  # un passage minuscule isolé ne crée pas une troisième personne
    labels = choose_speakers(x, d)
    assert len(np.unique(labels)) == 2


def test_forced_number():
    x, y, d = make_voices(2, spread=0.9, seed=4)
    assert len(np.unique(choose_speakers(x, d, forced=2))) == 2


def test_nombre_impose_ne_cree_pas_une_personne_de_deux_mots():
    import numpy as np

    from verbatim.speakers import choose_speakers

    rng = np.random.default_rng(5)
    a = rng.normal(0, 0.15, (40, 16)) + np.eye(16)[0]
    b = rng.normal(0, 0.15, (25, 16)) + 0.6 * np.eye(16)[0] + 0.8 * np.eye(16)[1]  # deux voix assez proches
    outlier = np.eye(16)[[7]] * 1.0           # un rire ou une toux, très différent
    x = np.vstack([a, b, outlier])
    d = np.r_[np.full(40, 4.0), np.full(25, 3.0), [0.6]]
    lab = choose_speakers(x, d, forced=2)
    assert len(set(lab[:40])) == 1 and len(set(lab[40:65])) == 1 and lab[0] != lab[40]
