#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# The backups of the database (roadmap S17, ADR-0029, docs/ops/restore.md). POSIX sh: it runs
# in the backup image (Debian, dash) and in the tests (macOS and Linux).
#
#   backup.sh        dump the database, encrypt it, upload it, then delete the old backups
#   backup.sh plan   read the names of the backups on stdin, print those to delete
#   backup.sh restore NAME|latest
#                    rebuild a new, empty database from a backup, as its owner
#                    (PAROLES_DATABASE_URL), with the private key at RESTORE_IDENTITY
#   backup.sh demo-dump
#                    write the dump of the demo on stdout: public data only (demo-tables.txt),
#                    from a database whose statements are all public and accounts all bots
set -eu

# The name of a backup: paroles-<UTC time of the dump>.dump.age. Any other file is never deleted.
BACKUP_NAME='^paroles-[0-9]{8}T[0-9]{6}Z\.dump\.age$'

# The number of the week (Monday to Sunday) of the day $1 (YYYYMMDD), counted from 1970: the
# days from 1970-01-01 (a Thursday) by the civil calendar, moved by 3 to start on a Monday.
week_of() {
	_year=${1%????}
	_month=${1#????}
	_day=${_month#??}
	_month=${_month%??}
	# 08 and 09 are not numbers for the shell's arithmetic (octal): drop the leading zero.
	_month=${_month#0}
	_day=${_day#0}
	if [ "$_month" -le 2 ]; then
		_year=$((_year - 1))
	fi
	_era=$((_year / 400))
	_year_of_era=$((_year - _era * 400))
	_day_of_year=$(((153 * ((_month + 9) % 12) + 2) / 5 + _day - 1))
	_day_of_era=$((_year_of_era * 365 + _year_of_era / 4 - _year_of_era / 100 + _day_of_year))
	echo $(((_era * 146097 + _day_of_era - 719468 + 3) / 7))
}

# Keep the newest backup of each of the 7 most recent days that have one, and the newest of
# each of the 4 most recent weeks that have one; print the other backups. It counts backups,
# not days: if the backups stop, the last ones stay.
plan() {
	grep -E "$BACKUP_NAME" | sort -r | {
		days=0
		weeks=0
		last_day=
		last_week=
		while IFS= read -r name; do
			day=${name#paroles-}
			day=${day%%T*}
			week=$(week_of "$day")
			keep=no
			if [ "$day" != "$last_day" ] && [ "$days" -lt 7 ]; then
				keep=yes
				days=$((days + 1))
				last_day=$day
			fi
			if [ "$week" != "$last_week" ] && [ "$weeks" -lt 4 ]; then
				keep=yes
				weeks=$((weeks + 1))
				last_week=$week
			fi
			if [ "$keep" = no ]; then
				printf '%s\n' "$name"
			fi
		done
	}
}

# The backups are encrypted to a public key (age1...); its private key stays off the server.
check_recipient() {
	case ${BACKUP_AGE_RECIPIENT:-} in
	AGE-SECRET-KEY-*)
		echo "BACKUP_AGE_RECIPIENT holds a private key: set the public key (age1...) in its place" \
			"and keep the private one off the server (docs/ops/restore.md)." >&2
		exit 2
		;;
	age1*) ;;
	*)
		echo "BACKUP_AGE_RECIPIENT must be the public key of the backups (age1...)." >&2
		exit 2
		;;
	esac
}

# The settings of libpq (PGHOST...) from a URL of the application,
# postgresql+psycopg://user:password@host:port/database: the password stays out of the command
# lines. The passwords of the server are hexadecimal (deploy/env.example), never URL-encoded.
connect_to() {
	_rest=${1#*://}
	_credentials=${_rest%%@*}
	_rest=${_rest#*@}
	_address=${_rest%%/*}
	export PGUSER="${_credentials%%:*}"
	export PGPASSWORD="${_credentials#*:}"
	export PGHOST="${_address%:*}"
	export PGPORT="${_address##*:}"
	export PGDATABASE="${_rest#*/}"
}

# pg_dump | age | rclone: the dump is never written in plain text. It is uploaded under a
# temporary name, then renamed: a remote never shows a backup cut short. Each command of the
# pipe leaves a mark when it fails (POSIX sh has no pipefail).
backup() {
	check_recipient
	remote=${BACKUP_REMOTE:?BACKUP_REMOTE is not set}
	connect_to "${PAROLES_APP_DATABASE_URL:?PAROLES_APP_DATABASE_URL is not set}"
	name="paroles-$(date -u +%Y%m%dT%H%M%SZ).dump.age"
	failed=$(mktemp -d)
	{ pg_dump --format=custom || : >"$failed/pg_dump"; } |
		{ age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" || : >"$failed/age"; } |
		{ rclone rcat "$remote/$name.partial" || : >"$failed/rclone"; }
	if [ -n "$(ls "$failed")" ]; then
		rclone deletefile "$remote/$name.partial" >/dev/null 2>&1 || :
		echo "Backup failed ($(ls "$failed" | tr '\n' ' ')): nothing was published, the older" \
			"backups are kept." >&2
		exit 1
	fi
	rclone moveto "$remote/$name.partial" "$remote/$name"
	echo "Backup written: $name"
	rclone lsf --files-only "$remote" | plan | while IFS= read -r old; do
		rclone deletefile "$remote/$old"
		echo "Old backup deleted: $old"
	done
}

# Into a new, empty database only: the backup is checked whole with the key before anything
# changes, then restored in one transaction (all or nothing), under the owner of this server.
# The role of the application is created without a login: the migrate service gives it one.
restore() {
	backup_name=${1:?usage: backup.sh restore NAME|latest}
	remote=${BACKUP_REMOTE:?BACKUP_REMOTE is not set}
	identity=${RESTORE_IDENTITY:-/run/age-identity}
	connect_to "${PAROLES_DATABASE_URL:?PAROLES_DATABASE_URL (the owner) is not set}"
	if [ "$backup_name" = latest ]; then
		backup_name=$(rclone lsf --files-only "$remote" | grep -E "$BACKUP_NAME" | sort | tail -n 1) || :
	fi
	if ! printf '%s\n' "$backup_name" | grep -Eq "$BACKUP_NAME"; then
		echo "Nothing was restored: no backup named '$backup_name' in $remote." >&2
		exit 1
	fi
	objects=$(psql -XAtq -c "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace")
	if [ "$objects" != 0 ]; then
		echo "The database $PGDATABASE is not empty ($objects objects in its schema public):" \
			"restore into a new, empty database only." >&2
		exit 1
	fi
	if ! rclone cat "$remote/$backup_name" | age --decrypt --identity "$identity" >/dev/null; then
		echo "Nothing was restored: $backup_name does not open with this key, or is cut short." >&2
		exit 1
	fi
	psql -Xq -v ON_ERROR_STOP=1 <<-'SQL'
		DO $$ BEGIN
		  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'paroles_app') THEN
		    CREATE ROLE paroles_app NOLOGIN;
		  END IF;
		END $$;
	SQL
	failed=$(mktemp -d)
	{ rclone cat "$remote/$backup_name" || : >"$failed/rclone"; } |
		{ age --decrypt --identity "$identity" || : >"$failed/age"; } |
		{
			pg_restore --no-owner --single-transaction --exit-on-error --dbname="$PGDATABASE" ||
				: >"$failed/pg_restore"
		}
	if [ -n "$(ls "$failed")" ]; then
		echo "Nothing was restored ($(ls "$failed" | tr '\n' ' ')): the database is still empty." >&2
		exit 1
	fi
	psql -Xq -v ON_ERROR_STOP=1 -c ANALYZE
	stamp=${backup_name#paroles-}
	stamp=${stamp%Z.dump.age}
	date=${stamp%T*}
	time=${stamp#*T}
	echo "Restored $backup_name into $PGDATABASE, owned by $PGUSER."
	echo "Data up to $(printf '%s-%s-%s %s:%s:%s' "${date%????}" "$(echo "$date" | cut -c5-6)" \
		"${date#??????}" "${time%????}" "$(echo "$time" | cut -c3-4)" "${time#????}") UTC," \
		"the time of the backup: redo the moderation decisions logged since (docs/ops/restore.md)."
	psql -XAtq -F ' ' -c "SELECT
		(SELECT count(*) FROM person), (SELECT count(*) FROM statement),
		(SELECT count(*) FROM passage), (SELECT count(embedding) FROM passage),
		(SELECT version_num FROM alembic_version)" | {
		read -r persons statements passages vectors migration
		echo "Persons: $persons, statements: $statements, passages: $passages" \
			"($vectors with a vector), migration $migration."
	}
	echo "Then start the migrate service: it lets paroles_app log in."
}

# The dump of the demo (docs/ops/demo.md), as the application role: the rows of the tables
# listed in demo-tables.txt only; a table that is not listed (a new one too) keeps its schema
# and loses its rows. Not encrypted: it is made to be published.
demo_dump() {
	connect_to "${PAROLES_APP_DATABASE_URL:?PAROLES_APP_DATABASE_URL is not set}"
	allowed=${DEMO_TABLES:-/usr/local/share/paroles/demo-tables.txt}
	# The rows of the tables kept are all dumped: a demo is made from a database built for it
	# (docs/ops/demo.md), whose statements are all public and whose accounts are all bots.
	hidden=$(psql -XAtq -c "SELECT 'statements: ' || (SELECT count(*) FROM statement
		WHERE visibility <> 'public') || ', passages: ' || (SELECT count(*) FROM passage
		WHERE visibility <> 'public')")
	if [ "$hidden" != "statements: 0, passages: 0" ]; then
		echo "Refused: not public, $hidden; a demo holds public data only (docs/ops/demo.md)." >&2
		exit 1
	fi
	persons=$(psql -XAtq -c "SELECT count(*) FROM app_user
		WHERE kind <> 'bot' OR email_hash IS NOT NULL OR email_encrypted IS NOT NULL")
	if [ "$persons" != 0 ]; then
		echo "Refused: accounts of persons or with an e-mail: $persons;" \
			"a demo holds the accounts of the bots only (docs/ops/demo.md)." >&2
		exit 1
	fi
	tables=$(psql -XAtq -c "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
	set --
	for table in $tables; do
		if ! grep -qxF "$table" "$allowed"; then
			set -- "$@" "--exclude-table-data=public.$table"
		fi
	done
	pg_dump --format=custom "$@"
}

case ${1:-} in
"") backup ;;
plan) plan ;;
restore) restore "${2:-}" ;;
demo-dump) demo_dump ;;
*)
	echo "usage: backup.sh [plan | restore NAME|latest | demo-dump]" >&2
	exit 2
	;;
esac
