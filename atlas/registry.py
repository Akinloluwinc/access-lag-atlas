"""Declarative product and country registry loaders.

Single source of truth read by both the unified engine (atlas/) and legacy
slice scripts (scripts/), replacing hard-coded per-script lookup tables.
"""
from __future__ import annotations

import json
import pathlib
from typing import Any

from atlas import REGISTRY


def load_products_doc(path: pathlib.Path | None = None) -> dict[str, Any]:
    target = path or (REGISTRY / "products.json")
    return json.loads(target.read_text(encoding="utf-8"))


def load_countries_doc(path: pathlib.Path | None = None) -> dict[str, Any]:
    target = path or (REGISTRY / "countries.json")
    return json.loads(target.read_text(encoding="utf-8"))


def load_products(modality: str | None = None) -> list[dict[str, Any]]:
    items = load_products_doc()["products"]
    if modality is None:
        return items
    return [p for p in items if p["modality"] == modality]


def load_countries(modality: str | None = None) -> list[dict[str, Any]]:
    items = load_countries_doc()["countries"]
    if modality is None:
        return items
    return [c for c in items if modality in c["active_modalities"]]


def vaccine_who_pq_pages() -> dict[str, list[str]]:
    return {
        p["product_id"]: list(p.get("who_pq_page_slugs", []))
        for p in load_products("vaccine")
        if p.get("who_pq_page_slugs")
    }


def vaccine_who_pq_list_names() -> dict[str, list[str]]:
    return {
        p["product_id"]: list(p.get("who_pq_list_names", []))
        for p in load_products("vaccine")
        if p.get("who_pq_list_names")
    }


def vaccine_brand_patterns() -> dict[str, str]:
    return {
        p["product_id"]: p["register_brand_regex"]
        for p in load_products("vaccine")
        if p.get("register_brand_regex")
    }


def vaccine_generic_by_maker() -> dict[str, tuple[tuple[str, ...], str]]:
    out: dict[str, tuple[tuple[str, ...], str]] = {}
    for p in load_products("vaccine"):
        rule = p.get("register_generic_by_maker")
        if rule:
            out[p["product_id"]] = (tuple(rule["words"]), rule["maker_regex"])
    return out


def vaccine_who_intro_names() -> dict[str, str]:
    return {
        p["product_id"]: p["who_intro_name"]
        for p in load_products("vaccine")
        if p.get("who_intro_name")
    }


def vaccine_types_without_label() -> dict[str, str]:
    return {
        p["product_id"]: p["unicef_type_without_label"]
        for p in load_products("vaccine")
        if p.get("unicef_type_without_label")
    }
