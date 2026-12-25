#!/bin/sh
# ci-plan.sh — which of the slow jobs does this push or pull request need?
# Prints build=, unisense= and version= for $GITHUB_OUTPUT.
#
# A new version always gets everything. Anything else is compared with the
# "nightly" tag, which only moves after a run in which every test passed: a
# change that failed earlier is therefore tested again, not forgotten.
set -u
cd "$(dirname "$0")/.."
ver="$(tr -d '[:space:]' < luci-theme-uniwrt/ucode/template/themes/uniwrt/version)"
build=false unisense=false why=""

if [ "${GITHUB_EVENT_NAME:-push}" = pull_request ]; then
	git fetch -q --depth=1 origin "${GITHUB_BASE_REF:-main}" || why="no base to compare with"
elif [ "${GITHUB_EVENT_NAME:-push}" != push ] || [ "${GITHUB_REF_TYPE:-branch}" = tag ]; then
	why="started by hand or by a tag"
elif ! git ls-remote --exit-code --tags origin "refs/tags/v$ver" >/dev/null; then
	why="new version $ver"
else
	git fetch -q --depth=1 origin refs/tags/nightly || why="no nightly to compare with"
fi
if [ -z "$why" ]; then
	files="$(git diff --name-only FETCH_HEAD HEAD)" || why="could not compare"
fi

if [ -n "$why" ]; then
	build=true unisense=true
else
	for f in $files; do
		case "$f" in
			README.md|CLAUDE.md|LICENSE*|.gitignore|docs/*|.github/release-notes/*|.github/ISSUE_TEMPLATE/*|scripts/dev.sh) ;;
			tests/unisense/*) unisense=true ;;
			luci-theme-uniwrt/root/*|scripts/*connect*) build=true unisense=true ;;
			.github/workflows/*|scripts/ci-plan.sh) build=true unisense=true ;;
			*) build=true ;;                      # when in doubt, build
		esac
	done
	why="changed files"
fi
echo "[plan] $why: build=$build unisense=$unisense" >&2
printf 'build=%s\nunisense=%s\nversion=%s\n' "$build" "$unisense" "$ver"
