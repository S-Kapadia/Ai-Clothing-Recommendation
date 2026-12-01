"""Resolve a brand slug to its Shopify store base URL via config/brands.yaml."""

from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path("config/brands.yaml")


def load_brand_config(slug: str, config_path: Path = DEFAULT_CONFIG_PATH) -> dict:
    """Return this brand's full config/brands.yaml entry (base_url, tag_prefix_noise,
    default_department, ...), or {} if the config file or brand entry doesn't exist.

    Unlike load_brand_base_url, a missing brand isn't an error here -- callers that
    only want optional per-brand overrides (tag_prefix_noise, default_department)
    should fall back to "no override" rather than fail.
    """
    if not config_path.exists():
        return {}
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    brands = data.get("brands") or {}
    return brands.get(slug) or {}


def load_brand_base_url(
    slug: str, override: str | None = None, config_path: Path = DEFAULT_CONFIG_PATH
) -> str:
    if override:
        print(
            f"Using --base-url override for '{slug}': {override} "
            f"(add it to {config_path} to reuse this without --base-url next time)"
        )
        return override

    if not config_path.exists():
        raise SystemExit(
            f"{config_path} does not exist and no --base-url was given for '{slug}'."
        )

    entry = load_brand_config(slug, config_path)
    if not entry.get("base_url"):
        raise SystemExit(
            f"No base_url for brand '{slug}' in {config_path}. "
            f"Pass --base-url, or add an entry under brands.{slug}.base_url."
        )
    return entry["base_url"]
