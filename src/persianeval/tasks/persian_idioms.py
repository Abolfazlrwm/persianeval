"""Persian idioms and proverbs task: four-choice MCQ over native figurative language."""

from __future__ import annotations

from persianeval.tasks.base import AbstractTask, ScoringKind, ScoringSpec


class PersianIdiomsTask(AbstractTask):
    """Choose the correct meaning of a Persian idiom or proverb.

    Persian figurative language (اصطلاحات و ضرب‌المثل‌ها) is one of the
    hardest corners of the language for LLMs: machine-translated training
    corpora almost never carry the native sense, and literal readings of
    the idiom are available as attractive wrong answers. Every distractor
    here is a *plausible but wrong* reading — usually the literal meaning
    of the idiom itself or the meaning of a different, similar idiom —
    so surface pattern matching is not enough.

    All items are hand-curated four-choice questions over widely known,
    unambiguous idioms and proverbs (scripts/generate_data/gen_idioms.py).
    Exact scoring after Persian normalization, like ``cultural_knowledge``.
    """

    name = "persian_idioms"
    title_en = "Persian Idioms & Proverbs"
    title_fa = "اصطلاحات و ضرب‌المثل‌های فارسی"
    description_en = (
        "Four-choice questions asking for the correct figurative meaning of "
        "hand-curated Persian idioms and proverbs, with literal readings as "
        "distractors."
    )
    description_fa = (
        "پرسش‌های چهارگزینه‌ای دربارهٔ معنای کنایی اصطلاحات و ضرب‌المثل‌های رایج فارسی؛ "
        "گزینه‌های انحرافی از معنای لغوی اصطلاح یا معنای اصطلاح‌های مشابه ساخته شده‌اند."
    )
    data_file = "persian_idioms.jsonl"
    min_samples = 200
    system_prompt = "فقط حرف گزینهٔ درست (الف، ب، ج یا د) را بنویس."
    scoring = ScoringSpec(kind=ScoringKind.EXACT)
    source = (
        "Expert-curated native idioms and proverbs across six categories "
        "(animals, body parts, character, everyday situations, classic "
        "proverbs, emotions) (scripts/generate_data/gen_idioms.py). No "
        "scraped or copyrighted corpora. Apache-2.0."
    )
