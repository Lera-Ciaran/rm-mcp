"""
Document and page tags.

The tablet keeps tags in a document's .content: ``tags`` for the document and
``pageTags`` for single pages, each page tag naming its page by id. Tags are
read at sync time with the page count and shown on every document result.
"""

import json

import pytest
from test_tools import HANDWRITING, NOTEBOOK, TYPED, WORK, cloud, data, edit  # noqa: F401

from rm_mcp.clients.cloud import content_info


def _tagged_content(**extra) -> bytes:
    content = {
        "cPages": {
            "pages": [
                {"id": "p-typed"},
                {"id": "p-gone", "deleted": {"timestamp": "1:2", "value": 1}},
                {"id": "p-hand"},
            ]
        },
        "tags": [
            {"name": "work", "timestamp": 1},
            {"name": "Standup", "timestamp": 2},
            {"name": "work", "timestamp": 3},
        ],
        "pageTags": [
            {"name": "todo", "pageId": "p-hand", "timestamp": 1},
            {"name": "draft", "pageId": "p-hand", "timestamp": 2},
            {"name": "intro", "pageId": "p-typed", "timestamp": 3},
            {"name": "lost", "pageId": "p-gone", "timestamp": 4},
            {"name": "orphan", "pageId": "nowhere", "timestamp": 5},
        ],
        **extra,
    }
    return json.dumps(content).encode()


def test_content_info_reads_tags_by_tablet_page():
    info = content_info(_tagged_content())

    assert info["page_count"] == 2
    assert info["tags"] == ["Standup", "work"]
    # The deleted page does not count, so p-hand is page 2; tags on deleted or
    # unknown pages are dropped.
    assert info["page_tags"] == [
        {"page": 1, "tags": ["intro"]},
        {"page": 2, "tags": ["draft", "todo"]},
    ]


def test_content_info_format_1_page_list():
    raw = json.dumps(
        {"pages": ["a", "b"], "pageTags": [{"name": "x", "pageId": "b"}], "tags": []}
    ).encode()
    info = content_info(raw)

    assert info["tags"] == []
    assert info["page_tags"] == [{"page": 2, "tags": ["x"]}]


@pytest.mark.parametrize("raw", [b"not json", b"[]", b"{}", json.dumps({"tags": "x"}).encode()])
def test_content_info_without_tags(raw):
    info = content_info(raw)
    assert info["tags"] == [] and info["page_tags"] == []


def _tag_standup(cloud):  # noqa: F811
    edit(
        cloud,
        NOTEBOOK,
        "Standup",
        {
            f"{NOTEBOOK}.content": _tagged_content(),
            f"{NOTEBOOK}/p-typed.rm": TYPED,
            f"{NOTEBOOK}/p-hand.rm": HANDWRITING,
        },
        parent=WORK,
        modified=1750000300000,
    )


async def test_results_carry_tags(cloud):  # noqa: F811
    _tag_standup(cloud)

    found = {r["id"]: r for r in (await data("remarkable_find"))["results"]}
    assert found[NOTEBOOK]["tags"] == ["Standup", "work"]
    assert found[NOTEBOOK]["page_tags"] == [
        {"page": 1, "tags": ["intro"]},
        {"page": 2, "tags": ["draft", "todo"]},
    ]
    assert all(r["tags"] == [] for i, r in found.items() if i != NOTEBOOK)

    listed = {i["id"]: i for i in (await data("remarkable_list", folder="/Work"))["items"]}
    assert listed[NOTEBOOK]["tags"] == ["Standup", "work"]

    read = await data("remarkable_read", id=NOTEBOOK, pages="1")
    assert read["tags"] == ["Standup", "work"]
    assert read["page_tags"][1] == {"page": 2, "tags": ["draft", "todo"]}


async def test_find_filters_by_tag(cloud):  # noqa: F811
    _tag_standup(cloud)

    # Document tag, case-insensitive.
    assert [r["id"] for r in (await data("remarkable_find", tag="WORK"))["results"]] == [NOTEBOOK]
    # A page tag counts too.
    assert [r["id"] for r in (await data("remarkable_find", tag="todo"))["results"]] == [NOTEBOOK]
    # Combined with a query.
    hits = await data("remarkable_find", query="standup", tag="draft")
    assert [r["id"] for r in hits["results"]] == [NOTEBOOK]
    assert (await data("remarkable_find", tag="nope"))["results"] == []
