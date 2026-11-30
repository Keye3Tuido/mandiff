---
name: mandiff
description: Use when a reader wants to learn how to read a Git diff and understand the architecture and implementation behind a change, including AI-written code.
---

# ManDiff

Teach the reader how to work from a Git diff back to the architecture and implementation. Use the actual change as a worked example so the reader can follow the same method on their own. Follow the conversation language and deliver one standalone HTML report.

## Capture and explain

```sh
python3 scripts/mandiff.py prepare --explain --repo <repo> --unstaged
# Read inventory.json and the frozen diff. Fill explanation.json.
python3 scripts/mandiff.py explain <report-directory>
```

Use the requested selector (`--staged`, `--uncommitted`, `--commit REV`, `--range BASE..HEAD`, or `--patch FILE`). A merge needs `--parent N`. Keep the reviewed repository read-only. Use `--output` for a specific writable directory outside it. The capture command prints the actual draft path. See [capture details](references/compiler-workflow.md#1-prepare) for unusual selectors and [redaction](references/evidence-protocol.md) for private values.

1. Put the main change and its effect in a one- or two-sentence `summary`. Then introduce the affected architecture. Explain the entry point, ownership of the relevant state, and how the components work together. When several files matter, add a short `structure` list in reading order, starting with the entry point. Give each row the repo-relative `file`, its `role` in this change, and an optional `symbol`. Include unchanged files that explain the path. Add `evidence` with one captured ID for that file when it gives the reader a useful starting point in the diff. Use `overview` for how the pieces interact, with one diagram if it clarifies the flow. A local change can use `overview` alone.
2. Group hunks by responsibility or feature. Keep one behavior together across files. A batch may include supporting tests when they explain that behavior. Keep distinct responsibilities separate, even when they are implemented in one file. Assign each inventory evidence ID exactly once.
3. In each substantive batch, briefly explain the behavior in `explanation` and put the code walkthrough in `notes`, a map from an evidence ID assigned to the batch to short Markdown text or to a list of line notes. In a note, name the file or symbol and tell the reader what to compare in the `-` and `+` lines. Follow a concrete input through the old and new code, using unchanged context to reach the return value, state update, or next call. Point to an unchanged caller, callee, or a test when it completes the explanation. For a single note focused on the first changed line, use a text value. For distinct points in a hunk, use `{"line": "+7", "text": "..."}` entries. `+7` means result line 7; `-7` means base line 7. Use the actual source line shown by the hunk, including unchanged context where needed. The HTML aligns each note with that line on wide screens and places it immediately above the line on narrow screens. Write notes for the parts that need explanation, and keep a simple edit to one sentence.
4. Use a table when several inputs help explain the boundary. Use a diagram when it helps the reader find the right call or component. Explain Git notation where it helps with the actual change. Use original content and the captured code. See the [optional Visual Thinking reference](references/presentation.md#optional-visual-thinking-reference) for choosing a form.

Use the selector's actual pre-change and result snapshots. For commits and ranges, use the base and result. For staged changes, use HEAD and INDEX. For unstaged changes, use INDEX and WORKTREE. Identify both transitions if the selection includes both. When a patch lacks surrounding source, limit the explanation to what its visible context establishes. Cite a path, symbol, or line for important facts outside the shown diff. Describe behavior from source as such when it matters.

Write `summary`, `overview`, structure roles, and each batch `explanation` and `notes` in the conversation language. `summary`, `structure`, and `notes` are optional. In `explanation` or `notes`, `[file or symbol](#F01-H01)` can link to another diff in the same batch. Give batch titles that name the behavior so the reader can scan the contents. The HTML renderer supports paragraphs, lists, inline code, bold text, and Markdown tables. For a short architecture path, use a fenced `mermaid` block with `flowchart LR` or `flowchart TD` and one `A[Read] -->|cache miss| B[Queue]` edge per line. Use the same node ID for shared steps, and label branches with the conditions that lead to them. The tool appends the frozen diff under each batch and collapses long diffs to keep the explanations easy to scan.

```json
{
  "title": "Cache refresh on read",
  "summary": "Reading a cached empty value still returns immediately and now queues a refresh.",
  "structure": [
    {"file": "app.py", "symbol": "request()", "role": "Passes the key and scheduling callback to the read service."},
    {"file": "service.py", "symbol": "load() · refresh()", "role": "Decides whether to serve the cached value or queue a refresh.", "evidence": "F01-H01"},
    {"file": "scheduler.py", "symbol": "tick()", "role": "Runs the queued refresh callback."}
  ],
  "overview": "The request returns immediately after queuing a refresh. An external call to `tick()` runs the callback later.",
  "batches": [
    {
      "title": "Read service · empty cache entries",
      "explanation": "Reading an empty cached entry still returns `None` and now queues a refresh.",
      "evidence": ["F01-H01"],
      "notes": {
        "F01-H01": "In `load()`, compare the deleted check `key in CACHE` with the new condition. A cached `None` used to return inside the `if`. It now reaches `schedule(refresh, key)` before returning."
      }
    }
  ]
}
```

Deliver `explanation.html`. It opens directly in a browser and can be shared as a single file. Keep the report focused on the system and changes. Apply user corrections directly to the explanation and regenerate from the same frozen diff. The existing [audit workflow](references/audit-workflow.md) is available when explicitly requested or when continuing a legacy audit.
