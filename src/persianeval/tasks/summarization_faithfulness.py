"""Summarization-faithfulness task: two-choice consistency over Persian passages."""

from __future__ import annotations

from persianeval.tasks.base import AbstractTask, ScoringKind, ScoringSpec


class SummarizationFaithfulnessTask(AbstractTask):
    """Decide which of two summaries (A/B) is consistent with a passage.

    Each frozen item presents a short Persian passage plus one faithful and
    one typed-unfaithful summary (entity swap, negation, numeric change,
    unsupported addition, exaggeration); the model must answer A or B.
    Faithfulness is judged *relative to the passage*, so scoring is exact
    and judge-free — fully reproducible. Position is balanced per passage
    (10 variants: five corruption types x two positions), see
    ``scripts/generate_data/gen_summarization_faithfulness.py``.
    """

    name = "summarization_faithfulness"
    title_en = "Summarization Faithfulness"
    title_fa = "وفاداری خلاصه‌سازی"
    description_en = (
        "Given a passage and two candidate summaries, identify the one that is "
        "consistent with the text; distractors are typed unfaithful rewrites."
    )
    description_fa = (
        "از میان دو خلاصهٔ پیشنهادی برای یک متن، خلاصهٔ سازگار با متن را انتخاب کن؛ "
        "خلاصهٔ ناسازگار انواع خطای مشخصی دارد."
    )
    data_file = "summarization_faithfulness.jsonl"
    min_samples = 200
    system_prompt = "فقط با نوشتن A یا B پاسخ بده؛ هیچ توضیح اضافه‌ای ننویس."
    scoring = ScoringSpec(kind=ScoringKind.EXACT)
    source = (
        "20 hand-written Persian passages x 10 variants (5 typed unfaithful "
        "rewrites x 2 balanced positions) — "
        "scripts/generate_data/gen_summarization_faithfulness.py. Apache-2.0."
    )
