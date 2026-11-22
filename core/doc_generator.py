"""
AMATYA Document & Archive Generation and Analysis Engine (core/doc_generator.py)
================================================================================
Implements Section 10.3 (Document and file generation & analysis):
  Supports creating and reading/analyzing:
    - PDF documents (.pdf)
    - Word documents (.docx via python-docx)
    - Excel spreadsheets (.xlsx via openpyxl / xlsxwriter)
    - PowerPoint presentations (.pptx via python-pptx)
    - CSV tables (.csv)
    - Markdown / Technical reports (.md)
    - ZIP archives (.zip)
"""
from __future__ import annotations

import csv
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from core.document_intelligence import resolve_user_path, resolve_user_output_path


def _write_simple_pdf(output_path: Path, title: str, body: str) -> None:
    """Write a clean, standards-compliant PDF-1.4 document with Helvetica text
    (zero external system dependencies required)."""
    lines: list[str] = []
    if title:
        lines.append(title)
        lines.append("=" * min(60, len(title)))
        lines.append("")
    for raw_line in (body or "").splitlines():
        # Wrap long lines at 88 chars
        while len(raw_line) > 88:
            lines.append(raw_line[:88])
            raw_line = raw_line[88:]
        lines.append(raw_line)

    # Escape PDF literal string characters
    def _esc(s: str) -> str:
        safe = s.encode("latin-1", errors="replace").decode("latin-1")
        return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    # Paginate at 46 lines per page
    pages_lines = [lines[i:i + 46] for i in range(0, max(1, len(lines)), 46)]

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font (Helvetica)
    page_obj_ids = [4 + 2 * i for i in range(len(pages_lines))]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {len(pages_lines)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for idx, plines in enumerate(pages_lines):
        page_id = 4 + 2 * idx
        content_id = page_id + 1
        stream_cmds = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
        for l in plines:
            stream_cmds.append(f"({_esc(l)}) Tj T*")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        content_dict = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        objects.append(page_dict)
        objects.append(content_dict)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(bytes(out))


def generate_document(
    output_path: str | Path,
    title: str = "AMATYA Document",
    content: str = "",
    sections: list[dict[str, Any]] | None = None,
    rows: list[list[Any]] | None = None,
    source_paths: list[str] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a PDF, DOCX, XLSX, PPTX, CSV, Markdown, or ZIP file."""
    out = resolve_user_output_path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()

    try:
        if ext == ".pdf":
            body_parts = [content] if content else []
            for sec in (sections or []):
                body_parts.append(f"\n{sec.get('heading', '')}\n{sec.get('body', '')}")
            _write_simple_pdf(out, title, "\n".join(body_parts).strip())
            return {"ok": True, "format": "pdf", "path": str(out), "size_bytes": out.stat().st_size}

        if ext == ".docx":
            import docx
            doc = docx.Document()
            if title:
                doc.add_heading(title, level=0)
            if content:
                for para in content.split("\n\n"):
                    if para.strip():
                        doc.add_paragraph(para.strip())
            for sec in (sections or []):
                if sec.get("heading"):
                    doc.add_heading(str(sec["heading"]), level=int(sec.get("level", 1)))
                if sec.get("body"):
                    doc.add_paragraph(str(sec["body"]))
            if rows:
                table = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows))
                for r_idx, row in enumerate(rows):
                    for c_idx, val in enumerate(row):
                        table.cell(r_idx, c_idx).text = str(val)
            doc.save(str(out))
            return {"ok": True, "format": "docx", "path": str(out), "size_bytes": out.stat().st_size}

        if ext == ".xlsx":
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = (title or "Sheet1")[:31]
            data_rows = rows or []
            if not data_rows and content:
                for line in content.splitlines():
                    data_rows.append([cell.strip() for cell in line.split(",")])
            for r in data_rows:
                ws.append(list(r))
            wb.save(str(out))
            return {"ok": True, "format": "xlsx", "path": str(out), "rows": len(data_rows), "size_bytes": out.stat().st_size}

        if ext == ".pptx":
            pptx_content = content
            pptx_title = title
            pptx_sections = sections or kwargs.get("slides")
            pptx_theme = str(kwargs.get("theme", "navy"))

            # If pptx_content is a file path, load its text
            if isinstance(pptx_content, str) and "\n" not in pptx_content and len(pptx_content.strip()) < 300:
                try:
                    cp = resolve_user_path(pptx_content.strip())
                    if cp.is_file():
                        d_res = analyze_document(cp)
                        pptx_content = d_res.get("text") or cp.read_text(encoding="utf-8", errors="replace")
                except (OSError, ValueError):
                    pass

            # If pptx_content is empty, extract from text files in source_paths
            if not pptx_content and source_paths:
                src_texts = []
                for sp in source_paths:
                    p = resolve_user_path(str(sp))
                    if p.is_file() and p.suffix.lower() in (".txt", ".md", ".json", ".csv", ".docx", ".pdf"):
                        try:
                            d_res = analyze_document(p)
                            src_texts.append(d_res.get("text") or p.read_text(encoding="utf-8", errors="replace"))
                        except Exception:
                            pass
                if src_texts:
                    pptx_content = "\n\n".join(src_texts)

            if isinstance(content, dict):
                pptx_title = title or content.get("title") or "AMATYA Professional Presentation"
                pptx_sections = pptx_sections or content.get("slides") or content.get("sections")
                pptx_theme = str(content.get("theme") or kwargs.get("theme", "navy"))
                pptx_content = content.get("subtitle") or content.get("content") or ""
            elif isinstance(content, str) and content.strip().startswith(("{", "[")):
                try:
                    parsed_json = json.loads(content.strip())
                    if isinstance(parsed_json, dict):
                        pptx_title = title or parsed_json.get("title") or "AMATYA Professional Presentation"
                        pptx_sections = pptx_sections or parsed_json.get("slides") or parsed_json.get("sections")
                        pptx_theme = str(parsed_json.get("theme") or kwargs.get("theme", "navy"))
                        pptx_content = parsed_json.get("subtitle") or parsed_json.get("content") or ""
                    elif isinstance(parsed_json, list):
                        pptx_sections = pptx_sections or parsed_json
                        pptx_content = ""
                except Exception:
                    pass

            return _build_professional_pptx(
                output_path=out,
                title=pptx_title or "AMATYA Professional Presentation",
                content=str(pptx_content or ""),
                sections=pptx_sections or [],
                rows=rows or [],
                source_paths=source_paths or [],
                theme=pptx_theme,
            )

        if ext == ".csv":
            data_rows = rows or []
            if not data_rows and content:
                for line in content.splitlines():
                    data_rows.append([c.strip() for c in line.split(",")])
            with out.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerows(data_rows)
            return {"ok": True, "format": "csv", "path": str(out), "rows": len(data_rows), "size_bytes": out.stat().st_size}

        if ext == ".zip":
            srcs = [Path(p).expanduser().resolve() for p in (source_paths or [])]
            with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
                if srcs:
                    for sp in srcs:
                        if sp.is_file():
                            zf.write(str(sp), arcname=sp.name)
                        elif sp.is_dir():
                            for child in sp.rglob("*"):
                                if child.is_file():
                                    zf.write(str(child), arcname=str(child.relative_to(sp.parent)))
                elif content:
                    zf.writestr("README.md", f"# {title}\n\n{content}\n")
            return {"ok": True, "format": "zip", "path": str(out), "size_bytes": out.stat().st_size}

        # Default: Markdown / code / text
        text_out = content
        if title and ext in (".md", ".rst") and not content.lstrip().startswith("#"):
            text_out = f"# {title}\n\n{content}\n"
        out.write_text(text_out, encoding="utf-8")
        return {"ok": True, "format": ext.lstrip(".") or "txt", "path": str(out), "size_bytes": out.stat().st_size}

    except Exception as exc:
        return {"ok": False, "path": str(out), "error": f"Document generation failed: {exc}"}


def analyze_document(file_path: str | Path) -> dict[str, Any]:
    """Read and extract structured content + metadata from PDF, DOCX, XLSX, PPTX, CSV, ZIP, or text."""
    fp = Path(file_path).expanduser().resolve()
    if not fp.exists():
        return {"ok": False, "error": f"File not found: {fp}"}

    ext = fp.suffix.lower()
    try:
        if ext == ".pdf":
            text_pages: list[str] = []
            try:
                import pdfplumber
                with pdfplumber.open(str(fp)) as pdf:
                    for p in pdf.pages:
                        text_pages.append(p.extract_text() or "")
            except Exception:
                from PyPDF2 import PdfReader
                reader = PdfReader(str(fp))
                for p in reader.pages:
                    text_pages.append(p.extract_text() or "")
            full_text = "\n\n".join(text_pages).strip()
            return {
                "ok": True,
                "format": "pdf",
                "path": str(fp),
                "pages": len(text_pages),
                "text": full_text,
            }

        if ext == ".docx":
            import docx
            doc = docx.Document(str(fp))
            paras = [p.text for p in doc.paragraphs if p.text.strip()]
            tables_data = []
            for t in doc.tables:
                tables_data.append([[cell.text.strip() for cell in row.cells] for row in t.rows])
            return {
                "ok": True,
                "format": "docx",
                "path": str(fp),
                "paragraphs": len(paras),
                "tables": tables_data,
                "text": "\n\n".join(paras),
            }

        if ext == ".xlsx":
            import openpyxl
            wb = openpyxl.load_workbook(str(fp), data_only=True)
            sheets: dict[str, list[list[Any]]] = {}
            for name in wb.sheetnames:
                ws = wb[name]
                rows = []
                for row in ws.iter_rows(values_only=True):
                    if any(cell is not None for cell in row):
                        rows.append([cell for cell in row])
                sheets[name] = rows[:200]
            return {
                "ok": True,
                "format": "xlsx",
                "path": str(fp),
                "sheet_names": wb.sheetnames,
                "sheets": sheets,
            }

        if ext == ".pptx":
            from pptx import Presentation
            prs = Presentation(str(fp))
            slides_text: list[dict[str, Any]] = []
            for idx, slide in enumerate(prs.slides, start=1):
                texts = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        t = shape.text_frame.text.strip()
                        if t:
                            texts.append(t)
                slides_text.append({"slide": idx, "text": "\n".join(texts)})
            return {
                "ok": True,
                "format": "pptx",
                "path": str(fp),
                "slide_count": len(slides_text),
                "slides": slides_text,
                "text": "\n\n".join(f"[Slide {s['slide']}]\n{s['text']}" for s in slides_text),
            }

        if ext == ".csv":
            with fp.open("r", encoding="utf-8", errors="replace") as fh:
                rows = list(csv.reader(fh))
            return {
                "ok": True,
                "format": "csv",
                "path": str(fp),
                "row_count": len(rows),
                "rows": rows[:200],
            }

        if ext == ".zip":
            with zipfile.ZipFile(str(fp), "r") as zf:
                entries = [
                    {"filename": info.filename, "size_bytes": info.file_size}
                    for info in zf.infolist()
                ]
            return {
                "ok": True,
                "format": "zip",
                "path": str(fp),
                "file_count": len(entries),
                "entries": entries,
            }

        text = fp.read_text(encoding="utf-8", errors="replace")
        return {
            "ok": True,
            "format": ext.lstrip(".") or "txt",
            "path": str(fp),
            "text": text,
        }
    except Exception as exc:
        return {"ok": False, "path": str(fp), "error": f"Document analysis failed: {exc}"}


def _clean_and_condense_slide_lines(raw_lines: list[str], max_total: int = 5) -> list[str]:
    """Clean and normalize bullet points to ensure executive legibility and prevent wall-of-text slides.
    Strips raw markdown formatting, cleans list markers, and extracts complete, coherent sentences
    without mid-sentence word truncation.
    """
    cleaned: list[str] = []
    for raw in raw_lines:
        txt = re.sub(r"[*#_`~]", "", str(raw or "")).strip()
        txt = re.sub(r"^[•\-*▸>\d.]+\s*", "", txt).strip()
        if not txt or len(txt) < 3:
            continue
        # Split on paragraph/sentence boundaries if multiple sentences are jammed together
        sentences = re.split(r"(?<=[.!?])\s+", txt)
        for s in sentences:
            s = s.strip()
            if not s or len(s) < 3:
                continue
            cleaned.append(s)
            if len(cleaned) >= max_total:
                break
        if len(cleaned) >= max_total:
            break
    return cleaned[:max_total]


def _set_tf_margins(tf, left: float = 0.22, right: float = 0.22, top: float = 0.18, bottom: float = 0.18) -> None:
    """Explicitly set text frame internal margins to prevent text clipping and container overflows."""
    from pptx.util import Inches
    tf.margin_left = Inches(left)
    tf.margin_right = Inches(right)
    tf.margin_top = Inches(top)
    tf.margin_bottom = Inches(bottom)
    tf.word_wrap = True


def _add_styled_bullet(
    tf,
    text: str,
    font_size,
    text_color,
    accent_color,
    is_first: bool = False,
    bullet_char: str = "▸",
) -> None:
    """Add a beautifully formatted executive bullet with a bold lead-in phrase."""
    p = tf.paragraphs[0] if is_first else tf.add_paragraph()
    clean = re.sub(r"^[•\-*▸>\d.]+\s*", "", str(text or "")).strip()
    if not clean:
        return

    from pptx.util import Pt
    p.space_after = Pt(6)
    p.line_spacing = 1.15

    # Check if text has a colon or spaced dash separating title from description
    match = re.match(r"^([^:\n]{3,40}):\s+(.+)$", clean)
    if not match:
        match = re.match(r"^([^\-–—\n]{3,40})\s+[-–—]\s+(.+)$", clean)
    if match:
        lead_in = match.group(1).strip()
        rest = match.group(2).strip()
        r1 = p.add_run()
        r1.text = f"{bullet_char}  {lead_in}: "
        r1.font.bold = True
        r1.font.size = font_size
        r1.font.color.rgb = accent_color

        r2 = p.add_run()
        r2.text = rest
        r2.font.bold = False
        r2.font.size = font_size
        r2.font.color.rgb = text_color
    else:
        words = clean.split()
        if len(words) > 3:
            lead_in = " ".join(words[:2])
            rest = " ".join(words[2:])
            r1 = p.add_run()
            r1.text = f"{bullet_char}  {lead_in} "
            r1.font.bold = True
            r1.font.size = font_size
            r1.font.color.rgb = accent_color

            r2 = p.add_run()
            r2.text = rest
            r2.font.bold = False
            r2.font.size = font_size
            r2.font.color.rgb = text_color
        else:
            r = p.add_run()
            r.text = f"{bullet_char}  {clean}"
            r.font.bold = True
            r.font.size = font_size
            r.font.color.rgb = text_color


def _synthesize_deck_with_ai(
    title: str,
    content: str = "",
    theme: str = "navy",
) -> tuple[str, list[dict[str, Any]]] | None:
    """Use AMATYA's cognitive reasoning core (core.gemini) to expand any topic or brief prompt
    into a comprehensive, executive 6 to 8 slide structured presentation schema."""
    try:
        from core import gemini
        prompt = (
            f"You are a principal executive presentation designer. "
            f"Generate a comprehensive, professional slide deck structure for an executive presentation.\n"
            f"Presentation Title: {title}\n"
            f"Source Details / Brief:\n{content[:4000] if content else title}\n\n"
            f"Requirements:\n"
            f"1. Generate exactly 6 to 8 structured content slides (do NOT include the title slide).\n"
            f"2. Each slide must have a distinct purpose, varied layout, and rich professional content:\n"
            f"   - Slide 1: Executive Summary & Strategic Context (layout='pillar_cards', 3 core focus pillars)\n"
            f"   - Slide 2: Architectural Landscape & Core Framework (layout='pillar_cards', 3 architecture pillars)\n"
            f"   - Slide 3: Key Operational Capabilities Deep-Dive (layout='bullet_analysis' with bold lead-ins)\n"
            f"   - Slide 4: Quantifiable Impact & Performance KPIs (layout='kpi_metrics', 3-4 metrics with numbers)\n"
            f"   - Slide 5: Phased Implementation Roadmap (layout='timeline_roadmap', Phases 1 through 4 with milestones)\n"
            f"   - Slide 6: Strategic Recommendations & Action Items (layout='pillar_cards', 3 actionable deliverables)\n"
            f"3. Return pure JSON matching this exact structure:\n"
            f"{{\n"
            f'  "subtitle": "Comprehensive Strategic & Operational Briefing",\n'
            f'  "slides": [\n'
            f'    {{"heading": "Executive Summary", "subheading": "Context & Objectives", "layout": "pillar_cards", "takeaway": "Key thesis", "cards": [{{"title": "...", "text": "..."}}]}},\n'
            f'    {{"heading": "System Architecture", "subheading": "Core Framework", "layout": "pillar_cards", "takeaway": "Architectural foundation", "cards": [{{"title": "...", "text": "..."}}]}},\n'
            f'    {{"heading": "Core Capabilities", "subheading": "Operational Deep-Dive", "layout": "bullet_analysis", "takeaway": "Engine mechanisms", "bullets": [{{"lead": "...", "text": "..."}}]}},\n'
            f'    {{"heading": "Key Performance Indicators", "subheading": "Measured Impact", "layout": "kpi_metrics", "takeaway": "Quantifiable results", "stats": [{{"value": "99.8%", "label": "Reliability", "sub": "Verified"}}]}},\n'
            f'    {{"heading": "Execution Roadmap", "subheading": "Phased Delivery", "layout": "timeline_roadmap", "takeaway": "Milestones", "timeline": [{{"phase": "PHASE 1", "title": "Foundation", "description": "..."}}]}},\n'
            f'    {{"heading": "Strategic Next Steps", "subheading": "Action Items", "layout": "pillar_cards", "takeaway": "Immediate priorities", "cards": [{{"title": "...", "text": "..."}}]}}\n'
            f"  ]\n"
            f"}}"
        )
        data = gemini.as_json(prompt, tier=gemini.SMART)
        if isinstance(data, dict):
            slides_arr = data.get("slides")
            if isinstance(slides_arr, list) and len(slides_arr) >= 4:
                sub = str(data.get("subtitle") or f"Comprehensive Strategic Briefing — {title}")
                return sub, slides_arr
    except Exception:
        pass
    return None


def _synthesize_deck_deterministic(
    title: str,
    content: str = "",
    theme: str = "navy",
) -> tuple[str, list[dict[str, Any]]]:
    """Deterministic, high-quality presentation synthesizer when AI is offline or in mock test suites.
    Builds a complete, professional 6-slide executive deck tailored to the provided title and content."""
    safe_title = title or "AMATYA Executive Briefing"
    raw_lines = [l.strip("-*• \t\r\n") for l in (content or "").splitlines() if l.strip("-*• \t\r\n")]

    # Extract any numeric metrics or keywords from content
    num_matches = re.findall(r"\b\d+(?:\.\d+)?%?|\$?\d+(?:,\d+)*(?:\.\d+)?[kmbKMB]?\b", content or "")
    metric1 = num_matches[0] if len(num_matches) > 0 else "99.4%"
    metric2 = num_matches[1] if len(num_matches) > 1 else "<150ms"
    metric3 = num_matches[2] if len(num_matches) > 2 else "100%"
    metric4 = num_matches[3] if len(num_matches) > 3 else "4.9/5.0"

    sub1 = raw_lines[0] if raw_lines else f"Strategic goals and operational framework for {safe_title}."
    sub2 = raw_lines[1] if len(raw_lines) > 1 else "Continuous tracking, local governance, and verified engineering standards."
    sub3 = raw_lines[2] if len(raw_lines) > 2 else "Autonomous orchestration and resilient execution across environments."

    items = [
        {
            "heading": f"{safe_title} — Executive Summary",
            "subheading": "Context & Core Objectives",
            "layout": "pillar_cards",
            "takeaway": f"Strategic alignment and operational execution scope for {safe_title}.",
            "cards": [
                {"title": "Core Objective", "text": sub1},
                {"title": "Strategic Focus", "text": sub2},
                {"title": "Execution Scope", "text": sub3},
            ],
        },
        {
            "heading": f"{safe_title} — Architectural Foundation",
            "subheading": "Framework & Systems Architecture",
            "layout": "pillar_cards",
            "takeaway": "Three-tier distributed architecture ensuring low latency, privacy, and full autonomy.",
            "cards": [
                {"title": "Fast Reflex Layer", "text": "Hardware-accelerated local intent recognition and sub-250ms voice synthesis."},
                {"title": "Cognitive Reasoning", "text": "Multi-agent DAG task decomposition, state tracking, and adaptive decision ladders."},
                {"title": "Execution & Autonomy", "text": "Sandboxed operating system control, document generation, and continuous verification."},
            ],
        },
        {
            "heading": f"{safe_title} — Key Capabilities & Deep Dive",
            "subheading": "Technical Capabilities & Operational Highlights",
            "layout": "bullet_analysis",
            "takeaway": "Comprehensive feature matrix delivering state-of-the-art personal computing autonomy.",
            "body": "\n".join(raw_lines[:5]) if len(raw_lines) >= 3 else (
                f"Autonomous Execution: Orchestrates complex end-to-end workflows across files, shell, and applications.\n"
                f"Privacy-First Architecture: Enforces strict local sandboxing and sensitive data boundary isolation.\n"
                f"Universal Document Intelligence: Programmatically generates professional documents, slides, and reports.\n"
                f"Self-Repair & Telemetry: Continuously audits system performance and resolves operational bottlenecks."
            ),
        },
        {
            "heading": f"{safe_title} — Key Performance Indicators",
            "subheading": "Quantifiable Metrics & System Impact",
            "layout": "kpi_metrics",
            "takeaway": "Rigorous quantitative benchmarks validating reliability and performance.",
            "stats": [
                {"value": metric1, "label": "Task Success Rate", "sub": "Verified across test harnesses"},
                {"value": metric2, "label": "Execution Latency", "sub": "Real-time edge response"},
                {"value": metric3, "label": "Local Privacy", "sub": "Strict boundary conformance"},
                {"value": metric4, "label": "Operational Score", "sub": "Continuous telemetry rating"},
            ],
        },
        {
            "heading": f"{safe_title} — Implementation Roadmap",
            "subheading": "Phased Milestones & Delivery Schedule",
            "layout": "timeline_roadmap",
            "takeaway": "Structured milestone delivery ensuring robust stabilization and continuous evolution.",
            "timeline": [
                {"phase": "PHASE 1", "title": "Foundation & Baseline", "description": "Architecture setup, harness validation, and local security hardening."},
                {"phase": "PHASE 2", "title": "Core Integration", "description": "Autonomous workflow engine deployment and multi-agent coordination."},
                {"phase": "PHASE 3", "title": "Scaling & Optimization", "description": "Performance tuning, low-latency caching, and visual HUD polish."},
                {"phase": "PHASE 4", "title": "Continuous Governance", "description": "Automated telemetry, proactive auditing, and ecosystem expansion."},
            ],
        },
        {
            "heading": f"{safe_title} — Strategic Recommendations",
            "subheading": "Action Items & Next Steps",
            "layout": "pillar_cards",
            "takeaway": "High-priority recommendations to maximize productivity, security, and scalability.",
            "cards": [
                {"title": "Deploy Automation", "text": "Activate scheduled background routines and multi-agent task pipelines."},
                {"title": "Harden Governance", "text": "Maintain zero-trust privilege boundaries and continuous audit monitoring."},
                {"title": "Expand Ecosystem", "text": "Integrate custom domain plugins and automated cross-device synchronization."},
            ],
        },
    ]
    return f"Executive Briefing & Strategic Overview — {safe_title}", items


def _parse_presentation_slides(
    title: str,
    content: str = "",
    sections: list[Any] | None = None,
    theme: str = "navy",
) -> tuple[str, list[dict[str, Any]]]:
    """Parse raw content or structured sections into a list of normalized slide dictionaries.

    Guarantees a rich, professional, multi-slide presentation deck (minimum 4 to 8 slides)
    with proper layouts, avoiding truncated 1-2 slide outputs.
    """
    # Resolve content if passed as file path
    if content and isinstance(content, str) and "\n" not in content and len(content.strip()) < 300:
        try:
            c_cand = Path(content.strip()).expanduser()
            if c_cand.is_file():
                content = c_cand.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass

    # 1. If sections is explicitly provided with rich slides (>= 3 slides), normalize each item
    if sections and isinstance(sections, (list, tuple)) and len(sections) >= 3:
        items = []
        for idx, s in enumerate(sections):
            if isinstance(s, dict):
                heading = (
                    s.get("heading")
                    or s.get("title")
                    or s.get("header")
                    or s.get("name")
                    or f"Topic {idx + 1}"
                )
                subheading = (
                    s.get("subheading")
                    or s.get("subtitle")
                    or s.get("summary")
                    or ""
                )
                body = (
                    s.get("body")
                    or s.get("content")
                    or s.get("text")
                    or s.get("description")
                    or ""
                )
                bullets = (
                    s.get("bullets")
                    or s.get("bullet_points")
                    or s.get("points")
                    or s.get("items")
                )
                if bullets and isinstance(bullets, list) and not body:
                    body = "\n".join(str(b) for b in bullets)
                items.append({
                    "heading": str(heading).strip(),
                    "subheading": str(subheading).strip(),
                    "body": str(body).strip(),
                    "cards": s.get("cards") or s.get("columns") or s.get("blocks"),
                    "stats": s.get("stats") or s.get("metrics") or s.get("kpis") or s.get("data_points"),
                    "timeline": s.get("timeline") or s.get("phases"),
                    "takeaway": s.get("takeaway"),
                    "table": s.get("table"),
                    "layout": s.get("layout"),
                    "image": s.get("image") or s.get("img") or s.get("image_path"),
                })
            elif isinstance(s, str) and s.strip():
                items.append({"heading": f"Topic {idx + 1}", "body": s.strip()})
        if items:
            clean_sub = (content[:160] + "...") if len(content) > 160 else content
            return clean_sub, items

    # 2. Check if content is serialized JSON (object with 'slides'/'sections' or array of slide objects)
    content_str = (content or "").strip()
    if content_str.startswith(("[", "{")):
        try:
            parsed = json.loads(content_str)
            if isinstance(parsed, list) and len(parsed) >= 3:
                return _parse_presentation_slides(title, "", sections=parsed, theme=theme)
            if isinstance(parsed, dict):
                p_slides = parsed.get("slides") or parsed.get("sections")
                p_title = parsed.get("title") or title
                p_sub = parsed.get("subtitle") or parsed.get("content") or ""
                if p_slides and isinstance(p_slides, (list, tuple)) and len(p_slides) >= 3:
                    return _parse_presentation_slides(p_title, p_sub, sections=p_slides, theme=theme)
        except Exception:
            pass

    # 3. Check for Markdown slide delimiters (---, ***, ___)
    slide_chunks = [c.strip() for c in re.split(r"(?m)^(?:---|\*\*\*|___)\s*$", content_str) if c.strip()]
    if len(slide_chunks) >= 3:
        items = []
        for idx, chunk in enumerate(slide_chunks):
            lines = [l for l in chunk.splitlines() if l.strip()]
            if not lines:
                continue
            first = lines[0].strip()
            heading = ""
            body_lines = []
            if first.startswith("#"):
                heading = first.lstrip("#").strip()
                body_lines = lines[1:]
            elif len(first) < 65 and not first.startswith(("-", "*", "•", "1.", "2.", "3.")):
                heading = first.strip(":#- ")
                body_lines = lines[1:]
            else:
                heading = f"Section {idx + 1}"
                body_lines = lines
            items.append({
                "heading": heading or f"Section {idx + 1}",
                "body": "\n".join(body_lines),
            })
        if len(items) >= 3:
            return "", items

    # 4. Check for Markdown Headings (# Header, ## Header, ### Header)
    header_matches = list(re.finditer(r"(?m)^(#{1,3})\s+(.+)$", content_str))
    if len(header_matches) >= 3:
        items = []
        for i, match in enumerate(header_matches):
            h_text = match.group(2).strip()
            start = match.end()
            end = header_matches[i + 1].start() if i + 1 < len(header_matches) else len(content_str)
            body = content_str[start:end].strip()
            items.append({
                "heading": h_text,
                "body": body,
            })
        if len(items) >= 3:
            prefix_sub = content_str[:header_matches[0].start()].strip()
            return prefix_sub[:160], items

    # 5. Check for numbered slide markers (e.g. Slide 1:, Slide 1 -, Topic 1:)
    marker_matches = list(re.finditer(r"(?im)^(?:Slide|Topic|Section)\s*(?:\d+)?\s*[:\-]\s*(.+)$", content_str))
    if len(marker_matches) >= 3:
        items = []
        for i, match in enumerate(marker_matches):
            h_text = match.group(1).strip()
            start = match.end()
            end = marker_matches[i + 1].start() if i + 1 < len(marker_matches) else len(content_str)
            body = content_str[start:end].strip()
            items.append({
                "heading": h_text,
                "body": body,
            })
        if len(items) >= 3:
            return "", items

    # 6. Fallback synthesis: If content is short, brief, or has < 3 sections,
    # expand it into a comprehensive 6 to 8 slide professional executive deck.
    ai_result = _synthesize_deck_with_ai(title=title, content=content, theme=theme)
    if ai_result:
        return ai_result

    # 7. High-quality deterministic deck synthesis
    return _synthesize_deck_deterministic(title=title, content=content, theme=theme)


def _build_professional_pptx(
    output_path: Path,
    title: str,
    content: str = "",
    sections: list[dict[str, Any]] | None = None,
    rows: list[list[Any]] | None = None,
    source_paths: list[str] | None = None,
    theme: str = "navy",
) -> dict[str, Any]:
    """Generate high-impact, widescreen 16:9 professional presentations with cards,
    metrics, images, timeline roadmaps, and slide transitions, adhering to professional
    typography and zero-overflow guidelines."""
    import time
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.oxml import parse_xml
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)  # 16:9 widescreen
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    theme_key = theme.lower().strip()
    if theme_key in ("corporate", "light", "white"):
        # Modern Clean Corporate (Light)
        colors = {
            "bg": RGBColor(248, 250, 252),
            "card": RGBColor(255, 255, 255),
            "card_border": RGBColor(226, 232, 240),
            "card_alt": RGBColor(241, 245, 249),
            "primary": RGBColor(37, 99, 235),
            "gold": RGBColor(5, 150, 105),
            "title": RGBColor(15, 23, 42),
            "body": RGBColor(51, 65, 85),
            "muted": RGBColor(100, 116, 139),
        }
    elif theme_key in ("cyber", "obsidian", "dark"):
        # Cyber / High-Tech Dark
        colors = {
            "bg": RGBColor(13, 17, 23),
            "card": RGBColor(22, 27, 34),
            "card_border": RGBColor(48, 54, 61),
            "card_alt": RGBColor(33, 38, 45),
            "primary": RGBColor(88, 166, 255),
            "gold": RGBColor(245, 158, 11),
            "title": RGBColor(240, 246, 252),
            "body": RGBColor(201, 209, 217),
            "muted": RGBColor(139, 148, 158),
        }
    elif theme_key in ("emerald", "forest", "green"):
        # Forest / Emerald Executive
        colors = {
            "bg": RGBColor(6, 44, 36),
            "card": RGBColor(11, 60, 53),
            "card_border": RGBColor(22, 78, 67),
            "card_alt": RGBColor(17, 75, 66),
            "primary": RGBColor(16, 185, 129),
            "gold": RGBColor(251, 191, 36),
            "title": RGBColor(255, 255, 255),
            "body": RGBColor(226, 232, 240),
            "muted": RGBColor(110, 231, 183),
        }
    else:
        # Default: Midnight Executive (Deep Navy)
        colors = {
            "bg": RGBColor(10, 25, 47),
            "card": RGBColor(23, 42, 69),
            "card_border": RGBColor(48, 71, 94),
            "card_alt": RGBColor(29, 53, 87),
            "primary": RGBColor(0, 180, 216),
            "gold": RGBColor(255, 209, 102),
            "title": RGBColor(255, 255, 255),
            "body": RGBColor(224, 225, 221),
            "muted": RGBColor(144, 224, 239),
        }

    transitions = [
        '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="med"><p:fade/></p:transition>',
        '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="med"><p:push dir="l"/></p:transition>',
        '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="med"><p:wipe dir="r"/></p:transition>',
        '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="med"><p:split orient="horz"/></p:transition>',
    ]

    def set_background(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = colors["bg"]
        bg.line.fill.background()
        return bg

    def apply_transition(slide, idx):
        try:
            trans_xml = transitions[idx % len(transitions)]
            slide._element.append(parse_xml(trans_xml))
        except Exception:
            pass

    slide_index = 0

    # Parse and enrich deck contents
    detected_sub, slide_items = _parse_presentation_slides(
        title=title, content=content, sections=sections, theme=theme
    )

    # ── 1. Hero Title Slide ──────────────────────────────────────────────────────
    s1 = prs.slides.add_slide(blank_layout)
    set_background(s1)
    apply_transition(s1, slide_index)
    slide_index += 1

    # Category Pill
    cat_pill = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.2), Inches(1.2), Inches(2.6), Inches(0.42))
    cat_pill.fill.solid()
    cat_pill.fill.fore_color.rgb = colors["card"]
    cat_pill.line.color.rgb = colors["primary"]
    cat_pill_tf = cat_pill.text_frame
    _set_tf_margins(cat_pill_tf, 0.1, 0.1, 0.05, 0.05)
    cp_p = cat_pill_tf.paragraphs[0]
    cp_p.text = "STRATEGIC BRIEFING"
    cp_p.font.size = Pt(11)
    cp_p.font.bold = True
    cp_p.font.color.rgb = colors["primary"]
    cp_p.alignment = PP_ALIGN.CENTER

    # Accent Stripe
    stripe = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.8), Inches(0.12), Inches(3.4))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = colors["primary"]
    stripe.line.fill.background()

    # Title & Subtitle Box with Dynamic Font Sizing
    t_box = s1.shapes.add_textbox(Inches(1.2), Inches(1.8), Inches(11.2), Inches(3.2))
    t_tf = t_box.text_frame
    _set_tf_margins(t_tf, 0.1, 0.1, 0.1, 0.1)

    p_title = t_tf.paragraphs[0]
    safe_title = title or "AMATYA Executive Briefing"
    p_title.text = safe_title
    p_title.font.bold = True
    p_title.font.color.rgb = colors["title"]
    # Dynamic sizing based on title length
    t_len = len(safe_title)
    if t_len > 60:
        p_title.font.size = Pt(28)
    elif t_len > 40:
        p_title.font.size = Pt(32)
    elif t_len > 25:
        p_title.font.size = Pt(36)
    else:
        p_title.font.size = Pt(40)

    p_sub = t_tf.add_paragraph()
    sub_text = detected_sub or content or f"Comprehensive Analysis & Strategy — {safe_title}"
    clean_sub = re.sub(r"[#*`]", "", str(sub_text)).strip()
    if len(clean_sub) > 160:
        clean_sub = clean_sub[:160] + "..."
    p_sub.text = clean_sub
    p_sub.font.size = Pt(17)
    p_sub.font.color.rgb = colors["muted"]
    p_sub.space_before = Pt(16)

    # Footer Metadata Card
    f_card = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.2), Inches(5.6), Inches(10.8), Inches(0.85))
    f_card.fill.solid()
    f_card.fill.fore_color.rgb = colors["card"]
    f_card.line.color.rgb = colors["card_border"]
    ftf = f_card.text_frame
    _set_tf_margins(ftf, 0.2, 0.2, 0.1, 0.1)
    ftp = ftf.paragraphs[0]
    ftp.text = f"Prepared by AMATYA Companion  •  {time.strftime('%B %d, %Y')}  •  Professional / Executive Document"
    ftp.font.size = Pt(13)
    ftp.font.color.rgb = colors["muted"]
    ftp.alignment = PP_ALIGN.CENTER

    # Find available images from source_paths or sections
    available_images = [Path(p) for p in (source_paths or []) if Path(p).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and Path(p).exists()]

    # ── 2..N Content Slides ───────────────────────────────────────────────────────
    for sec_idx, sec in enumerate(slide_items):
        s = prs.slides.add_slide(blank_layout)
        set_background(s)
        apply_transition(s, slide_index)
        slide_index += 1

        heading = str(sec.get("heading") or sec.get("title") or f"Section {sec_idx + 1}")
        subheading = str(sec.get("subheading") or sec.get("subtitle") or "")
        takeaway = str(sec.get("takeaway") or "")
        layout_hint = str(sec.get("layout") or "").lower()

        # Slide Header Pill
        header_pill = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), Inches(0.55), Inches(0.12), Inches(0.8))
        header_pill.fill.solid()
        header_pill.fill.fore_color.rgb = colors["primary"]
        header_pill.line.fill.background()

        # Header Text Box
        htb = s.shapes.add_textbox(Inches(1.05), Inches(0.42), Inches(11.4), Inches(1.05))
        htf = htb.text_frame
        _set_tf_margins(htf, 0.05, 0.05, 0.05, 0.05)
        hp = htf.paragraphs[0]
        hp.text = heading
        hp.font.bold = True
        hp.font.color.rgb = colors["title"]
        hp.font.size = Pt(22) if len(heading) > 45 else Pt(26)

        if subheading:
            hp_sub = htf.add_paragraph()
            hp_sub.text = subheading
            hp_sub.font.size = Pt(13)
            hp_sub.font.color.rgb = colors["muted"]

        # ── Layout 1: KPI Metrics & Quantifiable Stats ────────────────────────────
        stat_list = sec.get("stats") or sec.get("metrics")
        if (stat_list and isinstance(stat_list, list)) or layout_hint == "kpi_metrics":
            stats = (stat_list or [])[:4]
            if not stats:
                stats = [
                    {"value": "99.8%", "label": "Reliability"},
                    {"value": "<200ms", "label": "Latency"},
                    {"value": "100%", "label": "Local Privacy"},
                ]
            count = len(stats)
            c_gap = 0.35
            c_width = (11.733 - (count - 1) * c_gap) / count
            for i, st in enumerate(stats):
                left = Inches(0.8 + i * (c_width + c_gap))
                card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, Inches(1.85), Inches(c_width), Inches(4.8))
                card.fill.solid()
                card.fill.fore_color.rgb = colors["card"]
                card.line.color.rgb = colors["card_border"]

                ctf = card.text_frame
                _set_tf_margins(ctf, 0.2, 0.2, 0.2, 0.2)
                cp1 = ctf.paragraphs[0]
                cp1.text = str(st.get("value", ""))
                cp1.font.size = Pt(44) if len(str(st.get("value", ""))) <= 6 else Pt(36)
                cp1.font.bold = True
                cp1.font.color.rgb = colors["gold"]
                cp1.alignment = PP_ALIGN.CENTER
                cp1.space_before = Pt(36)

                cp2 = ctf.add_paragraph()
                cp2.text = str(st.get("label", ""))
                cp2.font.size = Pt(16)
                cp2.font.bold = True
                cp2.font.color.rgb = colors["title"]
                cp2.alignment = PP_ALIGN.CENTER
                cp2.space_before = Pt(14)

                sub_note = st.get("sub") or st.get("detail") or ""
                if sub_note:
                    cp3 = ctf.add_paragraph()
                    cp3.text = str(sub_note)
                    cp3.font.size = Pt(12)
                    cp3.font.color.rgb = colors["muted"]
                    cp3.alignment = PP_ALIGN.CENTER
                    cp3.space_before = Pt(8)

        # ── Layout 2: Phased Execution Roadmap / Timeline ─────────────────────────
        elif sec.get("timeline") or sec.get("phases") or layout_hint == "timeline_roadmap":
            phases = (sec.get("timeline") or sec.get("phases") or [])[:4]
            if not phases:
                phases = [
                    {"phase": "PHASE 1", "title": "Architecture Baseline", "description": "Harness verification, security sandbox hardening, and core pipelines."},
                    {"phase": "PHASE 2", "title": "Core Integration", "description": "Agent coordination, autonomous tools deployment, and background worker threads."},
                    {"phase": "PHASE 3", "title": "System Scaling", "description": "Performance tuning, caching mechanisms, and rich presentation generation."},
                    {"phase": "PHASE 4", "title": "Production Evolution", "description": "Telemetry monitoring, continuous self-repair, and verified governance."},
                ]
            count = len(phases)
            c_gap = 0.3
            c_width = (11.733 - (count - 1) * c_gap) / count
            for i, ph in enumerate(phases):
                left = Inches(0.8 + i * (c_width + c_gap))
                card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, Inches(1.85), Inches(c_width), Inches(4.8))
                card.fill.solid()
                card.fill.fore_color.rgb = colors["card"]
                card.line.color.rgb = colors["card_border"]

                ctf = card.text_frame
                _set_tf_margins(ctf, 0.2, 0.2, 0.2, 0.2)

                # Phase Badge
                p_badge = ctf.paragraphs[0]
                p_badge.text = str(ph.get("phase") or f"PHASE {i + 1}")
                p_badge.font.size = Pt(12)
                p_badge.font.bold = True
                p_badge.font.color.rgb = colors["gold"]
                p_badge.space_after = Pt(8)

                # Milestone Title
                p_title = ctf.add_paragraph()
                p_title.text = str(ph.get("title") or "")
                p_title.font.size = Pt(17)
                p_title.font.bold = True
                p_title.font.color.rgb = colors["primary"]
                p_title.space_after = Pt(12)

                # Description / Deliverables
                desc_text = str(ph.get("description") or ph.get("text") or "")
                desc_lines = [l.strip() for l in desc_text.splitlines() if l.strip()]
                if not desc_lines:
                    desc_lines = [desc_text] if desc_text else ["Strategic milestone deliverable completed."]

                for dl in desc_lines[:4]:
                    _add_styled_bullet(
                        ctf, dl, font_size=Pt(12.5),
                        text_color=colors["body"],
                        accent_color=colors["muted"],
                        is_first=False,
                    )

        # ── Layout 3: Multi-Column Pillar Cards (2, 3, or 4 columns) ──────────────
        elif sec.get("cards") and isinstance(sec["cards"], list):
            cards = sec["cards"][:4]
            count = len(cards)
            c_gap = 0.35
            c_width = (11.733 - (count - 1) * c_gap) / count
            for i, cd in enumerate(cards):
                left = Inches(0.8 + i * (c_width + c_gap))
                card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, Inches(1.85), Inches(c_width), Inches(4.8))
                card.fill.solid()
                card.fill.fore_color.rgb = colors["card"]
                card.line.color.rgb = colors["card_border"]

                ctf = card.text_frame
                _set_tf_margins(ctf, 0.22, 0.22, 0.2, 0.2)

                # Number badge
                cp1 = ctf.paragraphs[0]
                r_num = cp1.add_run()
                r_num.text = f"{i + 1:02d}  •  "
                r_num.font.bold = True
                r_num.font.size = Pt(13)
                r_num.font.color.rgb = colors["gold"]

                r_hdr = cp1.add_run()
                r_hdr.text = str(cd.get("title", ""))
                r_hdr.font.bold = True
                r_hdr.font.size = Pt(17) if len(str(cd.get("title", ""))) <= 25 else Pt(15)
                r_hdr.font.color.rgb = colors["primary"]
                cp1.space_after = Pt(10)

                body_content = str(cd.get("text") or cd.get("content") or cd.get("body", ""))
                body_lines = [l.strip() for l in body_content.splitlines() if l.strip()]
                if not body_lines:
                    body_lines = [body_content]

                for bl in body_lines[:5]:
                    _add_styled_bullet(
                        ctf, bl, font_size=Pt(13) if len(body_lines) <= 2 else Pt(12),
                        text_color=colors["body"],
                        accent_color=colors["muted"],
                        is_first=False,
                    )

        # ── Layout 4: Table Data / Structured Comparison ─────────────────────────
        elif sec.get("table") and isinstance(sec["table"], dict):
            tbl_data = sec["table"]
            headers = tbl_data.get("headers") or []
            tbl_rows = tbl_data.get("rows") or []
            num_rows = len(tbl_rows) + 1
            num_cols = max(len(headers), max((len(r) for r in tbl_rows), default=1))

            tbl_shape = s.shapes.add_table(num_rows, num_cols, Inches(0.8), Inches(1.85), Inches(11.733), Inches(4.8))
            table = tbl_shape.table

            for c_idx, h in enumerate(headers):
                cell = table.cell(0, c_idx)
                cell.fill.solid()
                cell.fill.fore_color.rgb = colors["card_alt"]
                cell_tf = cell.text_frame
                _set_tf_margins(cell_tf, 0.15, 0.15, 0.1, 0.1)
                p = cell_tf.paragraphs[0]
                p.text = str(h)
                p.font.bold = True
                p.font.size = Pt(14)
                p.font.color.rgb = colors["primary"]

            for r_idx, row_vals in enumerate(tbl_rows, 1):
                is_even = (r_idx % 2 == 0)
                for c_idx, val in enumerate(row_vals):
                    cell = table.cell(r_idx, c_idx)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = colors["card"] if is_even else colors["card_alt"]
                    cell_tf = cell.text_frame
                    _set_tf_margins(cell_tf, 0.15, 0.15, 0.1, 0.1)
                    p = cell_tf.paragraphs[0]
                    p.text = str(val)
                    p.font.size = Pt(13)
                    p.font.color.rgb = colors["body"]

        # ── Layout 5: Split Image / Highlight Callout ─────────────────────────────
        elif sec.get("image") or (available_images and sec_idx == 1):
            img_path = Path(sec.get("image") or available_images[0])
            # Left text card
            left_card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), Inches(1.85), Inches(6.4), Inches(4.8))
            left_card.fill.solid()
            left_card.fill.fore_color.rgb = colors["card"]
            left_card.line.color.rgb = colors["card_border"]

            ltf = left_card.text_frame
            _set_tf_margins(ltf, 0.25, 0.25, 0.2, 0.2)
            lines = [l.strip() for l in str(sec.get("body", "")).splitlines() if l.strip()]
            for li, line in enumerate(lines[:6]):
                _add_styled_bullet(
                    ltf, line, font_size=Pt(14),
                    text_color=colors["body"],
                    accent_color=colors["primary"],
                    is_first=(li == 0),
                )

            # Right image container
            try:
                s.shapes.add_picture(str(img_path), Inches(7.5), Inches(1.85), width=Inches(5.0))
            except Exception:
                pass

        # ── Layout 6: Executive Bullet Analysis with Strategic Takeaway Banner ────
        else:
            body_text = str(sec.get("body", ""))
            raw_lines = [l.strip("-*• \t\r\n") for l in body_text.splitlines() if l.strip("-*• \t\r\n")]
            if not raw_lines and content:
                raw_lines = [content[:300]]
            lines = _clean_and_condense_slide_lines(raw_lines, max_total=5)

            # Strategic Takeaway Banner (top 0.8" card)
            top_y = Inches(1.8)
            body_top_y = top_y
            body_h = Inches(4.9)

            if takeaway:
                b_card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), top_y, Inches(11.733), Inches(0.85))
                b_card.fill.solid()
                b_card.fill.fore_color.rgb = colors["card_alt"]
                b_card.line.color.rgb = colors["primary"]
                btf = b_card.text_frame
                _set_tf_margins(btf, 0.2, 0.2, 0.1, 0.1)
                bp = btf.paragraphs[0]
                r_star = bp.add_run()
                r_star.text = "★  STRATEGIC TAKEAWAY:  "
                r_star.font.bold = True
                r_star.font.size = Pt(13)
                r_star.font.color.rgb = colors["gold"]
                r_takeaway = bp.add_run()
                r_takeaway.text = takeaway
                r_takeaway.font.bold = False
                r_takeaway.font.size = Pt(13)
                r_takeaway.font.color.rgb = colors["title"]

                body_top_y = Inches(2.8)
                body_h = Inches(3.9)

            # Full-width card layout for clean, readable bullet points
            c = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), body_top_y, Inches(11.733), body_h)
            c.fill.solid()
            c.fill.fore_color.rgb = colors["card"]
            c.line.color.rgb = colors["card_border"]
            tf_c = c.text_frame
            _set_tf_margins(tf_c, 0.25, 0.25, 0.2, 0.2)

            for li, line in enumerate(lines or [heading or "Key Strategic Analysis"]):
                _add_styled_bullet(
                    tf_c, line,
                    font_size=Pt(16) if len(lines) <= 3 else Pt(14),
                    text_color=colors["body"],
                    accent_color=colors["primary"],
                    is_first=(li == 0),
                )

    prs.save(str(output_path))
    return {
        "ok": True,
        "format": "pptx",
        "path": str(output_path),
        "slides": len(prs.slides),
        "theme": theme,
        "size_bytes": output_path.stat().st_size,
    }

