import json
import re
import scrapy
from scrapy.http import JsonRequest
from scrapy.loader import ItemLoader
from hiking.items import TrailItem

OA_DIFFICULTY = {
    1: "easy",
    2: "medium",
    3: "hard",
}

def strip_html(text):
    """Remove HTML tags from a string."""
    if not text:
        return ""
    return re.sub(r"<[^>]+>", " ", text).strip()

class TicinoSpider(scrapy.Spider):
    """Scrape hiking trails from ticino.ch, which uses Outdooractive's API."""
    name = "ticino"
    allowed_domains = ["ticino.ch", "api-oa.com"]

    custom_settings = {
        "ROBOTSTXT_OBEY": False,
        "DOWNLOAD_DELAY": 1.0,
    }

    search_url = "https://www.ticino.ch/.rest/outdooractive/hike/search"
    oa_contents_url = (
        "https://api-oa.com/api/v2/project/api-ticino/contents/{ids}/"
        "?jsapi=1&key=IARYWWDK-EMWGMZEA-4OSSNFUC&lang=en&display=verbose&format=json"
    )

    async def start(self):
        payload = {"lang": "en"}

        yield JsonRequest(
            url=self.search_url,
            data=payload,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Origin": "https://www.ticino.ch",
                "Referer": "https://www.ticino.ch/en/explore/excursions/hike/hike.html",
            },
            callback=self.parse_search,
        )

    def parse_search(self, response):
        """Parse the search results from ticino.ch and extract the IDs of the hiking trails."""
        data = json.loads(response.text)
        light_items = data.get("lightItems") or []

        base_by_id = {}
        ids = []
        for item in light_items:
            item_id = str(item.get("itemId") or "")
            if item_id:
                ids.append(item_id)
                base_by_id[item_id] = item

        # Split the IDs into chunks to avoid too long URLs.
        chunk_size = 25
        for i in range(0, len(ids), chunk_size):
            batch = ",".join(ids[i : i + chunk_size])
            yield scrapy.Request(
                url=self.oa_contents_url.format(ids=batch),
                callback=self.parse_oa_batch,
                cb_kwargs={"base_by_id": base_by_id},
            )

    def parse_oa_batch(self, response, base_by_id):
        """Parse a batch of hiking trail details from Outdooractive."""
        data = json.loads(response.text)
        contents = (data.get("answer") or {}).get("contents") or []

        for item in contents:
            item_id = str(item.get("id") or "")
            base = base_by_id.get(item_id) or {}
            tour = base.get("tourDetail") or {}

            # Extract the title and construct a slug for the public URL.
            title = item.get("title") or tour.get("title") or base.get("denomination") or ""
            slug = re.sub(r"[^a-zA-Z0-9À-ÿ]", "-", title).strip("-")
            public_url = f"https://www.ticino.ch/en/hike/details/{slug}/{item_id}.html"

            # Populate the loader with the extracted data.
            loader = ItemLoader(item=TrailItem(), response=response)
            loader.add_value("url", public_url)
            loader.add_value("source", self.name)
            loader.add_value("name", title)

            # Difficulty
            diff_num = (
                (item.get("ratingInfo") or {}).get("difficulty") or (tour.get("rating") or {}).get("difficulty")
            )
            if diff_num in OA_DIFFICULTY:
                loader.add_value("difficulty", OA_DIFFICULTY[diff_num])

            # Length in kilometers
            length_m = item.get("metrics" or {}).get("length") or tour.get("length")
            if length_m is not None:
                loader.add_value("length_km", round(float(length_m) / 1000, 2))

            # Elevation gain
            elevation = item.get("metrics" or {}).get("elevation") or tour.get("elevation") or {}
            if elevation.get("ascent") is not None:
                loader.add_value("elevation_gain_m", int(elevation["ascent"]))

            # Duration
            minutes = (item.get("metrics" or {}).get("duration" or {}).get("min") or tour.get("time") or {}).get("min")
            if minutes is not None:
                h, m = divmod(int(minutes), 60)
                loader.add_value("duration", f"{h}h{m:02d}")

            # Description
            texts = item.get("texts") or {}
            desc = strip_html(texts.get("long") or texts.get("short"))
            if desc:
                loader.add_value("description", desc)

            # Starting Point and Ending Point
            start_point = (item.get("texts") or {}).get("startingPoint")
            if start_point:
                loader.add_value("start", strip_html(start_point))

            end_point = (item.get("texts") or {}).get("destination")
            if end_point:
                loader.add_value("end", strip_html(end_point))

            # Fitness level (stamina)
            stamina_text = (item.get("ratingInfo") or {}).get("staminaInfo" or {}).get("texts" or {}).get("long")
            if stamina_text:
                loader.add_value("fitness", strip_html(stamina_text))

            yield loader.load_item()