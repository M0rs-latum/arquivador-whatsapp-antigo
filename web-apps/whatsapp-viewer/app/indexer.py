from __future__ import annotations

import argparse
import sqlite3
import time

from .config import load_settings
from .storage import fallback_name, initialize, name_map, readonly, viewer


# Bump when what goes into the index changes; an older index is rebuilt automatically.
INDEX_VERSION = "2"
DOCUMENT_TYPE = 9


def _media_columns(source: sqlite3.Connection) -> set[str]:
    return {row[1] for row in source.execute("PRAGMA table_info(message_media)")}


def _source_query(columns: set[str]) -> str:
    """Select text, media caption, transcription and document name, using only columns this backup has."""
    optional = {
        "media_caption": "mm.media_caption",
        "raw_transcription_text": "mm.raw_transcription_text",
        "media_name": "mm.media_name",
    }
    selected = ",".join(f"{expr} {name}" if name in columns else f"NULL {name}" for name, expr in optional.items())
    searchable = ["m.text_data"] + [optional[name] for name in ("media_caption", "raw_transcription_text") if name in columns]
    if "media_name" in columns:
        searchable.append(f"CASE WHEN m.message_type={DOCUMENT_TYPE} THEN mm.media_name END")
    has_text = " OR ".join(f"trim(coalesce({expr},''))<>''" for expr in searchable)
    return f"""SELECT m._id,m.from_me,m.text_data,m.message_type,{selected},m.timestamp,m.chat_row_id,c.subject,
                      j.raw_string jid,sj.raw_string sender_jid
               FROM message m JOIN chat c ON c._id=m.chat_row_id JOIN jid j ON j._id=c.jid_row_id
               LEFT JOIN jid sj ON sj._id=m.sender_jid_row_id
               LEFT JOIN message_media mm ON mm.message_row_id=m._id
               WHERE m._id>? AND ({has_text})
               ORDER BY m._id LIMIT ?"""


def searchable_text(row: sqlite3.Row | dict) -> str:
    """Body stored in the index: text, caption, audio transcription and document name, without repeats."""
    parts: list[str] = []
    candidates = [row["text_data"], row["media_caption"], row["raw_transcription_text"]]
    if row["message_type"] == DOCUMENT_TYPE:
        candidates.append(row["media_name"])
    for value in candidates:
        value = (value or "").strip()
        if value and value not in parts:
            parts.append(value)
    return "\n".join(parts)


def build(reset: bool = False, batch_size: int = 5000) -> None:
    settings = load_settings()
    initialize(settings)
    with viewer(settings) as target:
        version = target.execute("SELECT value FROM index_state WHERE key='index_version'").fetchone()
        if not reset and (version is None or version[0] != INDEX_VERSION):
            if target.execute("SELECT 1 FROM message_fts LIMIT 1").fetchone():
                print("Formato do índice mudou: recriando o índice do zero.", flush=True)
            reset = True
        if reset:
            target.execute("DELETE FROM message_fts")
            target.execute("DELETE FROM index_state WHERE key='last_message_id'")
            target.execute("INSERT INTO index_state(key,value) VALUES('index_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (INDEX_VERSION,))
        row = target.execute("SELECT value FROM index_state WHERE key='last_message_id'").fetchone()
        last_id = int(row[0]) if row else 0
    total = 0
    started = time.time()
    while True:
        with readonly(settings.msgstore) as source:
            rows = source.execute(_source_query(_media_columns(source)), (last_id, batch_size)).fetchall()
        if not rows:
            break
        names = name_map(settings, [row["jid"] for row in rows] + [row["sender_jid"] for row in rows])
        payload = [(
            searchable_text(row), "Você" if row["from_me"] else (names.get(row["sender_jid"]) or fallback_name(row["sender_jid"])),
            names.get(row["jid"]) or row["subject"] or fallback_name(row["jid"]), row["jid"],
            row["chat_row_id"], row["_id"], row["timestamp"]
        ) for row in rows]
        with viewer(settings) as target:
            target.executemany(
                "INSERT INTO message_fts(body,sender_name,chat_name,jid,chat_id,message_id,timestamp) VALUES(?,?,?,?,?,?,?)",
                payload,
            )
            last_id = int(rows[-1]["_id"])
            target.execute("INSERT INTO index_state(key,value) VALUES('last_message_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(last_id),))
        total += len(rows)
        elapsed = max(time.time() - started, 0.01)
        print(f"Indexadas {total:,} mensagens nesta execução ({total/elapsed:,.0f}/s), última ID {last_id}", flush=True)
    with viewer(settings) as target:
        target.execute("INSERT INTO index_state(key,value) VALUES('completed_at',unixepoch()) ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        target.execute("PRAGMA optimize")
    print("Índice atualizado.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--batch-size", type=int, default=5000)
    args = parser.parse_args()
    build(args.reset, args.batch_size)


if __name__ == "__main__":
    main()
