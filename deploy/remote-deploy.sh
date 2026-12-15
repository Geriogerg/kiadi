#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# The server side of a deploy (roadmap S17, docs/ops/deploy.md). The deploy job of
# .github/workflows/deploy.yml runs it over ssh as the forced command of its key, in
# ~/.ssh/authorized_keys of the account that deploys:
#   command="/opt/paroles/deploy/remote-deploy.sh",restrict ssh-ed25519 AAAA... deploy
# It reads "deploy <release tag> <GitHub user>" (SSH_ORIGINAL_COMMAND) and, on its standard
# input, the token that pulls the image of the API from GHCR. POSIX sh.
#
# In this order: the files of the release (git), its images (the API pulled, the site and the
# backups built here), a backup when the schema changes, then the migrations and the services.
# If the site does not answer, the previous release comes back, unless a migration ran: the old
# code is never started on a newer schema.
set -eu

RELEASE='^v[0-9]+\.[0-9]+\.[0-9]+$'

# A value of .env (the settings of the server, next to the compose file).
setting() {
	sed -n "s/^$1=//p" .env | tail -n 1
}

# Write the release in .env, where the daily job and the operator's commands read it. The file
# is rewritten in place: it keeps its owner and its mode (600).
record_version() {
	_settings=$(sed "s/^PAROLES_VERSION=.*/PAROLES_VERSION=$1/" .env)
	printf '%s\n' "$_settings" >.env
	export PAROLES_VERSION="$1"
}

compose() {
	docker compose --file docker-compose.prod.yml "$@"
}

checkout() {
	git checkout --quiet --detach --force "refs/tags/$1"
}

# The token lives as long as the job that sent it; it is never written on the server.
fetch_images() {
	docker login ghcr.io --username "$1" --password-stdin >/dev/null || return 1
	_status=0
	{ compose pull api && compose build web backup; } || _status=1
	docker logout ghcr.io >/dev/null || :
	return "$_status"
}

# Through the proxy, as a visitor reaches it (the health check needs no password).
healthy() {
	_domain=$(setting SITE_DOMAIN)
	_tries=0
	while [ "$_tries" -lt "${DEPLOY_HEALTH_TRIES:-30}" ]; do
		if curl --fail --silent --show-error --max-time 10 \
			--resolve "$_domain:443:127.0.0.1" "https://$_domain/healthz" >/dev/null; then
			return 0
		fi
		_tries=$((_tries + 1))
		sleep "${DEPLOY_HEALTH_DELAY:-5}"
	done
	return 1
}

start() {
	compose up --detach --wait --wait-timeout 600 && healthy
}

main() {
	set -f # the words of the command are never file names
	# shellcheck disable=SC2086 # split into words on purpose, each checked below
	set -- ${SSH_ORIGINAL_COMMAND:-}
	if [ "$#" -ne 3 ] || [ "$1" != deploy ] ||
		! printf '%s\n' "$2" | grep -Eq "$RELEASE" ||
		! printf '%s\n' "$3" | grep -Eq '^[A-Za-z0-9-]+$'; then
		echo "usage: deploy vX.Y.Z GITHUB_USER (a release tag)" >&2
		exit 2
	fi
	tag=$2
	actor=$3
	cd -P "$(dirname "$0")/.."
	previous=$(setting PAROLES_VERSION)
	if ! printf '%s\n' "$previous" | grep -Eq "$RELEASE"; then
		previous= # the first deploy
	fi
	echo "Deploying $tag (running: ${previous:-nothing})."

	git fetch --quiet --force origin "refs/tags/$tag:refs/tags/$tag"
	checkout "$tag"
	export PAROLES_VERSION="$tag" # compose reads the shell before .env
	if ! fetch_images "$actor"; then
		[ -z "$previous" ] || checkout "$previous"
		echo "Deploy stopped: the images of $tag could not be pulled or built; nothing changed." >&2
		exit 1
	fi

	migrates=no
	if [ -n "$previous" ] &&
		! git diff --quiet "refs/tags/$previous" "refs/tags/$tag" -- backend/migrations; then
		migrates=yes
		echo "$tag changes the schema: a backup first."
		if ! compose run --rm -T backup; then
			checkout "$previous"
			echo "Deploy stopped: the backup before the migration failed; nothing changed." >&2
			exit 1
		fi
	fi
	record_version "$tag"
	if start; then
		echo "Deployed $tag."
		return 0
	fi

	if [ "$migrates" = yes ]; then
		echo "Deploy of $tag failed after its migration. The code of $previous is not started" \
			"on the new schema: deploy a fix, or restore the backup taken just before" \
			"(docs/ops/restore.md)." >&2
		exit 1
	fi
	if [ -z "$previous" ]; then
		echo "Deploy of $tag failed, and no release ran before it." >&2
		exit 1
	fi
	echo "Deploy of $tag failed: bringing back $previous." >&2
	checkout "$previous"
	record_version "$previous"
	if start; then
		echo "$previous runs again." >&2
	else
		echo "$previous does not answer either: see docs/ops/deploy.md." >&2
	fi
	exit 1
}

# One line: the shell reads it whole before it runs, so a deploy that rewrites this file (a new
# release) never makes it read the rest of a different file.
main; exit $?
