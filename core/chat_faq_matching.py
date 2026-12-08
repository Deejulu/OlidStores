"""Shared phrase matching for curated chat FAQ banks."""

import re
from typing import Iterable, NamedTuple


class ChatFAQ(NamedTuple):
    question: str
    phrases: tuple[str, ...]
    answer: str


def _normalize(value: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', (value or '').lower()).strip()


def answer_faq(message: str, faq_bank: Iterable[ChatFAQ]) -> str | None:
    """Return the most specific matching FAQ answer, if one matches."""
    normalized_message = f' {_normalize(message)} '
    best_faq = None
    best_score = 0

    for faq in faq_bank:
        for phrase in (faq.question, *faq.phrases):
            normalized_phrase = _normalize(phrase)
            if not normalized_phrase or f' {normalized_phrase} ' not in normalized_message:
                continue
            score = len(normalized_phrase.split()) * 100 + len(normalized_phrase)
            if score > best_score:
                best_faq = faq
                best_score = score

    return best_faq.answer if best_faq else None
