"""Generate the Persian colloquial↔standard task: 200 four-choice items.

Every item presents one Persian sentence in either the common spoken
colloquial register or standard written Persian, and four candidates in
the opposite register; the model must pick the closest correct
equivalent. Direction, gold and distractors come from 20 hand-written
standard↔colloquial sentence pairs, so the gold of each direction is
exactly the other side of the pair — fully reproducible, judge-free.

Corruption classes (5): register_leak (the candidate stays in the source
register), pronoun_swap (wrong person/agreement), verb_morph (wrong
tense/conjugation), lexicon_swap (a content word replaced, meaning
shifts), content_drop (part of the meaning dropped). Each pair carries
five wrong candidates per direction; variant k uses cyclic 3-subsets
{k, k+1, k+2} mod 5, so every class appears 3 times per direction per
pair (120 times across the corpus) and no class repeats within one item.

Curation: 20 pairs x 10 variants (5 per direction) = 200 items; both
directions are balanced 100/100 and answer letters الف/ب/ج/د are
balanced exactly 50/50/50/50 via per-pair position rotation.
"""

from __future__ import annotations

import random
from typing import Any

from scripts.generate_data.common import write_jsonl

LETTERS = ["الف", "ب", "ج", "د"]
ERROR_CLASSES = ["register_leak", "pronoun_swap", "verb_morph", "lexicon_swap", "content_drop"]

# Each pair: the standard written sentence, its common colloquial
# counterpart, and five typed wrong candidates per direction. The gold of
# colloquial→standard variants is `standard`; the gold of
# standard→colloquial variants is `colloquial`.
SEEDS: list[dict[str, Any]] = [
    {
        "id": "park_daily",
        "standard": "من هر روز صبح به پارک می‌روم.",
        "colloquial": "من هر روز صبح میرم پارک.",
        "cs": {
            "register_leak": "من هر روز صبح میرم پارک.",
            "pronoun_swap": "تو هر روز صبح به پارک می‌روی.",
            "verb_morph": "من هر روز صبح به پارک رفتم.",
            "lexicon_swap": "من هر روز شب به پارک می‌روم.",
            "content_drop": "من به پارک می‌روم.",
        },
        "sc": {
            "register_leak": "من هر روز صبح به پارک می‌روم.",
            "pronoun_swap": "تو هر روز صبح میری پارک.",
            "verb_morph": "من هر روز صبح رفتم پارک.",
            "lexicon_swap": "من هر روز صبح میرم سینما.",
            "content_drop": "میرم پارک.",
        },
    },
    {
        "id": "book_bought",
        "standard": "این کتاب را من دیروز خریدم.",
        "colloquial": "این کتابو دیروز خریدم.",
        "cs": {
            "register_leak": "این کتابو من دیروز خریدم.",
            "pronoun_swap": "این کتاب را تو دیروز خریدی.",
            "verb_morph": "این کتاب را من دیروز می‌خریدم.",
            "lexicon_swap": "این کتاب را من دیروز فروختم.",
            "content_drop": "این کتاب را خریدم.",
        },
        "sc": {
            "register_leak": "این کتاب را من دیروز خریدم.",
            "pronoun_swap": "این کتابو تو دیروز خریدی.",
            "verb_morph": "این کتابو دیروز می‌خریدم.",
            "lexicon_swap": "این کتابو دیروز فروختم.",
            "content_drop": "این کتابو خریدم.",
        },
    },
    {
        "id": "dinner_guests",
        "standard": "آن‌ها امشب برای شام به خانهٔ ما می‌آیند.",
        "colloquial": "اون‌ها امشب برای شام میان خونهٔ ما.",
        "cs": {
            "register_leak": "اون‌ها امشب برای شام به خانهٔ ما می‌آیند.",
            "pronoun_swap": "شما امشب برای شام به خانهٔ ما می‌آیید.",
            "verb_morph": "آن‌ها امشب برای شام به خانهٔ ما می‌آمدند.",
            "lexicon_swap": "آن‌ها امشب برای ناهار به خانهٔ ما می‌آیند.",
            "content_drop": "آن‌ها امشب به خانهٔ ما می‌آیند.",
        },
        "sc": {
            "register_leak": "آن‌ها امشب برای شام به خانهٔ ما می‌آیند.",
            "pronoun_swap": "شما امشب برای شام میان خونهٔ ما.",
            "verb_morph": "اون‌ها امشب برای شام اومدن خونهٔ ما.",
            "lexicon_swap": "اون‌ها امشب برای ناهار میان خونهٔ ما.",
            "content_drop": "اون‌ها میان خونهٔ ما.",
        },
    },
    {
        "id": "math_exam",
        "standard": "آیا می‌دانی فردا امتحان ریاضی داریم؟",
        "colloquial": "میدونی فردا امتحان ریاضی داریم؟",
        "cs": {
            "register_leak": "میدونی فردا امتحان ریاضی داریم؟",
            "pronoun_swap": "آیا می‌دانید فردا امتحان ریاضی دارید؟",
            "verb_morph": "آیا می‌دانستی فردا امتحان ریاضی داریم؟",
            "lexicon_swap": "آیا می‌دانی پس‌فردا امتحان ریاضی داریم؟",
            "content_drop": "آیا می‌دانی فردا امتحان داریم؟",
        },
        "sc": {
            "register_leak": "آیا می‌دانی فردا امتحان ریاضی داریم؟",
            "pronoun_swap": "میدونید فردا امتحان ریاضی دارید؟",
            "verb_morph": "میدونستی فردا امتحان ریاضی داریم؟",
            "lexicon_swap": "میدونی پس‌فردا امتحان ریاضی داریم؟",
            "content_drop": "میدونی فردا امتحان داریم؟",
        },
    },
    {
        "id": "sister_hospital",
        "standard": "خواهر من در بیمارستان شهر شیراز کار می‌کند.",
        "colloquial": "خواهرم تو بیمارستون شهر شیراز کار می‌کنه.",
        "cs": {
            "register_leak": "خواهرم تو بیمارستون شهر شیراز کار می‌کنه.",
            "pronoun_swap": "برادر من در بیمارستان شهر شیراز کار می‌کند.",
            "verb_morph": "خواهر من در بیمارستان شهر شیراز کار می‌کرد.",
            "lexicon_swap": "خواهر من در داروخانهٔ شهر شیراز کار می‌کند.",
            "content_drop": "خواهر من در بیمارستان کار می‌کند.",
        },
        "sc": {
            "register_leak": "خواهر من در بیمارستان شهر شیراز کار می‌کند.",
            "pronoun_swap": "برادرم تو بیمارستون شهر شیراز کار می‌کنه.",
            "verb_morph": "خواهرم تو بیمارستون شهر شیراز کار می‌کرد.",
            "lexicon_swap": "خواهرم تو داروخونهٔ شهر شیراز کار می‌کنه.",
            "content_drop": "خواهرم تو بیمارستون کار می‌کنه.",
        },
    },
    {
        "id": "kids_football",
        "standard": "بچه‌ها در حیاط مدرسه فوتبال بازی می‌کنند.",
        "colloquial": "بچه‌ها تو حیاط مدرسه فوتبال بازی می‌کنن.",
        "cs": {
            "register_leak": "بچه‌ها تو حیاط مدرسه فوتبال بازی می‌کنن.",
            "pronoun_swap": "آن‌ها در حیاط مدرسه فوتبال بازی می‌کنند.",
            "verb_morph": "بچه‌ها در حیاط مدرسه فوتبال بازی می‌کردند.",
            "lexicon_swap": "بچه‌ها در حیاط مدرسه والیبال بازی می‌کنند.",
            "content_drop": "بچه‌ها فوتبال بازی می‌کنند.",
        },
        "sc": {
            "register_leak": "بچه‌ها در حیاط مدرسه فوتبال بازی می‌کنند.",
            "pronoun_swap": "تو حیاط مدرسه فوتبال بازی می‌کنی.",
            "verb_morph": "بچه‌ها تو حیاط مدرسه فوتبال بازی می‌کردن.",
            "lexicon_swap": "بچه‌ها تو حیاط مدرسه والیبال بازی می‌کنن.",
            "content_drop": "فوتبال بازی می‌کنن.",
        },
    },
    {
        "id": "mothers_food",
        "standard": "این غذا را مادرم با کرفس و مرغ درست می‌کند.",
        "colloquial": "این غذا رو مامانم با کرفس و مرغ درست می‌کنه.",
        "cs": {
            "register_leak": "این غذا رو مامانم با کرفس و مرغ درست می‌کنه.",
            "pronoun_swap": "این غذا را مادرت با کرفس و مرغ درست می‌کند.",
            "verb_morph": "این غذا را مادرم با کرفس و مرغ درست می‌کرد.",
            "lexicon_swap": "این غذا را مادرم با کرفس و گوشت درست می‌کند.",
            "content_drop": "این غذا را مادرم درست می‌کند.",
        },
        "sc": {
            "register_leak": "این غذا را مادرم با کرفس و مرغ درست می‌کند.",
            "pronoun_swap": "این غذا رو مامانت با کرفس و مرغ درست می‌کنه.",
            "verb_morph": "این غذا رو مامانم با کرفس و مرغ درست می‌کرد.",
            "lexicon_swap": "این غذا رو مامانم با کرفس و گوشت درست می‌کنه.",
            "content_drop": "این غذا رو مامانم درست می‌کنه.",
        },
    },
    {
        "id": "visiting_uncle",
        "standard": "پدرم گفت فردا با هم به دیدن عمو می‌رویم.",
        "colloquial": "بابام گفت فردا با هم میریم دیدن عمو.",
        "cs": {
            "register_leak": "بابام گفت فردا با هم میریم دیدن عمو.",
            "pronoun_swap": "پدرت گفت فردا با هم به دیدن عمو می‌روید.",
            "verb_morph": "پدرم گفت فردا با هم به دیدن عمو رفتیم.",
            "lexicon_swap": "پدرم گفت فردا با هم به دیدن دایی می‌رویم.",
            "content_drop": "پدرم گفت فردا به دیدن عمو می‌رویم.",
        },
        "sc": {
            "register_leak": "پدرم گفت فردا با هم به دیدن عمو می‌رویم.",
            "pronoun_swap": "بابات گفت فردا با هم میرید دیدن عمو.",
            "verb_morph": "بابام گفت فردا با هم رفتیم دیدن عمو.",
            "lexicon_swap": "بابام گفت فردا با هم میریم دیدن دایی.",
            "content_drop": "بابام گفت میریم دیدن عمو.",
        },
    },
    {
        "id": "snowy_alley",
        "standard": "دیشب برف بارید و صبح کوچه‌ها سفید شدند.",
        "colloquial": "دیشب برف بارید و صبح کوچه‌ها سفید شدن.",
        "cs": {
            "register_leak": "دیشب برف بارید و صبح کوچه‌ها سفید شدن.",
            "pronoun_swap": "دیشب برف بارید و صبح کوچه‌ها سفید شد.",
            "verb_morph": "دیشب برف بارید و صبح کوچه‌ها سفید می‌شدند.",
            "lexicon_swap": "دیشب باران بارید و صبح کوچه‌ها سفید شدند.",
            "content_drop": "دیشب برف بارید.",
        },
        "sc": {
            "register_leak": "دیشب برف بارید و صبح کوچه‌ها سفید شدند.",
            "pronoun_swap": "دیشب برف بارید و صبح کوچه‌ها سفید شد.",
            "verb_morph": "دیشب برف بارید و صبح کوچه‌ها سفید می‌شدن.",
            "lexicon_swap": "دیشب باران بارید و صبح کوچه‌ها سفید شدن.",
            "content_drop": "دیشب برف بارید.",
        },
    },
    {
        "id": "turn_off_device",
        "standard": "دستگاه را خاموش کن و برق اتاق را قطع کن.",
        "colloquial": "دستگاهو خاموش کن و برق اتاقو قطع کن.",
        "cs": {
            "register_leak": "دستگاهو خاموش کن و برق اتاقو قطع کن.",
            "pronoun_swap": "دستگاه را خاموش کنید و برق اتاق را قطع کنید.",
            "verb_morph": "دستگاه را خاموش می‌کنم و برق اتاق را قطع می‌کنم.",
            "lexicon_swap": "دستگاه را روشن کن و برق اتاق را قطع کن.",
            "content_drop": "دستگاه را خاموش کن.",
        },
        "sc": {
            "register_leak": "دستگاه را خاموش کن و برق اتاق را قطع کن.",
            "pronoun_swap": "دستگاهو خاموش کنین و برق اتاقو قطع کنین.",
            "verb_morph": "دستگاهو خاموش می‌کنم و برق اتاقو قطع می‌کنم.",
            "lexicon_swap": "دستگاهو روشن کن و برق اتاقو قطع کن.",
            "content_drop": "دستگاهو خاموش کن.",
        },
    },
    {
        "id": "train_departure",
        "standard": "به من بگو ساعت چند قطار تهران حرکت می‌کند.",
        "colloquial": "به من بگو ساعت چند قطار تهران حرکت می‌کنه.",
        "cs": {
            "register_leak": "به من بگو ساعت چند قطار تهران حرکت می‌کنه.",
            "pronoun_swap": "به او بگو ساعت چند قطار تهران حرکت می‌کند.",
            "verb_morph": "به من بگو ساعت چند قطار تهران حرکت می‌کرد.",
            "lexicon_swap": "به من بگو ساعت چند اتوبوس تهران حرکت می‌کند.",
            "content_drop": "به من بگو قطار تهران حرکت می‌کند.",
        },
        "sc": {
            "register_leak": "به من بگو ساعت چند قطار تهران حرکت می‌کند.",
            "pronoun_swap": "به اون بگو ساعت چند قطار تهران حرکت می‌کنه.",
            "verb_morph": "به من بگو ساعت چند قطار تهران حرکت می‌کرد.",
            "lexicon_swap": "به من بگو ساعت چند اتوبوس تهران حرکت می‌کنه.",
            "content_drop": "به من بگو قطار تهران حرکت می‌کنه.",
        },
    },
    {
        "id": "wake_up_early",
        "standard": "فردا زود بیدار شو تا دیر نشود.",
        "colloquial": "فردا زود بیدار شو که دیر نشه.",
        "cs": {
            "register_leak": "فردا زود بیدار شو که دیر نشه.",
            "pronoun_swap": "فردا زود بیدار شوید تا دیر نشوید.",
            "verb_morph": "فردا زود بیدار می‌شود تا دیر نشود.",
            "lexicon_swap": "فردا زود بخواب تا دیر نشه.",
            "content_drop": "فردا زود بیدار شو.",
        },
        "sc": {
            "register_leak": "فردا زود بیدار شوید تا دیر نشوید.",
            "pronoun_swap": "فردا زود بیدار شه که دیر نشه.",
            "verb_morph": "فردا زود بیدار می‌شه که دیر نشه.",
            "lexicon_swap": "فردا زود بخوابه که دیر نشه.",
            "content_drop": "زود بیدار شو که دیر نشه.",
        },
    },
    {
        "id": "white_chador",
        "standard": "آن زن با چادر سفید از خیابان گذشت.",
        "colloquial": "اون زن با چادر سفید از خیابون گذشت.",
        "cs": {
            "register_leak": "اون زن با چادر سفید از خیابون گذشت.",
            "pronoun_swap": "این زن با چادر سفید از خیابان گذشت.",
            "verb_morph": "آن زن با چادر سفید از خیابان می‌گذشت.",
            "lexicon_swap": "آن زن با پالتو سفید از خیابان گذشت.",
            "content_drop": "آن زن از خیابان گذشت.",
        },
        "sc": {
            "register_leak": "آن زن با چادر سفید از خیابان گذشت.",
            "pronoun_swap": "این زن با چادر سفید از خیابون گذشت.",
            "verb_morph": "اون زن با چادر سفید از خیابون می‌گذشت.",
            "lexicon_swap": "اون زن با پالتو سفید از خیابون گذشت.",
            "content_drop": "اون زن از خیابون گذشت.",
        },
    },
    {
        "id": "wait_debate",
        "standard": "صبر کن تا بحثمان تمام شود، بعد می‌رویم.",
        "colloquial": "صبر کن بحثمون تموم شه، بعد میریم.",
        "cs": {
            "register_leak": "صبر کن بحثمون تموم شه، بعد میریم.",
            "pronoun_swap": "صبر کنید تا بحثمان تمام شود، بعد می‌رویم.",
            "verb_morph": "صبر کن تا بحثمان تمام شود، بعد می‌رفتیم.",
            "lexicon_swap": "صبر کن تا گفت‌وگومان تمام شود، بعد می‌رویم.",
            "content_drop": "صبر کن تا بحثمان تمام شود.",
        },
        "sc": {
            "register_leak": "صبر کن تا بحثمان تمام شود، بعد می‌رویم.",
            "pronoun_swap": "صبر کنین تا بحثمون تموم شه، بعد میرید.",
            "verb_morph": "صبر کن بحثمون تموم شه، بعد میرفتیم.",
            "lexicon_swap": "صبر کن گفت‌وگومون تموم شه، بعد میریم.",
            "content_drop": "صبر کن بحثمون تموم شه.",
        },
    },
    {
        "id": "dinner_ready",
        "standard": "مادر گفت شام آماده است و بچه‌ها را صدا کند.",
        "colloquial": "مامان گفت شام حاضره و بچه‌ها رو صدا کنه.",
        "cs": {
            "register_leak": "مامان گفت شام حاضره و بچه‌ها رو صدا کنه.",
            "pronoun_swap": "مادرت گفت شام آماده است و بچه‌ها را صدا کند.",
            "verb_morph": "مادر گفت شام آماده بود و بچه‌ها را صدا کند.",
            "lexicon_swap": "مادر گفت ناهار آماده است و بچه‌ها را صدا کند.",
            "content_drop": "مادر گفت شام آماده است.",
        },
        "sc": {
            "register_leak": "مادر گفت شام آماده است و بچه‌ها را صدا کند.",
            "pronoun_swap": "مامانت گفت شام حاضره و بچه‌ها رو صدا کنه.",
            "verb_morph": "مامان گفت شام حاضر بود و بچه‌ها رو صدا کنه.",
            "lexicon_swap": "مامان گفت ناهار حاضره و بچه‌ها رو صدا کنه.",
            "content_drop": "مامان گفت شام حاضره.",
        },
    },
    {
        "id": "classes_off",
        "standard": "مدیر مدرسه گفت فردا کلاس‌ها تعطیل است.",
        "colloquial": "مدیر مدرسه گفت فردا کلاس‌ها تعطیله.",
        "cs": {
            "register_leak": "مدیر مدرسه گفت فردا کلاس‌ها تعطیله.",
            "pronoun_swap": "مدیر مدرسه گفت فردا کلاس تعطیل است.",
            "verb_morph": "مدیر مدرسه گفت فردا کلاس‌ها تعطیل بود.",
            "lexicon_swap": "مدیر مدرسه گفت فردا کتاب‌خانه باز است.",
            "content_drop": "مدیر مدرسه گفت کلاس‌ها تعطیل است.",
        },
        "sc": {
            "register_leak": "مدیر مدرسه گفت فردا کلاس‌ها تعطیل است.",
            "pronoun_swap": "مدیر مدرسه گفت فردا کلاس تعطیله.",
            "verb_morph": "مدیر مدرسه گفت فردا کلاس‌ها تعطیل بود.",
            "lexicon_swap": "مدیر مدرسه گفت فردا کتاب‌خونه بازه.",
            "content_drop": "مدیر مدرسه گفت کلاس‌ها تعطیله.",
        },
    },
    {
        "id": "grandpa_village",
        "standard": "بچه که بودم، هر تابستان به روستای پدربزرگ می‌رفتیم.",
        "colloquial": "بچه که بودم هر تابستون میرفتیم روستای پدربزرگ.",
        "cs": {
            "register_leak": "بچه که بودم هر تابستون میرفتیم روستای پدربزرگ.",
            "pronoun_swap": "بچه که بودم، هر تابستان به روستای پدربزرگ می‌رفت.",
            "verb_morph": "بچه که بودم، هر تابستان به روستای پدربزرگ می‌رویم.",
            "lexicon_swap": "بچه که بودم، هر تابستان به شهر پدربزرگ می‌رفتیم.",
            "content_drop": "بچه که بودم، هر تابستان می‌رفتیم.",
        },
        "sc": {
            "register_leak": "بچه که بودم، هر تابستان به روستای پدربزرگ می‌رفتیم.",
            "pronoun_swap": "بچه که بود هر تابستون میرفت روستای پدربزرگ.",
            "verb_morph": "بچه که بودم هر تابستون میریم روستای پدربزرگ.",
            "lexicon_swap": "بچه که بودم هر تابستون میرفتیم شهر پدربزرگ.",
            "content_drop": "بچه که بودم هر تابستون میرفتیم.",
        },
    },
    {
        "id": "turn_off_light",
        "standard": "لطفاً چراغ را خاموش کنید و بخوابید.",
        "colloquial": "لطفاً چراغو خاموش کنین و بخوابین.",
        "cs": {
            "register_leak": "لطفاً چراغو خاموش کنین و بخوابین.",
            "pronoun_swap": "لطفاً چراغ را خاموش کن و بخواب.",
            "verb_morph": "لطفاً چراغ را خاموش می‌کنیم و می‌خوابیم.",
            "lexicon_swap": "لطفاً چراغ را روشن کنید و بخوابید.",
            "content_drop": "لطفاً چراغ را خاموش کنید.",
        },
        "sc": {
            "register_leak": "لطفاً چراغ را خاموش کنید و بخوابید.",
            "pronoun_swap": "لطفاً چراغو خاموش کن و بخواب.",
            "verb_morph": "لطفاً چراغو خاموش می‌کنیم و می‌خوابیم.",
            "lexicon_swap": "لطفاً چراغو روشن کنین و بخوابین.",
            "content_drop": "لطفاً چراغو خاموش کنین.",
        },
    },
    {
        "id": "bell_rang",
        "standard": "زنگ خورد و همه از کلاس بیرون رفتند.",
        "colloquial": "زنگ خورد و همه از کلاس بیرون رفتن.",
        "cs": {
            "register_leak": "زنگ خورد و همه از کلاس بیرون رفتن.",
            "pronoun_swap": "زنگ خورد و من از کلاس بیرون رفتم.",
            "verb_morph": "زنگ خورد و همه از کلاس بیرون می‌رفتند.",
            "lexicon_swap": "زنگ خورد و همه از کلاس بیرون آمدند.",
            "content_drop": "زنگ خورد.",
        },
        "sc": {
            "register_leak": "زنگ خورد و همه از کلاس بیرون رفتند.",
            "pronoun_swap": "زنگ خورد و من از کلاس بیرون رفتم.",
            "verb_morph": "زنگ خورد و همه از کلاس بیرون می‌رفتن.",
            "lexicon_swap": "زنگ خورد و همه از کلاس بیرون اومدن.",
            "content_drop": "زنگ خورد.",
        },
    },
    {
        "id": "no_mood_work",
        "standard": "امروز میل و اشتهایی برای رفتن به سر کار ندارم.",
        "colloquial": "امروز حوصله ندارم برم سر کار.",
        "cs": {
            "register_leak": "امروز حوصله ندارم برم سر کار.",
            "pronoun_swap": "امروز میل و اشتهایی برای رفتن به سر کار ندارد.",
            "verb_morph": "امروز میل و اشتهایی برای رفتن به سر کار نداشتم.",
            "lexicon_swap": "امروز میل و اشتهایی برای ماندن در خانه ندارم.",
            "content_drop": "امروز میل و اشتهایی برای رفتن ندارم.",
        },
        "sc": {
            "register_leak": "امروز میل و اشتهایی برای رفتن به سر کار ندارم.",
            "pronoun_swap": "امروز حوصله نداره بره سر کار.",
            "verb_morph": "امروز حوصله نداشتم برم سر کار.",
            "lexicon_swap": "امروز حوصله ندارم بمونم خونه.",
            "content_drop": "امروز حوصله ندارم.",
        },
    },
]

PROMPT_CS = (
    "جملهٔ زیر با محاورهٔ رایجِ فارسی نوشته شده است:\n\n"
    "{sentence}\n\n"
    "نزدیک‌ترین معادلِ درستِ آن در فارسیِ معیارِ مکتوب کدام است؟\n"
    "{rendered}\n"
    "فقط حرف گزینهٔ درست را بنویس."
)

PROMPT_SC = (
    "جملهٔ زیر به فارسیِ معیارِ مکتوب نوشته شده است:\n\n"
    "{sentence}\n\n"
    "نزدیک‌ترین معادلِ درستِ آن در محاورهٔ رایجِ گفتاری کدام است؟\n"
    "{rendered}\n"
    "فقط حرف گزینهٔ درست را بنویس."
)


def main() -> None:
    """Write the frozen 200-item dataset deterministically."""
    rows: list[dict[str, Any]] = []
    assert len(SEEDS) == 20, f"expected 20 pairs, got {len(SEEDS)}"
    for seed_number, seed in enumerate(SEEDS):
        seed_rows: list[dict[str, Any]] = []
        for direction_index, (direction, template, gold_text, wrongs, source_key) in enumerate(
            (
                ("colloquial_to_standard", PROMPT_CS, seed["standard"], seed["cs"], "colloquial"),
                ("standard_to_colloquial", PROMPT_SC, seed["colloquial"], seed["sc"], "standard"),
            )
        ):
            for variant in range(5):
                # cyclic 3-subsets of the 5 classes within this direction:
                # variant k uses classes {k, k+1, k+2} mod 5 -> every class
                # 3 times per direction per pair, no repetition per item.
                classes = [ERROR_CLASSES[(variant + offset) % 5] for offset in range(3)]
                wrong_texts = [wrongs[class_name] for class_name in classes]
                assert all(wrong != gold_text for wrong in wrong_texts), (
                    f"{seed['id']} {direction} v{variant}: distractor equals gold"
                )
                assert len({gold_text, *wrong_texts}) == 4, (
                    f"{seed['id']} {direction} v{variant}: duplicate options"
                )
                variant_number = direction_index * 5 + variant
                position = (variant_number + seed_number % 4) % 4
                options = [gold_text, *wrong_texts]
                answer_text = options.pop(0)
                options.insert(position, answer_text)
                rendered = "\n".join(f"{LETTERS[i]}) {option}" for i, option in enumerate(options))
                source_sentence = seed[source_key]
                seed_rows.append(
                    {
                        "id": f"persian_dialects-{len(rows) + len(seed_rows) + 1:04d}",
                        "prompt": template.format(sentence=source_sentence, rendered=rendered),
                        "expected": LETTERS[position],
                        "metadata": {
                            "sentence_id": seed["id"],
                            "direction": direction,
                            "options": options,
                            "answer_text": answer_text,
                            "error_types": classes,
                            "gold_text": gold_text,
                        },
                    }
                )
        rows.extend(seed_rows)
    rng = random.Random(202649)
    rng.shuffle(rows)
    for index, row in enumerate(rows, start=1):
        row["id"] = f"persian_dialects-{index:04d}"
    assert len(rows) == 200, f"expected 200 rows, got {len(rows)}"
    assert len({row["id"] for row in rows}) == 200, "ids must be unique"
    assert len({row["prompt"] for row in rows}) == 200, "prompts must be unique"
    directions = [row["metadata"]["direction"] for row in rows]
    assert directions.count("colloquial_to_standard") == 100, "directions must be balanced"
    assert directions.count("standard_to_colloquial") == 100, "directions must be balanced"
    counts = {letter: sum(1 for row in rows if row["expected"] == letter) for letter in LETTERS}
    assert set(counts.values()) == {50}, f"letter balance broken: {counts}"
    class_counts = {name: 0 for name in ERROR_CLASSES}
    for row in rows:
        for class_name in row["metadata"]["error_types"]:
            class_counts[class_name] += 1
    assert set(class_counts.values()) == {120}, f"class balance broken: {class_counts}"
    write_jsonl("persian_dialects", rows)


if __name__ == "__main__":
    main()
