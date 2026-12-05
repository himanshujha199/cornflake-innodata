# marshmallow @ 4.4.0 (a38b7f6842042e65fd1a485ed152ca99f87880c0)
# Builds the repository at the recorded base commit; all of its existing tests pass here.
FROM python:3.12-slim

# Optional extra CA certificates (empty by default; see ca-certificates/README.md).
COPY ca-certificates/ /usr/local/share/ca-certificates/
RUN apt-get update && apt-get install -y --no-install-recommends git less ca-certificates \
 && update-ca-certificates && rm -rf /var/lib/apt/lists/*
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /repo
# Exactly the base commit, shallow: no later upstream history inside the environment.
RUN git init -q \
 && git remote add origin https://github.com/marshmallow-code/marshmallow.git \
 && git fetch -q --depth 1 origin a38b7f6842042e65fd1a485ed152ca99f87880c0 \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "a38b7f6842042e65fd1a485ed152ca99f87880c0" \
 && printf '*.egg-info/\n__pycache__/\n*.pyc\n.pytest_cache/\nbuild/\ndist/\n' >> .git/info/exclude

# The repository's own install command plus pinned test runner.
RUN pip install -e . simplejson==4.3.0 && pip install --no-cache-dir pytest==9.2.0 pytest-json-report==1.5.0
