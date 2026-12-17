# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading the pages of a verification set (roadmap S21): ``pages/<id>.json`` and ``<id>.html``."""

import json
from pathlib import Path

import pytest

from paroles.adapters.eval_files import read_verification_pages, visible_text
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_verification import Category, Layout


def describe(folder: Path, page_id: str, *, named: str | None = None, html: bool = True) -> None:
    pages = folder / "pages"
    pages.mkdir(exist_ok=True)
    meta = {
        "page_id": named or page_id,
        "layout": "press_article",
        "publisher_kind": "media",
        "person": {"display_name": "Maëlle Lescarbat"},
        "title": "Un plan pour les écoles",
        "cases": [{"case_id": f"{named or page_id}-01", "quote": "un deux", "category": "absent"}],
    }
    (pages / f"{page_id}.json").write_text(json.dumps(meta), encoding="utf-8")
    if html:
        (pages / f"{page_id}.html").write_text("<p>Un texte.</p>", encoding="utf-8")


def test_pages_read_back_with_their_html_in_the_order_of_their_ids(tmp_path: Path) -> None:
    describe(tmp_path, "pa-02")
    describe(tmp_path, "pa-01")

    pages = read_verification_pages(tmp_path)

    assert [page.page_id for page in pages] == ["pa-01", "pa-02"]
    assert pages[0].layout is Layout.PRESS_ARTICLE
    assert pages[0].cases[0].category is Category.ABSENT
    assert pages[0].html == "<p>Un texte.</p>"


def test_a_page_without_html_or_named_after_another_is_refused(tmp_path: Path) -> None:
    describe(tmp_path, "pa-01", html=False)
    describe(tmp_path, "pa-02", named="pa-03")

    with pytest.raises(EvalSetError) as refused:
        read_verification_pages(tmp_path)

    assert "pa-01.json has no pa-01.html" in str(refused.value)
    assert "pa-02.json describes the page pa-03" in str(refused.value)


def test_a_case_on_a_page_where_its_category_cannot_be_is_refused(tmp_path: Path) -> None:
    describe(tmp_path, "pa-01")
    path = tmp_path / "pages" / "pa-01.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["cases"][0]["category"] = "genuine_tweet"
    path.write_text(json.dumps(meta), encoding="utf-8")

    with pytest.raises(EvalSetError, match="a genuine_tweet case on a press_article page"):
        read_verification_pages(tmp_path)


def test_visible_text_keeps_what_a_reader_sees_and_leaves_scripts_and_the_head_out() -> None:
    html = (
        "<html><head><title>Titre</title><style>p {}</style></head><body>"
        "<p>Un&nbsp;article.</p><blockquote>Une exergue.</blockquote>"
        '<script type="application/json">{"texte": "caché"}</script>'
        '<section id="comments"><p>Un commentaire.</p></section></body></html>'
    )

    text = visible_text(html)

    assert "Un\u00a0article." in text
    assert "Une exergue." in text
    assert "Un commentaire." in text
    assert "caché" not in text
    assert "Titre" not in text
    assert "p {}" not in text
