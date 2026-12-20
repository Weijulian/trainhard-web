#!/usr/bin/env bash
# Prints a small result folder as base64 tar.gz between markers into the job log, so results can be
# recovered from the log when an artefact download is not possible. Skips folders above 3 MB.
set -euo pipefail
dir="${1:?Ordner fehlt}"
[ -d "$dir" ] || { echo "kein Ordner $dir"; exit 0; }
bytes="$(tar -czf - -C "$dir" . | wc -c)"
if [ "$bytes" -gt 3145728 ]; then echo "Archiv $bytes Bytes – zu groß fürs Log, nur Artefakt."; exit 0; fi
echo "===PROBE-ARCHIVE-BEGIN $bytes==="
tar -czf - -C "$dir" . | base64 -w 0
echo
echo "===PROBE-ARCHIVE-END==="
