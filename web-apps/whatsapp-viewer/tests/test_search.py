"""Search, indexing and message-window tests against a small synthetic msgstore (no real backup data)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import indexer
from app.config import Settings
from app.repository import build_match_query, messages, messages_around, search
from app.storage import initialize, viewer

SCHEMA = """
CREATE TABLE jid(_id INTEGER PRIMARY KEY, raw_string TEXT, server TEXT);
CREATE TABLE jid_map(lid_row_id INTEGER, jid_row_id INTEGER);
CREATE TABLE chat(_id INTEGER PRIMARY KEY, jid_row_id INTEGER, subject TEXT);
CREATE TABLE message(_id INTEGER PRIMARY KEY, chat_row_id INTEGER, sort_id INTEGER, from_me INTEGER, timestamp INTEGER,
                     message_type INTEGER, text_data TEXT, status INTEGER, starred INTEGER, sender_jid_row_id INTEGER);
CREATE TABLE message_media(message_row_id INTEGER PRIMARY KEY, mime_type TEXT, file_path TEXT, media_name TEXT,
                           media_caption TEXT, media_duration INTEGER, width INTEGER, height INTEGER,
                           raw_transcription_text TEXT);
CREATE TABLE message_quoted(message_row_id INTEGER PRIMARY KEY, text_data TEXT, from_me INTEGER);
CREATE TABLE message_add_on(_id INTEGER PRIMARY KEY, parent_message_row_id INTEGER, sender_jid_row_id INTEGER);
CREATE TABLE message_add_on_reaction(message_add_on_row_id INTEGER, reaction TEXT);
"""


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    msgstore = tmp_path / "msgstore.db"
    with sqlite3.connect(msgstore) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO jid VALUES(1,'5511999990000@s.whatsapp.net','s.whatsapp.net')")
        db.execute("INSERT INTO jid VALUES(2,'120363000000000000@g.us','g.us')")
        db.execute("INSERT INTO chat VALUES(1,1,NULL)")
        db.execute("INSERT INTO chat VALUES(2,2,'Grupo Teste')")
        for i in range(1, 101):  # chat 1: 100 messages, sort_id = 10*i
            db.execute("INSERT INTO message VALUES(?,?,?,?,?,0,?,0,0,?)",
                       (i, 1, i * 10, i % 2, 1_700_000_000_000 + i * 60_000, f"mensagem {i}", None if i % 2 else 1))
        db.execute("INSERT INTO message VALUES(201,2,5,0,1700000000000,0,'<img src=x onerror=alert(1)> acórdão',0,0,1)")
        db.execute("INSERT INTO message VALUES(202,2,6,0,1800000000000,1,NULL,0,0,1)")
        db.execute("INSERT INTO message_media(message_row_id,mime_type,media_caption) VALUES(202,'image/jpeg','foto da procuração')")
        db.execute("INSERT INTO message VALUES(203,2,7,0,1800000060000,2,NULL,0,0,1)")
        db.execute("INSERT INTO message_media(message_row_id,mime_type,raw_transcription_text) VALUES(203,'audio/ogg','audiência marcada para terça')")
        db.execute("INSERT INTO message VALUES(204,2,8,0,1800000120000,9,NULL,0,0,1)")
        db.execute("INSERT INTO message_media(message_row_id,mime_type,media_name) VALUES(204,'application/pdf','contrato-honorarios.pdf')")
        db.execute("INSERT INTO message VALUES(205,2,9,0,1800000180000,1,NULL,0,0,1)")
        db.execute("INSERT INTO message_media(message_row_id,mime_type,media_name) VALUES(205,'image/jpeg','IMG-0001.jpg')")
    result = Settings(msgstore=msgstore, contacts=tmp_path / "wa.db", media=tmp_path / "Media", data_dir=tmp_path / "data")
    initialize(result)
    monkeypatch.setattr(indexer, "load_settings", lambda: result)
    return result


@pytest.mark.parametrize("query", ['-', 'a-b', 'AND', 'OR NOT', '"', '"aberto', 'col:valor', '(x', '*', 'NEAR(a b)', '^x', '- -'])
def test_match_query_never_breaks_fts5(query: str):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE t USING fts5(body, sender_name, tokenize='unicode61 remove_diacritics 2')")
    expression = build_match_query(query)
    if expression:
        db.execute("SELECT * FROM t WHERE t MATCH ?", (expression,)).fetchall()


def test_match_query_semantics():
    assert build_match_query("process") == 'body : ("process"*)'
    assert build_match_query('"frase exata" outro') == 'body : ("frase exata" AND "outro"*)'
    assert build_match_query("contrato -minuta") == '(body : ("contrato"*)) NOT body : "minuta"*'
    assert build_match_query("", sender="Maria") == 'sender_name : ("Maria"*)'
    assert build_match_query("   ") is None
    assert build_match_query("-so_exclusao") is None


def test_search_snippet_escapes_message_html(settings: Settings):
    indexer.build()
    rows = search(settings, "acordao")
    assert len(rows) == 1
    assert "<img" not in rows[0]["snippet"]
    assert "&lt;img" in rows[0]["snippet"]
    assert "<mark>acórdão</mark>" in rows[0]["snippet"]


def test_index_covers_captions_transcriptions_and_document_names(settings: Settings):
    indexer.build()
    assert [r["message_id"] for r in search(settings, "procuracao")] == [202]
    assert [r["message_id"] for r in search(settings, "audiencia")] == [203]
    assert [r["message_id"] for r in search(settings, "honorarios")] == [204]
    assert search(settings, "0001") == []  # names of images are not indexed


def test_index_is_incremental_and_rebuilds_old_format(settings: Settings):
    indexer.build()
    indexer.build()
    with viewer(settings) as db:
        assert db.execute("SELECT count(*) FROM message_fts").fetchone()[0] == 104
        db.execute("UPDATE index_state SET value='1' WHERE key='index_version'")
    indexer.build()
    with viewer(settings) as db:
        assert db.execute("SELECT count(*) FROM message_fts").fetchone()[0] == 104
        assert db.execute("SELECT value FROM index_state WHERE key='index_version'").fetchone()[0] == indexer.INDEX_VERSION


def test_indexer_works_without_optional_media_columns(settings: Settings):
    with sqlite3.connect(settings.msgstore) as db:
        db.executescript("""
            CREATE TABLE mm2(message_row_id INTEGER PRIMARY KEY, mime_type TEXT, file_path TEXT);
            INSERT INTO mm2 SELECT message_row_id,mime_type,file_path FROM message_media;
            DROP TABLE message_media; ALTER TABLE mm2 RENAME TO message_media;""")
    indexer.build()
    assert search(settings, "procuracao") == []
    assert len(search(settings, "mensagem")) == 100


def test_search_filters(settings: Settings):
    indexer.build()
    assert {r["message_id"] for r in search(settings, "mensagem", chat_id=2)} == set()
    in_range = search(settings, "mensagem", since=1_700_000_000_000 + 10 * 60_000, until=1_700_000_000_000 + 20 * 60_000)
    assert {r["message_id"] for r in in_range} == set(range(10, 20))
    recent = search(settings, "mensagem", order="recent", limit=3)
    assert [r["message_id"] for r in recent] == [100, 99, 98]
    page2 = search(settings, "mensagem", order="oldest", limit=3, offset=3)
    assert [r["message_id"] for r in page2] == [4, 5, 6]


def test_messages_are_chronological_in_both_directions(settings: Settings):
    latest = messages(settings, 1, limit=10)
    assert [m["message_id"] for m in latest] == list(range(91, 101))
    older = messages(settings, 1, before=latest[0]["sort_id"], limit=5)
    assert [m["message_id"] for m in older] == list(range(86, 91))
    newer = messages(settings, 1, after=500, limit=3)
    assert [m["message_id"] for m in newer] == [51, 52, 53]


def test_messages_around_centres_on_target(settings: Settings):
    window = messages_around(settings, 1, 50, limit=10)
    assert window is not None
    assert [m["message_id"] for m in window["messages"]] == list(range(46, 56))
    assert window["has_older"] and window["has_newer"]
    edge = messages_around(settings, 1, 2, limit=10)
    assert [m["message_id"] for m in edge["messages"]] == list(range(1, 8))
    assert not edge["has_older"] and edge["has_newer"]
    assert messages_around(settings, 2, 50) is None  # message belongs to another chat


def test_own_messages_are_indexed_as_voce(settings: Settings):
    indexer.build()
    assert {r["sender_name"] for r in search(settings, "mensagem", sender="Você")} == {"Você"}
    assert len(search(settings, "mensagem", sender="Você", limit=200)) == 50
