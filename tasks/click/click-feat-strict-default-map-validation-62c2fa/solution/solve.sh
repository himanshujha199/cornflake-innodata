#!/bin/bash
set -euo pipefail
cd /repo
git apply --whitespace=nowarn "$(cd "$(dirname "$0")" && pwd)/solution.diff"
