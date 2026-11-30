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

1. Put the main change and its effect in a one- or two-sentence `summary`. Then introduce the affected architecture. Explain the entry point, ownership of the relevant state, and how the components work together. For a local change, a short paragraph is enough. Add one diagram only if the reader otherwise has to reconstruct a relationship or execution order.
2. Group hunks by responsibility or feature. Keep one behavior together across files. A batch may include supporting tests when they explain that behavior. Keep distinct responsibilities separate, even when they are implemented in one file. Assign each inventory evidence ID exactly once.
3. In each substantive batch, show where to start reading. Name the file and symbol, then link to the relevant diff using `[file or symbol](#F01-H01)` in a paragraph or list. Use the actual inventory ID assigned to that batch. Explain what to compare in the `-` and `+` lines and which unchanged context carries the result forward. Follow one concrete input through the old and new code to the return value, state update, or next call. Point to an unchanged caller or callee when it completes the explanation, and name a test when it demonstrates the behavior. Keep this proportional to the change. A simple edit can take one sentence.
4. Use a table when several inputs help explain the boundary. Use a diagram when it helps the reader find the right call or component. Explain Git notation where it helps with the actual change. Use original content and the captured code. See the [optional Visual Thinking reference](references/presentation.md#optional-visual-thinking-reference) for choosing a form.

Use the selector's actual pre-change and result snapshots. For commits and ranges, use the base and result. For staged changes, use HEAD and INDEX. For unstaged changes, use INDEX and WORKTREE. Identify both transitions if the selection includes both. When a patch lacks surrounding source, limit the explanation to what its visible context establishes. Cite a path, symbol, or line for important facts outside the shown diff. Describe behavior from source as such when it matters.

Write `summary`, `overview`, and each batch `explanation` in the conversation language. Older drafts may omit `summary`. Give batch titles that name the behavior so the reader can scan the contents. The HTML renderer supports paragraphs, lists, inline code, bold text, and Markdown tables. For a short architecture path, use a fenced `mermaid` block with `flowchart LR` or `flowchart TD` and one `A[Read] -->|cache miss| B[Queue]` edge per line. Use the same node ID for shared steps, and label branches with the conditions that lead to them. The tool appends the frozen diff under each batch and collapses long diffs to keep the explanations easy to scan.

```json
{
  "title": "Cache refresh on read",
  "summary": "Reading a cached empty value still returns immediately and now queues a refresh.",
  "overview": "The read service owns the cache decision. The scheduler runs refresh callbacks after the request returns.",
  "batches": [
    {
      "title": "Read service · empty cache entries",
      "explanation": "Start at [`service.py` → `load()`](#F01-H01). Compare the deleted check `key in CACHE` with the added `is not None` condition. Trace a present key whose value is `None`. The old path returns from inside the `if`. The new path falls through to `schedule(refresh, key)` and then returns `None`.",
      "evidence": ["F01-H01"]
    }
  ]
}
```

Deliver `explanation.html`. It opens directly in a browser and can be shared as a single file. Keep the report focused on the system and changes. Apply user corrections directly to the explanation and regenerate from the same frozen diff. The existing [audit workflow](references/audit-workflow.md) is available when explicitly requested or when continuing a legacy audit.
