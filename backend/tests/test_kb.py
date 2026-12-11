import io

import docx
import pytest
from sqlalchemy import select

from app.db.enums import ChannelType, KBDocStatus, KBSourceType
from app.db.models import KBDocument, KBGap
from app.db.tenancy import set_tenant
from app.kb.chunking import chunk_text
from app.kb.indexing import create_document, index_document
from app.kb.parsing import UnsupportedFile, extract_text
from app.kb.search import hybrid_search, keyword_query
from tests.conftest import auth_headers, make_channel

SHIPPING = ("# Shipping\n\nDelivery to Alexandria takes 3-5 business days. "
            "Free shipping above 1000 EGP.")
REFUND = "# Refunds\n\nDamaged items are refunded in full within 14 days of delivery."
SHIPPING_AR = "# الشحن\n\nالتوصيل لإسكندرية بياخد من 3 لـ 5 أيام عمل. الشحن مجاني فوق 1000 جنيه."


# --- parsing / chunking -----------------------------------------------------------------

def test_extract_markdown_html_and_arabic_windows_text():
    assert extract_text("a.md", SHIPPING.encode())[1] == "text/markdown"
    text, _ = extract_text("a.html", b"<h1>Title</h1><p>Body</p><script>x()</script>")
    assert "Title" in text and "Body" in text and "x()" not in text
    text, _ = extract_text("a.txt", "سياسة الشحن".encode("cp1256"))
    assert text == "سياسة الشحن"


def test_extract_docx_keeps_headings_and_tables():
    d = docx.Document()
    d.add_heading("Returns", level=1)
    d.add_paragraph("Return within 14 days.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Cairo", "2 days"
    buf = io.BytesIO()
    d.save(buf)
    text, mime = extract_text("policy.docx", buf.getvalue())
    assert "# Returns" in text and "Return within 14 days." in text and "Cairo | 2 days" in text
    assert mime.endswith("wordprocessingml.document")


@pytest.mark.parametrize("name, data, msg", [
    ("a.exe", b"x", "unsupported"),
    ("a.pdf", b"not a pdf", "could not read PDF"),
    ("a.docx", b"not a docx", "could not read DOCX"),
    ("a.txt", b"   ", "no text"),
])
def test_extract_rejects_bad_files(name, data, msg):
    with pytest.raises(UnsupportedFile, match=msg):
        extract_text(name, data)


def test_chunks_keep_heading_and_respect_size():
    body = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(10))
    chunks = chunk_text(f"# Section A\n\n{body}\n\n# Section B\n\nShort.", title="Doc")
    assert all(len(c.content) < 1100 for c in chunks)
    assert chunks[0].content.startswith("Doc — Section A\n")
    assert chunks[-1].content == "Doc — Section B\nShort."
    assert [c.index for c in chunks] == list(range(len(chunks)))
    # Overlap: the end of one chunk starts the next.
    assert chunks[0].content.split()[-1] in chunks[1].content


def test_keyword_query_is_any_word():
    assert keyword_query("Where is my order? فين الأوردر") == (
        "where or is or my or order or فين or الأوردر")


# --- indexing / search ------------------------------------------------------------------

def _doc(db, tenant, title, text, **kw):
    set_tenant(db, tenant.id)
    d = create_document(db, title=title, text=text, source_type=KBSourceType.upload, **kw)
    index_document(db, d)
    db.commit()
    return d


def test_search_ranks_relevant_document_first(db, two_tenants):
    (acme, _), _ = two_tenants
    _doc(db, acme, "Shipping", SHIPPING)
    _doc(db, acme, "Refunds", REFUND)
    hits = hybrid_search(db, "how many days for delivery to Alexandria")
    assert hits[0].title == "Shipping" and hits[0].keyword_rank is not None
    assert hits[0].similarity > hits[-1].similarity


def test_search_finds_arabic(db, two_tenants):
    (acme, _), _ = two_tenants
    _doc(db, acme, "الشحن", SHIPPING_AR)
    _doc(db, acme, "Refunds", REFUND)
    assert hybrid_search(db, "الشحن لإسكندرية بياخد قد ايه")[0].title == "الشحن"


def test_search_ignores_old_versions_archived_and_other_tenants(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    old = _doc(db, acme, "Shipping", "# Shipping\n\nDelivery takes 10 days (old policy).")
    set_tenant(db, acme.id)
    new = create_document(db, title="Shipping", text=SHIPPING,
                          source_type=KBSourceType.upload, previous=old)
    index_document(db, new)
    db.commit()
    assert (new.version, old.is_current) == (2, False)
    _doc(db, globex, "Globex shipping", "# Shipping\n\nDelivery takes 1 day everywhere.")

    set_tenant(db, acme.id)
    contents = [h.content for h in hybrid_search(db, "delivery days", k=10)]
    assert contents and all("old policy" not in c and "1 day" not in c for c in contents)

    new.is_current = False
    db.commit()
    assert hybrid_search(db, "delivery days") == []


def test_reindex_replaces_chunks(db, two_tenants):
    (acme, _), _ = two_tenants
    d = _doc(db, acme, "Shipping", SHIPPING)
    assert index_document(db, d) == 1
    db.commit()
    assert len(hybrid_search(db, "delivery", k=10)) == 1


# --- API --------------------------------------------------------------------------------

def test_upload_index_search_version_and_archive(client, db, two_tenants, kb_indexed_inline):
    h = auth_headers(client, "acme", "supervisor@acme.test")
    r = client.post("/api/v1/kb/documents", headers=h,
                    files={"file": ("shipping.md", SHIPPING.encode(), "text/markdown")},
                    data={"language": "en", "tags": "shipping, policy"})
    assert r.status_code == 202, r.text
    doc = r.json()
    assert doc["tags"] == ["shipping", "policy"] and doc["title"] == "shipping.md"

    listed = client.get("/api/v1/kb/documents", headers=h).json()
    assert listed[0]["status"] == "indexed" and listed[0]["chunk_count"] == 1

    hits = client.get("/api/v1/kb/search", params={"q": "delivery Alexandria"}, headers=h).json()
    assert hits[0]["document_id"] == doc["id"]

    v2 = client.post("/api/v1/kb/documents", headers=h, data={"replaces": doc["id"]},
                     files={"file": ("shipping.md", b"# Shipping\n\nNow 2 days.", "text/markdown")})
    assert v2.json()["version"] == 2 and v2.json()["tags"] == ["shipping", "policy"]
    detail = client.get(f"/api/v1/kb/documents/{v2.json()['id']}", headers=h).json()
    assert [v["version"] for v in detail["versions"]] == [1]
    assert len(client.get("/api/v1/kb/documents", headers=h).json()) == 1
    assert len(client.get("/api/v1/kb/documents", params={"include_history": True},
                          headers=h).json()) == 2
    again = client.post("/api/v1/kb/documents", headers=h, data={"replaces": doc["id"]},
                        files={"file": ("s.md", b"x y", "text/markdown")})
    assert again.status_code == 409

    client.post(f"/api/v1/kb/documents/{v2.json()['id']}/archive", headers=h)
    assert client.get("/api/v1/kb/search", params={"q": "shipping"}, headers=h).json() == []


def test_faq_url_stub_and_reindex(client, db, two_tenants, kb_indexed_inline):
    h = auth_headers(client, "acme", "admin@acme.test")
    faq = client.post("/api/v1/kb/faq", headers=h, json={
        "question": "هل فيه شحن مجاني؟", "answer": "أيوه، فوق 1000 جنيه.", "language": "ar"}).json()
    assert faq["source_type"] == "faq" and faq["status"] in ("pending", "indexed")
    assert client.post(f"/api/v1/kb/documents/{faq['id']}/reindex", headers=h).status_code == 202

    url = client.post("/api/v1/kb/urls", headers=h, json={"url": "https://shop.example/faq"})
    assert url.status_code == 202 and url.json()["status"] == "pending"
    r = client.post(f"/api/v1/kb/documents/{url.json()['id']}/reindex", headers=h)
    assert r.status_code == 422


def test_kb_rbac_and_bad_upload(client, two_tenants):
    agent = auth_headers(client, "acme", "agent@acme.test")
    assert client.get("/api/v1/kb/documents", headers=agent).status_code == 200
    assert client.post("/api/v1/kb/faq", headers=agent,
                       json={"question": "q??", "answer": "a"}).status_code == 403
    assert client.get("/api/v1/kb/gaps", headers=agent).status_code == 403
    sup = auth_headers(client, "acme", "supervisor@acme.test")
    r = client.post("/api/v1/kb/documents", headers=sup,
                    files={"file": ("virus.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 422


# --- retrieval step + gaps --------------------------------------------------------------

def test_pipeline_retrieves_sources_or_records_gap(client, db, two_tenants, fake_llm):
    from tests.conftest import classification
    from tests.test_intake import receive

    (acme, _), _ = two_tenants
    acme.settings = {"kb_min_relevance": 0.2}
    db.commit()
    _doc(db, acme, "Shipping", SHIPPING)
    db.info.pop("tenant_id")
    fake_llm.handlers["classify"] = lambda u: classification(
        category="shipping", intent="delivery time", summary="Asks delivery time to Alexandria")
    ch, _ = make_channel(db, acme, ChannelType.webchat)

    _, ctx = receive(db, ch, {"session_id": "s1", "visitor": {"email": "a@example.com"},
                              "text": "How many days is delivery to Alexandria?"})
    assert [h.title for h in ctx.data["sources"]] == ["Shipping"]
    assert not ctx.data.get("no_sources")

    fake_llm.handlers["classify"] = lambda u: classification(
        category="shipping", intent="buy gift card", summary="Asks about birthday gift cards")
    _, ctx = receive(db, ch, {"session_id": "s2", "visitor": {"email": "a@example.com"},
                              "text": "Do you sell gift cards for birthdays?"})
    assert ctx.data["no_sources"]
    set_tenant(db, acme.id)
    gap = db.scalar(select(KBGap))
    assert "gift cards" in gap.query and gap.category.value == "shipping"

    h = auth_headers(client, "acme", "supervisor@acme.test")
    gaps = client.get("/api/v1/kb/gaps", headers=h).json()
    assert len(gaps) == 1
    client.post(f"/api/v1/kb/gaps/{gaps[0]['id']}/resolve", headers=h)
    assert client.get("/api/v1/kb/gaps", headers=h).json() == []


def test_seed_style_pending_docs_are_listed_as_pending(db, two_tenants):
    (acme, _), _ = two_tenants
    set_tenant(db, acme.id)
    create_document(db, title="x", text="y z", source_type=KBSourceType.upload)
    db.commit()
    assert db.scalar(select(KBDocument.status)) == KBDocStatus.pending
