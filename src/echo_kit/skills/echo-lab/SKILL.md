---
name: echo-lab
description: Run and compare Echo Kit experiments when the user explicitly requests an experiment or Lab execution.
---

# Echo Lab

1. Run `echo-kit guide echo-lab` at first use and after an execution version change. For exported Skills, start with [core rules](../references/protocol.md#core-rules).
2. State the hypothesis and required evidence. Use `echo-kit cases list --query TEXT` and `echo-kit cases show CASE` to reuse a project case and read its prerequisites. Read the shared project entry with `echo-kit docs show shared` if registered. See [acceptance approaches](../references/protocol.md#acceptance-approaches).
3. Check `echo-kit operations list --unfinished` and the readiness of any required services. Lab uses the existing case interpreter. Prepare needed services, login or browsers explicitly.
4. Run once as a smoke check. Add variants or repetitions when needed to answer the hypothesis.

   ```sh
   echo-kit --workspace PATH --actor "experiment purpose" --json lab run CASE --repeat 1
   echo-kit --workspace PATH --actor "experiment purpose" --json lab compare CASE --variants baseline candidate --repeat 3
   ```

5. Use `echo-kit runs list --case CASE` to find history, `echo-kit runs show ID` for the selected record, and `echo-kit runs compare LEFT RIGHT` for checks and metrics. Review artifacts before reporting or sharing. A single run is a smoke check.
6. For model experiments, specify the task count before expanding. Start with representative samples and check contracts, units, references and saved results. Stop on confirmed structural failures. Report actual requests, retries, wall time and model usage when known. Keep incomplete samples and record strategy changes. See [economical model experiments](../references/protocol.md#economical-model-experiments).

## Read by capability

Run `echo-kit guide echo-lab --topic TOPIC` before using that capability. Exported copies can follow these links.

- `cases` — [Discovery and layered reading](../references/protocol.md#experiment-directory-and-layered-reading), [adapter and cleanup contract](../references/protocol.md#experiment-and-verification-subprocess) and [runtime debugging](../references/runtime-debugging.md).
- `configuration` — Check `configuration_sources` in `cases show CASE` before editing [shared/local settings](../references/protocol.md#shared-and-local-configuration) or [modular includes](../references/protocol.md#modular-configuration).
- `services` — [Shared instances](../references/protocol.md#shared-service-instances), [startup](../references/protocol.md#parallel-service-startup), [lifetime](../references/protocol.md#managed-service-lifetime) and [occupancy](../references/protocol.md#shared-operations-local-user). Use `service_access="exclusive"` when concurrent cases could interfere with data. Finished operation records with released reservations archive under `operations/archive/` and remain accessible through `operations show ID`.
- `auth` — [Authentication](../references/protocol.md#authentication-subprocess) and [test identities](../references/test-identities.md) for cases that need them.
- `browser` — Use `echo-kit browser observe --url URL` for one-off appearance checks. In native sessions, `echo-kit browser up --url URL` can navigate without restarting, and `echo-kit browser exec --batch --compact` runs multiple actions in one request. Trace is opt-in (`--trace` or `browser.trace = true`). See [native browser](../references/protocol.md#visible-browser), [fast observation](../references/visual-observation.md), [external endpoints](../references/protocol.md#current-guides-and-release-notes) and [Windows tray](../references/protocol.md#windows-tray-viewer-080).
- `browser-compatibility` — Explicit Playwright browser cases require `shinnjyuu-echo-kit[playwright]`. See the [browser adapter contract](../references/protocol.md#browser-and-records).
- `visual` — Use a fixed baseline and selected requirement lines for [prototype comparison](../references/visual-comparison.md). For changes to user-visible pages, include key screenshots and brief instructions. See [page change handoff](../references/protocol.md#page-change-handoff).
- `documents` — Read `echo-kit docs context PATH` for module rules. See [directory rules](../references/protocol.md#directory-documentation-and-rules) and [shared/private entries](../references/protocol.md#shared-and-private-project-documents).
- `resources` — Use [resource accounting](../references/protocol.md#resource-usage) on demand. Pin evidence with `echo-kit resources keep UNIT_ID` before any authorized [disk reclamation](../references/protocol.md#disk-reclamation).
- `updates` — Check the actual version in the run record. `echo-kit --version` and `--help` report the local entry. See [release checks and cache](../references/protocol.md#latest-version-execution).
