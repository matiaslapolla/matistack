# changelog

**Use for:** changelogs, release notes, commit messages, pull request titles.
**Voice:** formal, serious, respectful, matter-of-fact. The format is fixed and a tool can parse it.

## Rules

1. A changelog is for people. Do not paste the commit log into it.
2. Give one entry for each version, the latest first, with its date in ISO 8601 (`2026-03-14`). Keep an "Unreleased" section at the top.
3. Group the changes under Added, Changed, Deprecated, Removed, Fixed and Security.
4. Always list each deprecation, each removal and each breaking change.
5. A commit message starts with `<type>[optional scope]: <description>`. Use `feat` for a new feature and `fix` for a bug fix. The scope is a noun in parentheses.
6. The description is a short summary of the change. The body starts one blank line after it.
7. Mark a breaking change with `!` before the colon, or with a `BREAKING CHANGE:` footer.

## Example

- Do: `feat(lang): add Polish language` (Conventional Commits)
- Don't: `updated some stuff`

## Sources

- Keep a Changelog 1.1.0: https://keepachangelog.com/en/1.1.0/
- Conventional Commits 1.0.0: https://www.conventionalcommits.org/en/v1.0.0/
