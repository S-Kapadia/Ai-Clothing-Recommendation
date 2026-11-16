"""Crawl a Shopify store's /products.json endpoint to data/raw/<brand>/.

Usage: python -m pipeline.crawl.run --brand <slug> [--base-url URL]
"""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import requests

from pipeline.crawl.brands import load_brand_base_url
from pipeline.crawl.http_client import USER_AGENT, check_robots_allowed, rate_limited_get

DEFAULT_RAW_DIR = Path("data/raw")


@dataclass
class CrawlSummary:
    pages_written: int
    products_total: int


def fetch_page(
    session: requests.Session, base_url: str, page: int, limit: int, user_agent: str
) -> dict:
    url = f"{base_url.rstrip('/')}/products.json"
    response = rate_limited_get(
        session, url, params={"limit": limit, "page": page}, headers={"User-Agent": user_agent}, timeout=15
    )
    response.raise_for_status()
    return response.json()


def crawl_brand(
    brand: str,
    base_url: str,
    out_dir: Path = DEFAULT_RAW_DIR,
    limit: int = 250,
    max_pages: int = 200,
    user_agent: str = USER_AGENT,
) -> CrawlSummary:
    brand_dir = out_dir / brand
    brand_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()

    if not check_robots_allowed(session, base_url, "/products.json", user_agent):
        raise SystemExit(f"robots.txt disallows fetching /products.json on {base_url}")

    pages_written = 0
    products_total = 0
    for page in range(1, max_pages + 1):
        data = fetch_page(session, base_url, page, limit, user_agent)
        products = data.get("products", [])
        if not products:
            break

        page_path = brand_dir / f"page_{page:04d}.json"
        page_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        pages_written += 1
        products_total += len(products)
    else:
        raise SystemExit(
            f"Hit --max-pages={max_pages} without finding an empty page; "
            "store may be larger than expected or pagination isn't terminating."
        )

    return CrawlSummary(pages_written=pages_written, products_total=products_total)


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl a Shopify store's /products.json")
    parser.add_argument("--brand", required=True, help="Brand slug (used as the output folder name)")
    parser.add_argument("--base-url", default=None, help="Override base URL instead of config/brands.yaml")
    parser.add_argument("--limit", type=int, default=250, help="Products per page (Shopify max is 250)")
    parser.add_argument("--max-pages", type=int, default=200, help="Safety cap on pagination")
    args = parser.parse_args()

    base_url = load_brand_base_url(args.brand, args.base_url)
    summary = crawl_brand(args.brand, base_url, limit=args.limit, max_pages=args.max_pages)
    print(f"Wrote {summary.pages_written} page(s), {summary.products_total} product(s) for '{args.brand}'.")


if __name__ == "__main__":
    main()
