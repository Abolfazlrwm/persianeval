"""Persian colloquial↔standard task: typed four-choice register mapping."""

from __future__ import annotations

from persianeval.tasks.base import AbstractTask, ScoringKind, ScoringSpec


class PersianDialectsTask(AbstractTask):
    """Map between colloquial spoken Persian and standard written Persian.

    Each frozen item presents a sentence in one register (the common
    spoken colloquial, ``محاورهٔ رایج``, or standard written Persian,
    ``فارسی معیار``) plus four candidates in the opposite register; the
    model must pick the closest correct equivalent. Gold and distractors
    come from 20 hand-written standard↔colloquial pairs, so the gold of
    each direction is exactly the other side of the pair — exact scoring,
    no judge, fully reproducible. Distractors are typed failures:
    register_leak, pronoun_swap, verb_morph, lexicon_swap, content_drop.
    Both directions are balanced 100/100, letters الف/ب/ج/د 50/50/50/50;
    see ``scripts/generate_data/gen_dialects.py``.
    """

    name = "persian_dialects"
    title_en = "Colloquial↔Standard Mapping"
    title_fa = "تنوع گویشی: محاوره و معیار"
    description_en = (
        "Given a Persian sentence in either the common spoken colloquial or "
        "standard written Persian, pick the closest correct equivalent in the "
        "opposite register; distractors are typed register-mapping failures."
    )
    description_fa = (
        "با توجه به جملهٔ فارسی در یکی از دو رجیسترِ محاورهٔ رایج یا فارسی معیار، "
        "نزدیک‌ترین معادل درست در رجیستر مقابل را انتخاب کن؛ گزینه‌های انحرافی "
        "خطاهای تایپ‌دارِ نگاشت رجیستر هستند."
    )
    data_file = "persian_dialects.jsonl"
    min_samples = 200
    system_prompt = (
        "فقط با نوشتن حرفِ گزینهٔ درست (الف، ب، ج یا د) پاسخ بده؛ "
        "هیچ توضیح اضافه‌ای ننویس."
    )
    scoring = ScoringSpec(kind=ScoringKind.EXACT)
    source = (
        "20 hand-written standard↔colloquial Persian pairs x 10 variants "
        "(5 per direction; cyclic 3-subsets of 5 typed corruptions; balanced "
        "letters) — scripts/generate_data/gen_dialects.py. Apache-2.0."
    )
