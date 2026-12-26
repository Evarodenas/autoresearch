#!/bin/sh
# The name the skill docs use. Same checks as CI.
cd "$(dirname "$0")/.." && exec python3 -m unittest discover -s tests "$@"
