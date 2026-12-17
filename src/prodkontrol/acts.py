from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .models import parse_iso_date

BASE_ACTS: list[dict] = [
    {
        "id": "fz52",
        "kind": "base",
        "doc_type": "Федеральный закон",
        "title": (
            "Федеральный закон от 30.03.1999 № 52-ФЗ «О санитарно-эпидемиологическом "
            "благополучии населения»"
        ),
        "number": "52-ФЗ",
        "date": "1999-03-30",
        "effective_from": "1999-03-30",
        "effective_to": "",
        "amends_id": "",
        "source": "Официальный интернет-портал правовой информации",
        "local_resource": "",
        "notes": "Статья 32 — организация и проведение производственного контроля.",
    },
    {
        "id": "sp19",
        "kind": "base",
        "doc_type": "Постановление Главного государственного санитарного врача РФ",
        "title": (
            "Постановление Главного государственного санитарного врача РФ от 02.06.2026 № 19 "
            "«Об утверждении СП 2.4.2.4283-26 „Санитарно-эпидемиологические требования к "
            "организациям воспитания и обучения, отдыха и оздоровления детей и молодежи“»"
        ),
        "number": "19",
        "date": "2026-06-02",
        "effective_from": "2026-09-01",
        "effective_to": "2032-09-01",
        "amends_id": "",
        "source": "Официальный интернет-портал правовой информации",
        "local_resource": "postanovlenie_19_02.06.2026.pdf",
        "notes": "Утверждены СП 2.4.2.4283-26; применяются с 01.09.2026 до 01.09.2032.",
    },
]

SP_BASIS_SHORT = "СП 2.4.2.4283-26"
SP_BASIS_FULL = (
    "СП 2.4.2.4283-26, утв. постановлением Главного государственного санитарного врача РФ "
    "от 02.06.2026 № 19"
)

# Ключевые фрагменты для поиска упоминаний изменений в Интернете и на флешке.
TRACKED_IDENTIFIERS = [
    "2.4.2.4283-26",
    "2.4.2.4283",
    "2.4.4283-26",
    "2.4.4283",
    "4283-26",
    "52-ФЗ",
    "52-фз",
]

CHANGE_MARKERS = [
    "изменен",
    "изменени",
    "поправк",
    "новая редакция",
    "новой редакции",
    "вступает в силу",
    "вступают в силу",
    "утверждены изменения",
    "утверждено изменение",
    "пересмотр",
    "дополнен",
]


@dataclass
class ActRecord:
    id: int | None
    kind: str
    doc_type: str
    title: str
    number: str
    date: str
    effective_from: str
    effective_to: str
    amends_id: int | None
    source: str
    file_path: str
    file_hash: str
    notes: str
    added_at: str

    def effective_date(self) -> date | None:
        return parse_iso_date(self.effective_from)
