#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# make demo (roadmap S17, docs/ops/demo.md): the site on a public dump, in its own compose
# project (docker-compose.demo.yml). POSIX sh, macOS and Linux.
#
#   DEMO_VERSION   the release the dump goes with (vX.Y.Z): its API image is pulled
#   DEMO_DUMP      the dump: a file, or an http(s) address to download it from
#   DEMO_SHA256    its checksum, published with it: a dump that differs is refused
# The dump is restored once, into the empty database of the demo; after that, the demo starts
# again as it was, and needs neither DEMO_DUMP nor DEMO_SHA256.
set -eu
cd -P "$(dirname "$0")/.."

demo_dir=${DEMO_DIR:-data/demo}
allowed=deploy/backup/demo-tables.txt

compose() {
	docker compose --file docker-compose.demo.yml --project-name paroles-demo "$@"
}

sha256() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | cut -d ' ' -f 1
	else
		shasum -a 256 "$1" | cut -d ' ' -f 1
	fi
}

# The dump, checked: its checksum, then what it holds (the rows of the listed tables only).
verified_dump() {
	dump=${DEMO_DUMP:?DEMO_DUMP: the file or the address of the demo dump}
	expected=${DEMO_SHA256:?DEMO_SHA256: the checksum published with the dump}
	case $dump in
	http://* | https://*)
		mkdir -p "$demo_dir"
		file="$demo_dir/paroles-demo.dump"
		curl --fail --location --silent --show-error --output "$file.partial" "$dump"
		mv "$file.partial" "$file"
		;;
	*) file=$dump ;;
	esac
	actual=$(sha256 "$file")
	if [ "$actual" != "$expected" ]; then
		echo "Refused: $file has the checksum $actual, not $expected (DEMO_SHA256)." >&2
		exit 1
	fi
	held=$(compose exec -T db pg_restore --list <"$file" |
		sed -n 's/^[0-9]*; [0-9]* [0-9]* TABLE DATA public \([a-z0-9_]*\) .*/\1/p')
	for table in $held; do
		if ! grep -qxF "$table" "$allowed"; then
			echo "Refused: the dump holds rows of $table, which a demo never holds ($allowed)." >&2
			exit 1
		fi
	done
}

version=${DEMO_VERSION:?DEMO_VERSION: the release of the dump, vX.Y.Z}
if ! printf '%s\n' "$version" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
	echo "DEMO_VERSION must be a release tag (vX.Y.Z), not $version." >&2
	exit 2
fi
export PAROLES_VERSION="$version"

compose up --detach --wait db
tables=$(compose exec -T db psql --username paroles --dbname paroles -XAtq \
	--command "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
if [ "$tables" = 0 ]; then
	verified_dump
	# The grants of the dump name the application role; a restore tried again finds it there.
	compose exec -T db psql --username paroles --dbname paroles -Xq -v ON_ERROR_STOP=1 <<-'SQL'
		DO $$ BEGIN
		  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'paroles_app') THEN
		    CREATE ROLE paroles_app NOLOGIN;
		  END IF;
		END $$;
	SQL
	compose exec -T db pg_restore --no-owner --single-transaction --exit-on-error \
		--username paroles --dbname paroles <"$file"
	echo "Demo data restored from $file."
else
	echo "The database of the demo is already filled: the demo starts again as it was."
fi
compose up --detach --wait --wait-timeout 600
echo "Demo ready: http://localhost:${DEMO_WEB_PORT:-3100} (make demo-down to stop it)."
