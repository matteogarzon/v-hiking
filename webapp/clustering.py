"""Results clustering: group the current search results into topics.

Algorithm (book ch. 14, "Text Clustering"): K-means on the TF-IDF document vectors
that the recommender already builds (lecture 3 VSM, lecture 5 preprocessing).
The vectors are L2-normalised, so the dot product is the cosine similarity and
each centroid is re-normalised after averaging ("spherical" K-means).

- Initialisation is deterministic (farthest-first), so the same results always give
  the same topics when the page is reloaded.
- Each topic is labelled with the 3 heaviest terms of its centroid.
- Topics are sorted by number of results, largest first (as the project asks).
"""

import math
from collections import defaultdict

try:
    from webapp.recommender import stem
except ImportError:
    from recommender import stem

# Words that say nothing about a topic: function words of the other languages used in
# trail names (it/fr/de/rm) and boilerplate of the source websites ("an easy 3.4-mile hike").
# They are removed from the vectors before clustering, so topics are not split by
# language or by website template.
NOISE_WORDS = {
    "di", "del", "della", "dei", "delle", "dell", "da", "al", "alla", "il", "la", "le", "lo", "per", "con", "tra", "sul",
    "de", "du", "des", "et", "en", "au", "aux", "sur", "les",
    "der", "die", "das", "dem", "den", "und", "im", "am", "zum", "zur", "von", "auf", "bei", "ob",
    "st", "sta", "san", "sankt",
    "hike", "hiking", "hikes", "trail", "trails", "route", "routes", "walk", "tour", "loop", "path",
    "mile", "miles", "km", "minute", "minutes", "hour", "hours", "moderate", "easy", "difficult",
    "embark", "typically", "takes", "complete", "start", "stage",
    "can", "will", "also", "may", "one", "two", "first", "along", "around", "about", "which", "there",
    "feet", "ft", "elevation", "gain", "meters", "metres",
}
NOISE_STEMS = {stem(w) for w in NOISE_WORDS}

MAX_TOPICS = 8
MAX_ITERATIONS = 15
LABEL_TERMS = 3


def _dot(vec, centroid):
    """Cosine similarity between a sparse unit vector and a sparse unit centroid."""
    return sum(w * centroid.get(t, 0.0) for t, w in vec.items())


def _normalise(vec):
    norm = math.sqrt(sum(w * w for w in vec.values()))
    return {t: w / norm for t, w in vec.items()} if norm > 0 else {}


def _mean(vectors):
    total = defaultdict(float)
    for vec in vectors:
        for t, w in vec.items():
            total[t] += w
    return _normalise(total)


def choose_k(n):
    """Rule of thumb k ~ sqrt(n/2), between 2 and MAX_TOPICS."""
    return max(2, min(MAX_TOPICS, round(math.sqrt(n / 2))))


def _initial_centroids(vectors, k):
    """Farthest-first: start from the most 'central' document, then repeatedly add the
    document that is least similar to all centroids chosen so far."""
    overall = _mean(vectors)
    first = max(range(len(vectors)), key=lambda i: _dot(vectors[i], overall))
    chosen = [first]
    best_sim = [_dot(v, vectors[first]) for v in vectors]
    while len(chosen) < k:
        nxt = min((i for i in range(len(vectors)) if i not in chosen), key=lambda i: best_sim[i])
        chosen.append(nxt)
        best_sim = [max(s, _dot(v, vectors[nxt])) for s, v in zip(best_sim, vectors)]
    return [dict(vectors[i]) for i in chosen]


def kmeans(vectors, k):
    """Return a cluster index (0..k-1) for each vector."""
    centroids = _initial_centroids(vectors, k)
    assignment = None
    for _ in range(MAX_ITERATIONS):
        # E-step: assign each document to its most similar centroid
        new_assignment = [max(range(k), key=lambda c: _dot(v, centroids[c])) for v in vectors]
        if new_assignment == assignment:
            break  # converged
        assignment = new_assignment
        # M-step: recompute each centroid as the (normalised) mean of its documents
        for c in range(k):
            members = [v for v, a in zip(vectors, assignment) if a == c]
            if members:
                centroids[c] = _mean(members)
    return assignment, centroids


def cluster_results(trails, recommender):
    """Group `trails` (the filtered search results) into topics.

    Returns a list of {"label": str, "trails": [...]} sorted by size (largest first),
    or [] when there are too few results to make clustering meaningful.
    """
    indexed = [(t, recommender.url_to_idx.get(t.get("url"))) for t in trails]
    cleaned = [
        (t, _normalise({term: w for term, w in recommender.tfidf_vecs[i].items() if term not in NOISE_STEMS}))
        if i is not None else (t, {})
        for t, i in indexed
    ]
    with_text = [(t, v) for t, v in cleaned if v]
    without_text = [t for t, v in cleaned if not v]
    if len(with_text) < 4:
        return []

    k = choose_k(len(with_text))
    vectors = [v for _, v in with_text]
    assignment, centroids = kmeans(vectors, k)

    topics = []
    for c in range(k):
        members = [t for (t, _), a in zip(with_text, assignment) if a == c]
        if not members:
            continue
        top_terms = sorted(centroids[c].items(), key=lambda tw: tw[1], reverse=True)[:LABEL_TERMS]
        label = ", ".join(recommender._display(term) for term, _ in top_terms)
        topics.append({"label": label, "trails": members})
    if without_text:
        topics.append({"label": "other (no description)", "trails": without_text})

    topics.sort(key=lambda topic: len(topic["trails"]), reverse=True)
    return topics
