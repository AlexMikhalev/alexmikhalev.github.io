# Agent notes

- Every published page must have a Markdown version that is linked from `llms.txt`. After publishing, run `bash .github/scripts/llms-md.sh` and commit the result; CI fails otherwise.
- `.nojekyll` must stay: without it GitHub Pages would render the generated `.md` files over the HTML pages.
