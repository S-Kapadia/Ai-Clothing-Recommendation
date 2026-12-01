"""Blind spot-check labeling + scoring for the rules-based classifier.

Usage:
    python -m pipeline.classify.spot_check --brand <slug>                        # generate
    python -m pipeline.classify.spot_check --brand <slug> --mode refresh-predictions
    python -m pipeline.classify.spot_check --brand <slug> --mode score

`generate` writes a blind CSV (no predicted category/department) for the human to
label by hand, plus a separate predictions file the human never sees. `refresh-predictions`
re-runs classification and rewrites predictions for the *same* already-sampled
product_urls (no resampling) -- use this after a classifier_rules.yaml/brands.yaml
change, so scoring never runs against stale pre-fix predictions. `score` joins
the labels and predictions files back together and appends accuracy to
results/metrics.csv. Claude-authored code never writes to the `your_label`
column -- that's the human's job.
"""

import argparse
import csv
import json
import random
import re
import sys
from datetime import date
from pathlib import Path

from pipeline.classify.classifier import contains_phrase
from pipeline.classify.run import classify_brand

DEFAULT_SAMPLE_SIZE = 50
DEFAULT_SEED = 42
BLIND_COLUMNS = ["title", "product_type", "tags", "description", "product_url", "your_label"]

_TAG_RE = re.compile(r"<[^>]+>")


def _labels_path(brand: str) -> Path:
    return Path("eval/classifier_spot_check") / f"{brand}.csv"


def _predictions_path(brand: str) -> Path:
    return Path("data/raw") / brand / "spot_check_predictions.jsonl"


def short_description(body_html: str, max_len: int = 200) -> str:
    text = _TAG_RE.sub(" ", body_html or "")
    text = " ".join(text.split())
    return text[:max_len]


def sample_products(classified: list[dict], n: int, seed: int) -> list[dict]:
    if len(classified) < n:
        print(
            f"Warning: only {len(classified)} classified products available, "
            f"sampling all of them instead of {n}.",
            file=sys.stderr,
        )
        n = len(classified)
    return random.Random(seed).sample(classified, n)


def _tag_list(tags) -> list[str]:
    # Shopify's /products.json has returned tags as both a comma-separated
    # string and a JSON list across stores -- str()'ing a list first would
    # split its Python repr on commas instead of the tag text (real bug hit
    # crawling Taylor Stitch, whose API returns a list).
    raw = tags if isinstance(tags, list) else str(tags or "").split(",")
    return [str(t).strip() for t in raw if str(t).strip()]


def build_blind_rows(sample: list[dict]) -> list[dict]:
    rows = []
    for product in sample:
        rows.append(
            {
                "title": product.get("title", ""),
                "product_type": product.get("product_type", ""),
                "tags": "; ".join(_tag_list(product.get("tags", ""))),
                "description": short_description(product.get("body_html", "")),
                "product_url": product.get("product_url", ""),
                "your_label": "",
            }
        )
    return rows


def write_blind_csv(rows: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BLIND_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def write_predictions_cache(sample: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for product in sample:
            f.write(
                json.dumps(
                    {
                        "product_url": product.get("product_url", ""),
                        "predicted_category": product.get("category"),
                        "predicted_department": product.get("department"),
                    }
                )
                + "\n"
            )


def generate(
    brand: str,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    seed: int = DEFAULT_SEED,
    labels_out: Path | None = None,
    predictions_out: Path | None = None,
) -> None:
    labels_out = labels_out or _labels_path(brand)
    predictions_out = predictions_out or _predictions_path(brand)

    result = classify_brand(brand)
    sample = sample_products(result.classified, sample_size, seed)

    write_blind_csv(build_blind_rows(sample), labels_out)
    write_predictions_cache(sample, predictions_out)

    print(f"Wrote {len(sample)} products to {labels_out} -- fill in the your_label column by hand.")
    print(f"(Predictions withheld at {predictions_out}; score with --mode score once labeled.)")


def refresh_predictions(
    brand: str,
    predictions_file: Path | None = None,
) -> None:
    """Re-classify and rewrite predictions for the already-sampled product_urls in
    predictions_file, in the same order, without resampling or touching the labels
    CSV. Use this after a classifier_rules.yaml/brands.yaml change so scoring never
    runs against stale pre-fix predictions for rows you've already started labeling.
    """
    predictions_file = predictions_file or _predictions_path(brand)
    sampled_urls = list(_read_predictions(predictions_file).keys())

    result = classify_brand(brand)
    classified_by_url = {p["product_url"]: p for p in result.classified}

    missing = [url for url in sampled_urls if url not in classified_by_url]
    if missing:
        raise SystemExit(
            f"{len(missing)} previously-sampled product(s) no longer classify at all under "
            f"the updated rules -- investigate before refreshing predictions: {missing[:3]}..."
        )

    refreshed = [classified_by_url[url] for url in sampled_urls]
    write_predictions_cache(refreshed, predictions_file)
    print(f"Refreshed predictions for {len(refreshed)} already-sampled product(s) (same rows, no resample).")


def _read_labels(path: Path) -> dict[str, str]:
    if not path.exists():
        raise SystemExit(f"Labels file not found: {path}. Run --mode generate first.")
    labels = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            labels[row["product_url"]] = row["your_label"]
    return labels


def _read_predictions(path: Path) -> dict[str, dict]:
    if not path.exists():
        raise SystemExit(f"Predictions file not found: {path}. Run --mode generate first.")
    predictions = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            predictions[row["product_url"]] = row
    return predictions


def score(
    brand: str,
    labels_file: Path | None = None,
    predictions_file: Path | None = None,
    metrics_path: Path = Path("results/metrics.csv"),
) -> None:
    labels_file = labels_file or _labels_path(brand)
    predictions_file = predictions_file or _predictions_path(brand)

    labels = _read_labels(labels_file)
    predictions = _read_predictions(predictions_file)

    missing_predictions = set(labels) - set(predictions)
    if missing_predictions:
        raise SystemExit(
            f"{len(missing_predictions)} labeled product_url(s) have no matching prediction "
            f"(labels/predictions files out of sync): {sorted(missing_predictions)[:3]}..."
        )

    blank = 0
    category_correct = 0
    department_correct = 0
    scored = 0
    for product_url, your_label in labels.items():
        if not your_label.strip():
            blank += 1
            continue
        scored += 1
        pred = predictions[product_url]
        label_lower = your_label.lower()
        if pred["predicted_category"] and contains_phrase(label_lower, pred["predicted_category"]):
            category_correct += 1
        if pred["predicted_department"] and contains_phrase(label_lower, pred["predicted_department"]):
            department_correct += 1

    if scored == 0:
        raise SystemExit("No labeled rows (your_label all blank) -- nothing to score yet.")

    category_accuracy = category_correct / scored
    department_accuracy = department_correct / scored
    notes = f"rules-based spot check; {blank} of {len(labels)} left your_label blank"

    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not metrics_path.exists()
    with metrics_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(["date", "phase", "component", "metric", "value", "baseline", "n", "brand", "notes"])
        writer.writerow([date.today().isoformat(), 1, "classifier", "category_accuracy", f"{category_accuracy:.4f}", "", scored, brand, notes])
        writer.writerow([date.today().isoformat(), 1, "classifier", "department_accuracy", f"{department_accuracy:.4f}", "", scored, brand, notes])

    print(f"category_accuracy={category_accuracy:.4f} department_accuracy={department_accuracy:.4f} (n={scored}, {notes})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Blind spot-check labeling + scoring")
    parser.add_argument("--brand", required=True)
    parser.add_argument("--mode", choices=["generate", "refresh-predictions", "score"], default="generate")
    parser.add_argument("--sample-size", type=int, default=DEFAULT_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--labels-file", type=Path, default=None)
    parser.add_argument("--predictions-file", type=Path, default=None)
    args = parser.parse_args()

    if args.mode == "generate":
        generate(args.brand, args.sample_size, args.seed, args.labels_file, args.predictions_file)
    elif args.mode == "refresh-predictions":
        refresh_predictions(args.brand, args.predictions_file)
    else:
        score(args.brand, args.labels_file, args.predictions_file)


if __name__ == "__main__":
    main()
