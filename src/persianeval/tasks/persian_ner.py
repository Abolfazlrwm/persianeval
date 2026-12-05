"""Persian NER task: typed four-choice entity recognition, judge-free."""

from __future__ import annotations

from persianeval.tasks.base import AbstractTask, ScoringKind, ScoringSpec


class PersianNerTask(AbstractTask):
    """Identify named entities and their types in a Persian sentence.

    Each frozen item presents a Persian sentence plus four candidate
    entity lists (span + type, in order of appearance); one list is the
    gold and three are typed corruptions: wrong_type, swap, missing,
    extra (over-extraction of a common noun) and boundary. The model must
    answer with the correct option letter — exact scoring, no judge, fully
    reproducible. Letters الف/ب/ج/د are balanced 50/50/50/50 and every
    corruption class appears 120 times; see
    ``scripts/generate_data/gen_ner.py``.
    """

    name = "persian_ner"
    title_en = "Persian Named-Entity Recognition"
    title_fa = "شناسایی نام‌های اختصاصی فارسی"
    description_en = (
        "Given a Persian sentence, pick the option that correctly lists all "
        "named entities with their types (person, location, organization) in "
        "order of appearance; distractors are typed NER failures."
    )
    description_fa = (
        "در جملهٔ فارسی داده‌شده، گزینه‌ای را انتخاب کن که همهٔ نام‌های اختصاصی را "
        "با نوع درست (شخص، مکان، سازمان) و به ترتیب ظهور فهرست می‌کند؛ گزینه‌های "
        "انحرافی خطاهای تایپ‌دارِ NER هستند."
    )
    data_file = "persian_ner.jsonl"
    min_samples = 200
    system_prompt = (
        "فقط با نوشتن حرفِ گزینهٔ درست (الف، ب، ج یا د) پاسخ بده؛ "
        "هیچ توضیح اضافه‌ای ننویس."
    )
    scoring = ScoringSpec(kind=ScoringKind.EXACT)
    source = (
        "20 hand-written Persian sentences x 10 variants (cyclic 3-subsets of 5 "
        "typed corruptions; balanced الف/ب/ج/د positions) — "
        "scripts/generate_data/gen_ner.py. Apache-2.0."
    )
