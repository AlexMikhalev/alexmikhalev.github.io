# Agent notes

- Every published page must have a Markdown version that is linked from `llms.txt`. After publishing, run `bash .github/scripts/llms-md.sh` and commit the result; CI fails otherwise.
- GitHub Pages builds this site with Jekyll. Keep unpublished drafts listed under `exclude` in `_config.yml`; do not add `.nojekyll`, which would serve every committed file.
