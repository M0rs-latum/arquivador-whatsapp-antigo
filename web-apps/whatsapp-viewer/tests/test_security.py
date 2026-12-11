from pathlib import Path

from app.storage import fallback_name, normalize_phone, parse_contacts_csv
from app.repository import display_name, media_relative_path, phone_label, vcard_escape


def test_normalize_phone():
    assert normalize_phone("+55 (11) 99999-0000") == "5511999990000"


def test_fallback_name():
    assert fallback_name("5511999990000@s.whatsapp.net") == "5511999990000"
    assert fallback_name(None) == "Desconhecido"


def test_sensitive_paths_ignored():
    gitignore = (Path(__file__).parents[1] / ".gitignore").read_text()
    assert "data/" in gitignore
    assert "certs/" in gitignore


def test_whatsapp_media_paths_are_relative_to_media_root():
    expected = Path("WhatsApp Voice Notes/202622/PTT-20260530-WA0029.opus")
    assert media_relative_path("Media/WhatsApp Voice Notes/202622/PTT-20260530-WA0029.opus") == expected
    assert media_relative_path("WhatsApp/Media/WhatsApp Voice Notes/202622/PTT-20260530-WA0029.opus") == expected
    assert media_relative_path("/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Voice Notes/202622/PTT-20260530-WA0029.opus") == expected


def test_message_links_open_safely_in_new_tab():
    javascript = (Path(__file__).parents[1] / "app/static/linkify.js").read_text(encoding="utf-8")
    assert 'link.target = "_blank"' in javascript
    assert 'link.rel = "noopener noreferrer"' in javascript


def test_vcard_escaping():
    assert vcard_escape("Empresa, Nome; Sul\\SP\nFilial") == "Empresa\\, Nome\\; Sul\\\\SP\\nFilial"


def test_phone_display():
    assert phone_label("5511999990000") == "+5511999990000"
    assert display_name("Maria", "5511999990000") == "Maria · +5511999990000"
    assert display_name("5511999990000", "5511999990000") == "+5511999990000"


def test_contact_profile_media_links_are_safe():
    javascript = (Path(__file__).parents[1] / "app/static/contact-profile.js").read_text(encoding="utf-8")
    assert 'rel="noopener noreferrer"' in javascript
    assert "/api/messages/${messageId}/contact-profile" in javascript


def test_semicolon_contacts_csv():
    rows = parse_contacts_csv("Phone;Name;PushName;ShortName;IsBusiness\n13135550002;Meta AI;;Meta AI;true\n")
    assert rows == [{"phone": "13135550002", "name": "Meta AI", "push_name": "", "short_name": "Meta AI", "is_business": 1}]


def test_contacts_csv_name_fallback():
    rows = parse_contacts_csv("Phone;Name;PushName;ShortName;IsBusiness\n+5511999990000;;Maria;Mari;false\n")
    assert rows[0]["name"] == "Maria"
    assert rows[0]["is_business"] == 0


def test_contacts_csv_skips_internal_system_entries():
    rows = parse_contacts_csv("Phone;Name;PushName;ShortName;IsBusiness\n0;WhatsApp;;WhatsApp;false\n5511999990000;Maria;;;false\n")
    assert len(rows) == 1
    assert rows[0]["phone"] == "5511999990000"


def test_image_viewer_supports_click_and_escape():
    javascript = (Path(__file__).parents[1] / "app/static/image-viewer.js").read_text(encoding="utf-8")
    assert ".message .media-card img" in javascript
    assert 'imageViewer.addEventListener("cancel"' in javascript


def test_password_bypass_only_for_loopback_requests():
    from app.config import is_local_request
    assert is_local_request("127.0.0.1", "localhost:8765")
    assert is_local_request("127.0.0.1", "127.0.0.1:8765")
    assert is_local_request("::1", "[::1]:8765")
    # LAN client is never exempt
    assert not is_local_request("192.168.0.10", "localhost:8765")
    # DNS rebinding: loopback client but foreign Host header
    assert not is_local_request("127.0.0.1", "evil.example:8765")
    assert not is_local_request("127.0.0.1", "localhost.evil.example")
    assert not is_local_request("127.0.0.1", None)
    assert not is_local_request(None, "localhost")


def test_vcf_21_quoted_printable_from_android():
    from app.storage import parse_vcf
    text = (
        "BEGIN:VCARD\r\nVERSION:2.1\r\n"
        "N;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:;=4A=6F=C3=A3=6F;;;\r\n"
        "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=4A=6F=C3=A3=6F\r\n"
        "TEL;CELL:+55 48 99999-0000\r\n"
        "NOTE;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=61=62=63=\r\n=64=65\r\n"
        "END:VCARD\r\n"
        "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Maria Teste\r\nTEL;TYPE=CELL:(48) 3333-0000\r\nEND:VCARD\r\n"
        "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Sem Telefone\r\nEND:VCARD\r\n"
    )
    assert parse_vcf(text) == [("João", ["+55 48 99999-0000"]), ("Maria Teste", ["(48) 3333-0000"])]


def test_phone_candidates_add_country_code_and_ninth_digit():
    from app.storage import phone_candidates
    assert phone_candidates("(48) 99999-0000") == ["5548999990000", "554899990000"]
    assert phone_candidates("+55 48 9999-0000") == ["554899990000", "5548999990000"]
    assert phone_candidates("048 3333-0000") == ["554833330000"]
    assert phone_candidates("+1 415 555 0000") == ["14155550000"]
    assert phone_candidates("00 1 415 555 0000") == ["14155550000"]


def test_chat_filter_phone_variants():
    from app.repository import phone_query_variants
    assert phone_query_variants("9999-0000") == ["99990000"]
    assert phone_query_variants("48 99999-0000") == ["48999990000", "4899990000"]
    assert phone_query_variants("+55 (48) 99999-0000") == ["5548999990000", "554899990000"]
    assert phone_query_variants("0000") == ["0000"]
    assert phone_query_variants("000") == []
    assert phone_query_variants("Maria") == []
