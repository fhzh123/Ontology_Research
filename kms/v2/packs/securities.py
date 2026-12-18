"""Securities-trading alias pack (moved out of canonical.py). Not used unless KMS_PACK=securities / pack='securities'."""
from kms.v2.packs import Pack

ALIASES: dict[str, list[str]] = {
    "KRX": ["한국거래소", "KRX", "krx", "유가증권시장"],
    "NXT": ["넥스트레이드", "NXT", "nxt", "넥스트 레이드"],
    "정규장": ["정규시장", "정규장", "정규 거래시간", "메인마켓"],
    "시간외단일가": ["시간외 단일가", "시간외단일가"],
    "프리마켓": ["프리마켓", "pre-market", "premarket"],
    "애프터마켓": ["애프터마켓", "after-market", "aftermarket"],
    "HTS": ["HTS", "hts", "영웅문4"],
    "MTS": ["MTS", "mts", "영웅문S#", "영웅문SG", "영웅문G"],
    "영업점": ["영업점", "키움금융센터"],
    "간편인증": ["간편인증", "간편 인증"],
    "공동인증서": ["공동인증서", "공동인증", "공인인증서"],
    "지정가": ["지정가", "지정가(보통)", "보통"],
}
WHOLE_ONLY = {"HTS": ["영웅문4"], "MTS": ["영웅문S#", "영웅문SG", "영웅문G"], "지정가": ["보통", "지정가(보통)"]}

PACK = Pack(name="securities", aliases=ALIASES, whole_only=WHOLE_ONLY, domain_hint="증권 매매 업무")
