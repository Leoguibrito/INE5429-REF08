"""Shared normalization for exact-name lookup and synthetic data."""

import unicodedata


def normalize_name(text: str) -> str:
    """Remove accents and normalize case/spacing, preserving punctuation."""
    decomposed = unicodedata.normalize("NFKD", text)
    unaccented = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(unaccented.casefold().split())
