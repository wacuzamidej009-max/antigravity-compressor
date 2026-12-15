"""DocumentCompactor & vectorless PageIndexRetriever (MarkItDown / Docling / PageIndex inspired)."""

from __future__ import annotations

import csv
import html
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..core.optional_deps import OptionalDeps

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(?:script|style)[^>]*>[\s\S]*?</(?:script|style)>", flags=re.IGNORECASE)
_WORD_RE = re.compile(r"[a-zA-Zа-яА-Я0-9_]{2,}")

DOC_EXTENSIONS: tuple[str, ...] = (
    ".md",
    ".txt",
    ".rst",
    ".html",
    ".htm",
    ".csv",
    ".tsv",
    ".docx",
    ".xlsx",
    ".pdf",
    ".pptx",
)


@dataclass(frozen=True)
class DocumentSection:
    section_id: str
    level: int
    title: str
    start_line: int
    end_line: int
    content: str
    chars: int


@dataclass(frozen=True)
class PageIndexResult:
    source_path: str
    toc_markdown: str
    selected_sections: list[DocumentSection] = field(default_factory=list)
    rendered_context: str = ""
    raw_chars: int = 0
    saved_pct: float = 0.0


class DocumentCompactor:
    """Converts MD/HTML/CSV/DOCX/XLSX (Pure-Python) and PDF/PPTX (optional [docs]) into compact Markdown."""

    @staticmethod
    def _docx_to_markdown(path: Path) -> str:
        # Try optional python-docx first if available, else stdlib zipfile + XML
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        lines: list[str] = []
        for para in root.findall(".//w:p", ns):
            pstyle = para.find(".//w:pStyle", ns)
            style_val = pstyle.attrib.get(f"{{{ns['w']}}}val", "") if pstyle is not None else ""
            texts = [t.text for t in para.findall(".//w:t", ns) if t.text]
            joined = "".join(texts).strip()
            if not joined:
                continue
            m = re.search(r"Heading(\d)", style_val, flags=re.IGNORECASE)
            if m:
                lvl = min(6, max(1, int(m.group(1))))
                lines.append(f"{'#' * lvl} {joined}")
            else:
                lines.append(joined)
        return "\n".join(lines)

    @staticmethod
    def _xlsx_to_markdown(path: Path, max_rows_per_sheet: int = 80) -> str:
        openpyxl = OptionalDeps.get_module("openpyxl")
        if openpyxl is not None:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            out: list[str] = []
            try:
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    out.append(f"## Sheet: {sheet_name}")
                    row_count = 0
                    for row in ws.iter_rows(values_only=True):
                        vals = ["" if c is None else str(c).replace("\t", " ").replace("\n", " ").strip() for c in row]
                        if not any(vals):
                            continue
                        out.append("\t".join(vals))
                        row_count += 1
                        if row_count >= max_rows_per_sheet:
                            out.append(f"... [sheet truncated at {max_rows_per_sheet} rows]")
                            break
            finally:
                wb.close()
            return "\n".join(out)

        # Pure-Python stdlib zipfile + XML fallback for .xlsx
        with zipfile.ZipFile(path, "r") as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        parts = [t.text or "" for t in si.iter() if t.tag.endswith("}t")]
                        shared.append("".join(parts))

            sheet_files = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            out = []
            for idx, sfile in enumerate(sheet_files, start=1):
                out.append(f"## Sheet {idx}")
                sroot = ET.fromstring(zf.read(sfile))
                row_count = 0
                for row_el in sroot.iter():
                    if not row_el.tag.endswith("}row"):
                        continue
                    vals: list[str] = []
                    for c_el in row_el:
                        if not c_el.tag.endswith("}c"):
                            continue
                        ctype = c_el.attrib.get("t", "")
                        v_el = next((ch for ch in c_el if ch.tag.endswith("}v")), None)
                        if v_el is None or v_el.text is None:
                            vals.append("")
                        elif ctype == "s" and v_el.text.isdigit() and int(v_el.text) < len(shared):
                            vals.append(shared[int(v_el.text)].replace("\n", " "))
                        else:
                            vals.append(v_el.text)
                    if any(vals):
                        out.append("\t".join(vals))
                        row_count += 1
                        if row_count >= max_rows_per_sheet:
                            out.append(f"... [sheet truncated at {max_rows_per_sheet} rows]")
                            break
            return "\n".join(out)

    @staticmethod
    def _html_to_markdown(raw_html: str) -> str:
        cleaned = _SCRIPT_STYLE_RE.sub("", raw_html)
        for lvl in range(1, 7):
            cleaned = re.sub(
                rf"<h{lvl}[^>]*>(.*?)</h{lvl}>",
                lambda m, l=lvl: f"\n{'#' * l} {_TAG_RE.sub('', m.group(1)).strip()}\n",
                cleaned,
                flags=re.IGNORECASE | re.DOTALL,
            )
        cleaned = re.sub(r"<(?:br|p|div|li|tr)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
        text = html.unescape(_TAG_RE.sub("", cleaned))
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
        return "\n".join(ln for ln in lines if ln)

    @staticmethod
    def _csv_to_tsv(raw_csv: str, max_rows: int = 80) -> str:
        reader = csv.reader(io.StringIO(raw_csv))
        lines: list[str] = []
        for idx, row in enumerate(reader):
            if idx >= max_rows:
                lines.append(f"... [truncated at {max_rows} rows]")
                break
            lines.append("\t".join(cell.replace("\t", " ").replace("\n", " ").strip() for cell in row))
        return "\n".join(lines)

    @classmethod
    def to_markdown(cls, path: Path) -> str:
        p = path.resolve()
        suffix = p.suffix.lower()

        if suffix in {".md", ".txt", ".rst"}:
            return p.read_text(encoding="utf-8", errors="replace")
        if suffix in {".html", ".htm"}:
            return cls._html_to_markdown(p.read_text(encoding="utf-8", errors="replace"))
        if suffix == ".csv":
            return cls._csv_to_tsv(p.read_text(encoding="utf-8", errors="replace"))
        if suffix == ".tsv":
            return "\n".join(p.read_text(encoding="utf-8", errors="replace").splitlines()[:80])
        if suffix == ".docx":
            return cls._docx_to_markdown(p)
        if suffix == ".xlsx":
            return cls._xlsx_to_markdown(p)

        # Optional [docs] bridges for PDF / PPTX (MarkItDown / Docling / PyMuPDF / pypdf)
        markitdown = OptionalDeps.get_module("markitdown")
        if markitdown is not None and hasattr(markitdown, "MarkItDown"):
            try:
                res = markitdown.MarkItDown().convert(str(p))
                return str(getattr(res, "text_content", "") or "")
            except Exception:
                pass

        if suffix == ".pdf":
            fitz = OptionalDeps.get_module("fitz")
            if fitz is not None:
                doc = fitz.open(str(p))
                try:
                    return "\n\n".join(f"## Page {i + 1}\n{page.get_text()}" for i, page in enumerate(doc))
                finally:
                    doc.close()
            pypdf = OptionalDeps.get_module("pypdf")
            if pypdf is not None:
                reader = pypdf.PdfReader(str(p))
                return "\n\n".join(
                    f"## Page {i + 1}\n{page.extract_text() or ''}" for i, page in enumerate(reader.pages)
                )

        raise RuntimeError(
            f"Unsupported document format without optional [docs] extras: {suffix} "
            "(install `pip install 'antigravity-compressor[docs]'` for PDF/PPTX)"
        )


class PageIndexRetriever:
    """Vectorless hierarchical document index (inspired by VectifyAI/PageIndex).

    Builds a lightweight Heading/Section Table of Contents and retrieves only the
    highest-scoring sections for the task query without requiring a vector database.
    """

    def __init__(self, max_chars: int = 3500, top_k_sections: int = 3) -> None:
        self.max_chars = max_chars
        self.top_k_sections = top_k_sections

    @staticmethod
    def build_sections(markdown_text: str) -> list[DocumentSection]:
        lines = markdown_text.splitlines()
        headings: list[tuple[int, int, str]] = []
        for idx, line in enumerate(lines, start=1):
            m = _HEADING_RE.match(line)
            if m:
                headings.append((idx, len(m.group(1)), m.group(2).strip()))

        if not headings:
            # Fallback: chunk long unstructured text into numbered page blocks of ~40 lines
            sections: list[DocumentSection] = []
            step = 40
            for pos in range(0, len(lines), step):
                chunk = "\n".join(lines[pos : pos + step]).strip()
                if not chunk:
                    continue
                sec_idx = (pos // step) + 1
                sections.append(
                    DocumentSection(
                        section_id=f"P{sec_idx}",
                        level=1,
                        title=f"Block {sec_idx} (L{pos + 1}-L{min(len(lines), pos + step)})",
                        start_line=pos + 1,
                        end_line=min(len(lines), pos + step),
                        content=chunk,
                        chars=len(chunk),
                    )
                )
            return sections

        sections = []
        if headings[0][0] > 1:
            preamble = "\n".join(lines[: headings[0][0] - 1]).strip()
            if preamble:
                sections.append(
                    DocumentSection(
                        section_id="S0",
                        level=1,
                        title="Preamble",
                        start_line=1,
                        end_line=headings[0][0] - 1,
                        content=preamble,
                        chars=len(preamble),
                    )
                )

        for i, (start_ln, lvl, title) in enumerate(headings):
            end_ln = (headings[i + 1][0] - 1) if i + 1 < len(headings) else len(lines)
            body = "\n".join(lines[start_ln - 1 : end_ln]).strip()
            sections.append(
                DocumentSection(
                    section_id=f"S{i + 1}",
                    level=lvl,
                    title=title,
                    start_line=start_ln,
                    end_line=end_ln,
                    content=body,
                    chars=len(body),
                )
            )
        return sections

    @staticmethod
    def build_toc(sections: list[DocumentSection]) -> str:
        toc_lines = ["[DOCUMENT_TOC]"]
        for sec in sections:
            indent = "  " * max(0, sec.level - 1)
            toc_lines.append(f"{indent}- {sec.section_id} {sec.title} (L{sec.start_line}-L{sec.end_line}, ~{max(1, sec.chars // 4)} tok)")
        return "\n".join(toc_lines)

    def retrieve(
        self,
        markdown_text: str,
        query: str,
        source_path: str = "document.md",
        anchors: list[str] | None = None,
    ) -> PageIndexResult:
        sections = self.build_sections(markdown_text)
        toc = self.build_toc(sections)
        raw_chars = len(markdown_text)
        if not sections:
            return PageIndexResult(source_path, toc, [], toc, raw_chars, 0.0)

        q_tokens = {t.lower() for t in _WORD_RE.findall(query)}
        anchor_tokens = {a.lower() for a in (anchors or []) if len(a) >= 3}

        scored: list[tuple[float, DocumentSection]] = []
        for sec in sections:
            title_l = sec.title.lower()
            body_l = sec.content.lower()
            score = 0.0
            for tok in q_tokens:
                if tok in title_l:
                    score += 5.0
                elif tok in body_l:
                    score += 1.5
            for anc in anchor_tokens:
                if anc in title_l:
                    score += 8.0
                elif anc in body_l:
                    score += 4.0
            scored.append((score, sec))

        scored.sort(key=lambda item: (item[0], -item[1].start_line), reverse=True)
        picked = [sec for sc, sec in scored[: self.top_k_sections] if sc > 0]
        if not picked:
            picked = sections[: min(2, len(sections))]

        # Assemble TOC + top-K sections strictly within max_chars budget
        parts = [f"### {source_path} (PageIndex)\n{toc}"]
        used = len(parts[0])
        kept_sections: list[DocumentSection] = []
        for sec in picked:
            snippet = sec.content
            remaining = self.max_chars - used - 20
            if remaining <= 120:
                break
            if len(snippet) > remaining:
                snippet = snippet[: remaining - 18].rstrip() + "\n... [section trimmed]"
            parts.append(f"[{sec.section_id}: {sec.title}]\n{snippet}")
            used += len(parts[-1]) + 2
            kept_sections.append(sec)

        rendered = "\n\n".join(parts)
        saved_pct = (
            max(0.0, round((1.0 - len(rendered) / max(1, raw_chars)) * 100.0, 1)) if raw_chars else 0.0
        )
        return PageIndexResult(
            source_path=source_path,
            toc_markdown=toc,
            selected_sections=kept_sections,
            rendered_context=rendered,
            raw_chars=raw_chars,
            saved_pct=saved_pct,
        )

    def retrieve_from_file(
        self,
        path: Path,
        query: str,
        anchors: list[str] | None = None,
    ) -> PageIndexResult:
        md = DocumentCompactor.to_markdown(path)
        return self.retrieve(md, query=query, source_path=path.name, anchors=anchors)
