#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# The daily job of the server (roadmap S17, docs/ops/deploy.md), run by paroles-daily.timer from
# the clone of the repository. POSIX sh.
#
# In this order: the purge (docs/legal/retention.md), so that the backup holds nothing the
# retention periods no longer allow; the acknowledgments and the decisions on contributions a
# mail server did not take; the backup; the LLM budget. A failed step does not stop the others: it mails the operator its
# name (`paroles ops job-failed`), and the job ends in error.
set -u
cd -P "$(dirname "$0")/.."

failed=0

compose_run() {
	docker compose --file docker-compose.prod.yml run --rm -T "$@"
}

step() {
	name=$1
	shift
	if ! compose_run "$@"; then
		failed=1
		echo "Daily job: $name failed." >&2
		if ! compose_run ops paroles ops job-failed "$name"; then
			echo "Daily job: the operator could not be warned that $name failed." >&2
		fi
	fi
}

step purge ops paroles ops purge
step acknowledge-pending ops paroles moderation acknowledge-pending
step notify-pending ops paroles moderation notify-pending
step backup backup
step budget-alert ops paroles ops budget-alert
exit "$failed"
