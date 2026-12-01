import csv
import json
from types import SimpleNamespace

import pytest

import pipeline.classify.spot_check as spot_check
from pipeline.classify.spot_check import (
    BLIND_COLUMNS,
    build_blind_rows,
    refresh_predictions,
    sample_products,
    score,
    write_blind_csv,
    write_predictions_cache,
)


def make_classified(n: int) -> list[dict]:
    return [
        {
            "title": f"Product {i}",
            "product_type": "Apparel",
            "tags": "men,basics",
            "body_html": f"<p>Description {i}</p>",
            "product_url": f"https://example.test/products/item-{i}",
            "category": "tshirt",
            "department": "men",
        }
        for i in range(n)
    ]


def test_sample_products_returns_exactly_n():
    products = make_classified(100)
    sample = sample_products(products, n=50, seed=42)
    assert len(sample) == 50


def test_sample_products_is_reproducible_given_same_seed():
    products = make_classified(100)
    first = sample_products(products, n=10, seed=7)
    second = sample_products(products, n=10, seed=7)
    assert [p["product_url"] for p in first] == [p["product_url"] for p in second]


def test_sample_products_caps_at_catalog_size(capsys):
    products = make_classified(5)
    sample = sample_products(products, n=50, seed=42)
    assert len(sample) == 5
    assert "only 5" in capsys.readouterr().err


def test_build_blind_rows_excludes_category_and_department():
    sample = make_classified(3)
    rows = build_blind_rows(sample)
    for row in rows:
        assert set(row.keys()) == set(BLIND_COLUMNS)
        assert "category" not in row
        assert "department" not in row
        assert "reason" not in row


def test_build_blind_rows_your_label_always_blank():
    sample = make_classified(3)
    rows = build_blind_rows(sample)
    assert all(row["your_label"] == "" for row in rows)


def test_build_blind_rows_handles_list_tags_without_python_repr_leaking():
    # Real bug: Shopify's /products.json returns tags as a JSON list for some
    # stores (Taylor Stitch); str()'ing the list first produced garbage like
    # "['a', 'b']" split on commas instead of the actual tag text.
    sample = make_classified(1)
    sample[0]["tags"] = ["chino-variant-oos", "MENS", "Category: Pants"]
    rows = build_blind_rows(sample)
    assert rows[0]["tags"] == "chino-variant-oos; MENS; Category: Pants"
    assert "[" not in rows[0]["tags"] and "'" not in rows[0]["tags"]


def test_score_computes_accuracy_and_appends_metrics(tmp_path):
    labels_file = tmp_path / "labels.csv"
    predictions_file = tmp_path / "predictions.jsonl"
    metrics_file = tmp_path / "metrics.csv"

    with labels_file.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BLIND_COLUMNS)
        writer.writeheader()
        writer.writerow({**{c: "" for c in BLIND_COLUMNS}, "product_url": "url1", "your_label": "shirt, men"})
        writer.writerow({**{c: "" for c in BLIND_COLUMNS}, "product_url": "url2", "your_label": "pants, women"})
        writer.writerow({**{c: "" for c in BLIND_COLUMNS}, "product_url": "url3", "your_label": ""})

    with predictions_file.open("w", encoding="utf-8") as f:
        f.write(json.dumps({"product_url": "url1", "predicted_category": "shirt", "predicted_department": "men"}) + "\n")
        f.write(json.dumps({"product_url": "url2", "predicted_category": "pants", "predicted_department": "men"}) + "\n")
        f.write(json.dumps({"product_url": "url3", "predicted_category": "pants", "predicted_department": "men"}) + "\n")

    score("example-brand", labels_file=labels_file, predictions_file=predictions_file, metrics_path=metrics_file)

    with metrics_file.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    category_row = next(r for r in rows if r["metric"] == "category_accuracy")
    department_row = next(r for r in rows if r["metric"] == "department_accuracy")
    assert category_row["n"] == "2"
    assert float(category_row["value"]) == 1.0  # both url1 and url2 category guesses were right
    assert float(department_row["value"]) == 0.5  # url1 right, url2's "men" guess was wrong (label said women)
    assert "1 of 3 left your_label blank" in category_row["notes"]


def test_refresh_predictions_keeps_same_urls_with_updated_predictions(tmp_path, monkeypatch):
    predictions_file = tmp_path / "predictions.jsonl"
    with predictions_file.open("w", encoding="utf-8") as f:
        f.write(json.dumps({"product_url": "url1", "predicted_category": "pants", "predicted_department": "men"}) + "\n")
        f.write(json.dumps({"product_url": "url2", "predicted_category": "shorts", "predicted_department": "men"}) + "\n")

    # Simulates a rules fix that changes url1's category (e.g. the chino-variant-oos
    # bug) without touching which 2 products were sampled.
    monkeypatch.setattr(
        spot_check,
        "classify_brand",
        lambda brand: SimpleNamespace(
            classified=[
                {"product_url": "url1", "category": "shirt", "department": "men"},
                {"product_url": "url2", "category": "shorts", "department": "men"},
                {"product_url": "url3", "category": "pants", "department": "men"},
            ]
        ),
    )

    refresh_predictions("example-brand", predictions_file=predictions_file)

    with predictions_file.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    assert {r["product_url"] for r in rows} == {"url1", "url2"}
    assert next(r for r in rows if r["product_url"] == "url1")["predicted_category"] == "shirt"


def test_refresh_predictions_raises_if_a_sampled_product_no_longer_classifies(tmp_path, monkeypatch):
    predictions_file = tmp_path / "predictions.jsonl"
    with predictions_file.open("w", encoding="utf-8") as f:
        f.write(json.dumps({"product_url": "url1", "predicted_category": "pants", "predicted_department": "men"}) + "\n")

    monkeypatch.setattr(spot_check, "classify_brand", lambda brand: SimpleNamespace(classified=[]))

    with pytest.raises(SystemExit):
        refresh_predictions("example-brand", predictions_file=predictions_file)


def test_score_raises_on_mismatched_product_urls(tmp_path):
    labels_file = tmp_path / "labels.csv"
    predictions_file = tmp_path / "predictions.jsonl"

    with labels_file.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BLIND_COLUMNS)
        writer.writeheader()
        writer.writerow({**{c: "" for c in BLIND_COLUMNS}, "product_url": "url1", "your_label": "shirt, men"})

    predictions_file.write_text("", encoding="utf-8")

    with pytest.raises(SystemExit):
        score("example-brand", labels_file=labels_file, predictions_file=predictions_file, metrics_path=tmp_path / "metrics.csv")
