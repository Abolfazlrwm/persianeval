"""Generate the Persian NER task: 200 typed four-choice items.

Every item presents a Persian sentence and four candidate entity lists
(span + type, in order of appearance); one list is the gold and three are
typed corruptions. The model must pick the correct option letter — exact
scoring, no judge, fully reproducible.

Corruption classes (5): wrong_type (one entity gets the wrong label),
swap (two entities' labels exchanged), missing (one entity dropped),
extra (a common noun is over-extracted as an entity), boundary (one span
crosses the correct boundary). Each seed sentence carries one descriptor
per class; variants use cyclic 3-subsets {k, k+1, k+2} mod 5 so every
class appears exactly 6 times per seed (120 times across the corpus) and
no class repeats within one item.

Curation: 20 hand-written sentences (literature, history, geography,
media, sport — only high-confidence textbook facts) x 10 variants = 200
items. Gold positions rotate over الف/ب/ج/د with a per-seed offset so the
answer letters are balanced exactly 50/50/50/50 across the corpus.
"""

from __future__ import annotations

import random
from typing import Any

from scripts.generate_data.common import write_jsonl

LETTERS = ["الف", "ب", "ج", "د"]
ERROR_CLASSES = ["wrong_type", "swap", "missing", "extra", "boundary"]
TYPE_LABELS = {"person": "شخص", "loc": "مکان", "org": "سازمان"}

# Each seed: sentence, gold entities (span, type) in order of appearance,
# and one descriptor per corruption class. All spans must occur verbatim
# in the sentence. `swap` must target two entities with different types.
SEEDS: list[dict[str, Any]] = [
    {
        "id": "ferdowsi",
        "sentence": (
            "شاعر ایرانی فردوسی در شهر توس زاده شد و آرامگاه او در همان شهر "
            "زیارت‌گاه دوستداران شعر پارسی است."
        ),
        "gold": [("فردوسی", "person"), ("توس", "loc")],
        "wrong_type": (0, "loc"),
        "swap": (0, 1),
        "extra": ("آرامگاه", "loc"),
        "boundary": (1, "شهر توس"),
    },
    {
        "id": "hafez",
        "sentence": "حافظ در شیراز می‌زیست و دیوان او امروز در سراسر ایران خوانده می‌شود.",
        "gold": [("حافظ", "person"), ("شیراز", "loc"), ("ایران", "loc")],
        "wrong_type": (2, "person"),
        "swap": (0, 1),
        "extra": ("دیوان", "org"),
        "boundary": (2, "سراسر ایران"),
    },
    {
        "id": "saadi",
        "sentence": "سعدی در شهر شیراز زاده شد، در بغداد تحصیل کرد و سرانجام در زادگاهش درگذشت.",
        "gold": [("سعدی", "person"), ("شیراز", "loc"), ("بغداد", "loc")],
        "wrong_type": (2, "person"),
        "swap": (0, 1),
        "extra": ("زادگاه", "loc"),
        "boundary": (1, "شهر شیراز"),
    },
    {
        "id": "khayyam",
        "sentence": "عمر خیام در نیشابور زاده شد و در مدرسه‌ای مشهور به ستاره‌شناسی و ریاضی می‌پرداخت.",
        "gold": [("عمر خیام", "person"), ("نیشابور", "loc")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("مدرسه", "org"),
        "boundary": (0, "خیام"),
    },
    {
        "id": "molana",
        "sentence": "مولانا در بلخ زاده شد و سپس در قونیه خانقاهی بنیان نهاد.",
        "gold": [("مولانا", "person"), ("بلخ", "loc"), ("قونیه", "loc")],
        "wrong_type": (2, "person"),
        "swap": (0, 1),
        "extra": ("خانقاه", "org"),
        "boundary": (0, "مولانا در بلخ"),
    },
    {
        "id": "nezami",
        "sentence": "نظامی گنجوی در گنجه می‌زیست و در مدرسهٔ همان شهر به تدریس می‌پرداخت.",
        "gold": [("نظامی گنجوی", "person"), ("گنجه", "loc")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("مدرسه", "org"),
        "boundary": (0, "نظامی"),
    },
    {
        "id": "tabriz_bazaar",
        "sentence": (
            "بازار تبریز از بزرگ‌ترین بازارهای سرپوشیدهٔ جهان است و در سال ۲۰۱۰ "
            "در فهرست یونسکو ثبت شد."
        ),
        "gold": [("بازار تبریز", "loc"), ("یونسکو", "org"), ("جهان", "loc")],
        "wrong_type": (1, "loc"),
        "swap": (0, 1),
        "extra": ("فهرست", "org"),
        "boundary": (0, "بازار"),
    },
    {
        "id": "persepolis",
        "sentence": "تخت جمشید در استان فارس قرار دارد و در سال ۱۹۷۹ در فهرست میراث جهانی یونسکو ثبت شد.",
        "gold": [("تخت جمشید", "loc"), ("فارس", "loc"), ("یونسکو", "org")],
        "wrong_type": (2, "loc"),
        "swap": (1, 2),
        "extra": ("استان", "loc"),
        "boundary": (1, "استان فارس"),
    },
    {
        "id": "tehran_metro",
        "sentence": "متروی تهران روزانه میلیون‌ها سفر انجام می‌دهد و به شهر کرج وصل است.",
        "gold": [("متروی تهران", "org"), ("کرج", "loc")],
        "wrong_type": (1, "org"),
        "swap": (0, 1),
        "extra": ("شهر", "loc"),
        "boundary": (0, "مترو"),
    },
    {
        "id": "environment_dept",
        "sentence": "سازمان حفاظت از محیط زیست برنامه‌ای برای پایش پلنگ ایرانی در البرز اجرا می‌کند.",
        "gold": [("سازمان حفاظت از محیط زیست", "org"), ("البرز", "loc")],
        "wrong_type": (1, "org"),
        "swap": (0, 1),
        "extra": ("برنامه", "org"),
        "boundary": (0, "سازمان حفاظت"),
    },
    {
        "id": "national_library",
        "sentence": "کتابخانهٔ ملی ایران در تهران قرار دارد و در سال ۱۳۸۰ بنیان نهاده شد.",
        "gold": [("کتابخانهٔ ملی ایران", "org"), ("تهران", "loc")],
        "wrong_type": (1, "org"),
        "swap": (0, 1),
        "extra": ("سال", "loc"),
        "boundary": (0, "کتابخانه"),
    },
    {
        "id": "ali_daei",
        "sentence": "علی دایی، بازیکن سابق تیم ملی، در شهر اردبیل زاده شد.",
        "gold": [("علی دایی", "person"), ("تیم ملی", "org"), ("اردبیل", "loc")],
        "wrong_type": (0, "loc"),
        "swap": (1, 2),
        "extra": ("بازیکن", "person"),
        "boundary": (0, "علی"),
    },
    {
        "id": "kiarostami",
        "sentence": "عباس کیارستمی کارگردان ایرانی چندین جایزهٔ بین‌المللی از جشنوارهٔ کن دریافت کرد.",
        "gold": [("عباس کیارستمی", "person"), ("جشنوارهٔ کن", "org")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("کارگردان", "person"),
        "boundary": (1, "کن"),
    },
    {
        "id": "farhadi",
        "sentence": "اصغر فرهادی، کارگردان ایرانی، چندین فیلم مشهور را در تهران نوشته و کارگردانی کرده است.",
        "gold": [("اصغر فرهادی", "person"), ("تهران", "loc")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("کارگردان", "person"),
        "boundary": (0, "فرهادی"),
    },
    {
        "id": "amirkabir",
        "sentence": "امیرکبیر، صدراعظم ناصرالدین شاه، دارالفنون را در تهران بنیان نهاد.",
        "gold": [("امیرکبیر", "person"), ("ناصرالدین شاه", "person"), ("دارالفنون", "org"), ("تهران", "loc")],
        "wrong_type": (3, "org"),
        "swap": (0, 2),
        "extra": ("صدراعظم", "person"),
        "boundary": (1, "ناصرالدین"),
    },
    {
        "id": "avicenna",
        "sentence": "ابن سینا در همدان درگذشت و آرامگاه او امروز از دیدنی‌های همان شهر است.",
        "gold": [("ابن سینا", "person"), ("همدان", "loc")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("آرامگاه", "loc"),
        "boundary": (0, "سینا"),
    },
    {
        "id": "biruni",
        "sentence": "ابوریحان بیرونی در خوارزم زاده شد و در دربار غزنین به دانش‌پژوهی پرداخت.",
        "gold": [("ابوریحان بیرونی", "person"), ("خوارزم", "loc"), ("غزنین", "loc")],
        "wrong_type": (2, "person"),
        "swap": (0, 1),
        "extra": ("دربار", "org"),
        "boundary": (0, "بیرونی"),
    },
    {
        "id": "beyhaqi",
        "sentence": "ابوالفضل بیهقی در دیوان‌سالاری دربار غزنوی سمت داشت و رویدادهای عصر خود را ثبت کرد.",
        "gold": [("ابوالفضل بیهقی", "person"), ("دربار غزنوی", "org")],
        "wrong_type": (1, "person"),
        "swap": (0, 1),
        "extra": ("عصر", "loc"),
        "boundary": (0, "بیهقی"),
    },
    {
        "id": "central_bank",
        "sentence": "بانک مرکزی ایران در تهران قرار دارد و ناظر سیاست پولی کشور است.",
        "gold": [("بانک مرکزی ایران", "org"), ("تهران", "loc")],
        "wrong_type": (1, "org"),
        "swap": (0, 1),
        "extra": ("کشور", "loc"),
        "boundary": (0, "بانک"),
    },
    {
        "id": "shah_abbas",
        "sentence": "شاه عباس اول در اصفهان میدان نقش جهان را بنیان نهاد و مسجد شیخ لطف‌الله را ساخت.",
        "gold": [
            ("شاه عباس اول", "person"),
            ("اصفهان", "loc"),
            ("میدان نقش جهان", "loc"),
            ("مسجد شیخ لطف‌الله", "loc"),
        ],
        "wrong_type": (2, "person"),
        "swap": (0, 1),
        "extra": ("مسجد", "org"),
        "boundary": (2, "نقش جهان"),
    },
]

PROMPT_TEMPLATE = (
    "جملهٔ زیر را بخوانید:\n\n"
    "{sentence}\n\n"
    "فهرست نام‌های اختصاصیِ جمله، همراه با نوع هر یک (شخص، مکان یا سازمان) "
    "و به ترتیبِ ظهور، در کدام گزینه درست آمده است؟\n"
    "{rendered}\n"
    "فقط حرف گزینهٔ درست را بنویس."
)


def render_list(entities: list[tuple[str, str]]) -> str:
    """Render a labelled entity list in the canonical option format."""
    return "؛ ".join(f"{span} ← {TYPE_LABELS[kind]}" for span, kind in entities)


def distractors_for(seed: dict[str, Any], class_name: str) -> list[tuple[str, str]]:
    """Return the corrupted entity list for one corruption class."""
    gold = [tuple(entity) for entity in seed["gold"]]
    if class_name == "wrong_type":
        index, kind = seed["wrong_type"]
        corrupted = list(gold)
        corrupted[index] = (corrupted[index][0], kind)
    elif class_name == "swap":
        i, j = seed["swap"]
        corrupted = list(gold)
        label_i, label_j = corrupted[i][1], corrupted[j][1]
        corrupted[i] = (corrupted[i][0], label_j)
        corrupted[j] = (corrupted[j][0], label_i)
    elif class_name == "missing":
        corrupted = gold[:-1]
    elif class_name == "extra":
        span, kind = seed["extra"]
        corrupted = [*gold, (span, kind)]
    elif class_name == "boundary":
        index, span = seed["boundary"]
        corrupted = list(gold)
        corrupted[index] = (span, corrupted[index][1])
    else:  # pragma: no cover - guarded by ERROR_CLASSES
        raise ValueError(f"unknown class {class_name}")
    return corrupted


def main() -> None:
    """Write the frozen 200-item dataset deterministically."""
    rows: list[dict[str, Any]] = []
    assert len(SEEDS) == 20, f"expected 20 seeds, got {len(SEEDS)}"
    for seed_number, seed in enumerate(SEEDS):
        gold = [tuple(entity) for entity in seed["gold"]]
        gold_text = render_list(gold)
        seed_rows: list[dict[str, Any]] = []
        for variant in range(10):
            # cyclic 3-subsets of the 5 classes: variant k uses classes
            # {k, k+1, k+2} mod 5 -> every class 6 times per seed, no
            # repetition within one item.
            classes = [ERROR_CLASSES[(variant + offset) % 5] for offset in range(3)]
            wrongs = [render_list(distractors_for(seed, class_name)) for class_name in classes]
            assert all(wrong != gold_text for wrong in wrongs), (
                f"{seed['id']} v{variant}: distractor equals gold"
            )
            assert len({gold_text, *wrongs}) == 4, f"{seed['id']} v{variant}: duplicate options"
            position = (variant + seed_number % 4) % 4
            options = [gold_text, *wrongs]
            answer_text = options.pop(0)
            options.insert(position, answer_text)
            rendered = "\n".join(f"{LETTERS[i]}) {option}" for i, option in enumerate(options))
            seed_rows.append(
                {
                    "id": f"persian_ner-{len(rows) + len(seed_rows) + 1:04d}",
                    "prompt": PROMPT_TEMPLATE.format(sentence=seed["sentence"], rendered=rendered),
                    "expected": LETTERS[position],
                    "metadata": {
                        "sentence_id": seed["id"],
                        "options": options,
                        "answer_text": answer_text,
                        "error_types": classes,
                        "entities": [{"span": span, "type": kind} for span, kind in gold],
                    },
                }
            )
        rows.extend(seed_rows)
    rng = random.Random(202649)
    rng.shuffle(rows)
    for index, row in enumerate(rows, start=1):
        row["id"] = f"persian_ner-{index:04d}"
    assert len(rows) == 200, f"expected 200 rows, got {len(rows)}"
    assert len({row["id"] for row in rows}) == 200, "ids must be unique"
    assert len({row["prompt"] for row in rows}) == 200, "prompts must be unique"
    counts = {letter: sum(1 for row in rows if row["expected"] == letter) for letter in LETTERS}
    assert set(counts.values()) == {50}, f"letter balance broken: {counts}"
    class_counts = {name: 0 for name in ERROR_CLASSES}
    for row in rows:
        for class_name in row["metadata"]["error_types"]:
            class_counts[class_name] += 1
    assert set(class_counts.values()) == {120}, f"class balance broken: {class_counts}"
    write_jsonl("persian_ner", rows)


if __name__ == "__main__":
    main()
