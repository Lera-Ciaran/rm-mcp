"""
Native reMarkable notebooks built from Markdown.

A notebook (fileType "notebook") is what the tablet makes for a new note: each
page has its own template, so it can be changed on the tablet, unlike a PDF
page whose background is the PDF. The Markdown goes onto the first page as
typed text, with the tablet's own paragraph styles (heading, bold, bullets,
checkboxes); further pages are left blank for handwriting.

Page files are reMarkable v6 scene files written with rmscene. A paragraph's
style is keyed by the id of the newline that starts it (the first paragraph by
END_MARKER), which is how rmscene's TextDocument reads the tablet's own files.
"""

import io
import re
import uuid
from typing import Dict, List, Optional, Tuple

from rmscene import CrdtId, LwwValue, write_blocks
from rmscene import scene_items as si
from rmscene.crdt_sequence import CrdtSequence, CrdtSequenceItem
from rmscene.scene_stream import (
    AuthorIdsBlock,
    MigrationInfoBlock,
    PageInfoBlock,
    RootTextBlock,
    SceneGroupItemBlock,
    SceneTreeBlock,
    TreeNodeBlock,
)

Style = si.ParagraphStyle

# The template the tablet calls "Lines small" in portrait. Any template name the
# tablet knows can be passed instead (e.g. "Blank", "P Lines medium", "P Grid small").
DEFAULT_TEMPLATE = "P Lines small"
MAX_BLANK_PAGES = 20

# Pens by friendly name -> the tool name the tablet stores in .content
# extraMetadata ("LastPen", "Last<Tool>Color", "Last<Tool>Size").
PENS = {
    "ballpoint": "Ballpointv2",
    "fineliner": "Finelinerv2",
    "marker": "Markerv2",
    "pencil": "Pencilv2",
    "mechanical_pencil": "SharpPencilv2",
    "paintbrush": "Paintbrushv2",
    "calligraphy": "Calligraphy",
}
PEN_SIZES = (1, 2, 3)  # thin, medium, thick, as the tablet's size picker
DEFAULT_PEN_SIZE = 2


def pen_settings(pen: Optional[str], size: Optional[int] = None) -> Dict[str, str]:
    """extraMetadata that opens the notebook with `pen` selected, at `size`.

    No pen means no settings: the tablet then uses its own default pen.
    """
    if not pen:
        if size is not None:
            raise ValueError("pen_size needs a pen.")
        return {}
    key = pen.strip().lower().replace(" ", "_").replace("-", "_")
    if key not in PENS:
        raise ValueError(f"pen '{pen}' is not one of {', '.join(PENS)}.")
    size = DEFAULT_PEN_SIZE if size is None else int(size)
    if size not in PEN_SIZES:
        raise ValueError("pen_size must be 1 (thin), 2 (medium) or 3 (thick).")
    tool = PENS[key]
    return {
        "LastActiveTool": "primary",
        "LastPen": tool,
        f"Last{tool}Color": "Black",
        f"Last{tool}Size": str(size),
    }


# Typed text box position and width. The tablet itself starts typed text at
# y=234 (an eighth of the 1872-high page), which leaves a wide empty band at
# the top. 0 was too tight and 80 still too low on the tablet; 40 is between.
_TEXT_X, _TEXT_Y, _TEXT_WIDTH = -468.0, 40.0, 936.0
_FIRST_CHAR = 16  # counter of the first character's CrdtId (author 1)


# =============================================================================
# Markdown -> styled paragraphs
# =============================================================================


def _inline(text: str) -> str:
    """Strip inline Markdown the tablet cannot show: emphasis, code, links."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)  # images -> alt text
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)", r"\1 (\2)", text)  # links
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    return text.strip()


def markdown_paragraphs(markdown: str) -> List[Tuple[Style, str]]:
    """Markdown as (paragraph style, text) pairs, blank lines dropped."""
    out: List[Tuple[Style, str]] = []
    in_code = False
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith(("```", "~~~")):
            in_code = not in_code
            continue
        if in_code:
            if line.strip():
                out.append((Style.PLAIN, line))
            continue
        if not line.strip() or re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line):
            continue
        indent = len(line) - len(line.lstrip())
        body = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", body)
        task = re.match(r"^[-*+]\s+\[([ xX])\]\s+(.*)$", body)
        bullet = re.match(r"^[-*+]\s+(.*)$", body)
        quote = re.match(r"^>\s?(.*)$", body)
        if heading:
            style = Style.HEADING if len(heading.group(1)) == 1 else Style.BOLD
            out.append((style, _inline(heading.group(2))))
        elif task:
            style = Style.CHECKBOX if task.group(1) == " " else Style.CHECKBOX_CHECKED
            out.append((style, _inline(task.group(2))))
        elif bullet:
            out.append((Style.BULLET2 if indent >= 2 else Style.BULLET, _inline(bullet.group(1))))
        elif quote:
            out.append((Style.PLAIN, _inline(quote.group(1))))
        elif body.startswith("|"):
            if re.fullmatch(r"\|?[\s:|-]+\|?", body):  # table separator row
                continue
            cells = [_inline(c) for c in body.strip("|").split("|")]
            out.append((Style.PLAIN, " | ".join(cells)))
        else:
            out.append((Style.PLAIN, _inline(body)))
    return [(style, text) for style, text in out if text or style == Style.PLAIN]


# =============================================================================
# Page files
# =============================================================================


def text_page(paragraphs: List[Tuple[Style, str]], author: uuid.UUID) -> bytes:
    """A v6 page holding `paragraphs` as typed text."""
    text = "\n".join(t for _style, t in paragraphs)
    styles: Dict[CrdtId, LwwValue] = {}
    offset = 0
    for n, (style, para) in enumerate(paragraphs):
        # The first paragraph is keyed by END_MARKER, every other one by the
        # id of the newline in front of it.
        key = si.END_MARKER if n == 0 else CrdtId(1, _FIRST_CHAR + offset - 1)
        styles[key] = LwwValue(timestamp=CrdtId(1, 15), value=style)
        offset += len(para) + 1

    blocks = [
        AuthorIdsBlock(author_uuids={1: author}),
        MigrationInfoBlock(migration_id=CrdtId(1, 1), is_device=True),
        PageInfoBlock(
            loads_count=1,
            merges_count=0,
            text_chars_count=len(text) + 1,
            text_lines_count=text.count("\n") + 1,
        ),
        SceneTreeBlock(
            tree_id=CrdtId(0, 11), node_id=CrdtId(0, 0), is_update=True, parent_id=CrdtId(0, 1)
        ),
        RootTextBlock(
            block_id=CrdtId(0, 0),
            value=si.Text(
                items=CrdtSequence(
                    [
                        CrdtSequenceItem(
                            item_id=CrdtId(1, _FIRST_CHAR),
                            left_id=CrdtId(0, 0),
                            right_id=CrdtId(0, 0),
                            deleted_length=0,
                            value=text,
                        )
                    ]
                ),
                styles=styles,
                pos_x=_TEXT_X,
                pos_y=_TEXT_Y,
                width=_TEXT_WIDTH,
            ),
        ),
        TreeNodeBlock(si.Group(node_id=CrdtId(0, 1))),
        TreeNodeBlock(
            si.Group(
                node_id=CrdtId(0, 11), label=LwwValue(timestamp=CrdtId(0, 12), value="Layer 1")
            )
        ),
        SceneGroupItemBlock(
            parent_id=CrdtId(0, 1),
            item=CrdtSequenceItem(
                item_id=CrdtId(0, 13),
                left_id=CrdtId(0, 0),
                right_id=CrdtId(0, 0),
                deleted_length=0,
                value=CrdtId(0, 11),
            ),
        ),
    ]
    buf = io.BytesIO()
    write_blocks(buf, blocks)
    return buf.getvalue()


def _page_index(n: int) -> str:
    """Fractional-index keys the tablet sorts pages by: 'ba', 'bb', ... 'bz', 'bza', ..."""
    key = "b"
    while n >= 25:
        key += "z"
        n -= 25
    return key + chr(ord("a") + n)


def content(
    page_ids: List[str],
    template: str,
    author: uuid.UUID,
    extra_metadata: Optional[Dict[str, str]] = None,
) -> dict:
    """The notebook's .content, shaped like the tablet's own (firmware 3, format 2)."""
    return {
        "cPages": {
            "lastOpened": {"timestamp": "1:1", "value": page_ids[0]},
            "original": {"timestamp": "0:0", "value": -1},
            "pages": [
                {
                    "id": pid,
                    "idx": {"timestamp": "1:2", "value": _page_index(n)},
                    "template": {"timestamp": "1:1", "value": template},
                }
                for n, pid in enumerate(page_ids)
            ],
            "uuids": [{"first": str(author), "second": 1}],
        },
        "coverPageNumber": 0,
        "documentMetadata": {},
        "extraMetadata": dict(extra_metadata or {}),
        "fileType": "notebook",
        "fontName": "",
        "formatVersion": 2,
        "lineHeight": -1,
        "orientation": "portrait",
        "pageCount": len(page_ids),
        "pageTags": [],
        "tags": [],
        "textAlignment": "justify",
        "textScale": 1,
        "zoomMode": "bestFit",
    }


def build(
    markdown: Optional[str],
    template: str = DEFAULT_TEMPLATE,
    blank_pages: int = 1,
    pen: Optional[str] = None,
    pen_size: Optional[int] = None,
) -> Tuple[dict, List[Tuple[str, Optional[bytes]]]]:
    """(.content, [(page id, page file or None for a blank page)]) for a new notebook.

    The Markdown, if any, goes on the first page as typed text; `blank_pages`
    empty pages follow. A notebook always has at least one page. With `pen`,
    the notebook opens with that pen selected (see PENS).
    """
    settings = pen_settings(pen, pen_size)
    template = (template or DEFAULT_TEMPLATE).strip()
    blank_pages = max(0, min(int(blank_pages), MAX_BLANK_PAGES))
    author = uuid.uuid4()
    pages: List[Tuple[str, Optional[bytes]]] = []
    paragraphs = markdown_paragraphs(markdown or "")
    if paragraphs:
        pages.append((str(uuid.uuid4()), text_page(paragraphs, author)))
    pages += [(str(uuid.uuid4()), None) for _ in range(blank_pages)]
    if not pages:
        pages.append((str(uuid.uuid4()), None))
    return content([pid for pid, _ in pages], template, author, settings), pages
