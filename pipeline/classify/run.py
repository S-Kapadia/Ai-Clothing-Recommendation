"""Classify a crawled brand's products and write classified/unmatched output.

Usage: python -m pipeline.classify.run --brand <slug>
"""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pipeline.classify.classifier import DEFAULT_RULES_PATH, classify_catalog, load_rules
from pipeline.crawl.brands import load_brand_base_url, load_brand_config

DEFAULT_RAW_DIR = Path("data/raw")


@dataclass
class ClassifyRunResult:
    total: int
    classified: list[dict]
    unmatched: list[dict]


def load_crawled_pages(brand: str, raw_dir: Path = DEFAULT_RAW_DIR) -> list[dict]:
    brand_dir = raw_dir / brand
    page_files = sorted(brand_dir.glob("page_*.json"))
    if not page_files:
        raise SystemExit(f"No crawled pages found under {brand_dir}; run pipeline.crawl.run first.")

    base_url = load_brand_base_url(brand)
    products = []
    for page_file in page_files:
        data = json.loads(page_file.read_text(encoding="utf-8"))
        for product in data.get("products", []):
            product = dict(product)
            product["brand"] = brand
            product["product_url"] = f"{base_url.rstrip('/')}/products/{product.get('handle')}"
            products.append(product)
    return products


def classify_brand(
    brand: str, rules_path: Path = DEFAULT_RULES_PATH, raw_dir: Path = DEFAULT_RAW_DIR
) -> ClassifyRunResult:
    products = load_crawled_pages(brand, raw_dir)
    rules = load_rules(rules_path)
    brand_config = load_brand_config(brand)
    classified, unmatched = classify_catalog(products, rules, brand_config)

    brand_dir = raw_dir / brand
    with (brand_dir / "classified.jsonl").open("w", encoding="utf-8") as f:
        for product in classified:
            f.write(json.dumps(product) + "\n")
    with (brand_dir / "unmatched.jsonl").open("w", encoding="utf-8") as f:
        for product in unmatched:
            f.write(json.dumps(product) + "\n")

    return ClassifyRunResult(total=len(products), classified=classified, unmatched=unmatched)


def print_summary(result: ClassifyRunResult) -> None:
    print(f"Total products: {result.total}")
    print(f"Classified: {len(result.classified)}")
    print(f"Unmatched: {len(result.unmatched)}")

    category_counts = Counter(p["category"] for p in result.classified)
    department_counts = Counter(p["department"] for p in result.classified)
    print("By category:", dict(category_counts))
    print("By department:", dict(department_counts))

    defaulted = sum(1 for p in result.classified if p.get("department_source") == "default")
    if defaulted:
        print(f"Department defaulted (no tag signal, brand default applied): {defaulted}")

    if result.unmatched:
        reason_counts = Counter(p["reason"].split(":")[0] for p in result.unmatched)
        print("Unmatched reasons:", dict(reason_counts))


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify a crawled brand's products")
    parser.add_argument("--brand", required=True)
    args = parser.parse_args()

    result = classify_brand(args.brand)
    print_summary(result)


if __name__ == "__main__":
    main()
