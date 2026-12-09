# SPDX-License-Identifier: AGPL-3.0-or-later
"""``LEADERBOARD.md``: the latest run of each config (docs/07-evaluation.md §7.4)."""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence

from paroles.domain.eval_retrieval import Interval, RetrievalResult, reranker_verdict
from paroles.domain.eval_stance import Measure, StanceEvalResult
from paroles.domain.eval_topics import TopicsEvalResult

_QUALITY = (
    ("Recall@20", "recall@20"),
    ("nDCG@10", "ndcg@10"),
    ("P@5", "precision@5"),
    ("MRR", "mrr"),
    ("judged@10", "judged@10"),
    ("judged@20", "judged@20"),
)
_LATENCY = (("p50 (ms)", "p50"), ("p95 (ms)", "p95"))


type Result = RetrievalResult | StanceEvalResult | TopicsEvalResult


def render_leaderboard(results: Mapping[str, Result]) -> str:
    """``LEADERBOARD.md``: per dataset and split, the latest run of each config of each task.

    ``results`` maps the file name of each result to it. Under each dataset and split, a
    "Recherche" table, a "Position" table and a "Thèmes" table. The best figure of each column
    is in bold (highest for quality, lowest for flips, calibration error, latency and cost);
    each row links to its JSON.
    """
    lines = [
        "# Classement des évaluations",
        "",
        "Généré par `paroles eval retrieval`, `paroles eval stance`, `paroles eval topics` ou "
        "`paroles eval leaderboard` : ne pas modifier à la main. Méthode : "
        "`docs/07-evaluation.md` §7.2–7.4 ; intervalles à 95 % par bootstrap sur les hypothèses "
        "(sur les passages pour les thèmes).",
        "",
    ]
    if not results:
        lines.append(
            "Aucun résultat pour l'instant : lancer `paroles eval retrieval` "
            "(`docs/ops/eval-retrieval.md`) ou `paroles eval stance` (`docs/ops/eval-stance.md`)."
        )
        return "\n".join(lines) + "\n"
    latest: dict[tuple[str, str, str, str], tuple[str, Result]] = {}
    for file_name, result in sorted(results.items()):
        key = (result.task, result.dataset, result.split, result.config.name)
        if key not in latest or (result.run_at, file_name) > (
            latest[key][1].run_at,
            latest[key][0],
        ):
            latest[key] = (file_name, result)
    # Configs that count relevance from another grade measure something else: their own table.
    searches: dict[tuple[str, str, int], list[tuple[str, RetrievalResult]]] = defaultdict(list)
    positions: dict[tuple[str, str, int], list[tuple[str, StanceEvalResult]]] = defaultdict(list)
    themes: dict[tuple[str, str, int], list[tuple[str, TopicsEvalResult]]] = defaultdict(list)
    for (_, dataset, split, _), (file_name, result) in sorted(latest.items()):
        if isinstance(result, RetrievalResult):
            searches[(dataset, split, result.config.min_relevance)].append((file_name, result))
        elif isinstance(result, TopicsEvalResult):
            themes[(dataset, split, 1)].append((file_name, result))
        else:
            positions[(dataset, split, 1)].append((file_name, result))
    for dataset, split, level in sorted(searches.keys() | positions.keys() | themes.keys()):
        threshold = "" if level == 1 else f" · pertinent si grade ≥ {level}"
        lines += [f"## {dataset} · {split}{threshold}", ""]
        if entries := searches.get((dataset, split, level)):
            lines += ["### Recherche", ""]
            lines += _table(entries)
            lines += _verdicts(entries)
        if stance_entries := positions.get((dataset, split, level)):
            lines += ["### Position", ""]
            lines += _stance_table(stance_entries)
        if topic_entries := themes.get((dataset, split, level)):
            lines += ["### Thèmes", ""]
            lines += _topics_table(topic_entries)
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


_POSITION = (
    ("Macro-F1", "macro_f1", max),
    ("Inversions critiques", "critical_flip_rate", min),
    ("P(supports)", "precision_supports", max),
    ("P(contradicts)", "precision_contradicts", max),
    ("F1 hors sujet", "f1_off_topic", max),
    ("ECE", "ece", min),
)


def _stance_table(entries: Sequence[tuple[str, StanceEvalResult]]) -> list[str]:
    def figure(result: StanceEvalResult, metric: str) -> Measure | None:
        return result.report.metrics.get(metric)

    def latency(result: StanceEvalResult, metric: str) -> Measure | None:
        return result.report.latency_ms.get(metric)

    columns = [(title, metric, figure, choose, 3) for title, metric, choose in _POSITION]
    columns.append(("p95 (ms)", "p95", latency, min, 0))
    best: dict[str, str] = {}
    for _, metric, read, choose, digits in columns:
        values = [v.value for _, r in entries if (v := read(r, metric)) is not None]
        if values:
            best[metric] = _number(choose(values), digits)
    cheapest = _number(min(r.report.cost_per_search_eur for _, r in entries), 4)
    header = [
        "Configuration",
        *(c[0] for c in columns),
        "Erreurs",
        "Coût par recherche (€)",
        "Date",
        "Révision",
        "Résultat",
    ]
    rows = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    for file_name, result in entries:
        cells = [result.config.name]
        for _, metric, read, _, digits in columns:
            measure = read(result, metric)
            if measure is None:
                cells.append("–")
                continue
            value = _number(measure.value, digits)
            shown = f"**{value}**" if best.get(metric) == value else value
            low, high = _number(measure.low, digits), _number(measure.high, digits)
            cells.append(f"{shown} [{low}–{high}]")
        cost = _number(result.report.cost_per_search_eur, 4)
        cells += [
            f"{result.report.errors} / {result.report.cases}",
            f"**{cost}**" if cost == cheapest else cost,
            result.run_at.date().isoformat(),
            f"`{result.git_revision}`",
            f"[JSON]({file_name})",
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return [*rows, ""]


_THEMES = (
    ("Micro-F1", "micro_f1"),
    ("Macro-F1", "macro_f1"),
    ("Précision", "micro_precision"),
    ("Rappel", "micro_recall"),
)


def _topics_table(entries: Sequence[tuple[str, TopicsEvalResult]]) -> list[str]:
    best: dict[str, str] = {}
    for _, metric in _THEMES:
        values = [v.value for _, r in entries if (v := r.report.metrics.get(metric)) is not None]
        if values:
            best[metric] = _number(max(values), 3)
    cheapest = _number(min(r.report.cost_eur for _, r in entries), 4)
    header = [
        "Configuration",
        *(title for title, _ in _THEMES),
        "Passages",
        "Sans thème (annoté / prédit)",
        "Arbitrés",
        "Coût du run (€)",
        "Date",
        "Révision",
        "Résultat",
    ]
    rows = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    for file_name, result in entries:
        report = result.report
        cells = [result.config.name]
        for _, metric in _THEMES:
            measure = report.metrics.get(metric)
            if measure is None:
                cells.append("–")
                continue
            value = _number(measure.value, 3)
            shown = f"**{value}**" if best.get(metric) == value else value
            cells.append(f"{shown} [{_number(measure.low, 3)}–{_number(measure.high, 3)}]")
        cost = _number(report.cost_eur, 4)
        cells += [
            str(report.passages),
            f"{report.without_gold_topic} / {report.without_predicted_topic}",
            str(report.arbitrated),
            f"**{cost}**" if cost == cheapest else cost,
            result.run_at.date().isoformat(),
            f"`{result.git_revision}`",
            f"[JSON]({file_name})",
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return [*rows, ""]
