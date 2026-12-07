# SPDX-License-Identifier: AGPL-3.0-or-later
"""``LEADERBOARD.md``: the latest run of each config (docs/07-evaluation.md §7.4)."""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence

from paroles.domain.eval_retrieval import Interval, RetrievalResult, reranker_verdict

_QUALITY = (
    ("Recall@20", "recall@20"),
    ("nDCG@10", "ndcg@10"),
    ("P@5", "precision@5"),
    ("MRR", "mrr"),
    ("judged@10", "judged@10"),
)
_LATENCY = (("p50 (ms)", "p50"), ("p95 (ms)", "p95"))


def render_leaderboard(results: Mapping[str, RetrievalResult]) -> str:
    """``LEADERBOARD.md``: per dataset and split, the latest run of each config.

    ``results`` maps the file name of each result to it. The best figure of each column is in
    bold (highest for quality, lowest for latency); each row links to its JSON.
    """
    lines = [
        "# Classement des évaluations",
        "",
        "Généré par `paroles eval retrieval` ou `paroles eval leaderboard` : ne pas modifier à la "
        "main. Méthode : `docs/07-evaluation.md` §7.2–7.4 ; intervalles à 95 % par bootstrap sur "
        "les hypothèses.",
        "",
    ]
    if not results:
        lines.append(
            "Aucun résultat pour l'instant : lancer `paroles eval retrieval` "
            "(`docs/ops/eval-retrieval.md`)."
        )
        return "\n".join(lines) + "\n"
    latest: dict[tuple[str, str, str], tuple[str, RetrievalResult]] = {}
    for file_name, result in sorted(results.items()):
        key = (result.dataset, result.split, result.config.name)
        if key not in latest or (result.run_at, file_name) > (
            latest[key][1].run_at,
            latest[key][0],
        ):
            latest[key] = (file_name, result)
    # Configs that count relevance from another grade measure something else: their own table.
    groups: dict[tuple[str, str, int], list[tuple[str, RetrievalResult]]] = defaultdict(list)
    for (dataset, split, _), entry in sorted(latest.items()):
        groups[(dataset, split, entry[1].config.min_relevance)].append(entry)
    for (dataset, split, level), entries in sorted(groups.items()):
        threshold = "" if level == 1 else f" · pertinent si grade ≥ {level}"
        lines += [f"## {dataset} · {split}{threshold}", "", "### Recherche", ""]
        lines += _table(entries)
        lines += _verdicts(entries)
    return "\n".join(lines).rstrip("\n") + "\n"


def _table(entries: Sequence[tuple[str, RetrievalResult]]) -> list[str]:
    def quality(result: RetrievalResult, metric: str) -> Interval | None:
        return result.report.metrics.get(metric)

    def latency(result: RetrievalResult, metric: str) -> Interval | None:
        return result.report.latency_ms.get(metric)

    columns = [(title, metric, quality, max, 3) for title, metric in _QUALITY]
    columns += [(title, metric, latency, min, 0) for title, metric in _LATENCY]
    best: dict[str, str] = {}
    for _, metric, read, choose, digits in columns:
        values = [v.value for _, r in entries if (v := read(r, metric)) is not None]
        if values:
            best[metric] = _number(choose(values), digits)
    header = ["Configuration", *(c[0] for c in columns), "Date", "Révision", "Résultat"]
    rows = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    for file_name, result in entries:
        cells = [result.config.name]
        for _, metric, read, _, digits in columns:
            interval = read(result, metric)
            if interval is None:
                cells.append("–")
                continue
            value = _number(interval.value, digits)
            shown = f"**{value}**" if best.get(metric) == value else value
            low, high = _number(interval.low, digits), _number(interval.high, digits)
            cells.append(f"{shown} [{low}–{high}]")
        cells += [
            result.run_at.date().isoformat(),
            f"`{result.git_revision}`",
            f"[JSON]({file_name})",
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return [*rows, ""]


def _verdicts(entries: Sequence[tuple[str, RetrievalResult]]) -> list[str]:
    baselines = {r.config.baseline_key(): r for _, r in entries if r.config.reranker is None}
    lines: list[str] = []
    for _, result in entries:
        baseline = baselines.get(result.config.baseline_key())
        if result.config.reranker is None or baseline is None:
            continue
        verdict = reranker_verdict(baseline, result)
        decision = "conservé" if verdict.kept else "non retenu"
        gain = "–" if math.isnan(verdict.ndcg_gain) else f"{verdict.ndcg_gain:+.3f}"
        p95 = "–" if math.isnan(verdict.p95_ms) else f"{verdict.p95_ms:.0f} ms"
        lines.append(
            f"- {result.config.name} : nDCG@10 {gain} par rapport à "
            f"{baseline.config.name}, p95 {p95} → **{decision}** ({verdict.reason})"
        )
    if not lines:
        return []
    return ["Reranker (seuils : +0,02 de nDCG@10 et p95 sous 3 s, ADR-0004) :", "", *lines, ""]


def _number(value: float, digits: int) -> str:
    if math.isnan(value):
        return "–"
    return f"{value:.{digits}f}"
