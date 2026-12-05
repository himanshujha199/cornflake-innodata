"""The task environment: one self-contained Dockerfile, shared by every task package and by the
factory's own internal test runs (so what we validate is exactly what Harbor builds).

It builds the repository at the recorded base commit from the public GitHub URL (shallow fetch of that
exact commit, so no later upstream history is present), installs it with its own tooling, and pins the
test runner versions.

Corporate TLS proxies: the package ships an EMPTY `ca-certificates/` directory. For local builds behind
a TLS-inspecting proxy, `local_context()` copies the environment into a temp dir and adds the extra
CA certificates from `docker/certs/` there. Shipped task packages never contain a certificate.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from .config import DOCKER_DIR, RepoSpec

GIT_EXCLUDES = ["*.egg-info/", "__pycache__/", "*.pyc", ".pytest_cache/", "build/", "dist/"]

CA_README = """Optional extra CA certificates (*.crt) for building behind a TLS-inspecting proxy.
Empty on purpose: nothing here is needed on a normal network.
"""


def dockerfile(spec: RepoSpec) -> str:
    from .profiles import profile_for
    prof = profile_for(spec)
    sha = spec.base_commit
    excludes = "\\n".join(GIT_EXCLUDES)
    return f"""# {spec.name} @ {spec.ref} ({sha})
# Builds the repository at the recorded base commit; all of its existing tests pass here.
FROM {prof.base_image(spec)}

# Optional extra CA certificates (empty by default; see ca-certificates/README.md).
COPY ca-certificates/ /usr/local/share/ca-certificates/
RUN apt-get update && apt-get install -y --no-install-recommends {' '.join(prof.apt_packages)} \\
 && update-ca-certificates && rm -rf /var/lib/apt/lists/*
{prof.env()}

WORKDIR /repo
# Exactly the base commit, shallow: no later upstream history inside the environment.
RUN git init -q \\
 && git remote add origin {spec.url} \\
 && git fetch -q --depth 1 origin {sha} \\
 && git checkout -q FETCH_HEAD \\
 && test "$(git rev-parse HEAD)" = "{sha}" \\
 && printf '{excludes}\\n' >> .git/info/exclude

# The repository's own install command plus pinned test runner.
{prof.install(spec)}
"""


def write_env_dir(dst: Path, spec: RepoSpec) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "Dockerfile").write_text(dockerfile(spec))
    ca = dst / "ca-certificates"
    ca.mkdir(exist_ok=True)
    for old in ca.glob("*.crt"):
        old.unlink()  # never ship a certificate
    (ca / "README.md").write_text(CA_README)
    return dst


def local_context(env_dir: Path) -> Path:
    """Temp copy of an environment dir with local proxy CAs added (for building on this machine)."""
    tmp = Path(tempfile.mkdtemp(prefix="tf-envctx-"))
    shutil.copytree(env_dir, tmp, dirs_exist_ok=True)
    (tmp / "ca-certificates").mkdir(exist_ok=True)
    for crt in (DOCKER_DIR / "certs").glob("*.crt"):
        shutil.copy(crt, tmp / "ca-certificates" / crt.name)
    return tmp
