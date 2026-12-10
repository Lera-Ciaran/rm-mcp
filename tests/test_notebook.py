# ruff: noqa: F811  (the cloud fixture is imported from test_tools and named as a parameter)
"""
Native notebooks from Markdown (remarkable_send format='notebook').

A notebook page has its own template, which the tablet lets you change; a PDF
page does not. The text goes on page 1 as typed text in the tablet's paragraph
styles, then blank pages follow.
"""

import io
import json
import uuid

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from rmscene import read_tree
from rmscene import scene_items as si
from rmscene.text import TextDocument
from test_tools import cloud, data, pdf_bytes  # noqa: F401

from rm_mcp import notebook
from rm_mcp.clients.cloud import parse_index
from rm_mcp.server import mcp

S = si.ParagraphStyle

MARKDOWN = """# Strategic IT Council

Prep for **Monday** — see [the deck](https://example.org/deck).

## Agenda
- Budget
  - Q1 numbers
- [ ] Confirm owners
- [x] Send invite

```
code stays as is
```

| Item | Owner |
|------|-------|
| Risk | Ana |
"""


@pytest.fixture(autouse=True)
def _write_env(monkeypatch):
    for var in ("REMARKABLE_WRITE_ROOT", "REMARKABLE_READ_ONLY", "REMARKABLE_ROOT_PATH"):
        monkeypatch.delenv(var, raising=False)


def test_markdown_maps_to_tablet_paragraph_styles():
    assert notebook.markdown_paragraphs(MARKDOWN) == [
        (S.HEADING, "Strategic IT Council"),
        (S.PLAIN, "Prep for Monday — see the deck (https://example.org/deck)."),
        (S.BOLD, "Agenda"),
        (S.BULLET, "Budget"),
        (S.BULLET2, "Q1 numbers"),
        (S.CHECKBOX, "Confirm owners"),
        (S.CHECKBOX_CHECKED, "Send invite"),
        (S.PLAIN, "code stays as is"),
        (S.PLAIN, "Item | Owner"),
        (S.PLAIN, "Risk | Ana"),
    ]


def test_text_page_reads_back_with_styles():
    paragraphs = notebook.markdown_paragraphs(MARKDOWN)
    page = notebook.text_page(paragraphs, uuid.uuid4())

    assert page.startswith(b"reMarkable .lines file, version=6")
    text = TextDocument.from_scene_item(read_tree(io.BytesIO(page)).root_text)
    assert [(p.style.value, str(p)) for p in text.contents] == paragraphs


def test_text_starts_near_the_top_of_the_page():
    page = notebook.text_page([(S.PLAIN, "Hello")], uuid.uuid4())
    root = read_tree(io.BytesIO(page)).root_text
    # The page is 1872 high; the tablet's own 234 left a wide empty band.
    assert root.pos_y == 40.0
    assert (root.pos_x, root.width) == (-468.0, 936.0)


def test_build_sets_the_template_on_every_page():
    content, pages = notebook.build(MARKDOWN, "P Grid small", blank_pages=2)

    assert content["fileType"] == "notebook" and content["pageCount"] == 3
    listed = content["cPages"]["pages"]
    assert [p["id"] for p in listed] == [pid for pid, _ in pages]
    assert {p["template"]["value"] for p in listed} == {"P Grid small"}
    keys = [p["idx"]["value"] for p in listed]
    assert keys == sorted(keys) and len(set(keys)) == 3
    assert pages[0][1] is not None and [d for _, d in pages[1:]] == [None, None]


def test_page_index_keys_keep_order_past_26_pages():
    keys = [notebook._page_index(n) for n in range(80)]
    assert keys == sorted(keys) and len(set(keys)) == 80


def test_pen_settings_match_the_tablets_own_keys():
    content, _pages = notebook.build("text", pen="fineliner", pen_size=1)
    assert content["extraMetadata"] == {
        "LastActiveTool": "primary",
        "LastPen": "Finelinerv2",
        "LastFinelinerv2Color": "Black",
        "LastFinelinerv2Size": "1",
    }
    assert notebook.pen_settings("Mechanical pencil")["LastPen"] == "SharpPencilv2"
    assert notebook.pen_settings("ballpoint")["LastBallpointv2Size"] == "2"
    assert notebook.build("text")[0]["extraMetadata"] == {}  # tablet default


@pytest.mark.parametrize(
    "pen, size, error",
    [("crayon", None, "not one of"), ("marker", 4, "pen_size must"), (None, 2, "needs a pen")],
)
def test_pen_settings_refuse_unknown_values(pen, size, error):
    with pytest.raises(ValueError, match=error):
        notebook.pen_settings(pen, size)


async def test_send_notebook_with_pen_and_env_default(cloud, monkeypatch):
    sent = await data("remarkable_send", source="# Pen", format="notebook", pen="marker")
    content = json.loads(_doc_files(cloud, sent["id"])[f"{sent['id']}.content"])
    assert content["extraMetadata"]["LastPen"] == "Markerv2"

    monkeypatch.setenv("REMARKABLE_NOTEBOOK_PEN", "pencil")
    monkeypatch.setenv("REMARKABLE_NOTEBOOK_PEN_SIZE", "3")
    sent = await data("remarkable_send", source="# Env", format="notebook")
    content = json.loads(_doc_files(cloud, sent["id"])[f"{sent['id']}.content"])
    assert content["extraMetadata"]["LastPen"] == "Pencilv2"
    assert content["extraMetadata"]["LastPencilv2Size"] == "3"


def test_build_defaults_and_limits():
    content, pages = notebook.build("", blank_pages=0)
    assert len(pages) == 1 and pages[0][1] is None  # never zero pages
    assert content["cPages"]["pages"][0]["template"]["value"] == "P Lines small"
    _content, pages = notebook.build("text", blank_pages=999)
    assert len(pages) == 1 + notebook.MAX_BLANK_PAGES


def _doc_files(cloud, doc_id):
    entry = next(e for e in parse_index(cloud.blobs[cloud.root_hash]) if e["id"] == doc_id)
    return {f["id"]: cloud.blobs[f["hash"]] for f in parse_index(cloud.blobs[entry["hash"]])}


async def test_send_markdown_as_notebook(cloud):
    sent = await data(
        "remarkable_send",
        source=MARKDOWN,
        folder="/Meetings",
        format="notebook",
        template="P Lines medium",
        blank_pages=2,
    )

    assert sent["type"] == "notebook" and sent["page_count"] == 3
    assert sent["name"] == "Strategic IT Council"
    assert sent["path"] == "/Meetings/Strategic IT Council"
    doc = sent["id"]
    files = _doc_files(cloud, doc)
    rm_files = [name for name in files if name.endswith(".rm")]
    assert len(rm_files) == 1 and not any(name.endswith(".pdf") for name in files)
    content = json.loads(files[f"{doc}.content"])
    assert content["fileType"] == "notebook"
    assert {p["template"]["value"] for p in content["cPages"]["pages"]} == {"P Lines medium"}

    found = await data("remarkable_find", query="Strategic")
    assert found["results"][0]["id"] == doc and found["results"][0]["type"] == "notebook"
    read = await data("remarkable_read", id=doc, pages="all")
    assert read["page_count"] == 3
    assert "Confirm owners" in read["pages"][0]["text"]
    assert read["pages"][1]["text"] == "" and not read["pages"][1]["handwriting"]


async def test_notebook_needs_markdown(cloud, tmp_path):
    path = tmp_path / "paper.pdf"
    path.write_bytes(pdf_bytes(["A real PDF."]))
    with pytest.raises(ToolError, match="needs Markdown"):
        await mcp.call_tool("remarkable_send", {"source": str(path), "format": "notebook"})
    assert cloud.root_updates == 0
