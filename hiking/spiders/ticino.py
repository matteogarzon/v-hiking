import json
import re

from scrapy.loader import ItemLoader
from scrapy.spiders import SitemapSpider

from hiking.items import TrailItem


class TicinoSpider(SitemapSpider):
    """Hiking routes from ticino.ch, found through the public sitemap.

    1. tours.xml (linked from robots.txt) lists every route as an Italian URL.
    2. Each page links to its English version (<link rel="alternate" hreflang="en">);
       we parse the English page so the data matches the other sources.
    3. The data comes from the page's schema.org JSON-LD block and the
       Outdooractive details table (difficulty on the T1-T6 Swiss hiking scale).
    Only routes with a T-grade are kept: that is how hikes differ from bike routes.
    """

    name = "ticino"
    allowed_domains = ["www.ticino.ch"]
    sitemap_urls = ["https://www.ticino.ch/it/sitemaps/tours.xml"]
    sitemap_alternate_links = True
    sitemap_rules = [
        (r"/en/route/", "parse_tour"),          # English page listed directly in the sitemap
        (r"/it/itinerario/", "parse_italian"),  # otherwise: Italian page -> follow its English link
    ]

    def sitemap_filter(self, entries):
        """If the sitemap already lists the English alternate, request only that one."""
        for entry in entries:
            english = [a for a in entry.get("alternate", []) if "/en/route/" in a]
            yield {"loc": english[0]} if english else entry

    def parse_italian(self, response):
        """Italian page: jump to its English version."""
        english = response.xpath("//link[@rel='alternate'][@hreflang='en']/@href").get()
        if english:
            yield response.follow(english, callback=self.parse_tour)

    def parse_tour(self, response):
        """English route page: extract one record."""
        t_grade = response.css(".oax_specificDifficulty::text").re_first(r"T\d")
        if not t_grade:
            return  # no Swiss hiking grade -> bike route or other activity, skip

        ld = self.get_jsonld(response)
        features = {f.get("name"): f.get("value") for f in ld.get("amenityFeature", [])}
        action = ld.get("potentialAction") or {}
        distance_m = (action.get("distance") or {}).get("value")
        places = [p.get("name") for p in ld.get("containsPlace", []) if p.get("name")]

        loader = ItemLoader(item=TrailItem(), response=response)
        loader.add_value("url", response.url)
        loader.add_value("source", self.name)
        loader.add_value("name", ld.get("name") or response.css("h1::text").get())
        # Short teaser from the JSON-LD + the full text that follows the figures block
        long_text = response.xpath(
            "//div[contains(@class,'oax_marg_top_22')]"
            "[preceding-sibling::div[1][.//span[normalize-space()='Ascent']]]"
        ).xpath("normalize-space()").get()
        loader.add_value("description", [d for d in (ld.get("description"), long_text) if d])
        loader.add_value("difficulty", t_grade)              # T1..T6, mapped in the pipeline
        if distance_m is not None:
            loader.add_value("length_km", round(float(distance_m) / 1000, 2))
        if features.get("elevation_ascent") is not None:
            loader.add_value("elevation_gain_m", int(features["elevation_ascent"]))
        if features.get("duration") is not None:
            h, m = divmod(int(features["duration"]), 60)
            loader.add_value("duration", f"{h}h{m:02d}")
        # Start/end: names like "Alpe Foppa – Piano di Mora – Rivera" list the stops in order;
        # the JSON-LD place list is not always in route order, so use it only as a fallback.
        stops = [re.sub(r"\s*\([^)]*\)$", "", s).strip() for s in (ld.get("name") or "").split(" – ") if s.strip()]
        if len(stops) < 2:
            stops = places
        if stops:
            loader.add_value("start", stops[0])
            loader.add_value("end", stops[0] if features.get("Round trip") else stops[-1])
            loader.add_value("via", stops[1:-1])
        yield loader.load_item()

    @staticmethod
    def get_jsonld(response):
        """Return the page's schema.org JSON-LD object ({} if missing or invalid)."""
        for raw in response.xpath("//script[@type='application/ld+json']/text()").getall():
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and data.get("name"):
                return data
        return {}