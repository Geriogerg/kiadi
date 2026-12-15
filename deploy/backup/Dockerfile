# syntax=docker/dockerfile:1
# The image of the backups and of the restore (roadmap S17, ADR-0029, docs/ops/restore.md): the
# client tools of the database at the version of the server, age (encryption, Debian package)
# and rclone (upload; the official build, a static binary). Built on the server from this
# folder alone: `docker compose --file docker-compose.prod.yml build backup`.
FROM rclone/rclone:1.76.1 AS rclone

FROM pgvector/pgvector:0.8.7-pg18-bookworm
RUN apt-get update \
    && apt-get install --yes --no-install-recommends age \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY --chmod=755 backup.sh /usr/local/bin/
# The tables whose rows the demo dump holds (backup.sh demo-dump).
COPY demo-tables.txt /usr/local/share/paroles/
# The user of the base image, not root; the database server of the image never starts here.
USER postgres
ENTRYPOINT []
CMD ["backup.sh"]
