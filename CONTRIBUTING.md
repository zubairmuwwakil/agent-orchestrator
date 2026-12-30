# How we work

`orc` is built by one person working with AI coding agents. Zubair Muwwakil owns the project, decides what gets built and merges every change. AI agents write much of the code and are credited for it.

## From idea to `main`

| Step | Who | What happens |
| --- | --- | --- |
| 1. Issue | Zubair, or an agent he asks | Says what is wrong or wanted, and how we'll know it's done. A typo can skip this step. |
| 2. Branch | Agent or Zubair | Starts from the latest `main`. One issue, one branch. |
| 3. Pull request | Whoever wrote the change | Links the issue, explains before and after, and stays small enough to read in one sitting. |
| 4. Checks | GitHub Actions | Runs the tests, lint and type checks. |
| 5. Review | Zubair, plus a second AI model for risky changes | Every comment gets a fix or an answer. |
| 6. Merge | Zubair only | Squash merge, then delete the branch. |

GitHub doesn't let people approve their own pull requests, and agents open theirs from Zubair's account. So there is no approval badge to look for: his review comments and the merge are the record. We don't add approvals or accounts to make it look otherwise.

### Risky changes get a second model

Changes to quota accounting, git safety or a vendor adapter's contract are reviewed by a model from a different vendor than the one that wrote them. The reviewer gets the task, the diff and the check results, never the author's transcript. Post its findings on the pull request and name the model. If an automated check can settle the question, write the check instead.

## Branches and commits

- Name branches `type/short-description`, such as `feat/review-gate` or `fix/quota-reset`.
- Write commits and pull request titles as [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `ci:` or `chore:`. The squash merge uses the pull request title as the commit on `main`.
- Agents sharing one computer each work in their own [git worktree](https://git-scm.com/docs/git-worktree), so switching branches never disturbs another session.

## Crediting AI

- A commit written with an AI agent ends with that agent's `Co-Authored-By` line. Keep those lines when squashing.
- Credit only who did the work. Don't add a person or a tool that had no part in it.
- Whoever merges is responsible for the change, whoever wrote it.

## Before you open a pull request

```sh
uv sync
uv run pytest -q
uv run ruff check .
uv run mypy orc
```

Tests marked `live` run real vendor tools and use real quota, so they are off by default. Run them with `uv run pytest -m live` when you change an adapter, and say so in the pull request.

Read [SPEC.md](SPEC.md) before changing behavior and the [development policy](docs/policies/development.md) before changing code. Agents never push to `main`, never merge, and never weaken a test to make it pass.
