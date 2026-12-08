---
name: echo-init
description: Initialize or maintain Echo Kit project adapters when the user explicitly requests Echo setup or project onboarding.
---

# Echo Init

1. Run `echo-kit guide echo-init` at first use and after an execution version change. For exported Skills, start with [core rules](../references/protocol.md#core-rules).
2. Inspect the project README, directory rules, existing Kit configuration, and startup, test and login entrypoints. For configured workspaces, use `echo-kit docs context PATH` for the rule chain. Reuse project-owned adapters and external instances.
3. Run `echo-kit --workspace PATH workspace init` if the workspace is absent. Configure only the requested capabilities. Keep team settings in `echo-kit.toml` and machine overrides in `.echo-kit/local.toml`.
4. Choose [human, AI interactive or repeatable acceptance](../references/protocol.md#acceptance-approaches). Add case metadata and an adapter only when repeatable evidence is needed. For requested project document setup, read the documents topic before `echo-kit docs setup`.
5. Run `echo-kit workspace check` and the smallest authorized validation. For authenticated checks, verify login, role and tenant separately. Report what was configured, verified or still needs preparation.

## Configure only what the task uses

Run `echo-kit guide echo-init --topic TOPIC` before using that capability. Exported copies can follow these links.

- `configuration` — [Shared, local and environment values](../references/protocol.md#shared-and-local-configuration) and [modular includes](../references/protocol.md#modular-configuration).
- `cases` — [Discover existing cases](../references/protocol.md#experiment-directory-and-layered-reading), then `echo-kit cases show CASE` for prerequisites and configuration sources. See the [adapter contract](../references/protocol.md#experiment-and-verification-subprocess).
- `services` — [Shared instances](../references/protocol.md#shared-service-instances), [startup](../references/protocol.md#parallel-service-startup), [lifetime](../references/protocol.md#managed-service-lifetime) and [occupancy](../references/protocol.md#shared-operations-local-user). Check `echo-kit operations list --unfinished` before changing resources.
- `browser` — Use `echo-kit browser up --url URL` for native headed Chrome. Use URL-only calls to navigate an existing session and `echo-kit browser exec --batch --compact` for several steps. Capture gzipped `trace-*.json.gz` only when requested via `--trace` or `browser.trace = true`. See [native browser](../references/protocol.md#visible-browser), [fast observation](../references/visual-observation.md), [external endpoints](../references/protocol.md#current-guides-and-release-notes) and [Windows tray](../references/protocol.md#windows-tray-viewer-080).
- `browser-compatibility` — For explicit Playwright/Docker use, install `uv tool install --upgrade "shinnjyuu-echo-kit[playwright]"` and read the [compatibility contract](../references/protocol.md#browser-and-records).
- `auth` — Prepare test identities explicitly, using the project's normal entrypoints and approved target. Follow [authentication](../references/protocol.md#authentication-subprocess) and [test identity preparation](../references/test-identities.md).
- `documents` — Use `echo-kit docs check --rules` after rule edits and `echo-kit docs check` after changes to registered entries. See [directory rules](../references/protocol.md#directory-documentation-and-rules) and [shared/private entries](../references/protocol.md#shared-and-private-project-documents).
- `visual` — Use fixed reference evidence for [prototype comparison](../references/visual-comparison.md). For user-visible changes, deliver key screenshots with usage captions. See [page change handoff](../references/protocol.md#page-change-handoff).
- `resources` — Inspect [resource usage](../references/protocol.md#resource-usage) or preview [disk reclamation](../references/protocol.md#disk-reclamation) when relevant. Declare only regenerable project caches.
- `updates` — Use `echo-kit --version` for the local entry, `echo-kit updates check --refresh` for a fresh release check, and `echo-kit skills export EMPTY_DIR` to compare and merge project copies. See [release routing](../references/protocol.md#latest-version-execution).

For unresolved behavior, follow [runtime debugging](../references/runtime-debugging.md) and validate the failing prerequisite before repeating the full flow.
