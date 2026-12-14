"""What can be bought. Prices are in Telegram Stars (currency code XTR)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    id: str
    title: str
    description: str
    price_stars: int


CATALOG: dict[str, Product] = {
    p.id: p
    for p in (
        Product("chapter-2", "Chapter 2", "The second chapter of the story.", 25),
        Product("full-story", "Full story", "Every chapter, including the ones still to come.", 100),
    )
}
