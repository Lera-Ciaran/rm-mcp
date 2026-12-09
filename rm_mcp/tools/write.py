"""The write tools: remarkable_send, remarkable_organize and remarkable_undo.

None of them deletes anything. Each write is one root commit, refused before
any upload when a path is outside the write scope (see rm_mcp/write_scope.py).
"""

from typing import List, Literal, Optional

from mcp.types import ToolAnnotations

from rm_mcp import notebook, writes
from rm_mcp.apps import REVIEW, ui_meta
from rm_mcp.server import mcp
from rm_mcp.tools import _helpers
from rm_mcp.tools.schemas import Change, OrganizeResult, SendResult, UndoResult

SEND_ANNOTATIONS = ToolAnnotations(
    title="Send to reMarkable",
    read_only_hint=False,
    destructive_hint=False,  # adds a document; never replaces or removes one
    idempotent_hint=False,  # sending twice makes two documents
    open_world_hint=True,  # may fetch a URL
)
ORGANIZE_ANNOTATIONS = ToolAnnotations(
    title="Organize reMarkable Library",
    read_only_hint=False,
    destructive_hint=False,  # renames, moves and new folders; undoable, nothing deleted
    idempotent_hint=False,
    open_world_hint=False,
)
UNDO_ANNOTATIONS = ToolAnnotations(
    title="Undo reMarkable Organize",
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)


@mcp.tool(title=SEND_ANNOTATIONS.title, annotations=SEND_ANNOTATIONS)
async def remarkable_send(
    source: str,
    folder: Optional[str] = None,
    title: Optional[str] = None,
    format: Literal["pdf", "notebook"] = "pdf",
    template: str = notebook.DEFAULT_TEMPLATE,
    blank_pages: int = 1,
    pen: Optional[
        Literal[
            "ballpoint",
            "fineliner",
            "marker",
            "pencil",
            "mechanical_pencil",
            "paintbrush",
            "calligraphy",
        ]
    ] = None,
    pen_size: Optional[Literal[1, 2, 3]] = None,
) -> SendResult:
    """Put a PDF, EPUB, image or native notebook on the reMarkable.

    source is one of: a local file path (.pdf, .epub, .png, .jpg, or .md which
    is typeset), an http(s) URL to a PDF, EPUB, PNG or JPEG (up to 100 MB,
    public hosts only), or Markdown text, which is typeset into a clean PDF
    sized for the tablet (headings, lists, code, links). An image becomes a
    one-page PDF of its shape at full resolution; remarkable_strokes later
    returns the ink drawn on it in the image's pixels (image_svg). The document
    is added in one commit; nothing existing is changed. There is no undo for
    a send.

    With format='notebook', Markdown becomes a native notebook instead of a PDF:
    the text goes on page 1 as typed text (headings, bullets and checkboxes in
    the tablet's own styles), followed by blank_pages empty pages to write on.
    Every page uses `template`, and it can be changed on the tablet like any
    notebook made there. Use it for notes to be written in (meeting notes, 1-1s).

    Args:
        source: File path, URL, or Markdown text.
        folder: Destination folder. '/A/B' is a path from the top; a path without
            a leading '/' is under the default write folder. Missing folders
            are created. Omitted: the default write folder (see remarkable_status).
        title: Name on the tablet. Default: the file name, or the first heading.
        format: 'pdf' (default) or 'notebook' (Markdown only).
        template: For notebooks: the page template, as the tablet names it, e.g.
            'P Lines small' (default), 'P Lines medium', 'P Grid small', 'Blank'.
        blank_pages: For notebooks: empty pages after the text (default 1, max 20).
        pen: For notebooks: the pen selected when it is opened. Omitted: the
            REMARKABLE_NOTEBOOK_PEN setting if set, else the tablet's default.
        pen_size: For notebooks with a pen: 1 thin, 2 medium (default), 3 thick.
    """
    return await _helpers.run_blocking(
        writes.send, source, folder, title, format, template, blank_pages, pen, pen_size
    )


@mcp.tool(title=ORGANIZE_ANNOTATIONS.title, annotations=ORGANIZE_ANNOTATIONS, meta=ui_meta(REVIEW))
async def remarkable_organize(changes: List[Change], dry_run: bool = True) -> OrganizeResult:
    """Rename, move and create folders as one batch. Dry run by default.

    With dry_run=true (the default) it returns the exact plan, each change with
    its path before and after, and changes nothing. With dry_run=false it applies
    all changes in one commit and returns an undo_token for remarkable_undo.
    Changes apply in order, so a batch can create a folder and move items into
    it. Every source and destination must be inside the write scope, or the
    whole batch is refused. Nothing is ever deleted.

    Args:
        changes: [{op: 'rename', item, name} | {op: 'move', item, to} |
            {op: 'create_folder', path}]. item is an id, path or unique name.
        dry_run: true to only plan (default); false to apply.
    """
    data = [c.model_dump() for c in changes]
    return await _helpers.run_blocking(writes.organize, data, dry_run)


@mcp.tool(title=UNDO_ANNOTATIONS.title, annotations=UNDO_ANNOTATIONS)
async def remarkable_undo(token: str) -> UndoResult:
    """Revert an applied remarkable_organize batch.

    Puts every renamed or moved item back, in one commit, but only if none of
    them changed since the batch (otherwise nothing is changed). Folders the
    batch created stay, since undo never deletes. Each token works once. A
    remarkable_send cannot be undone.

    Args:
        token: The undo_token remarkable_organize returned.
    """
    return await _helpers.run_blocking(writes.undo, token)
