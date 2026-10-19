---
name: toggle-pbip-views
description: Create or modify Power BI PBIP/PBIR pages so a bookmark navigator switches between overlapping visual groups without replacing existing visuals. Use when a user asks to alternate tables, charts, or other objects in the same canvas area; build mutually exclusive report views with bookmarks; group existing objects; or reproduce that workflow with the repository Power BI CLI for inspection, validation, Desktop reload, and DAX checks.
---

# Toggle PBIP Views

Build mutually exclusive canvas views with groups, bookmarks, and a bookmark navigator. Preserve every existing visual unless the user explicitly asks to replace it.

## Preflight

1. Locate the `.pbip`, report folder, page, and target visuals.
2. Locate the repository CLI, normally `tools/pbi-cli/bin/Debug/net8.0/pbi.dll`. Build `tools/pbi-cli/PbiCli.csproj` only when the DLL is absent or stale.
3. Run `dotnet <pbi.dll> --help`. Use only commands present in that output; do not assume bookmark support.
4. Inspect the project and focused page nodes:

```powershell
dotnet <pbi.dll> inspect --project <report.pbip>
dotnet <pbi.dll> inspect --project <report.pbip> --node "pages/<page-id>"
```

5. Record each existing visual ID, parent group, position, query fields, filters, and formatting before editing.

If the PBIP files are untracked, do not rely on Git for recovery. Never delete, rename, reuse, or replace an existing visual ID to create a new view.

## Model the views

- Represent each bookmark state with one top-level visual group.
- Reuse an existing group when it already represents a complete state.
- Create new IDs for every new group, visual, bookmark, bookmark group, and navigator.
- Give groups and bookmarks clear user-facing names.
- Give overlapping groups the same global bounds.
- Keep child coordinates relative to their parent group.
- When one view contains several visuals, preserve their relative layout inside its group.

Example: if view A occupies the area used by tables B and C together, group B and C and place group A over the same bounds. Do not turn B or C into A.

## Implement with the CLI boundary

Prefer a CLI command when `--help` explicitly exposes the required operation. The current CLI can inspect, validate, reload Desktop, create basic visuals, and run DAX, but it may not support groups, bookmarks, or bookmark navigators.

When bookmark operations are unsupported, read [references/pbir-pattern.md](references/pbir-pattern.md) and edit the PBIR JSON directly:

1. Preserve the complete JSON of existing visuals. Change only `parentGroupName` when grouping is required.
2. Add the new group and new visual directories with fresh IDs.
3. Set one group visible and the alternate group hidden initially.
4. Create one bookmark per state with `applyOnlyToTargetVisuals: true` and `suppressData: true`.
5. Target both groups and all their descendants so visibility changes are self-contained.
6. Store only the inverse group visibility in each bookmark; do not capture report data or slicer state.
7. Create a bookmark navigator bound to the bookmark group and select the default bookmark.

Use `add-visual` only when its generated layout and field contract fit the task. It does not justify overwriting an existing visual.

## Validate

1. Parse every modified JSON file.
2. Re-run `inspect` and confirm:
   - the expected number of visual groups and children;
   - all original visual IDs still exist;
   - all new visuals have fresh IDs and the intended parent;
   - no new unresolved semantic references appeared.
3. Run:

```powershell
dotnet <pbi.dll> validate --project <report.pbip> --offline
```

Separate pre-existing warnings from new failures.

4. When measures or data determine the new visual contents, validate them against the open model:

```powershell
dotnet <pbi.dll> dax --query '<DAX query>' --format json
```

5. If Power BI Desktop has the project open, run `desktop --action manifest`, then `desktop --action reload`. Use `--model` only when model files changed.
6. Observe both navigator states in Desktop and verify that each shows one complete group and hides the other.

If Desktop reload fails, report the exact error and do not save a stale open report over the edited files. Distinguish file-level validation from live Desktop validation.

## Handoff

Report the two view names, preserved original IDs, new IDs, CLI commands used, and validation result. Mention any pre-existing validator warnings or Desktop reload blocker separately.
