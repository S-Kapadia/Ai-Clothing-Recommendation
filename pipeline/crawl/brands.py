"""Resolve a brand slug to its Shopify store base URL via config/brands.yaml."""

from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path("config/brands.yaml")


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

    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    brands = data.get("brands") or {}
    entry = brands.get(slug)
    if not entry or not entry.get("base_url"):
        raise SystemExit(
            f"No base_url for brand '{slug}' in {config_path}. "
            f"Pass --base-url, or add an entry under brands.{slug}.base_url."
        )
    return entry["base_url"]
