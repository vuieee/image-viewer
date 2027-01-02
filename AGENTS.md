# wimgv Repository Rules

## Commit Message Format
- **Subject line:** Imperative mood, 50 characters or fewer (e.g., `Add spring animations and fix memory leak`).
- **Body:** Blank line after the subject, followed by a concise paragraph explaining what changed and why.

## Required Local QA Gate
Before committing or pushing code changes, run:

```powershell
.\scripts\qa.ps1
```

Use `.\scripts\qa.ps1 -SmokeTest` to also verify the compiled app starts cleanly with a responsive window. Do not commit or push if any warning, error, or QA check fails (`TreatWarningsAsErrors=true` is enforced locally and in CI).

## Release Workflow
- Pushes and pull requests to `main` run the QA gate only (no automatic GitHub Releases). Docs and preview assets (`**/*.md`, `LICENSE`, `.gitignore`, `.editorconfig`, `assets/**`) are ignored.
- Push a version tag (`git tag vX.Y.Z` then `git push origin vX.Y.Z`) to build `wimgvSetup.exe` and `wimgv-win-x64.zip`, and publish a GitHub Release with `- %s` bullets under `## What's Changed` and a `**Full Changelog**` compare link.
- Manual `workflow_dispatch` on `.github/workflows/release.yml` runs the QA gate and uploads an artifact-only installer build (no release published).
- Run `.github/workflows/store-msix.yml` manually after a release tag to pack the Microsoft Store MSIX (it automatically resolves the latest GitHub Release tag when `version` is left blank).
- Never force-rewrite old tagged commit history; edit past release notes in place via `gh release edit <tag> --notes-file <file>`.
