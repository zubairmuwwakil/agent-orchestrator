# orc

`orc` hands a coding task to an AI agent, then checks the result itself instead of trusting the agent's word. If the checks fail, it retries with more effort or moves on to another model, and it keeps an eye on how much of each subscription is left.

It drives the official Claude Code, Codex and Antigravity command-line tools, so there are no API keys to manage and no vendor SDKs.

```mermaid
flowchart LR
  task(["orc 'fix the flaky test'"]) --> branch["New branch in<br/>a clean repository"]
  branch --> quota{"Quota left<br/>in this pool?"}
  quota -->|"no"| next["Next candidate"]
  next --> quota
  quota -->|"yes"| agent["Agent runs"]
  agent --> verify{"orc runs tests,<br/>lint and types"}
  verify -->|"pass"| done(["Diff and report<br/>for a person to review"])
  verify -->|"fail, skipped work<br/>or unclear"| effort["Same model,<br/>more effort"]
  verify -->|"fail, really tried"| next
  effort --> agent
```

A run stops after a fixed number of attempts, and it ends early if the agent changed a test file.

## Try it

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), and at least one of the three tools installed and signed in.

```sh
uv sync
cd examples/sample-python
../../.venv/bin/orc "make the tests pass"
../../.venv/bin/orc quota
../../.venv/bin/orc log
```

`orc` works on a new branch and saves prompts, transcripts and check output under `.orc/` in the target repository. It reads `orc.toml` from the target or a folder above it. `orc quota` shows how much of each pool is used and whether the number was reported by the vendor or estimated.

## Where it stands

| Milestone | What it adds | State |
| --- | --- | --- |
| M1 | One Claude Code lane with independent checks and retries | Built |
| M2 | Codex and Antigravity, escalation between models, quota tracking | Built |
| M3 | Review by a different vendor's model, and one-off consult questions | [Designed](docs/superpowers/specs/2026-09-08-m3-design.md), not built |
| M4 | GitHub Copilot | Planned |

[SPEC.md](SPEC.md) holds the design decisions and the reasons for them. [CONTRIBUTING.md](CONTRIBUTING.md) explains how changes are made and who, or what, makes them.
