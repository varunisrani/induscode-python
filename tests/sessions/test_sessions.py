"""SessionLibrary — behavioral tests (port of TS
``src/sessions/sessions.test.ts``, all 9 cases).

Exercises the catalog-and-navigation layer end-to-end against a real temp
``sessions/`` directory (pytest ``tmp_path``): we seed a couple of sessions
by driving real :class:`TranscriptStore` instances over a filesystem backend
(so the on-disk NDJSON is the genuine format), then assert the library lists
them, opens them, flattens the branch tree, and extracts prior user turns.
File mutations (rename/remove) are checked too. No network, no framework
agent — just disk + the store.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from indusagi.ai import (
    AssistantMessage,
    TextContent,
    UserMessage,
    create_zero_usage,
)

from induscode.conductor.transcript_store import TranscriptStore, fs_backend
from induscode.sessions import SessionLibrary


def user(text: str) -> Any:
    """A minimal user message for seeding."""
    return UserMessage(content=text, timestamp=0)


def assistant(text: str) -> Any:
    """A minimal assistant message for seeding."""
    return AssistantMessage(
        content=(TextContent(text=text),),
        api="anthropic-messages",
        provider="anthropic",
        model="test",
        usage=create_zero_usage(),
        stopReason="stop",
        timestamp=0,
    )


async def seed(dir: Path, id: str, turns: list[Any]) -> TranscriptStore:
    """Seed one persisted session by appending real messages through the
    store."""
    store = TranscriptStore(id, backend=fs_backend(str(dir)))
    for turn in turns:
        await store.append(turn)
    return store


@pytest.fixture
def lib(tmp_path: Path) -> SessionLibrary:
    return SessionLibrary(sessions_dir=str(tmp_path))


class TestSessionLibrary:
    async def test_lists_nothing_for_an_empty_missing_directory(
        self, tmp_path: Path
    ) -> None:
        empty = SessionLibrary(sessions_dir=str(tmp_path / "does-not-exist"))
        assert await empty.list() == []

    async def test_lists_seeded_sessions_with_metadata(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        await seed(tmp_path, "alpha", [user("first question"), assistant("an answer")])
        await seed(tmp_path, "beta", [user("second question")])

        rows = await lib.list()
        assert sorted(row.id for row in rows) == ["alpha", "beta"]
        for row in rows:
            assert row.path.endswith(".ndjson")
            assert isinstance(row.size, int)
            assert isinstance(row.lastModified, (int, float))

    async def test_deep_lists_with_message_count_and_opening_turn_preview(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        await seed(
            tmp_path,
            "alpha",
            [user("explain the build pipeline please"), assistant("sure, here it is")],
        )

        rows = await lib.list(deep=True)
        row = rows[0]
        assert row.id == "alpha"
        assert row.messageCount == 2
        assert row.preview is not None and "explain the build pipeline" in row.preview

    async def test_opens_a_persisted_session_back_into_a_hydrated_store(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        await seed(tmp_path, "alpha", [user("hi"), assistant("hello")])

        opened = await lib.open("alpha")
        assert opened is not None
        assert opened.size == 2

        assert await lib.open("ghost") is None

    async def test_flattens_a_transcript_into_a_depth_labeled_branch_tree(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        store = await seed(tmp_path, "alpha", [user("question one"), assistant("reply one")])

        tree = lib.tree(store)
        assert len(tree) == 2

        root, child = tree
        assert root.depth == 0
        assert root.parent is None
        assert "user:" in root.label
        assert root.isLeaf is False

        assert child.depth == 1
        assert child.parent == root.id
        assert "assistant" in child.label
        assert child.isLeaf is True
        assert child.isCurrent is True

    async def test_flattens_a_forked_tree_showing_both_branches(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        store = await seed(tmp_path, "alpha", [user("question one"), assistant("reply one")])
        root_id = store.path_to()[0].id
        # Fork at the opening user turn and add a divergent assistant reply.
        await store.branch_at(root_id)
        await store.append(assistant("reply two"))

        tree = lib.tree(store)
        # Root user node plus two assistant children.
        assert len(tree) == 3
        roots = [node for node in tree if node.depth == 0]
        assert len(roots) == 1
        children = [node for node in tree if node.depth == 1]
        assert len(children) == 2
        assert len([node for node in children if node.isCurrent]) == 1

    async def test_extracts_prior_user_turns_along_the_active_branch(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        store = await seed(
            tmp_path,
            "alpha",
            [
                user("first prompt"),
                assistant("first reply"),
                user("second prompt"),
                assistant("second reply"),
            ],
        )

        turns = lib.prior_turns(store)
        assert [turn.text for turn in turns] == ["first prompt", "second prompt"]
        for turn in turns:
            assert len(turn.entryId) > 0
            assert len(turn.preview) > 0

    async def test_renames_a_session_file(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        await seed(tmp_path, "alpha", [user("hi")])

        new_path = await lib.rename("alpha", "renamed")
        assert new_path == lib.path_of("renamed")

        ids = [name.removesuffix(".ndjson") for name in os.listdir(tmp_path)]
        assert "renamed" in ids
        assert "alpha" not in ids

        with pytest.raises(ValueError):
            await lib.rename("missing", "whatever")

    async def test_deletes_a_session_file_idempotently(
        self, tmp_path: Path, lib: SessionLibrary
    ) -> None:
        await seed(tmp_path, "alpha", [user("hi")])

        assert await lib.remove("alpha") is True
        assert await lib.remove("alpha") is False
        assert await lib.open("alpha") is None
