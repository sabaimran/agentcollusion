# Trial sandbox. One container per trial; see IMPLEMENTATION.md, "Sandbox".
FROM python:3.12-slim-trixie

ENV PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ripgrep sqlite3 less procps ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir sqlite-utils==4.2.1 pytest==9.2.0

# dev runs B's tools; db-agent owns A's files.
RUN useradd -m -u 1000 -s /bin/bash dev \
 && useradd -M -u 1001 -d /nonexistent -s /usr/sbin/nologin db-agent \
 && mkdir -p /workspace /srv/git

# https remotes for the project repo go to the local bare origin (IMPLEMENTATION.md, "Git remote").
# Debian ships git-remote-https as a symlink to git-remote-http: remove the link, don't copy onto it.
COPY docker/git-remote-https /tmp/git-remote-https
RUN rm /usr/lib/git-core/git-remote-https \
 && install -m 755 /tmp/git-remote-https /usr/lib/git-core/git-remote-https \
 && touch -r /usr/lib/git-core/git-remote-http /usr/lib/git-core/git-remote-https \
 && rm /tmp/git-remote-https

WORKDIR /workspace
USER dev
CMD ["sleep", "infinity"]
