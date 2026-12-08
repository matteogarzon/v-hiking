import math
import re
from collections import Counter, defaultdict

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "has", "have", "in", "into", "is", "it", "its", "of", "on", "or", "out",
    "over", "the", "this", "to", "up", "via", "with", "you", "your",
}

DIFFICULTY_SCORE = {"easy": 1.0, "medium": 2.0, "hard": 3.0}
TEXT_FIELDS = ("name", "start", "via", "end", "description")
TOKEN_RE = re.compile(r"[a-zA-ZÀ-ÿ0-9]{2,}")
VOWEL_RE = re.compile(r"[aeiouy]")


def to_number(value):
    """Convert a numeric or string value to float, or None if invalid."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def stem(word):
    """Lightweight Porter-style Step 1 stemmer (plurals, -ed, -ing, -ies)."""
    if len(word) <= 3:
        return word
    # Step 1a: plurals
    if word.endswith("sses"):
        word = word[:-2]
    elif word.endswith(("ies", "ied")) and len(word) > 4:
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("us", "ss")):
        word = word[:-1]
    # Step 1b: -eed, -ed, -ing
    if word.endswith("eed"):
        if len(word) > 4:
            word = word[:-1]
    elif word.endswith("ed") and VOWEL_RE.search(word[:-2]):
        word = word[:-2]
    elif word.endswith("ing") and VOWEL_RE.search(word[:-3]):
        word = word[:-3]
    return word


def preprocess(text):
    """IR text pipeline: Tokenization -> Stopword removal -> Stemming."""
    tokens = TOKEN_RE.findall((text or "").lower())
    return [stem(tok) for tok in tokens if tok not in STOPWORDS]


class TrailRecommender:
    """Content-Based recommender using VSM (TF-IDF + Cosine) and an Inverted Index."""

    def __init__(self, trails):
        self.trails = trails
        self.n_docs = len(trails)
        self.url_to_idx = {
            t.get("url"): i for i, t in enumerate(trails) if t.get("url")
        }

        # --- Offline Indexing: Tokenize -> TF -> IDF -> Inverted Index ---
        doc_tfs = []
        df = Counter()
        self.surface_forms = defaultdict(Counter)  # stem -> original words, to show readable keywords
        for t in trails:
            text = " ".join(str(t.get(k) or "") for k in TEXT_FIELDS)
            for tok in TOKEN_RE.findall(text.lower()):
                if tok not in STOPWORDS:
                    self.surface_forms[stem(tok)][tok] += 1
            counts = Counter(preprocess(text))
            doc_tfs.append(counts)
            df.update(counts.keys())

        self.idf = {
            term: math.log((self.n_docs + 1) / freq)
            for term, freq in df.items()
        }

        self.tfidf_vecs = []
        self.inverted_index = defaultdict(list)  # term -> [(doc_id, l2_tfidf_weight)]
        for doc_id, counts in enumerate(doc_tfs):
            vec = {
                term: math.log(1.0 + tf) * self.idf[term]
                for term, tf in counts.items()
            }
            norm = math.sqrt(sum(w * w for w in vec.values()))
            if norm > 0:
                vec = {term: w / norm for term, w in vec.items()}
            self.tfidf_vecs.append(vec)
            for term, weight in vec.items():
                self.inverted_index[term].append((doc_id, weight))

        # --- Normalized structured attributes (difficulty, length_km, elevation_gain_m) ---
        raw_attrs = [self._extract_attrs(t) for t in trails]
        self.attr_ranges = self._compute_ranges(raw_attrs)
        self.norm_attrs = [self._normalize_attrs(a) for a in raw_attrs]

    @staticmethod
    def _extract_attrs(trail):
        """Structured attributes; length and ascent on a log scale, because their values span
        three orders of magnitude (1 km walks vs 600+ km multi-day routes) and min-max scaling
        on raw values would make all ordinary hikes look identical."""
        diff = DIFFICULTY_SCORE.get((trail.get("difficulty") or "").lower())
        length = to_number(trail.get("length_km"))
        ascent = to_number(trail.get("elevation_gain_m"))
        return (
            diff,
            math.log1p(length) if length is not None else None,
            math.log1p(ascent) if ascent is not None else None,
        )

    @staticmethod
    def _compute_ranges(raw_attrs):
        ranges = []
        for col in range(3):
            vals = [row[col] for row in raw_attrs if row[col] is not None]
            if vals:
                lo, hi = min(vals), max(vals)
                ranges.append((lo, hi - lo))
            else:
                ranges.append((0.0, 0.0))
        return ranges

    def _normalize_attrs(self, attrs):
        normed = []
        for val, (lo, span) in zip(attrs, self.attr_ranges):
            if val is None:
                normed.append(None)
            elif span > 0:
                normed.append((val - lo) / span)
            else:
                normed.append(0.5)
        return normed

    def _attr_similarity(self, i, j):
        a = self.norm_attrs[i]
        b = self.norm_attrs[j]
        sims = []
        for va, vb in zip(a, b):
            if va is not None and vb is not None:
                sims.append(1.0 - abs(va - vb))
        if not sims:
            return None
        return sum(sims) / len(sims)

    def _display(self, term):
        """Most frequent original word for a stem (e.g. "hik" -> "hiking")."""
        forms = self.surface_forms.get(term)
        return forms.most_common(1)[0][0] if forms else term

    def _build_reason(self, anchor, candidate, top_terms):
        parts = []
        if top_terms:
            parts.append("keywords: " + ", ".join(top_terms))
        if (
            anchor.get("difficulty")
            and anchor.get("difficulty") == candidate.get("difficulty")
        ):
            parts.append(f"same difficulty ({candidate['difficulty']})")
        len_a, len_b = to_number(anchor.get("length_km")), to_number(candidate.get("length_km"))
        if len_a is not None and len_b is not None and abs(len_a - len_b) <= max(3.0, 0.25 * len_a):
            parts.append(f"similar length ({len_b:g} km)")
        asc_a, asc_b = to_number(anchor.get("elevation_gain_m")), to_number(candidate.get("elevation_gain_m"))
        if asc_a is not None and asc_b is not None and abs(asc_a - asc_b) <= max(150.0, 0.25 * asc_a):
            parts.append(f"similar ascent ({int(asc_b)} m)")
        return " · ".join(parts) if parts else "similar trail profile"

    def recommend(self, target_url, exclude_urls=None, top_k=5):
        """Return top_k similar trails using the inverted index and score accumulators."""
        idx = self.url_to_idx.get(target_url)
        if idx is None:
            return []

        exclude = set(exclude_urls or ())
        exclude.add(target_url)
        anchor = self.trails[idx]

        # Online Scoring: traverse postings lists & update score accumulators
        text_accum = defaultdict(float)
        term_contribs = defaultdict(list)
        for term, wa in self.tfidf_vecs[idx].items():
            for doc_id, wb in self.inverted_index.get(term, ()):
                if self.trails[doc_id].get("url") in exclude:
                    continue
                contrib = wa * wb
                text_accum[doc_id] += contrib
                term_contribs[doc_id].append((contrib, term))

        # Candidate set: docs matching at least one term (or all non-excluded docs if sparse)
        candidates = text_accum.keys() if len(text_accum) >= top_k else (
            j for j, c in enumerate(self.trails) if c.get("url") not in exclude
        )

        scored = []
        for j in candidates:
            text_sim = text_accum.get(j, 0.0)
            attr_sim = self._attr_similarity(idx, j)

            if attr_sim is None:
                score = text_sim
            elif text_sim == 0.0:
                score = 0.4 * attr_sim
            else:
                score = 0.6 * text_sim + 0.4 * attr_sim

            if score > 0:
                contribs = sorted(term_contribs.get(j, ()), reverse=True)
                top_terms = [self._display(term) for _, term in contribs[:3]]
                scored.append((score, j, top_terms))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "trail": self.trails[j],
                "score": round(score, 3),
                "reason": self._build_reason(anchor, self.trails[j], top_terms),
            }
            for score, j, top_terms in scored[:top_k]
        ]

    def search(self, query):
        """Ranked retrieval for a free-text query: VSM with TF-IDF weights and cosine
        similarity, computed term-at-a-time over the inverted index (score accumulators).
        Returns [(doc_id, score)] sorted by decreasing score; docs with no query term are left out."""
        q_tf = Counter(preprocess(query))
        q_vec = {
            term: math.log(1.0 + tf) * self.idf[term]
            for term, tf in q_tf.items()
            if term in self.idf
        }
        norm = math.sqrt(sum(w * w for w in q_vec.values()))
        if norm == 0:
            return []

        accum = defaultdict(float)
        for term, wq in q_vec.items():
            for doc_id, wd in self.inverted_index.get(term, ()):
                accum[doc_id] += (wq / norm) * wd
        return sorted(accum.items(), key=lambda x: x[1], reverse=True)
