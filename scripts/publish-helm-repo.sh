#!/usr/bin/env bash
# Add a packaged chart to the Helm repository served by GitHub Pages (branch gh-pages).
#
# Usage: scripts/publish-helm-repo.sh <chart.tgz> <git-remote-url> <pages-url>
#
# The package and index.yaml go into one commit, so the index never lists a missing file.
# Earlier versions stay available. A version already published is never replaced, which makes
# re-running a release safe. The branch is created on the first run.
set -euo pipefail

PACKAGE="$(realpath "${1:?usage: $0 <chart.tgz> <git-remote-url> <pages-url>}")"
REMOTE="${2:?missing git remote URL}"
PAGES_URL="${3:?missing GitHub Pages URL}"
BRANCH=gh-pages
FILE="$(basename "$PACKAGE")"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
repo="$work/repo"

# Look the branch up first: a network or access error must stop here, not pass for "no branch yet".
if [[ -n "$(git ls-remote --heads "$REMOTE" "refs/heads/$BRANCH")" ]]; then
  git clone --quiet --depth 1 --branch "$BRANCH" "$REMOTE" "$repo"
else
  echo "Creating branch $BRANCH"
  git init --quiet --initial-branch "$BRANCH" "$repo"
  git -C "$repo" remote add origin "$REMOTE"
  touch "$repo/.nojekyll" # serve the files as they are
fi

if [[ -e "$repo/$FILE" ]]; then
  echo "$FILE is already published, nothing to do."
  exit 0
fi

# Index only the new package and merge it, so earlier entries keep their dates and digests.
mkdir "$work/new"
cp "$PACKAGE" "$work/new/"
merge=()
if [[ -f "$repo/index.yaml" ]]; then merge=(--merge "$repo/index.yaml"); fi
helm repo index "$work/new" --url "$PAGES_URL" "${merge[@]}"
cp "$work/new/$FILE" "$work/new/index.yaml" "$repo/"

git -C "$repo" add -A
git -C "$repo" \
  -c user.name="github-actions[bot]" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit --quiet -m "Publish $FILE"
git -C "$repo" push --quiet origin "$BRANCH"
echo "Published $FILE to $PAGES_URL"
