"""Render a self-contained explanation alongside the exact frozen diff."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Set
from functools import partial
from html import escape
from io import BytesIO
from pathlib import Path
from string import Template
from typing import Any

from compile_review import _read_frozen_sources


PAGE = Path(__file__).resolve().parents[1] / "assets" / "explanation-template.html"
INLINE = re.compile(
    r"`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\(#(F[0-9]+-[A-Z][A-Z0-9]*)\)"
)
TABLE_RULE = re.compile(r"\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?")
FENCE = re.compile(r"(`{3,})([\w+-]*)")
LIST_ITEM = re.compile(r"([-*]|\d+\.)\s+(.+)")
EDGE = re.compile(r"\s*(\w+)(?:\[([^\]]+)\])?\s*-->\s*(?:\|([^|]+)\|\s*)?(\w+)(?:\[([^\]]+)\])?\s*")


def _text(record: dict[str, Any], key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"explanation.json requires nonempty text for {key}")
    return value.strip()


def _inline(text: str, evidence: Set[str] | None = None) -> str:
    parts = []
    end = 0
    for match in INLINE.finditer(text):
        parts.append(escape(text[end:match.start()]))
        code, bold, label, anchor = match.groups()
        if code is not None:
            parts.append(f"<code>{escape(code)}</code>")
        elif bold is not None:
            parts.append(f"<strong>{escape(bold)}</strong>")
        elif evidence is None:
            parts.append(escape(match[0]))
        else:
            if anchor not in evidence:
                raise SystemExit(f"walkthrough link {anchor} must reference evidence in the same batch")
            parts.append(f'<a class="diff-link" href="#{anchor}">{_inline(label)}</a>')
        end = match.end()
    parts.append(escape(text[end:]))
    return "".join(parts)


def _flow(lines: list[str], continued_label: str) -> str | None:
    """Render the supported Mermaid edge syntax with native HTML."""
    if not lines or lines[0].strip() not in ("flowchart LR", "flowchart TD"):
        return None
    labels: dict[str, str] = {}
    outgoing: dict[str, list[tuple[str, str]]] = defaultdict(list)
    incoming: dict[str, int] = defaultdict(int)
    for line in lines[1:]:
        if not line.strip():
            continue
        edge = EDGE.fullmatch(line)
        if not edge:
            return None
        source, source_label, caption, target, target_label = edge.groups()
        for node, label in ((source, source_label), (target, target_label)):
            if label is not None:
                labels[node] = label
            else:
                labels.setdefault(node, node)
        outgoing[source].append((target, caption or ""))
        incoming[target] += 1
    if not labels:
        return None

    starts = [node for node in labels if incoming[node] == 0]
    single_path = all(len(edges) == 1 for edges in outgoing.values()) and max(incoming.values()) == 1
    if len(starts) == 1 and single_path:
        steps = []
        node, caption = starts[0], ""
        while True:
            edge_label = f'<span class="flow-edge">{_inline(caption)}</span>'
            steps.append(f'<li>{edge_label}<span class="flow-node">{_inline(labels[node])}</span></li>')
            if node not in outgoing:
                break
            node, caption = outgoing[node][0]
        if len(steps) == len(labels):
            direction = ' data-direction="vertical"' if lines[0].strip().endswith('TD') or len(steps) > 5 else ''
            return f'<ol class="flow"{direction}>{"".join(steps)}</ol>'

    return _branch_flow(labels, outgoing, starts, continued_label)


def _branch_flow(labels, outgoing, starts, continued_label: str) -> str:
    # Shared nodes are described once. Subsequent edges point to the same label.
    visited: set[str] = set()

    def walk(node: str, caption: str, *, root: bool = False, depth: int = 0) -> str:
        label = _inline(labels[node])
        incoming = '' if root else (
            '<span class="branch-edge"><span aria-hidden="true">↓</span>'
            f'<span class="branch-caption">{_inline(caption)}</span></span>'
        )
        if node in visited:
            return (f'<li>{incoming}<span class="flow-node flow-reference">{label}'
                    f'<small>{continued_label}</small></span></li>')
        visited.add(node)
        targets = outgoing.get(node, [])
        children = ''
        if targets and depth < 12:
            fork = ' branch-fork' if len(targets) > 1 else ''
            items = ''.join(walk(target, edge, depth=depth + 1) for target, edge in targets)
            children = f'<ul class="branch-children{fork}">{items}</ul>'
        elif targets:
            # Keep very deep graphs readable without nesting another level.
            links = ''.join(f'<li>{_inline(caption)} <span aria-hidden="true">→</span> {_inline(labels[target])}</li>'
                            for target, caption in targets)
            children = f'<ul class="branch-children">{links}</ul>'
        return f'<li>{incoming}<span class="flow-node">{label}</span>{children}</li>'

    roots = []
    for node in [*starts, *labels]:
        if node not in visited:
            roots.append(walk(node, "", root=True))
    return f'<ul class="flow-branches">{"".join(roots)}</ul>'


def _cells(row: str) -> list[str]:
    # An escaped pipe or a pipe within an inline code span is not a separator.
    pattern = re.compile(r"`[^`]*`|\\\||\|")
    cells = []
    start = 0
    for match in pattern.finditer(row):
        if match.group() == "|":
            cells.append(row[start:match.start()].strip().replace(r"\|", "|"))
            start = match.end()
    cells.append(row[start:].strip().replace(r"\|", "|"))
    if row.startswith("|"):
        cells.pop(0)
    if row.endswith("|") and not row.endswith(r"\|"):
        cells.pop()
    return cells


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f'<th scope="col">{_inline(cell)}</th>' for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="comparison"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _narrative(text: str, continued_label: str, evidence: Set[str] | None = None) -> str:
    """Render the small Markdown vocabulary used by explanation drafts."""
    inline = partial(_inline, evidence=evidence)
    blocks = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        fence = FENCE.fullmatch(line)
        if fence:
            marker, language = fence.groups()
            end = index
            while end < len(lines) and lines[end].strip() != marker:
                end += 1
            content = lines[index:end]
            diagram = _flow(content, continued_label) if language == "mermaid" else None
            blocks.append(diagram or f'<pre class="example"><code>{escape(chr(10).join(content))}</code></pre>')
            index = end + 1
            continue
        if index < len(lines) and "|" in line and TABLE_RULE.fullmatch(lines[index].strip()):
            headers = _cells(line)
            end = index + 1
            rows = []
            while end < len(lines) and "|" in lines[end]:
                row = _cells(lines[end].strip())
                if len(row) != len(headers):
                    break
                rows.append(row)
                end += 1
            if rows:
                blocks.append(_table(headers, rows))
                index = end
                continue
        item = LIST_ITEM.fullmatch(line)
        if item:
            tag = "ol" if item[1].endswith(".") else "ul"
            items = []
            while item and item[1].endswith(".") == (tag == "ol"):
                items.append(f"<li>{inline(item[2])}</li>")
                if index >= len(lines):
                    break
                item = LIST_ITEM.fullmatch(lines[index].strip())
                if item and item[1].endswith(".") == (tag == "ol"):
                    index += 1
            blocks.append(f'<{tag}>{"".join(items)}</{tag}>')
            continue
        heading = re.fullmatch(r"#{1,6}\s+(.+)", line)
        if heading:
            blocks.append(f"<h3>{inline(heading[1])}</h3>")
            continue
        paragraph = [line]
        while index < len(lines) and lines[index].strip():
            next_line = lines[index].strip()
            if FENCE.fullmatch(next_line) or LIST_ITEM.fullmatch(next_line):
                break
            paragraph.append(next_line)
            index += 1
        blocks.append(f'<p>{inline(" ".join(paragraph))}</p>')
    return "\n".join(blocks)


def _render_structure(entries: Any, evidence: dict[str, dict[str, Any]], *, chinese: bool) -> str:
    if not isinstance(entries, list):
        raise SystemExit("explanation structure must be a list")
    if not entries:
        return ""
    title, jump_label = ("代码结构与阅读顺序", "跳到改动") if chinese else ("Code structure and reading order", "Jump to diff")
    rows = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise SystemExit("each explanation structure entry must be an object")
        path = _text(entry, "file")
        role = _inline(_text(entry, "role"))
        symbol = f'<code class="structure-symbol">{escape(_text(entry, "symbol"))}</code>' if "symbol" in entry else ""
        jump = ""
        if "evidence" in entry:
            identifier = _text(entry, "evidence")
            if identifier not in evidence or evidence[identifier]["path"] != path:
                raise SystemExit(f"structure link {identifier} must reference evidence for {path}")
            jump = (f' <a class="diff-link" href="#{escape(identifier)}" '
                    f'aria-label="{jump_label} · {escape(path)}">{jump_label}</a>')
        rows.append(f'<li><div class="structure-place"><code>{escape(path)}</code>{symbol}</div>'
                    f'<p class="structure-role">{role}{jump}</p></li>')
    return (f'<div class="structure"><h3 id="code-structure">{title}</h3>'
            f'<ol aria-labelledby="code-structure">{"".join(rows)}</ol></div>')


def _note_offsets(item: dict[str, Any], chunk: bytes, notes: Any) -> dict[int, str]:
    """Resolve note targets to byte offsets within one frozen evidence chunk."""
    identifier = item["evidence_id"]
    if isinstance(notes, str):
        text = _text({"note": notes}, "note")
        offset = 0
        if item["kind"] == "text_hunk":
            for line in BytesIO(chunk):
                if line.startswith((b"+", b"-")):
                    return {offset: text}
                offset += len(line)
        return {0: text}

    if item["kind"] != "text_hunk" or not isinstance(notes, list) or not notes:
        raise SystemExit(f"notes for {identifier} require text or a list of targets in a text hunk")
    lines = BytesIO(chunk)
    offset = len(next(lines))  # The hunk header does not represent a source line.
    old_line, new_line = item["old_start"], item["new_start"]
    offsets = {}
    for line in lines:
        if line.startswith((b" ", b"-")):
            offsets[f"-{old_line}"] = offset
            old_line += 1
        if line.startswith((b" ", b"+")):
            offsets[f"+{new_line}"] = offset
            new_line += 1
        offset += len(line)

    targets = {}
    for note in notes:
        if not isinstance(note, dict):
            raise SystemExit(f"each note for {identifier} requires a line and text")
        target = _text(note, "line")
        if target not in offsets:
            raise SystemExit(f"note line {target} is outside evidence {identifier}")
        position = offsets[target]
        if position in targets:
            raise SystemExit(f"more than one note on line {target} in {identifier}")
        targets[position] = _text(note, "text")
    return dict(sorted(targets.items()))


def _diff_block(
    diff: bytes, anchors: dict[int, str], path: str, transition: str | None, label: str,
    notes: dict[int, str], notes_title: str,
) -> str:
    parts = []
    bands = []
    asides = []
    in_hunk = False
    offset = 0
    for raw_line in BytesIO(diff):
        if offset in notes:
            if parts:
                bands.append(''.join(parts))
                parts.clear()
            band = len(bands) + 1
            asides.append(f'<aside class="diff-notes" aria-label="{notes_title}" style="--band:{band}">'
                          f'{notes[offset]}</aside>')
        line = raw_line.decode("utf-8")
        if line.startswith("diff --git "):
            in_hunk = False
        if line.startswith("@@"):
            in_hunk = True
            color = "range"
        elif not in_hunk:
            color = "meta"
        else:
            color = {"+": "add", "-": "delete"}.get(line[:1], "context")
        # Represent CR explicitly so browser HTML newline normalization keeps CRLF evidence intact.
        escaped = escape(line).replace("\r", "&#13;")
        anchor = f' id="{escape(anchors[offset])}"' if offset in anchors else ''
        parts.append(f'<span class="line {color}"{anchor}>{escaped}</span>')
        offset += len(raw_line)
    source = f'<span class="transition">{escape(transition)}</span>' if transition else ""
    contents = ''.join(parts)
    if asides:
        bands.append(contents)
        contents = ''.join(f'<span class="diff-band" style="--band:{number}">{band}</span>'
                           for number, band in enumerate(bands, 1))
    code = f'<pre class="diff-code" tabindex="0" aria-label="{label}"><code>{contents}</code></pre>'
    body = code
    if asides:
        body = f'<div class="diff-with-notes" style="--bands:{len(bands)}">{code}{"".join(asides)}</div>'
    return f'<figure class="diff"><figcaption><bdi>{escape(path)}</bdi>{source}</figcaption>{body}</figure>'


def render_explanation(inventory: dict[str, Any], draft: dict[str, Any]) -> str:
    title = _text(draft, "title")
    overview = _text(draft, "overview")
    summary = _text(draft, "summary") if "summary" in draft and draft["summary"] != "" else None
    batches = draft.get("batches")
    if not isinstance(batches, list) or not batches:
        raise SystemExit("explanation.json requires one or more batches")

    # A draft's language is reflected in fixed page furniture as well as its prose.
    chinese = bool(re.search(r"[\u4e00-\u9fff]", title + overview))
    language, kind, index_title, context_title, diff_title, continued = (
        ("zh-CN", "Git 变更说明", "报告目录", "架构与上下文", "原始差异", "同一节点") if chinese else
        ("en", "Git change walkthrough", "On this page", "Architecture and context", "Original diff", "Same node")
    )
    notes_title, note_link = ("代码附注", "定位对应行") if chinese else ("Code notes", "Jump to annotated line")
    evidence = {item["evidence_id"]: item for item in inventory["evidence"]}
    structure = _render_structure(draft.get("structure", []), evidence, chinese=chinese)
    assigned: set[str] = set()
    raw_sources, _ = _read_frozen_sources(inventory)
    compact = sum(raw.count(b"\n") for raw in raw_sources.values()) > 120
    transitions = {"staged": "HEAD → INDEX", "unstaged": "INDEX → WORKTREE"}
    source_labels = {source["id"]: transitions.get(source["provenance"]) for source in inventory["sources"]}
    navigation = []
    sections = []
    for number, batch in enumerate(batches, 1):
        if not isinstance(batch, dict):
            raise SystemExit("each explanation batch must be an object")
        heading = _text(batch, "title")
        if summary is None:
            summary = heading
        explanation = _text(batch, "explanation")
        identifiers = batch.get("evidence")
        if not isinstance(identifiers, list) or not identifiers:
            raise SystemExit("each explanation batch requires evidence IDs")
        files: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for identifier in identifiers:
            if not isinstance(identifier, str) or identifier not in evidence:
                raise SystemExit("explanation contains an unknown evidence ID")
            if identifier in assigned:
                raise SystemExit(f"evidence assigned more than once: {identifier}")
            assigned.add(identifier)
            item = evidence[identifier]
            files[item["source_artifact_id"], item["file_id"]].append(item)

        batch_ids = set(identifiers)
        notes = batch.get("notes", {})
        if not isinstance(notes, dict):
            raise SystemExit("batch notes must map evidence IDs to notes")
        for identifier in notes:
            if identifier not in batch_ids:
                raise SystemExit(f"side note {identifier} must reference evidence in the same batch")

        display_number = f"{number:02d}"
        navigation.append(f'<li><a href="#batch-{number}"><span aria-hidden="true">{display_number}</span>{escape(heading)}</a></li>')
        sections.append(f'<section class="chapter" id="batch-{number}">'
                        f'<h2><span class="chapter-number" aria-hidden="true">{display_number}</span>{escape(heading)}</h2>'
                        f'<div class="narrative">{_narrative(explanation, continued, batch_ids)}</div>')
        diff_blocks = []
        diff_lines = 0
        for (source_id, _), items in files.items():
            raw = raw_sources[source_id]
            chunks = []
            anchors = {}
            file_notes = {}
            offset = 0
            if items[0]["kind"] == "text_hunk":
                metadata = raw[items[0]["file_start"]:items[0]["metadata_end"]]
                chunks.append(metadata)
                offset += len(metadata)
            for item in sorted(items, key=lambda entry: entry["byte_start"]):
                start = item["byte_start"]
                chunk = raw[start:start + item["byte_length"]]
                if hashlib.sha256(chunk).hexdigest() != item["display_fingerprint"]:
                    raise SystemExit(f"frozen evidence changed: {item['evidence_id']}")
                identifier = item["evidence_id"]
                anchors[offset] = identifier
                if identifier in notes:
                    targets = _note_offsets(item, chunk, notes[identifier])
                    for number, (position, text) in enumerate(targets.items(), 1):
                        line_offset = offset + position
                        anchor = anchors.setdefault(line_offset, f"{identifier}-L{number}")
                        note = _narrative(text, continued, batch_ids)
                        file_notes[line_offset] = (f'<div class="diff-note narrative">{note}'
                                                   f'<p><a class="diff-link" href="#{escape(anchor)}">'
                                                   f'{note_link}</a></p></div>')
                chunks.append(chunk)
                offset += len(chunk)
            diff = b"".join(chunks)
            diff_lines += diff.count(b"\n") + bool(diff and not diff.endswith(b"\n"))
            diff_blocks.append(_diff_block(diff, anchors, items[0]["path"], source_labels[source_id],
                                           diff_title, file_notes, notes_title))
        if compact or diff_lines > 40:
            count = f"{diff_lines:,} 行" if chinese else f"{diff_lines:,} lines"
            sections.append(f'<details class="batch-diffs"><summary>{diff_title} <small>{count}</small></summary>'
                            f'{"".join(diff_blocks)}</details>')
        else:
            sections.extend(diff_blocks)
        sections.append('</section>')

    missing = evidence.keys() - assigned
    if missing:
        raise SystemExit(f"unassigned evidence: {', '.join(sorted(missing))}")
    return Template(PAGE.read_text(encoding="utf-8")).substitute(
        language=language, title=escape(title), kind=kind, index_title=index_title,
        context_title=context_title, summary=_inline(summary), overview=_narrative(overview, continued),
        structure=structure, navigation="\n".join(navigation), sections="\n".join(sections),
    )
