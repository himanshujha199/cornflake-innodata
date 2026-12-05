# click @ 8.5.1 (cf19179e8e2fd54c601378cec9e0d21bb12b6fb1)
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
 && git remote add origin https://github.com/pallets/click.git \
 && git fetch -q --depth 1 origin cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1" \
 && printf '*.egg-info/\n__pycache__/\n*.pyc\n.pytest_cache/\nbuild/\ndist/\n' >> .git/info/exclude

# The repository's own install command plus pinned test runner.
RUN pip install -e . && pip install --no-cache-dir pytest==9.2.0 pytest-json-report==1.5.0
