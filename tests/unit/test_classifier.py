import yaml

from pipeline.classify.classifier import classify_catalog, classify_product, load_rules

RULES = {
    "match_fields": ["title", "product_type", "tags"],
    "category_rules": {
        "tshirt": {"any_of": ["t-shirt", "tshirt", "tee"]},
        "shirt": {
            "any_of": ["shirt", "oxford", "button-down"],
            "none_of": ["t-shirt", "tshirt", "tee"],
        },
        "pants": {"any_of": ["pant", "trouser", "chino", "jean"]},
        "shorts": {"any_of": ["short"]},
    },
    "department_rules": {
        "unisex": {"any_of": ["unisex"]},
        "men": {"any_of": ["men", "mens", "men's"], "none_of": ["women", "womens", "women's"]},
        "women": {"any_of": ["women", "womens", "women's"], "none_of": ["men's", "mens"]},
    },
}


def product(**overrides) -> dict:
    base = {"title": "", "product_type": "", "tags": ""}
    base.update(overrides)
    return base


def test_tshirt_category_matches():
    result = classify_product(product(title="Classic Tee", product_type="", tags="men"), RULES)
    assert result.category == "tshirt"
    assert result.matched


def test_shirt_category_matches_each_keyword():
    for title in ["Oxford Shirt", "Button-Down Shirt"]:
        result = classify_product(product(title=title, tags="men"), RULES)
        assert result.category == "shirt", title


def test_pants_and_shorts_match():
    assert classify_product(product(title="Slim Chino Pant", tags="men"), RULES).category == "pants"
    assert classify_product(product(title="Running Shorts", tags="men"), RULES).category == "shorts"


def test_none_of_disambiguates_shirt_from_tshirt():
    result = classify_product(product(title="Graphic T-Shirt", tags="men"), RULES)
    assert result.category == "tshirt"


def test_zero_category_matches_is_unmatched():
    result = classify_product(product(title="Mystery Item", tags="men"), RULES)
    assert not result.matched
    assert result.reason == "no_category_match"
    assert result.category is None


def test_conflicting_category_matches_is_unmatched():
    result = classify_product(product(title="Shirt and Short combo set", tags="men"), RULES)
    assert not result.matched
    assert result.reason.startswith("conflicting_category:")


def test_zero_department_matches_is_unmatched():
    result = classify_product(product(title="Classic Tee", tags=""), RULES)
    assert not result.matched
    assert result.reason == "no_department_match"


def test_conflicting_department_matches_is_unmatched():
    # "unisex" and "men" have no none_of relationship, so a product genuinely
    # tagged with both triggers two independent department matches.
    result = classify_product(product(title="Classic Tee", tags="unisex, men"), RULES)
    assert not result.matched
    assert result.reason.startswith("conflicting_department:")


def test_men_and_women_tags_resolve_to_women_not_conflict():
    # none_of is asymmetric by design: "men" excludes on seeing "women", but
    # "women" only excludes on seeing "men's"/"mens" (apostrophe/plural forms),
    # not bare "men". A product tagged with both literal words resolves to
    # "women" alone rather than registering as a conflict -- documenting this
    # as a known rules-based gap (docs/PLAN.md Phase 2 pitfalls), not a bug to
    # silently "fix" by guessing which tag the brand meant.
    result = classify_product(product(title="Classic Tee", tags="men, women"), RULES)
    assert result.matched
    assert result.department == "women"


def test_unisex_department_matches_cleanly():
    result = classify_product(product(title="Classic Tee", tags="unisex"), RULES)
    assert result.matched
    assert result.department == "unisex"


def test_matching_is_case_insensitive():
    result = classify_product(product(title="CLASSIC TEE", tags="MEN"), RULES)
    assert result.matched
    assert result.category == "tshirt"
    assert result.department == "men"


def test_tags_field_is_comma_split_string():
    result = classify_product(product(title="Oxford Shirt", tags="basics,men"), RULES)
    assert result.matched
    assert result.department == "men"


def test_classify_catalog_splits_matched_and_unmatched():
    products = [
        product(title="Classic Tee", tags="men"),
        product(title="Mystery Item", tags="men"),
    ]
    classified, unmatched = classify_catalog(products, RULES)
    assert len(classified) == 1
    assert len(unmatched) == 1
    assert classified[0]["category"] == "tshirt"
    assert unmatched[0]["reason"] == "no_category_match"


def test_load_rules_parses_yaml(tmp_path):
    rules_path = tmp_path / "rules.yaml"
    rules_path.write_text(yaml.safe_dump(RULES), encoding="utf-8")
    loaded = load_rules(rules_path)
    assert loaded == RULES
