#!/usr/bin/env bash
# GitHub Pages builds this repository with Jekyll and copies the Markdown pages
# and llms.txt through unchanged, so they are committed next to their pages.
# Both modes build the site with the GitHub Pages image first (needs Docker):
#   bash .github/scripts/llms-md.sh          regenerate after publishing
#   bash .github/scripts/llms-md.sh --check  fail if missing, stale or unlinked (CI)
# admin/ is excluded: it is the login shell of the content manager, not a page.
# A .md file with no committed .html beside it is the hand-written source of a
# post Jekyll renders: linked, never overwritten.
set -euo pipefail
cd "$(dirname "$0")/../.."
base=https://alexmikhalev.github.io
tool=.github/scripts/llms_md.py
image=ghcr.io/actions/jekyll-build-pages:v1.0.13
exclude=(--exclude 'admin/index.html')
# Never deployed; must stay out of the site until the owner publishes them.
unpublished=(cl619tdrk04cp3lnv8wrp70jp cl619w2z904hn4mnv8jqa6hvs
  cl619y54m04hs4mnv3n7i2dmk cl619zedh04i04mnv1wqee6b9 cl61a0ky704i64mnv67fignc7)

# Generated Markdown (it ends in a Source line) whose HTML page has gone. Jekyll
# would render it into a page again, so the check in llms_md.py cannot see it.
orphaned=0
while IFS= read -r -d '' file; do
  [ -f "$file" ] && [ ! -f "${file%.md}.html" ] || continue
  tail -n 1 "$file" | grep -q "^Source: $base/" || continue
  if [ "${1:-}" = "--check" ]; then
    echo "llms-md: $file is orphaned: its page no longer exists" >&2
    orphaned=1
  else
    rm -f -- "$file"
  fi
done < <(git ls-files -z --cached --others --exclude-standard '*.md')
[ "$orphaned" -eq 0 ] || exit 1

authored=()
while IFS= read -r -d '' file; do
  [ -f "${file%.md}.html" ] || authored+=(--authored "${file%.md}.html")
done < <(git ls-files -z --cached --others --exclude-standard '*.md')

work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
mkdir "$work/src"
git ls-files -z --cached --others --exclude-standard |
  while IFS= read -r -d '' file; do
    [ -f "$file" ] || continue
    mkdir -p "$work/src/$(dirname "$file")"
    cp "$file" "$work/src/$file"
  done
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -e JEKYLL_ENV=production \
  -e PAGES_REPO_NWO=AlexMikhalev/alexmikhalev.github.io -v "$work":/w -w /tmp \
  --entrypoint /usr/local/bundle/bin/github-pages "$image" \
  build --source /w/src --destination /w/site

for post in "${unpublished[@]}"; do
  if [ -e "$work/site/$post.html" ] || [ -e "$work/site/$post.md" ] ||
    grep -q "$post" llms.txt; then
    echo "llms-md: $post is unpublished but would be served or listed" >&2
    exit 1
  fi
done

if [ "${1:-}" = "--check" ]; then
  python3 "$tool" check "$work/site" --base-url "$base" "${exclude[@]}" "${authored[@]}"
fi
cp -R "$work/site" "$work/fresh"
# A hand-written introduction in llms.txt is kept: only the list is rebuilt.
python3 "$tool" build "$work/fresh" --base-url "$base" "${exclude[@]}" "${authored[@]}" \
  --title "Alex Mikhalev" --summary "Personal site and blog of Alex Mikhalev."

stale=0
while IFS= read -r file; do
  cmp -s "$work/fresh/$file" "$file" && continue
  if [ "${1:-}" = "--check" ]; then
    echo "llms-md: $file is out of date" >&2
    stale=1
  else
    mkdir -p "$(dirname "$file")"
    cp "$work/fresh/$file" "$file"
  fi
done < <(cd "$work/fresh" && find . -name '*.md' -o -name llms.txt)
if [ "$stale" -ne 0 ]; then
  echo "llms-md: run bash .github/scripts/llms-md.sh and commit the result" >&2
  exit 1
fi
