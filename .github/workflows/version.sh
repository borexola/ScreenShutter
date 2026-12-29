#!/usr/bin/env bash
# The version of this run, for both installers. A tag must say VERSION; on beta it becomes VERSION-beta.<run number>,
# written into screenshutter/__init__.py of this checkout only. Prints it and gives it to GITHUB_OUTPUT.
set -euo pipefail
file=screenshutter/__init__.py
version=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$file")
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "VERSION in $file is '$version', not X.Y.Z" >&2; exit 1; }
case "${GITHUB_REF:-}" in
  refs/tags/v*)
    [ "$GITHUB_REF_NAME" = "v$version" ] || { echo "tag $GITHUB_REF_NAME, program $version" >&2; exit 1; } ;;
  refs/heads/beta)
    version="$version-beta.${GITHUB_RUN_NUMBER:?}"
    sed -i "s/^VERSION = \".*\"$/VERSION = \"$version\"/" "$file"
    grep -qx "VERSION = \"$version\"" "$file" ;;
esac
echo "version $version"
[ -z "${GITHUB_OUTPUT:-}" ] || echo "version=$version" >> "$GITHUB_OUTPUT"
