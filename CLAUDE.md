# CLAUDE.md

Guidance for agents working in this repository.

`README.md` is the content: how to reach the Canvas LMS API with a token, with an admin developer key, or
through the instructor's logged-in browser session, and how to install and guard `canvas-cli`.

- Keep it institution-neutral. A Canvas host, a course ID, or anything else specific to one school or one
  course goes in that course's repository.
- Never commit a token, a session cookie, or anything pulled from Canvas that identifies a student.
- Confirm with the user before any write to a live course.

## CI

Every workflow is a thin caller of a reusable workflow in
[`Morrison-Lab/gha`](https://github.com/Morrison-Lab/gha), pinned at `@v2`:
`claude-review.yml` (automated PR review), `claude-bot.yml` (`@claude` mentions),
`check-secrets.yml` (gitleaks over the full history), `check-typos.yml`,
`check-junk-files.yml`, `lint-workflows.yml` (actionlint and zizmor, configured by
`.github/zizmor.yml`), and the warn-only `check-new-line-breaks.yml` and
`check-ai-tells.yml`. `.github/dependabot.yml` keeps the action pins current.
