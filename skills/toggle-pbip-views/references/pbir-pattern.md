# PBIR View Toggle Pattern

Use this pattern only when the repository CLI does not expose group, bookmark, and navigator creation. Copy schema versions and object conventions from the target report rather than forcing the versions shown in another project.

## Contents

- [Required invariants](#required-invariants)
- [Group and child relationship](#group-and-child-relationship)
- [Bookmark metadata](#bookmark-metadata)
- [Bookmark state](#bookmark-state)
- [Bookmark navigator](#bookmark-navigator)
- [CLI verification sequence](#cli-verification-sequence)

## Required invariants

- Existing visual IDs and their full `visual` objects remain intact.
- Each state is represented by one top-level group.
- New visuals receive new IDs.
- Both groups share the same global canvas bounds.
- Child positions are relative to their parent group.
- Each bookmark changes only the visibility of the participating groups.
- Bookmark targets include both groups and every child.

For two states, the visibility matrix must be:

| Bookmark | Group A | Group B |
| --- | --- | --- |
| View A | visible | hidden |
| View B | hidden | visible |

## Group and child relationship

Create a group visual under the page `visuals` directory:

```json
{
  "$schema": "<copy the page visual schema>",
  "name": "<group-b-id>",
  "position": {
    "x": 392,
    "y": 216,
    "z": 2100,
    "height": 848,
    "width": 1512,
    "tabOrder": 7004
  },
  "visualGroup": {
    "displayName": "View B",
    "groupMode": "ScaleMode"
  },
  "isHidden": true
}
```

Every child references its group. Preserve all other child properties:

```json
{
  "name": "<new-child-id>",
  "position": {
    "x": 0,
    "y": 0,
    "z": 0,
    "height": 304,
    "width": 1512,
    "tabOrder": 6001
  },
  "visual": {
    "visualType": "tableEx"
  },
  "parentGroupName": "<group-b-id>"
}
```

If an existing state is not grouped, add a new group and add only `parentGroupName` to its existing visual files. Do not replace their query, formatting, filters, IDs, or positions.

## Bookmark metadata

Create or extend `definition/bookmarks/bookmarks.json`:

```json
{
  "$schema": "<copy the report bookmark metadata schema>",
  "items": [
    {
      "name": "<bookmark-group-id>",
      "displayName": "View selector",
      "children": [
        "<view-a-bookmark-id>",
        "<view-b-bookmark-id>"
      ]
    }
  ]
}
```

Preserve unrelated bookmark items when the file already exists.

## Bookmark state

Create one `.bookmark.json` file per state. The following fragment shows View A:

```json
{
  "$schema": "<copy the report bookmark schema>",
  "displayName": "View A",
  "name": "<view-a-bookmark-id>",
  "options": {
    "applyOnlyToTargetVisuals": true,
    "targetVisualNames": [
      "<group-a-id>",
      "<group-a-child-1-id>",
      "<group-a-child-2-id>",
      "<group-b-id>",
      "<group-b-child-1-id>",
      "<group-b-child-2-id>"
    ],
    "suppressData": true
  },
  "explorationState": {
    "version": "1.11",
    "activeSection": "<page-id>",
    "sections": {
      "<page-id>": {
        "visualContainers": {},
        "visualContainerGroups": {
          "<group-a-id>": {
            "isHidden": false
          },
          "<group-b-id>": {
            "isHidden": true
          }
        }
      }
    }
  }
}
```

View B uses the same targets and reverses the two `isHidden` values. Do not capture filters or slicer state for a visibility-only switch.

## Bookmark navigator

Create a `bookmarkNavigator` visual and bind it to the bookmark group:

```json
{
  "$schema": "<copy the page visual schema>",
  "name": "<navigator-id>",
  "position": {
    "x": 392,
    "y": 152,
    "z": 4000,
    "height": 48,
    "width": 520,
    "tabOrder": 7005
  },
  "visual": {
    "visualType": "bookmarkNavigator",
    "objects": {
      "bookmarks": [
        {
          "properties": {
            "bookmarkGroup": {
              "expr": {
                "Literal": {
                  "Value": "'<bookmark-group-id>'"
                }
              }
            },
            "selectedBookmark": {
              "expr": {
                "Literal": {
                  "Value": "'<view-a-bookmark-id>'"
                }
              }
            }
          }
        }
      ]
    },
    "drillFilterOtherVisuals": true
  },
  "howCreated": "InsertVisualButton"
}
```

Copy navigator styling from the target report when one already exists. Otherwise keep the styling minimal and make every label readable at the report's normal zoom.

## CLI verification sequence

```powershell
dotnet <pbi.dll> inspect --project <report.pbip> --node "pages/<page-id>"
dotnet <pbi.dll> inspect --project <report.pbip> --node "report/bookmarks"
dotnet <pbi.dll> validate --project <report.pbip> --offline
dotnet <pbi.dll> desktop --action manifest
dotnet <pbi.dll> desktop --action reload
```

After inspection, assert that:

1. both original IDs are still present;
2. both groups have the expected child count;
3. the bookmark target lists contain all participants;
4. the two bookmarks have inverse group visibility;
5. new visuals introduce no unresolved semantic references.

When live data matters, add a focused `dax --query` or `dax --file` check. A successful DAX query validates model results, not bookmark interaction; verify the interaction separately in Desktop.
