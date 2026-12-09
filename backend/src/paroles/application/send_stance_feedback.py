# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record a reader's feedback on the stance label of a passage of a search (roadmap S12).

The reader names a search and one of its passages, never a label: the label is the one the
search shows, stored under the search's own method. Nothing about the reader is kept, so a
label, not a client, holds a bounded number of feedbacks.
"""

from collections.abc import Callable

from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConflictError, FeedbackLimitError, NotFoundError
from paroles.domain.feedback import clean_comment
from paroles.domain.ids import ClaimQueryId, PassageId
from paroles.domain.stance import JudgmentKey
from paroles.ports.repositories import UnitOfWork


class SendStanceFeedback:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], *, per_label_limit: int) -> None:
        self._uow_factory = uow_factory
        self._per_label_limit = per_label_limit

    async def run(
        self,
        query_id: ClaimQueryId,
        passage_id: PassageId,
        *,
        suggested_label: StanceLabel,
        comment: str | None = None,
    ) -> None:
        """Record that a reader finds the label of ``passage_id`` in the search wrong.

        Raises:
            InvariantViolationError: If the comment is too long or holds hidden characters.
            NotFoundError: If there is no such search, or the passage is not one of its own.
            ConflictError: If the search shows no label for the passage (not classified).
            FeedbackLimitError: If the label already holds as much feedback as it may.
        """
        comment = clean_comment(comment)
        async with self._uow_factory() as uow:
            query = await uow.claim_queries.get(query_id)
            if query is None or passage_id not in query.passage_ids:
                raise NotFoundError(f"no passage {passage_id} in search {query_id}")
            stance = query.method.stance
            judgment = None
            if stance is not None:
                key = JudgmentKey(
                    hypothesis_hash=query.hypothesis_hash,
                    engine=stance.engine,
                    engine_version=stance.engine_version,
                    prompt_version=stance.prompt_version,
                )
                judgment = await uow.stance_feedback.lock_judgment(passage_id, key)
            if judgment is None:
                raise ConflictError(f"passage {passage_id} has no label in search {query_id}")
            if await uow.stance_feedback.count(judgment) >= self._per_label_limit:
                raise FeedbackLimitError(f"the label of passage {passage_id} holds its limit")
            await uow.stance_feedback.add(judgment, suggested_label, comment)
            await uow.commit()
