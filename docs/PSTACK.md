# pstack for Claude Code agents

[pstack](https://github.com/cursor/plugins/tree/main/pstack) is the agent workflow plugin from Cursor (Lauren Tan, MIT licence). It supplies 60 skills, 2 subagents, and 22 playbooks for rigorous engineering work. This repository enables it for Claude Code. The plugin does not change the service code, the build, or the sync pipeline.

## Installed state on this PC

| Item | Value |
|---|---|
| Marketplace | `cursor-plugins` from `github.com/cursor/plugins` |
| Plugin | `pstack@cursor-plugins` |
| Version | `0.15.51` |
| Upstream commit | `200f83121db39557df1aaed3bd11738d6b4f2eff` |
| Scope | `user` (one installation for the Windows account) |
| Install path | `~/.claude/plugins/cache/cursor-plugins/pstack/0.15.51` |
| Model rule | `~/.claude/rules/pstack-models.md` |
| Components | 60 skills, 2 agents (`pstack:poteto-agent`, `pstack:comment-sicko`), 0 hooks, 0 MCP servers |
| Always-on context | about 4,863 tokens for the skill index |

The install used the Claude Code CLI:

```powershell
claude plugin marketplace add cursor/plugins --scope user --json
claude plugin install pstack@cursor-plugins --json
claude plugin details pstack
```

## Repository wiring

`.claude/settings.json` declares the marketplace and enables the plugin for every Claude Code session that starts in this repository:

```json
{
  "extraKnownMarketplaces": {
    "cursor-plugins": {
      "source": {
        "source": "github",
        "repo": "cursor/plugins"
      }
    }
  },
  "enabledPlugins": {
    "pstack@cursor-plugins": true
  }
}
```

Claude Code names the plugin skills with a prefix. Type `/pstack:poteto-mode` to start a rigorous task. Other entry points include `/pstack:interrogate` for a multi-model review, `/pstack:tdd` for a fix with a local test, `/pstack:unslop` for prose, and `/pstack:poteto-help` to pick a skill.

## Model rule

Claude Code loads every `.md` file in `~/.claude/rules/` into each new session. `~/.claude/rules/pstack-models.md` sets the reasoning budget (`large`, xhigh) and the per-role models, mapped through the plugin's Claude Code adapter (`docs/harness/claude-code.md`):

```text
# defaults: 3
# budget: large (xhigh)
feature, refactoring: opus xhigh
bug-fix: opus xhigh
perf-issue: opus xhigh
hillclimb: opus xhigh
judgment and prose: opus xhigh
arena runners: fable high, opus high, inherit-parent
arena cross-judge pool: opus high, inherit-parent
swarm workers: opus high
interrogate reviewers: fable high, opus high, inherit-parent
```

The rule takes effect in new sessions. Run `/pstack:setup-pstack` to change the budget or the roles. The adapter maps Cursor tool names to Claude Code: `Task` becomes `Agent`, `poteto-agent` becomes `pstack:poteto-agent`, `AskQuestion` becomes `AskUserQuestion`, and Cursor-only steps (Automations, Bugbot, cloud agents) are skipped with a one-line note.

## Rules that override pstack

The repository rules in [AGENTS.md](../AGENTS.md) and [README.md](../README.md) come before any pstack playbook:

- Do not edit, build, commit, switch branch, reset, or stash in the live folder (`review-implementation-20261221`).
- Do not push to `main`. Work in a separate worktree, push your own branch, and open a pull request. CI and the sync pipeline publish the change.
- Do not deploy, restart a service, or edit the release folder. Write "needs deploy" or "needs restart" in the pull request.
- Do not put books, catalogue data, credentials, personal data, hostnames, or addresses in the repository, an issue, or a pull request.
- Use ASD-STE100 for text. Do not add comments or docstrings to code.

## Update

1. Refresh the marketplace and update the plugin:

   ```powershell
   claude plugin marketplace update cursor-plugins
   claude plugin update pstack@cursor-plugins
   ```

2. Start a new Claude Code session. Run `claude plugin details pstack`. Check that the version and the component counts are correct.
3. Read the upstream [pstack changelog and README](https://github.com/cursor/plugins/tree/main/pstack) for new skill names, removed roles, or changed defaults. If a role changed, run `/pstack:setup-pstack` again and update the model rule.
4. Update the version and commit in the table above through a pull request.

## Check

```powershell
claude plugin list | Select-String -Pattern "pstack" -Context 0,4
claude plugin details pstack | Select-Object -First 12
Test-Path "$HOME\.claude\rules\pstack-models.md"
```

Expected: `pstack@cursor-plugins`, version `0.15.51`, status `enabled`, 60 skills and 2 agents, and `True` for the model rule path.
