"""Keyword matching for chat search."""

import unicodedata


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def matches(text: str, query: str) -> bool:
    """Return True if every whitespace-separated keyword in query occurs in text.

    Text and query are NFKC-normalized and casefolded. An empty or
    whitespace-only query matches everything.
    """
    haystack = _normalize(text)
    return all(word in haystack for word in _normalize(query).split())


def search_history(db, slot, owner, query: str) -> list:
    """Return (cid, title, remote) rows of chats whose title, prompts or
    replies jointly contain every keyword in query.

    Scope and order match chat_rpc.history: only the given slot and owner,
    newest message activity first, each chat at most once. An empty owner
    returns nothing; an empty query returns the full history.
    """
    if not owner:
        return []
    if not query.strip():
        # The usual sidebar refresh needs only titles, never message bodies.
        from chat_rpc import history

        return history(db, slot, owner)
    rows = db.execute(
        """SELECT c.cid,c.title,c.remote,m.prompt,m.reply FROM chats c
        JOIN chat_messages m ON c.cid=m.cid
        WHERE slot=? AND owner=? ORDER BY m.mid DESC""",
        (slot, owner),
    )
    chats = {}
    for cid, title, remote, prompt, reply in rows:
        if cid not in chats:
            chats[cid] = ((cid, title, remote), [title or ""])
        chats[cid][1].extend((prompt or "", reply or ""))
    return [row for row, texts in chats.values() if matches("\n".join(texts), query)]
