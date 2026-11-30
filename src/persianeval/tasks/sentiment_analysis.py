"""Sentiment analysis task: three-class Persian sentence classification."""

from __future__ import annotations

from persianeval.tasks.base import AbstractTask, ScoringKind, ScoringSpec


class SentimentAnalysisTask(AbstractTask):
    """Classify the writer's sentiment of a short native Persian sentence.

    Three classes (مثبت / منفی / خنثی) over hand-written everyday-domain
    sentences (restaurants, shopping, apps, travel, entertainment, banking,
    transport, support). The neutral class holds only factual,
    evaluation-free statements, so surface keyword matching alone cannot
    solve the task.
    """

    name = "sentiment_analysis"
    title_en = "Sentiment Analysis (FA)"
    title_fa = "تحلیل احساسات فارسی"
    description_en = (
        "Three-class sentiment classification (positive / negative / neutral) "
        "of short, naturally written Persian sentences from everyday domains."
    )
    description_fa = (
        "دسته‌بندی سه‌کلاسی احساسات (مثبت / منفی / خنثی) در جمله‌های کوتاه و طبیعی فارسی از حیطه‌های روزمره."
    )
    data_file = "sentiment_analysis.jsonl"
    min_samples = 200
    system_prompt = "فقط با یک واژه پاسخ بده: مثبت، منفی یا خنثی."
    scoring = ScoringSpec(kind=ScoringKind.EXACT)
    source = (
        "Expert-authored native Persian sentences across nine everyday domains "
        "(scripts/generate_data/gen_sentiment.py). 77 positive / 75 negative / "
        "48 neutral; no scraped or copyrighted corpora. Apache-2.0."
    )
