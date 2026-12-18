import pytest

from kms.models import OntoClass, OntoProperty, TBox
from kms.store.db import connect, save_tbox

TEXT1 = "KRX 정규장은 09:00부터 15:30까지 운영된다.  단, 공휴일은 휴장한다."
TEXT2 = "정규장 거래시간은 09:00 ~ 15:30 이다."
TEXT3 = "NXT 프리마켓 거래시간은 08:00 ~ 08:50 이다. 정규장 시작은 09:00 이다."


def tbox():
    return TBox(
        classes=[
            OntoClass(class_id="Thing", label_ko="사물", origin="seed"),
            OntoClass(class_id="Exchange", label_ko="거래소", parent_id="Thing", origin="seed"),
            OntoClass(class_id="TradingSession", label_ko="거래시간대", parent_id="Thing", origin="seed"),
            OntoClass(class_id="Market", label_ko="시장", parent_id="Thing", origin="seed"),
        ],
        properties=[
            OntoProperty(prop_id="partOf", label_ko="일부", kind="object", domain="Thing", range="Thing", transitive=True),
            OntoProperty(prop_id="hasSession", label_ko="세션", kind="object", domain="Exchange", range="TradingSession"),
            OntoProperty(prop_id="startTime", label_ko="시작시각", kind="datatype", domain="TradingSession", range="xsd:time", functional=True),
            OntoProperty(prop_id="limitPct", label_ko="가격제한폭", kind="datatype", domain="Thing", range="xsd:decimal", functional=True),
            OntoProperty(prop_id="description", label_ko="설명", kind="datatype", domain="Thing", range="xsd:string"),
        ],
    )


@pytest.fixture
def conn():
    c = connect(":memory:")
    save_tbox(c, tbox())
    for did, title, typ in (("D01", "교육A", "교육자료"), ("D08", "매뉴얼B", "업무매뉴얼")):
        c.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,sha256,page_count) VALUES(?,?,?,?,?,?,?)",
                  (did, title, title + ".pdf", "/x", typ, "0", 3))
    pad = "PAD" * 10
    for cid, doc, page, text, start in (
        ("D01:p001:001", "D01", 1, TEXT1, 1000),
        ("D08:p001:001", "D08", 1, TEXT2, 5000),
        ("D01:p002:001", "D01", 2, TEXT3, 2000),
    ):
        c.execute("INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,text,char_start,char_end) VALUES(?,?,?,?,?,?,?,?)",
                  (cid, doc, page, 1, "paragraph", text, start, start + len(text)))
    return c
