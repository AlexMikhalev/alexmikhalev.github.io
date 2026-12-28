#!/usr/bin/env bash
# GitHub Pages serves this repository as it is (.nojekyll), so the Markdown
# pages and llms.txt are committed next to the HTML.
#   bash .github/scripts/llms-md.sh          regenerate after publishing
#   bash .github/scripts/llms-md.sh --check  fail if missing, stale or unlinked (CI)
# admin/ is excluded: it is the login shell of the content manager, not a page.
# cl*.md are the hand-written sources of cl*.html: linked, never overwritten.
set -euo pipefail
cd "$(dirname "$0")/../.."
base=https://alexmikhalev.github.io
tool=.github/scripts/llms_md.py
exclude=(--exclude 'admin/index.html')
build() {
  python3 "$tool" build "$1" --base-url "$base" "${exclude[@]}" --authored 'cl*.html' \
    --title "Alex Mikhalev" \
    --summary "Personal site and blog of Alex Mikhalev."
}
if [ "${1:-}" != "--check" ]; then
  build .
  exit 0
fi
python3 "$tool" check . --base-url "$base" "${exclude[@]}"
fresh=$(mktemp -d)
trap 'rm -r "$fresh"' EXIT
git ls-files -z '*.html' 'cl*.md' | xargs -0 -I{} cp --parents {} "$fresh"
# Keep a hand-written introduction: only the generated list is rebuilt.
[ -f llms.txt ] && cp llms.txt "$fresh"/
build "$fresh" >/dev/null
stale=0
while IFS= read -r file; do
  cmp -s "$fresh/$file" "$file" || { echo "llms-md: $file is out of date" >&2; stale=1; }
done < <(cd "$fresh" && find . -name '*.md' -o -name llms.txt)
if [ "$stale" -ne 0 ]; then
  echo "llms-md: run bash .github/scripts/llms-md.sh and commit the result" >&2
  exit 1
fi
