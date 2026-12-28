#!/usr/bin/env bash
# Rename polybind to connective in existing projects.
#   migrate-from-polybind.sh [--dry-run] <project-dir>...
# Each project must be a clean git work tree, so `git diff` shows every change and `git reset --hard` undoes it.
# Afterwards, in each project: pip install -U connective && cnv upgrade
set -euo pipefail

min=0.14.0
dry=0
if [ "${1:-}" = "--dry-run" ]; then dry=1; shift; fi
[ $# -gt 0 ] || { echo "usage: $0 [--dry-run] <project-dir>..." >&2; exit 2; }

rename() { local s=${1//polybind/connective}; s=${s//Polybind/Connective}; printf '%s' "${s//POLYBIND/CONNECTIVE}"; }

sha() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d ' ' -f 1; }

migrate() {
    cd "$1"
    git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "$1: not a git work tree" >&2; return 1; }
    cd "$(git rev-parse --show-toplevel)"
    [ -z "$(git status --porcelain)" ] || { echo "$1: commit or stash your changes first" >&2; return 1; }

    local file new i
    # Vendored files that nobody edited by hand have their hash in polybind.lock or in a VENDORED stamp. After the
    # rename the record gets the new hash, so connective may replace them. A file you did edit keeps a mismatch.
    local records=() pristine=() hashes=()
    while IFS= read -r file; do records+=("$file"); done < <(git ls-files polybind.lock '*/polybind/VENDORED')
    if [ ${#records[@]} -gt 0 ]; then
        while IFS= read -r -d '' file; do
            case "$file" in *polybind*) ;; *) continue ;; esac
            [ -f "$file" ] || continue
            i=$(sha "$file")
            if grep -q "$i" "${records[@]}"; then pristine+=("$file"); hashes+=("$i"); fi
        done < <(git ls-files -z)
    fi

    while IFS= read -r -d '' file; do
        case "$file" in *CHANGELOG*) continue ;; esac
        [ -f "$file" ] && [ ! -L "$file" ] && grep -Iqi polybind "$file" || continue
        if [ "$dry" = 1 ]; then echo "would edit: $file"; continue; fi
        perl -pi -e '
            s{mohammadraziei/polybind}{zerocost-dev/connective}gi;
            s{\bpolybind\s*(?:==|~=|>=)\s*[0-9][0-9.]*(?:\s*,\s*<=?\s*[0-9.]+)?}{connective>='"$min"'}g;
            s/polybind/connective/g; s/Polybind/Connective/g; s/POLYBIND/CONNECTIVE/g;
        ' "$file"
    done < <(git ls-files -z)

    while IFS= read -r -d '' file; do
        new=$(rename "$file")
        [ "$new" != "$file" ] || continue
        if [ "$dry" = 1 ]; then echo "would rename: $file -> $new"; continue; fi
        mkdir -p "$(dirname "$new")"
        git mv "$file" "$new"
    done < <(git ls-files -z)
    if [ "$dry" = 0 ]; then
        for ((i = 0; i < ${#pristine[@]}; i++)); do
            new=$(sha "$(rename "${pristine[$i]}")")
            for file in "${records[@]}"; do
                perl -pi -e "s/${hashes[$i]}/$new/g" "$(rename "$file")"
            done
        done
    fi
    # the older layout, without a lock: `vendor` writes these files again
    while IFS= read -r file; do
        echo "$1: then run: cnv vendor $(dirname "$(dirname "$file")")"
    done < <(git ls-files '*/connective/VENDORED' '*/polybind/VENDORED')
    echo "$1: done"
}

status=0
for project in "$@"; do
    (migrate "$project") || status=1
done
exit $status
