import json
from pathlib import Path

from flask import Flask, render_template, request

try:
    from webapp.recommender import TrailRecommender, to_number
    from webapp.clustering import cluster_results
except ImportError:
    from recommender import TrailRecommender, to_number
    from clustering import cluster_results

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SORTABLE = ["name", "source", "difficulty", "length_km", "elevation_gain_m", "rating"]
NUMERIC = {"length_km", "elevation_gain_m", "rating"}
PER_PAGE = 50

app = Flask(__name__)
_CACHE = {"sig": None, "trails": [], "recommender": None}

def get_data():
    """Load data/*.jsonl and build the recommender, cached by file mtimes."""
    paths = sorted(DATA_DIR.glob("*.jsonl"))
    sig = tuple((str(p), p.stat().st_mtime_ns) for p in paths)
    if _CACHE["sig"] == sig and _CACHE["recommender"] is not None:
        return _CACHE["trails"], _CACHE["recommender"]

    trails = []
    for path in paths:
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    trails.append(json.loads(line))

    recommender = TrailRecommender(trails)
    _CACHE.update({"sig": sig, "trails": trails, "recommender": recommender})
    return trails, recommender

@app.route("/")
def index(): 
    all_trails, recommender = get_data()
    trails = all_trails

    # read the filters from the URL (?q=...&source=...&difficulty=...)
    q = request.args.get("q", "").strip().lower()
    source = request.args.get("source", "")
    difficulty = request.args.get("difficulty", "")
    # type=float returns None for empty / invalid input
    min_len = request.args.get("min_len", type=float)
    max_len = request.args.get("max_len", type=float)
    sort = request.args.get("sort", "relevance" if q else "name")
    order = request.args.get("order", "asc")
    page = request.args.get("page", 1, type=int)
    similar = request.args.get("similar", "").strip()
    view = request.args.get("view", "table")
    if view not in ("table", "topics"):
        view = "table"

    # We could hard-code the values ["Komoot", "myswitzerland", ...] but this is more mantainable
    sources = sorted({t.get("source") for t in trails if t.get("source")})

    # ---- filter ----
    if q:
        # ranked retrieval: results come back ordered by TF-IDF cosine score
        trails = [all_trails[doc_id] for doc_id, _ in recommender.search(q)]
    if source:
        trails = [t for t in trails if t.get("source") == source]
    if difficulty:
        trails = [t for t in trails if t.get("difficulty") == difficulty]
    if min_len is not None or max_len is not None:
        # if bound is set -> exclude trails with no length
        def in_range(t):
            length = to_number(t.get("length_km"))
            if length is None:
                return False
            if min_len is not None and length < min_len:
                return False
            if max_len is not None and length > max_len:
                return False
            return True

        trails = [t for t in trails if in_range(t)]


    # ---- sort (missing values always go last) ----
    if sort == "relevance" and not q:
        sort = "name"  # nothing to rank without a query
    if sort != "relevance" and sort not in SORTABLE:
        sort = "name"  # fallback

    if sort != "relevance":  # "relevance" keeps the ranked order from search()
        def value(t):
            if sort in NUMERIC:
                return to_number(t.get(sort))
            return (t.get(sort) or "").lower() or None

        with_value = [t for t in trails if value(t) is not None]
        without = [t for t in trails if value(t) is None]
        with_value.sort(key=value, reverse=(order == "desc"))
        trails = with_value + without

    # ---- results clustering (all filtered results, not just one page) ----
    topics = cluster_results(trails, recommender) if view == "topics" else []

    # ---- paginate ----
    total = len(trails)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(max(page, 1), pages)
    page_trails = trails[(page - 1) * PER_PAGE : page * PER_PAGE]

    # ---- automatic recommendations (Content-Based Filtering) ----
    recommendations = []
    rec_anchor = None
    has_query = bool(q or source or difficulty or min_len is not None or max_len is not None)

    if similar and similar in recommender.url_to_idx:
        rec_anchor = all_trails[recommender.url_to_idx[similar]]
        recommendations = recommender.recommend(similar, top_k=5)
    elif has_query and trails:
        rec_anchor = page_trails[0]
        visible_urls = {t.get("url") for t in page_trails if t.get("url")}
        recommendations = recommender.recommend(
            rec_anchor.get("url"), exclude_urls=visible_urls, top_k=5
        )
        if not recommendations:
            recommendations = recommender.recommend(rec_anchor.get("url"), top_k=5)

    return render_template(
        "results.html",
        trails=page_trails, total=total, page=page, pages=pages,
        sources=sources, q=q, source=source, difficulty=difficulty,
        min_len=min_len, max_len=max_len,
        sort=sort, order=order, similar=similar,
        rec_anchor=rec_anchor, recommendations=recommendations,
        view=view, topics=topics,
    )

if __name__ == "__main__":
    app.run(debug=True)