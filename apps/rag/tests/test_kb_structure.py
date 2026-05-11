"""KB structural tests — every file must parse with the expected frontmatter.

Fast: no services, no model loading. Catches a missing `**Category:**` line or
a typo in the category slug at lint-time, before ingestion.
"""

from __future__ import annotations

import re

import pytest


# Categories the ingestor and retriever will key on. Adding a new category
# means adding both a subdirectory and an entry here.
EXPECTED_CATEGORIES = {
    "fiber_modem",
    "wifi_connectivity",
    "internet_speed",
    "network_config",
    "device_issues",
    "billing_account",
}

_CATEGORY_RE = re.compile(r"^\*\*Category:\*\*\s*(\S+)\s*$", re.MULTILINE)
_LANGUAGES_RE = re.compile(r"^\*\*Languages:\*\*\s*([^\n]+)$", re.MULTILINE)
_TITLE_RE = re.compile(r"^##\s+\S", re.MULTILINE)


@pytest.fixture(scope="module")
def kb_files(settings) -> list:
    files = sorted(settings.kb_path.rglob("*.md"))
    assert files, f"No .md files under {settings.kb_path}"
    return files


def test_minimum_file_count(kb_files):
    assert len(kb_files) >= 10, f"Expected at least 10 KB files, found {len(kb_files)}"


def test_minimum_category_count(settings):
    cats = {p.name for p in settings.kb_path.iterdir() if p.is_dir()}
    assert len(cats) >= 5, f"Expected at least 5 categories, found {len(cats)}: {cats}"


def test_each_file_has_required_frontmatter(kb_files):
    for f in kb_files:
        text = f.read_text(encoding="utf-8")
        assert _TITLE_RE.search(text), f"{f}: missing '## Title' heading"
        m_cat = _CATEGORY_RE.search(text)
        assert m_cat, f"{f}: missing '**Category:** ...' line"
        assert m_cat.group(1) in EXPECTED_CATEGORIES, (
            f"{f}: unknown category {m_cat.group(1)!r}"
        )
        assert _LANGUAGES_RE.search(text), f"{f}: missing '**Languages:** ...' line"


def test_category_in_frontmatter_matches_parent_dir(kb_files):
    for f in kb_files:
        text = f.read_text(encoding="utf-8")
        m = _CATEGORY_RE.search(text)
        assert m, f"{f}: missing frontmatter (caught earlier)"
        declared = m.group(1)
        parent = f.parent.name
        assert declared == parent, (
            f"{f}: frontmatter says {declared!r} but lives under {parent!r}"
        )


def test_minimum_body_length(kb_files):
    # Spec says "at least 100 words of body". Approximate by total word count
    # minus frontmatter lines.
    for f in kb_files:
        words = len(f.read_text(encoding="utf-8").split())
        assert words >= 100, f"{f}: only {words} words; spec requires >= 100"
