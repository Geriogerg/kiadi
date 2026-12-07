# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreement between the annotators of an evaluation set (docs/07-evaluation.md §7.1).

Targets: 30 % of the items annotated twice, every item of a sensitive hypothesis annotated
twice, and a stance alpha of at least 0.67 to publish. The adjudicator's labels are not counted:
they come after the disagreement.

- The **stance alpha**, the one held to the threshold, counts the passages that every annotator
  found relevant: agreeing that a passage is off the subject says nothing of the stance labels,
  and pools are mostly off-subject passages.
- The **label alpha** counts every double-annotated passage, a passage judged off the subject
  taking the value ``off_subject``: an annotator who sees no stance disagrees with one who does.
- The relevance kappa measures the agreement on the relevance itself.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from paroles.domain.agreement import (
    UndefinedAgreementError,
    cohen_kappa,
    confusion_matrix,
    krippendorff_alpha_nominal,
)
from paroles.domain.eval_set import ADJUDICATOR, Annotation, Hypothesis, JudgedItem, Relevance

ALPHA_THRESHOLD = 0.67
OFF_SUBJECT = "off_subject"
STANCE_VALUES = ("supports", "contradicts", "nuanced", "off_topic", OFF_SUBJECT)


@dataclass(frozen=True, slots=True)
class AgreementReport:
    items: int
    annotated: int
    double: int
    sensitive_annotated: int
    sensitive_double: int
    stance_units: int  # double-annotated passages every annotator found relevant
    stance_alpha: float | None
    stance_alpha_undefined: str | None
    label_alpha: float | None
    label_alpha_undefined: str | None
    relevance_kappa: float | None
    relevance_kappa_undefined: str | None
    confusion: list[list[int]]  # rows: first annotator of each item, columns: second


def stance_value(annotation: Annotation) -> str:
    return str(annotation.stance) if annotation.stance is not None else OFF_SUBJECT


def measure_agreement(
    items: Sequence[JudgedItem], hypotheses: Sequence[Hypothesis]
) -> AgreementReport:
    sensitive = {hypothesis.id for hypothesis in hypotheses if hypothesis.sensitive}
    annotated = double = sensitive_annotated = sensitive_double = 0
    units: list[list[str]] = []
    stances: list[list[str]] = []
    pairs: list[tuple[Annotation, Annotation]] = []
    for item in items:
        labels = sorted(
            (a for a in item.annotations if a.annotator != ADJUDICATOR),
            key=lambda annotation: annotation.annotator,
        )
        if not labels:
            continue
        annotated += 1
        is_sensitive = item.hypothesis_id in sensitive
        sensitive_annotated += is_sensitive
        if len(labels) < 2:  # noqa: PLR2004 (a pair)
            continue
        double += 1
        sensitive_double += is_sensitive
        units.append([stance_value(annotation) for annotation in labels])
        if all(annotation.relevance is not Relevance.OFF_SUBJECT for annotation in labels):
            stances.append([stance_value(annotation) for annotation in labels])
        pairs.append((labels[0], labels[1]))

    alpha, alpha_undefined = _measured(lambda: krippendorff_alpha_nominal(stances))
    label_alpha, label_alpha_undefined = _measured(lambda: krippendorff_alpha_nominal(units))
    kappa, kappa_undefined = _measured(
        lambda: cohen_kappa(
            [(first.relevance, second.relevance) for first, second in pairs],
            categories=list(Relevance),
            weights="linear",
        )
    )
    return AgreementReport(
        items=len(items),
        annotated=annotated,
        double=double,
        sensitive_annotated=sensitive_annotated,
        sensitive_double=sensitive_double,
        stance_units=len(stances),
        stance_alpha=alpha,
        stance_alpha_undefined=alpha_undefined,
        label_alpha=label_alpha,
        label_alpha_undefined=label_alpha_undefined,
        relevance_kappa=kappa,
        relevance_kappa_undefined=kappa_undefined,
        confusion=confusion_matrix(
            [(stance_value(first), stance_value(second)) for first, second in pairs],
            STANCE_VALUES,
        ),
    )


def _measured(measure: Callable[[], float]) -> tuple[float | None, str | None]:
    try:
        return measure(), None
    except UndefinedAgreementError as exc:
        return None, str(exc)
