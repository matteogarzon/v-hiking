# V-Hiking

Search engine for hiking trails in Switzerland, built for the Information Retrieval course (USI, 2026-27).

It crawls trails from three websites, indexes them, and lets the user search, filter and browse them in a web interface, with automatic recommendations and results clustering.

**Team:** Alberto Ghignone, Matteo Garzon, Leonardo Longhi

## Sources

| Spider | Website | How it crawls | Trails |
|---|---|---|---|
| `komoot` | [komoot.com](https://www.komoot.com/guide/525/hiking-in-switzerland) | `CrawlSpider` from the "Hiking in Switzerland" guide; reads the schema.org JSON-LD of each tour page; keeps only tours located in Switzerland (breadcrumb) | ~280 |
| `switzerlandmobility` | [SchweizMobil](https://schweizmobil.ch/en/hiking-in-switzerland) | Public JSON route lists (national, regional, local routes) | ~350 |
| `ticino` | [ticino.ch](https://www.ticino.ch) | `SitemapSpider` on the public `tours.xml` sitemap; parses the English route pages (JSON-LD + details table); keeps only routes with a T1–T6 hiking grade | ~400 |

All spiders obey `robots.txt` and wait between requests (`DOWNLOAD_DELAY`, one request at a time per site).
Every trail is stored with the same fields: `url, source, name, start, via, end, difficulty (easy/medium/hard), fitness, length_km, elevation_gain_m, duration, stages, rating, description`.

## Installation

Requires [conda](https://docs.conda.io) (as described in the course slides). The conda environment replaces `venv`: it is already an isolated environment, so no extra virtual environment is needed.

```bash
git clone https://github.com/matteogarzon/v-hiking.git
cd v-hiking
conda create -n scrapyenv            # only the first time
conda activate scrapyenv
conda install -c conda-forge python=3.12 scrapy
pip install -r requirements.txt      # remaining dependencies (Flask)
```

## 1. Crawl the data

The data is not in the repository; the spiders create it in `data/<spider>.jsonl` (each run overwrites the previous file).

```bash
scrapy crawl switzerlandmobility   # a few seconds
scrapy crawl ticino                # a few minutes
scrapy crawl komoot                # slowest (large pages, 2 s delay)
```

`scrapy list` shows the available spiders.

## 2. Run the web app

```bash
python webapp/app.py
```

Then open <http://127.0.0.1:5000>. The app reads every `data/*.jsonl` file at startup and rebuilds the index automatically when the files change.

## Features

### Search (ranked retrieval)
The query and every trail (name, start, via, end, description) go through the same pipeline: tokenization → stopword removal → stemming (Porter step 1). Trails are represented as TF-IDF vectors (`log(1+tf) · idf`, L2-normalised) in an **inverted index**. A query is scored against the index term-at-a-time with score accumulators, and results are ranked by **cosine similarity** (vector space model).

### Results presentation and filtering
Results are shown in a **table** (name, route start → via → end, difficulty, length, ascent, duration, rating, source, short description), 50 per page.
They can be **filtered** by source, difficulty and length range (min/max km), and **sorted** by clicking any column header (or back by relevance).

### Automatic recommendation (complex feature)
Content-based recommender: for a trail, it suggests 5 similar trails.
- Text similarity: cosine between the TF-IDF vectors (computed through the inverted index).
- Attribute similarity: difficulty, length and ascent, normalised to [0, 1] (length and ascent on a log scale, because they range from 1 km walks to 600 km multi-day routes).
- Final score = 0.6 · text + 0.4 · attributes.

Each recommendation shows **why** it was suggested (shared keywords, same difficulty, similar length/ascent).
Recommendations appear automatically for the top search result, or for any trail via its **Similar** button.

### Results clustering (complex feature)
"Group by topic" groups all current results into topics with **K-means** on the TF-IDF vectors (spherical K-means: cosine similarity, deterministic farthest-first initialisation, so the same results always give the same topics).
Each topic is labelled with the top 3 terms of its centroid, can be **expanded/collapsed**, and topics are **sorted by number of results** (largest first).

## Project structure

```
v-hiking/
├── hiking/                  # Scrapy project
│   ├── items.py             # TrailItem: common fields + cleaning
│   ├── pipelines.py         # normalises difficulty to easy/medium/hard
│   ├── settings.py          # robots.txt, delays, output to data/
│   └── spiders/             # komoot.py, switzerlandmobility.py, ticino.py
├── webapp/
│   ├── app.py               # Flask app: search, filters, sorting, pagination
│   ├── recommender.py       # preprocessing, TF-IDF, inverted index, search, recommendations
│   ├── clustering.py        # K-means results clustering
│   └── templates/results.html
├── data/                    # crawled trails (created by the spiders, not in git)
├── requirements.txt
└── scrapy.cfg
```
