# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval verification-split` and `paroles eval verification` (roadmap S21).

Synthetic pages of fictional persons, written in a temporary folder.
"""

import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from paroles.adapters.eval_files import check_lock, read_jsonl
from paroles.cli.main import app
from paroles.domain.eval_verification import Category, VerificationPage

SENTENCES = {
    "pa-01": "Nous ouvrirons douze classes dans les villages du canton.",
    "pa-02": "Nous ne fermerons aucune ligne de bus avant la rentrée.",
    "pa-03": "La région financera 40 kilomètres de pistes cyclables.",
    "pa-04": "Chaque commune recevra une aide pour rénover son école.",
}


def write_page(dataset: Path, page_id: str, *cases: tuple[str, str]) -> None:
    pages = dataset / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    sentence = SENTENCES[page_id]
    html = (
        f"<html><body><p>La présidente a parlé. « {sentence} » Fin de la brève.</p></body></html>"
    )
    meta = {
        "page_id": page_id,
        "layout": "press_article",
        "publisher_kind": "media",
        "person": {"display_name": "Maëlle Lescarbat"},
        "title": f"Article {page_id}",
        "cases": [
            {"case_id": f"{page_id}-{n:02d}", "quote": quote, "category": category}
            for n, (quote, category) in enumerate(cases, start=1)
        ],
    }
    (pages / f"{page_id}.json").write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    (pages / f"{page_id}.html").write_text(html, "utf-8")


def dataset(tmp_path: Path) -> Path:
    folder = tmp_path / "verification_text_v1"
    for page_id, sentence in SENTENCES.items():
        write_page(
            folder,
            page_id,
            (sentence, "genuine_sentence"),
            ("Nous construirons un nouveau lycée.", "absent"),
        )
    return folder


def split(folder: Path) -> Any:
    return CliRunner().invoke(app, ["eval", "verification-split", "--dataset", str(folder)])


def test_the_split_writes_both_halves_with_their_mutations_and_locks_the_test_one(
    tmp_path: Path,
) -> None:
    folder = dataset(tmp_path)

    result = split(folder)

    assert result.exit_code == 0, result.output
    dev = read_jsonl(folder / "dev.jsonl", VerificationPage)
    test = read_jsonl(folder / "test.jsonl", VerificationPage)
    assert sorted(page.page_id for page in dev + test) == sorted(SENTENCES)
    assert dev
    assert test
    assert all(page.html.startswith("<html>") for page in dev + test)
    generated = [case for page in dev + test for case in page.cases if "~" in case.case_id]
    assert {case.category for case in generated} >= {Category.ALTERED_WORD, Category.NUMBER}
    assert check_lock(folder) == []
    lock = json.loads((folder / "LOCK.json").read_text("utf-8"))
    assert lock["test_pages"] == [page.page_id for page in test]
    assert "pages" in result.output
    assert "locked" in result.output

    again = split(folder)

    assert again.exit_code == 1
    assert "locked" in again.output
    assert check_lock(folder) == []


def test_the_split_names_what_only_one_half_would_hold_and_writes_nothing(tmp_path: Path) -> None:
    folder = dataset(tmp_path)
    write_page(folder, "pa-01", (SENTENCES["pa-01"], "genuine_sentence"), ("un avis", "typo"))

    result = split(folder)

    assert result.exit_code == 1
    assert "typo" in result.output
    assert not (folder / "dev.jsonl").exists()
    assert not (folder / "test.jsonl").exists()


def measure(tmp_path: Path, folder: Path, *extra: str, bounds: str | None = None) -> Any:
    config = tmp_path / "verbatim.yaml"
    config.write_text("method: verbatim\n", encoding="utf-8")
    thresholds = tmp_path / "thresholds.yaml"
    thresholds.write_text(
        bounds
        or "verification:\n  false_positive_rate: {max: 0.01}\n  in_scope_recall: {min: 0.9}\n",
        encoding="utf-8",
    )
    args = ["eval", "verification", "--config", str(config), "--dataset", str(folder)]
    args += ["--results", str(tmp_path / "results"), "--thresholds", str(thresholds), *extra]
    return CliRunner().invoke(app, args)


def test_eval_verification_writes_a_result_and_the_leaderboard(tmp_path: Path) -> None:
    folder = dataset(tmp_path)
    assert split(folder).exit_code == 0

    result = measure(tmp_path, folder)

    assert result.exit_code == 0, result.output
    assert "false positive rate 0.000" in result.output
    assert "in-scope recall 1.000" in result.output
    assert "bound met: false_positive_rate at most 0.01, in_scope_recall at least 0.9" in (
        result.output
    )
    (written,) = (tmp_path / "results").glob("*_verification_text_v1-dev_verbatim.json")
    stored = json.loads(written.read_text("utf-8"))
    assert stored["task"] == "verification"
    assert stored["report"]["metrics"]["false_positive_rate"]["value"] == 0.0
    assert stored["systems"]["method_version"] == "verbatim/2"
    assert stored["systems"]["extractor"].startswith("trafilatura/")
    # The short pages cannot contradict an absent sentence: the misses say so, with their code.
    assert {miss["code"] for miss in stored["misses"]} == {"not_found_partial_page"}
    leaderboard = (tmp_path / "results" / "LEADERBOARD.md").read_text("utf-8")
    assert "## verification_text_v1 · dev" in leaderboard
    assert "### Vérification" in leaderboard


def test_eval_verification_reports_a_bound_not_met_without_failing(tmp_path: Path) -> None:
    folder = dataset(tmp_path)
    split(folder)

    result = measure(tmp_path, folder, bounds="verification:\n  agreement: {min: 0.99}\n")

    assert result.exit_code == 0  # a measure, not a gate
    assert "bound NOT met: agreement" in result.output


def test_eval_verification_measures_the_test_half_only_while_it_is_locked(
    tmp_path: Path,
) -> None:
    folder = dataset(tmp_path)
    split(folder)
    (folder / "LOCK.json").unlink()

    result = measure(tmp_path, folder, "--split", "test")

    assert result.exit_code == 1
    assert "LOCK.json" in result.output
    assert not (tmp_path / "results").exists()
