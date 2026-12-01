"""Pure rules-based category/department classification (docs/DESIGN.md §5 step 2).

No file or network IO beyond load_rules(); classify_product/classify_catalog take
plain dicts in and return plain dataclasses/dicts out, so they're easy to unit test.
"""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_RULES_PATH = Path("config/classifier_rules.yaml")


def load_rules(path: Path = DEFAULT_RULES_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@dataclass
class ClassificationResult:
    category: str | None
    department: str | None
    matched: bool
    reason: str


def _searchable_text(
    product: dict,
    field: str,
    tag_noise: frozenset[str],
    tag_prefix_noise: tuple[str, ...] = (),
) -> str:
    value = product.get(field, "")
    if field == "tags":
        # Shopify's /products.json returns tags as a comma-separated string.
        parts = value.split(",") if isinstance(value, str) else [str(v) for v in value]
        parts = [
            p.strip()
            for p in parts
            if p.strip()
            and p.strip().lower() not in tag_noise
            and not p.strip().lower().startswith(tag_prefix_noise)
        ]
        return ", ".join(parts)
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value or "")


def _haystack(
    product: dict,
    match_fields: list[str],
    tag_noise: frozenset[str] = frozenset(),
    tag_prefix_noise: tuple[str, ...] = (),
) -> str:
    return " | ".join(
        _searchable_text(product, field, tag_noise, tag_prefix_noise) for field in match_fields
    ).lower()


def contains_phrase(haystack: str, phrase: str) -> bool:
    """True if phrase (optionally plural) appears in haystack as a whole word.

    Plain substring matching would let "men" match inside "women" -- alnum
    boundaries (treating "-"/"'" as separators) avoid that false positive.
    An optional trailing "s" is allowed so "shirt"/"short" still match the
    plurals "shirts"/"shorts" that Shopify product types commonly use.
    "shirt" still matches inside "t-shirt" (handled separately via none_of),
    since "-" is a valid left boundary.
    """
    pattern = r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"s?(?![a-z0-9])"
    return re.search(pattern, haystack) is not None


def _matched_buckets(haystack: str, rules: dict) -> list[str]:
    matches = []
    for bucket, spec in rules.items():
        any_of = spec.get("any_of", [])
        none_of = spec.get("none_of", [])
        if any(contains_phrase(haystack, phrase) for phrase in any_of) and not any(
            contains_phrase(haystack, phrase) for phrase in none_of
        ):
            matches.append(bucket)
    return matches


def classify_product(product: dict, rules: dict, brand_config: dict | None = None) -> ClassificationResult:
    brand_config = brand_config or {}
    tag_noise = frozenset(t.lower() for t in rules.get("tag_noise", []))
    tag_prefix_noise = tuple(p.lower() for p in brand_config.get("tag_prefix_noise", []))
    haystack = _haystack(product, rules["match_fields"], tag_noise, tag_prefix_noise)

    category_matches = _matched_buckets(haystack, rules["category_rules"])
    if len(category_matches) == 0:
        return ClassificationResult(None, None, False, "no_category_match")
    if len(category_matches) > 1:
        return ClassificationResult(None, None, False, f"conflicting_category:{','.join(category_matches)}")

    department_matches = _matched_buckets(haystack, rules["department_rules"])
    if len(department_matches) == 0:
        # A default is a guess standing in for a missing signal, applied only
        # when there's no department tag at all -- a real conflict (below)
        # still goes unmatched rather than being silently resolved by it.
        default_department = brand_config.get("default_department")
        if default_department:
            return ClassificationResult(
                category_matches[0], default_department, True, f"matched_default_department:{default_department}"
            )
        return ClassificationResult(None, None, False, "no_department_match")
    if len(department_matches) > 1:
        return ClassificationResult(
            None, None, False, f"conflicting_department:{','.join(department_matches)}"
        )

    return ClassificationResult(category_matches[0], department_matches[0], True, "matched")


def classify_catalog(
    products: list[dict], rules: dict, brand_config: dict | None = None
) -> tuple[list[dict], list[dict]]:
    classified = []
    unmatched = []
    for product in products:
        result = classify_product(product, rules, brand_config)
        if result.matched:
            classified.append(
                {
                    **product,
                    "category": result.category,
                    "department": result.department,
                    "department_source": "default" if result.reason.startswith("matched_default_department") else "tag",
                }
            )
        else:
            unmatched.append(
                {
                    "brand": product.get("brand"),
                    "shopify_product_id": product.get("id"),
                    "handle": product.get("handle"),
                    "title": product.get("title"),
                    "product_type": product.get("product_type"),
                    "tags": product.get("tags"),
                    "product_url": product.get("product_url"),
                    "reason": result.reason,
                }
            )
    return classified, unmatched
