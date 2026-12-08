---
name: echo-workbench
description: Manage Echo Kit services or perform API and browser verification when the user explicitly requests Workbench or acceptance testing.
---

# Echo Workbench

1. Run `echo-kit guide echo-workbench` at first use and after an execution version change. For exported Skills, start with [core rules](../references/protocol.md#core-rules).
2. Confirm workspace and environment. Read the shared entry (`echo-kit docs list`, then `echo-kit docs show shared`) and module rules.
3. Run `echo-kit operations list --unfinished` and `echo-kit services status NAME`. Reuse healthy instances and project entrypoints.
4. Choose the smallest [acceptance approach](../references/protocol.md#acceptance-approaches).
   - **Human** — Prepare needed services, give the business URL and brief checks, and report awaiting human acceptance.
   - **AI interactive** — Keep one owned browser session. Confirm the target and any required account, role and tenant, then check the visible page and exercise the requested behavior.
   - **Repeatable** — Discover with `echo-kit cases list --query TEXT`, read `echo-kit cases show CASE`, run `echo-kit verify run CASE`, then inspect `echo-kit runs show ID`. Verify prepares the case's declared dependencies.
5. For user-visible changes, show key current screenshots with where, what changed and how to use it. Report the actual checks, failed or unverified scope, and outstanding cleanup. See [page change handoff](../references/protocol.md#page-change-handoff).

## Native browser loop

Read the browser topic first. Keep the same workspace, environment and actor. Example in PowerShell.

```powershell
echo-kit browser up --url URL --service NAME
echo-kit browser exec -- snapshot -c
'[["get","url"],["snapshot","-c"]]' | echo-kit --json browser exec --batch --compact
echo-kit browser exec -- screenshot --ready-selector "main"
echo-kit browser down
```

- `echo-kit browser up --url URL` navigates an existing session without restarting it. Supply service and auth preparation on the initial start. To change preparation, inspect and close the owned session first.
- Batch reads JSON command token arrays in one CLI/IPC round trip. Check step results after a failure. Use private stdin for sensitive input. `browser exec` skips update checks.
- Native Chrome trace is off by default. Enable it at startup with `--trace` or `browser.trace = true` for gzipped `trace-*.json.gz` on close.
- Use `echo-kit browser observe --url URL --service NAME` for retained visual observation. Keep the current page state between actions and use images from the matching response. Check a page-specific visible marker before dependent actions. Inspect [blank-page diagnostics](../references/visual-observation.md#page-readiness-and-blank-evidence) when blocked.
- Playwright/Docker compatibility requires the optional `shinnjyuu-echo-kit[playwright]` extra and explicit backend selection. Verify client version and a minimal connection before running legacy flows.
- Close the browser at the end and leave reusable services available. Finished operations with no reservations archive under `operations/archive/`.

## Read by capability

Run `echo-kit guide echo-workbench --topic TOPIC` before using that capability. Exported copies can follow these links.

- `browser` — [Native commands](../references/protocol.md#visible-browser), [fast observation](../references/visual-observation.md), [external endpoints](../references/protocol.md#current-guides-and-release-notes) and [Windows tray](../references/protocol.md#windows-tray-viewer-080).
- `browser-compatibility` — [Explicit compatibility](../references/protocol.md#browser-and-records) and [legacy Python helper](../references/interactive-session.md).
- `visual` — Use `browser observe --reference` for HTML/URL baselines and `--spec` plus `docs read` for selected requirements. Inspect affected regions, capture a fixed reference, compare and report per-item evidence. See [visual comparison](../references/visual-comparison.md).
- `services` — [Shared instances](../references/protocol.md#shared-service-instances), [startup](../references/protocol.md#parallel-service-startup), [lifetime](../references/protocol.md#managed-service-lifetime) and [occupancy](../references/protocol.md#shared-operations-local-user).
- `auth` — [Authentication](../references/protocol.md#authentication-subprocess) and [test identity preparation](../references/test-identities.md) when needed.
- `cases` — [Discovery](../references/protocol.md#experiment-directory-and-layered-reading), [adapter contract](../references/protocol.md#experiment-and-verification-subprocess) and [runtime debugging](../references/runtime-debugging.md).
- `configuration` — [Shared, local and environment edits](../references/protocol.md#shared-and-local-configuration) and [modular includes](../references/protocol.md#modular-configuration).
- `documents` — [Shared/private entries](../references/protocol.md#shared-and-private-project-documents) and [directory rules](../references/protocol.md#directory-documentation-and-rules).
- `resources` — [Resource usage](../references/protocol.md#resource-usage) or [disk reclamation](../references/protocol.md#disk-reclamation) on demand.
- `updates` — [Local version/help and release routing](../references/protocol.md#latest-version-execution). PyPI checks reuse successful results for 30 minutes by default. Use `echo-kit updates check --refresh` for a fresh check.

For an explicitly requested all-workspace emergency stop, run `echo-kit --json emergency stop --all` and report stopped, already exited and unconfirmed targets plus pending operation IDs. See [emergency scope](../references/protocol.md#emergency-stop).
