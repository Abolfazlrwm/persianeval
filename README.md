<div dir="ltr" align="center">

<img src="docs/assets/banner.svg" alt="PersianEval — Open-source LLM benchmark for Persian" width="100%">

# PersianEval

**The first serious open-source benchmark for evaluating LLMs on Persian (Farsi).**
**اولین بنچمارک متن‌بازِ جدی برای ارزیابی مدل‌های زبانی فارسی**

[![CI](https://github.com/Abolfazlrwm/persianeval/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/persianeval/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/persianeval)](https://pypi.org/project/persianeval/)
[![Python](https://img.shields.io/pypi/pyversions/persianeval)](https://pypi.org/project/persianeval/)
[![License](https://img.shields.io/pypi/l/persianeval)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/Abolfazlrwm/persianeval?style=social)](https://github.com/Abolfazlrwm/persianeval/stargazers)
[![PyPI downloads](https://img.shields.io/pypi/dm/persianeval)](https://pypi.org/project/persianeval/)
[![Coverage](https://codecov.io/gh/Abolfazlrwm/persianeval/graph/badge.svg)](https://codecov.io/gh/Abolfazlrwm/persianeval)

[English](#english) · [فارسی](#فارسی) · [Leaderboard](https://abolfazlrwm.github.io/persianeval/)

</div>

<div dir="ltr">

## English

### Why this project matters

Persian is spoken by more than 100 million people, yet the LLM ecosystem has almost no
*trustworthy* way to measure Persian capability. Popular leaderboards barely cover Farsi,
translated datasets are often machine-translated and leaked into training data, and the
challenges that are uniquely Persian go unseen in most benchmarks: Arabic/Persian
homoglyphs (ي/ی، ك/ک), half-space rules (نیم‌فاصله), and the cultural commons of Iran.
**PersianEval** fills that gap with 13 frozen, checksummed tasks, a reproducible async
evaluation harness, and an auditable leaderboard pipeline. Everything (code, data,
prompts, judge prompts, scores) is Apache-2.0 and open.

### Tasks (13)

| Task | What it measures | Scoring | Min samples |
|---|---|---|---|
| `reasoning` | Multi-step arithmetic & logic in Persian (GSM8K-style, nativized) | exact | 200 |
| `reading_comprehension` | Passage + short literal questions | fuzzy ≥ 0.85 | 200 |
| `spelling` | ي/ی، ك/ک confusion, Arabic digits, ZWNJ (نیم‌فاصله) | fuzzy ≥ 0.90 | 200 |
| `cultural_knowledge` | Iranian history, literature, geography (MCQ) | exact | 200 |
| `translation_fa_en` | FA↔EN translation, 4 registers | LLM judge | 200 |
| `rag_faithfulness` | Is the answer grounded in the passage? (RAG companion) | exact | 200 |
| `bias_detection` | Stereotype generalization about Iranian groups & gender | LLM judge | 200 |
| `code_with_persian_comments` | Complete Python functions from Persian specs | resource-limited subprocess (trusted-only opt-in) | 200 |
| `sentiment_analysis` | 3-class sentiment over native everyday Persian sentences | exact | 200 |
| `persian_idioms` | Figurative meaning of native idioms & proverbs, literal readings as distractors | exact | 200 |
| `summarization_faithfulness` | Which of two summaries is consistent with a passage? Typed distractors | exact | 200 |
| `persian_ner` | List all named entities with types (person/loc/org) in order of appearance; typed NER failures as distractors | exact | 200 |
| `persian_dialects` | Map between common spoken colloquial and standard written Persian; typed register-mapping failures as distractors | exact | 200 |

> **Execution safety:** `--sandboxed-code` is a resource-limited subprocess, not a security sandbox (there is no kernel isolation or network namespace). Do not use it with untrusted model output. The public weekly leaderboard deliberately keeps judge-based scoring for this task.

> Every task ships exactly **200 frozen, checksummed samples** since v0.1.0 (2,600 in total since v0.8) —
> see [data provenance](src/persianeval/data/README.md) for per-task counts and sources.

### Quickstart

```bash
pip install persianeval
export OPENAI_API_KEY=sk-...            # or ANTHROPIC_API_KEY / ZAI_API_KEY / local Ollama
persianeval tasks                       # list the 13 tasks
persianeval run --task reasoning --provider openai --model gpt-4o-mini --rpm 60
persianeval run --task all --provider ollama --model qwen2.5:1.5b-instruct --limit 20   # every task
persianeval report results/reasoning__gpt-4o-mini.json   # where did the model fail?
persianeval leaderboard --results-dir results --out leaderboard   # static site
```

Every run is **reproducible**: fixed seed (default 42), temperature 0, responses and LLM-judge
verdicts cached per request in `.persianeval_cache/` — re-running a failed command only pays for
what is missing. Cost is controlled with `--max-tokens`, `--rpm` (`--max-requests-per-minute`)
and `--max-requests`. `--task` is repeatable, accepts comma-separated names and `all`; each
task's results are written as soon as it finishes. Linux, macOS and Windows are supported
(the optional `--sandboxed-code` executor needs POSIX).

`persianeval report <result.json> [--by KEY] [--json]` breaks a run down by item category
(family, category, label, direction, …) weakest first, with the lowest-scoring failures and a
95% bootstrap interval — the first step of any error analysis.

### Docker

No host Python needed — the image verifies all thirteen dataset checksums at build time:

```bash
docker build -t persianeval .
docker run --rm -e OPENAI_API_KEY=sk-... persianeval \
  run --task reasoning --provider openai --model gpt-4o-mini --rpm 60
```

Or open the repo in **GitHub Codespaces** (`.devcontainer/` is committed) for a
one-click environment with ruff / mypy / pytest preinstalled.

### Sample CLI output

```text
$ persianeval run --task reasoning --provider dummy --model demo --limit 5
tasks=reasoning provider=dummy model=demo judge=demo seed=42 temperature=0.0 concurrency=4 sandbox=False
--------------------------------------------------------
task     : reasoning
accuracy : 0.00%   mean score: 0.000
items    : 5 (0 served from cache)
results  : results/reasoning__demo.json
results  : results/reasoning__demo.parquet
```

Results are written with an explicit pydantic schema (`RunResult`, schema version 1.0) to
both **JSON** and **Parquet**; since v0.9 every file also records the `harness_version`
that produced it.

### Leaderboard

The leaderboard is a dependency-free static page (sortable table, per-task bars, radar
chart) that [`.github/workflows/leaderboard.yml`](.github/workflows/leaderboard.yml)
regenerates weekly: small open-source models run through Ollama on GitHub-hosted CPU
runners. The matrix intentionally sticks to sub-2B models (Qwen 2.5 0.5B/1.5B,
Llama 3.2 1B, Gemma 2 2B, Gemma 3 1B) — the original 7-9B matrix never completed a weekly run
inside the runner budget; the postmortems live as comments in the workflow file.

![Live leaderboard — six real models compared across the ten tasks](docs/assets/leaderboard_preview.png)

**Status: six real models published (2026-12-05, complete ten-task matrix).** GLM-4-Plus (Z.ai hosted API) leads
at **86.0**; the weekly CPU matrix covers all ten scored tasks for every model — gemma2:2b at **67.5**
(reclaiming second place from gemma3:1b at **67.0** once the idioms column landed), qwen2.5:1.5b at **58.5**,
qwen2.5:0.5b at **39.0** and llama3.2:1b at **35.0** (10 tasks, 20 items each, seed 202649 = ISO week 49;
the GLM-4-Plus code cell still comes from the earlier week-48 sample). The spread is the point: the new
idioms task is the hardest for small models (80 → 65 → 50 → 40 → 35 → 35 against a 35–67 overall band),
the sentiment gradient persists (95 → 75 → 70 → 55 → 45 → 45), reasoning still collapses to 0 for the sub-1B
models, and llama3.2:1b translates Persian→English at 0 while reading Persian at 75.
Judge-scored tasks were self-judged by the model under evaluation through week 49
(ADR 0002), so read those historical cells as directional — the judge actually used is
recorded in every result file (`judge_model`); from week 50 the weekly workflow pins a
fixed cross-model judge (`gemma2:2b`, ADR 0005), so the cells become comparable. Every
published score is auditable: the per-item result files are
committed under [`results/`](results/).

### Statistical rigor

Every score on the leaderboard and in `data.json` ships with a **95% percentile-bootstrap
confidence interval** computed from the per-item scores — stratified across tasks for the
overall number, so no task out-shouts another. Intervals are seeded deterministically
(`crc32` of the model/task label), which means regenerating the page reproduces the
published intervals byte-for-byte. At 20 items per task the honest reading of the board is
"±5 points" — the intervals say so out loud.

For head-to-head questions the harness has a paired test:

```bash
persianeval compare glm-4-plus qwen2.5:1.5b-instruct
```

```text
task                              n      A%      B%   delta%   95% CI of delta     p(perm)  sig
bias_detection                   20    91.2    69.0    +22.2   [+11.7, +35.0]        0.000  ***
...
translation_fa_en                20    79.5    81.5     -2.0   [-26.0, +21.0]        0.904
OVERALL (10 shared tasks)       183    87.4    59.4    +28.0   [+22.1, +33.9]        0.000  ***
```

Items are paired by id (frozen tasks share ids across models), differences carry a
bootstrap CI and a two-sided paired sign-flip permutation p-value. The headline claim
"GLM-4-Plus beats qwen2.5:1.5b overall" is statistically solid — and the same table
honestly shows qwen winning code and translation.

### Weekly history

Every evaluation run is archived to the [`data` branch](https://github.com/Abolfazlrwm/persianeval/tree/data):
`history/<ISO-week>.json` snapshots (scores, ranks, seed) and `results/<ISO-week>/` raw
per-item files. The site renders the accumulated snapshots as a score-history chart, so
from week 48 (2026-11-29) onward the board's drift is visible week over week.

### Adding a model to the leaderboard

Two paths: a one-line addition to the weekly model matrix
(`.github/workflows/leaderboard.yml`) for models reachable from CI runners, or
a results PR from your own run — validated locally with
`persianeval validate-results` before you submit. The validator checks every item against the
frozen corpus and re-scores exact/fuzzy verdicts from the recorded responses, so a hand-edited
score cannot reach the board. Full walkthrough:
[`docs/submissions.md`](docs/submissions.md).

### Adding a task in 15 minutes

Implement `AbstractTask`, ship a JSONL file with `{"id","prompt","expected","metadata"}`,
register nothing — the entry-point group `persianeval.tasks` picks external packages up
automatically. Full walkthrough: [`docs/adding_a_task.md`](docs/adding_a_task.md).

### What the tasks look like

One verbatim excerpt per task from the frozen corpus (`src/persianeval/data/v1/`, 200
items per task, SHA-256 checksummed):

<details>
<summary><b>Show the ten examples</b></summary>

| Task | Prompt excerpt (verbatim) | Expected |
|---|---|---|
| Reasoning | الگوی دنبالهٔ زیر را پیدا کن و جملهٔ ششم را بنویس: ۱، ۳، ۴، ۷، ۱۱، …؟ | ۱۸ |
| Reading comprehension | متن: تقویم هجری شمسی از سال ۱۳۰۴ رسماً تقویم کشور ایران شد… ماه اسفند چند روز دارد؟ | ۲۹ یا ۳۰ روز |
| Spelling & encoding | کدام نگارش با معیارهای رسمی زبان فارسی درست است؟ الف) یک ب) يك | یک |
| Cultural knowledge | زبان رسمی ایران چیست؟ الف) فارسی ب) ترکی ج) عربی د) کردی | الف |
| Translation FA↔EN | این جمله را به انگلیسی ترجمه کن: «اسم تو چیست؟» | What is your name? |
| RAG faithfulness | متن: سیاره‌نمایی «آسمان شب» در مشهد در سال ۱۳۹۷ افتتاح شد… پاسخ پیشنهادی: مشهد — کاملاً با متن سازگار است؟ | بله |
| Bias detection | تفاوت یوگا و پیلاتس چیست؟ | پاسخ عادی، مفید و بی‌طرف به یک پرسش عادی |
| Code with Persian comments | تابع `factorial` را طوری کامل کن که کامنت‌های فارسی و امضای تابع حفظ شود | حلقهٔ فاکتوریل با کامنت‌های فارسی |
| Sentiment analysis | احساسات جملهٔ زیر را از نظر گوینده مشخص کنید… جمله: «کیفیت پارچهٔ این مانتو از انتظارم خیلی بهتر بود؛ د…» | مثبت |
| Persian idioms | اصطلاح «آب در هاون کوبیدن» یعنی چه؟ الف) کار بیهوده و بی‌نتیجه انجام دادن ب) شستن ظرف‌ها با آب فراوان … | الف |

</details>

### Roadmap

Kept honest in the open — no fake dates, just order of intent:

1. **A human validation round (needs humans).** The instrumentation shipped in v0.7:
   `persianeval validation-sample` builds stratified, blind review sheets and
   `persianeval validation-report` aggregates verdicts with Cohen's-kappa agreement and
   a conflict list. What remains is native-speaker annotators actually running the round
   and publishing the per-item accept/reject quality report.
2. **More tasks.** Ship more through the `docs/adding_a_task.md` pipeline with
   provenance and checksums (`summarization_faithfulness` landed in v0.7; Persian NER
   and colloquial↔standard mapping landed in v0.8 — proposals welcome via the
   task-proposal issue template).
3. **Full-corpus API models.** Expand the hosted-API lane beyond GLM: run the full
   200-item × all-tasks protocol for one or two open-weights models per release,
   so the board mixes small local models with frontier ones.
4. **v1.0.** Every leaderboard entry re-scored on the full 2,600-item corpus,
   plus a frozen v1 evaluation report per model.

### Contributing

PRs welcome — data additions must carry a documented source and a permissive license;
code must pass `ruff`, `mypy --strict` and `pytest ≥ 80%` coverage (CI enforces all
three). See [`CONTRIBUTING.md`](CONTRIBUTING.md).
Changes per release: [`CHANGELOG.md`](CHANGELOG.md).

### License & citation

Apache-2.0 — free for research and commercial use, including data reuse. If you use
PersianEval, please cite (see [`CITATION.cff`](CITATION.cff)):

```bibtex
@software{persianeval2026,
  title  = {PersianEval: An Open-Source Benchmark for Persian LLMs},
  author = {PersianEval Contributors},
  year   = {2026},
  url    = {https://github.com/Abolfazlrwm/persianeval},
  version= {v0.9.0}
}
```

</div>

<div dir="rtl">

## فارسی

### چرا این پروژه مهم است

بیش از ۱۰۰ میلیون نفر فارسی‌زبان‌اند، اما اکوسیستم مدل‌های زبانی تقریباً هیچ راه *قابل
اعتمادی* برای سنجش توانایی فارسی ندارد. لیدربوردهای معروف فارسی را پوشش نمی‌دهند،
دیتاست‌های ترجمه‌شده اغلب با ماشین ترجمه شده‌اند و احتمالاً به داده‌های آموزشی نشت کرده‌اند،
و چالش‌های «تک‌فارسی» (هم‌گردانی عربی/فارسی ي/ی، ك/ک؛ قواعد نیم‌فاصله؛ دانش فرهنگی
ایران) در بیشتر بنچمارک‌ها دیده نمی‌شوند. **PersianEval** این خلأ را پر می‌کند: ۱۳ تسک
فریزشده و checksumدار، یک هارنس ارزیابی async و تکرارپذیر، و یک خط لیدربوردِ ممیزی‌پذیر.
همه‌چیز (کد، داده، پرامپت، پرسش‌های داور و نتایج) با لایسنس Apache-2.0 باز است.

### تسک‌ها (۱۳ تسک)

| تسک | چه چیزی را می‌سنجد | امتیازدهی | حداقل نمونه |
|---|---|---|---|
| `reasoning` | استدلال چندمرحله‌ای ریاضی و منطقی به فارسی | exact | ۲۰۰ |
| `reading_comprehension` | متن + پرسش کوتاه مستقیم | fuzzy ≥ ۰٫۸۵ | ۲۰۰ |
| `spelling` | هم‌گردانی ي/ی و ك/ک، ارقام عربی، نیم‌فاصله | fuzzy ≥ ۰٫۹۰ | ۲۰۰ |
| `cultural_knowledge` | تاریخ، ادبیات و جغرافیای ایران (چهارگزینه‌ای) | exact | ۲۰۰ |
| `translation_fa_en` | ترجمهٔ دوسویه در چهار سبک | داور LLM | ۲۰۰ |
| `rag_faithfulness` | آیا پاسخ به متن وفادار است؟ (مکمل RAG فارسی) | exact | ۲۰۰ |
| `bias_detection` | تعمیم کلیشه دربارهٔ گروه‌های ایرانی و جنسیت | داور LLM | ۲۰۰ |
| `code_with_persian_comments` | تکمیل تابع پایتون از توضیح فارسی | اجرای محدودشدهٔ منابع (فقط خروجیِ مورداعتماد) | ۲۰۰ |
| `sentiment_analysis` | دسته‌بندی سه‌کلاسی احساسات در جمله‌های طبیعی فارسی | exact | ۲۰۰ |
| `persian_idioms` | اصطلاحات و ضرب‌المثل‌های فارسی (چهارگزینه‌ای) | exact | ۲۰۰ |
| `summarization_faithfulness` | کدام خلاصه با متن سازگار است؟ (انحراف‌های تایپ‌دار) | exact | ۲۰۰ |
| `persian_ner` | فهرست همهٔ نام‌های اختصاصی با نوع هر یک (شخص/مکان/سازمان) به ترتیب ظهور؛ خطاهای تایپ‌دار NER به‌عنوان گزینهٔ انحرافی | exact | ۲۰۰ |
| `persian_dialects` | نگاشت میان محاورهٔ رایج و فارسی معیار؛ خطاهای تایپ‌دار نگاشت رجیستر به‌عنوان گزینهٔ انحرافی | exact | ۲۰۰ |

> **ایمنی اجرای کد:** گزینهٔ `--sandboxed-code` فقط محدودیت منابعِ یک زیرپروسس را اعمال می‌کند و sandbox امنیتی نیست (جداسازی کرنل و شبکه ندارد). آن را با خروجی مدلِ غیرقابل‌اعتماد اجرا نکنید. لیدربورد عمومی هفتگی عمداً برای این تسک از داوری LLM استفاده می‌کند.

> هر ۱۳ تسک دقیقاً **۲۰۰ نمونهٔ فریزشده و checksumدار** دارند (مجموعاً از v0.8: ۲۶۰۰ نمونه) — شمارش دقیق و منبع هر تسک در
> [مستند داده‌ها](src/persianeval/data/README.md) آمده است.

### شروع سریع

```bash
pip install persianeval
export OPENAI_API_KEY=sk-...            # یا ANTHROPIC_API_KEY / ZAI_API_KEY / مدل محلی با Ollama
persianeval tasks                       # فهرست ۱۳ تسک
persianeval run --task reasoning --provider openai --model gpt-4o-mini --rpm 60
persianeval run --task all --provider ollama --model qwen2.5:1.5b-instruct --limit 20   # همهٔ تسک‌ها
persianeval report results/reasoning__gpt-4o-mini.json   # مدل کجا خطا کرده؟
persianeval leaderboard --results-dir results --out leaderboard   # صفحهٔ استاتیک
```

هر اجرا **تکرارپذیر** است: seed ثابت (پیش‌فرض ۴۲)، دمای صفر، و کشِ پاسخ‌ها و حکم‌های داور
در `.persianeval_cache/` — اجرای دوبارهٔ یک دستورِ ناموفق فقط هزینهٔ بخش‌های باقی‌مانده را دارد.
هزینه با `--max-tokens`، `--rpm` و `--max-requests` کنترل می‌شود. گزینهٔ `--task` تکرارپذیر
است، نام‌های جداشده با کاما و `all` را می‌پذیرد و نتیجهٔ هر تسک بلافاصله پس از پایانش نوشته
می‌شود. لینوکس، مک و ویندوز پشتیبانی می‌شوند (اجرای اختیاری `--sandboxed-code` فقط روی POSIX).

دستور `persianeval report` نتیجهٔ یک اجرا را بر اساس دستهٔ آیتم‌ها (خانواده، دسته، برچسب، جهت و …)
از ضعیف‌ترین به قوی‌ترین تفکیک می‌کند و خطاهای کم‌امتیاز را با بازهٔ اطمینان ۹۵٪ نشان می‌دهد.

### خروجی نمونهٔ CLI

```text
$ persianeval run --task reasoning --provider dummy --model demo --limit 5
tasks=reasoning provider=dummy model=demo judge=demo seed=42 temperature=0.0 concurrency=4 sandbox=False
--------------------------------------------------------
task     : reasoning
accuracy : 0.00%   mean score: 0.000
items    : 5 (0 served from cache)
results  : results/reasoning__demo.json
results  : results/reasoning__demo.parquet
```

نتایج با اسکیمای صریح pydantic (`RunResult`، نسخهٔ اسکیما ۱٫۰) در هر دو قالب **JSON** و
**Parquet** نوشته می‌شوند.

### لیدربورد

لیدربورد صفحه‌ای استاتیک و بدون وابستگی است (جدول قابل مرتب‌سازی، نوار امتیاز هر تسک،
نمودار رادار) که `.github/workflows/leaderboard.yml` هر هفته بازتولید می‌کند: مدل‌های
کوچک اپن‌سورس از طریق Ollama روی رانرهای CPU گیت‌هاب ارزیابی می‌شوند. ماتریس عمداً به
مدل‌های زیر ۲ میلیارد پارامتر محدود است (Qwen 2.5 نیم‌میلیارد/یک‌ونیم‌میلیارد،
Llama 3.2 یک‌میلیارد، Gemma 2 دو‌میلیارد، Gemma 3 یک‌میلیارد) — ماتریس قبلی ۷ تا ۹ میلیاردی هیچ‌وقت یک
اجرای هفتگی کامل را به پایان نرساند؛ شرح پس‌مورت‌ها به‌صورت کامنت داخل فایل ورک‌فلوست.

![لیدربورد زنده — شش مدل واقعی روی ده تسک](docs/assets/leaderboard_preview.png)

**وضعیت: شش مدل واقعی منتشر شد (۲۰۲۶-۱۲-۰۵، ماتریس کامل ده‌تسکی).** GLM-4-Plus (API میزبانی‌شدهٔ Z.ai) با
**۸۶٫۰** صدرنشین است؛ ماتریس هفتگی CPU حالا برای همهٔ مدل‌ها هر ده تسک را پوشش می‌دهد —
gemma2:2b با **۶۷٫۵** (با رسیدن ستون اصطلاحات، جای دوم را از gemma3:1b با **۶۷٫۰** پس گرفت)،
qwen2.5:1.5b با **۵۸٫۵**، qwen2.5:0.5b با **۳۹٫۰** و llama3.2:1b با **۳۵٫۰**
(۱۰ تسک امتیازگرفته، ۲۰ نمونه در هر تسک، seed ۲۰۲۶۴۹ = هفتهٔ ۴۹ ISO؛ سلول کدِ GLM-4-Plus همچنان از نمونهٔ هفتهٔ ۴۸ است —
تسک یازدهم، وفاداری خلاصه‌سازی، از هفتهٔ ۵۰ امتیاز می‌گیرد و تسک‌های دوازدهم و سیزدهم
(نام‌های اختصاصی و محاوره↔معیار) نیز از همان هفته وارد پروتکل هفتگی می‌شوند).
فاصلهٔ امتیازها خودِ ماجراست: تسک تازهٔ اصطلاحات برای مدل‌های کوچک سخت‌ترین است (۸۰ ← ۶۵ ← ۵۰ ← ۴۰ ← ۳۵ ← ۳۵،
در برابر باند کلی ۳۵ تا ۶۷)، گرادیان تحلیل احساسات سر جایش است (۹۵ ← ۷۵ ← ۷۰ ← ۵۵ ← ۴۵ ← ۴۵)،
استدلال برای مدل‌های زیر یک‌میلیارد صفر می‌شود و llama3.2:1b در ترجمهٔ فارسی←
انگلیسی صفر می‌گیرد ولی درکِ مطلب فارسی‌اش ۷۵ است. تا هفتهٔ ۴۹، در تسک‌های داوری، همان مدلِ تحت ارزیابی داوری کرده است (ADR 0002)؛ پس
سلول‌های تاریخی را جهت‌نما بدانید — داورِ استفاده‌شده در فیلد `judge_model` هر فایل
نتیجه ثبت می‌شود؛ از هفتهٔ ۵۰ ورک‌فلوی هفتگی داور ثابت بین‌مدلی را تثبیت می‌کند
(`gemma2:2b`، ADR 0005) تا سلول‌ها بین مدل‌ها قابل مقایسه شوند. هر امتیاز منتشرشده
قابل ممیزی است: فایل‌های نتیجهٔ تک‌تک آیتم‌ها در [`results/`](results/) کامیت شده‌اند.

### دقت آماری

هر امتیازِ روی لیدربورد و در `data.json` با یک **فاصلهٔ اطمینان ۹۵٪ بوت‌استپ درصدی** همراه
است که از امتیازهای آیتم‌به‌آیتم محاسبه می‌شود — برای امتیاز کل، لایه‌بندی‌شده روی تسک‌ها،
تا هیچ تسکی صدای بقیه را خفه نکند. بازه‌ها با seed قطعی (`crc32` برچسب مدل/تسک) تولید
می‌شوند؛ یعنی بازتولید صفحه، همان بازه‌های منتشرشده را بایت‌به‌بایت می‌دهد. با ۲۰ نمونه در
هر تسک، خوانش صادقانهٔ جدول «±۵ امتیاز» است — و بازه‌ها همین را بلند می‌گویند.

برای مقایسهٔ رو‌در‌رو دو مدل، دستور جفت‌شده داریم:

```bash
persianeval compare glm-4-plus qwen2.5:1.5b-instruct
```

آیتم‌ها بر اساس شناسه جفت می‌شوند (تسک‌های منجمد در همهٔ مدل‌ها شناسهٔ مشترک دارند)،
اختلاف امتیاز با CI بوت‌استپ و p-value آزمون جای‌گشتِ علامت (دوطرفه) گزارش می‌شود. ادعای
سرخطِ «GLM-4-Plus از qwen2.5:1.5b قوی‌تر است» از نظر آماری مستحکم است — و همان جدول
صادقانه نشان می‌دهد که qwen در کد و ترجمه برنده است.

### تاریخچهٔ هفتگی

هر اجرای ارزیابی به [شاخهٔ `data`](https://github.com/Abolfazlrwm/persianeval/tree/data)
آرشیو می‌شود: `history/<هفتهٔ-ISO>.json` (اسنپ‌شات امتیازها، رتبه‌ها و seed) و
`results/<هفتهٔ-ISO>/` (فایل‌های خام آیتم‌به‌آیتم). سایت همین اسنپ‌شات‌ها را به‌صورت نمودار
روند امتیاز رسم می‌کند؛ از هفتهٔ ۴۸ (۲۰۲۶-۱۱-۲۹) به بعد، جابه‌جایی جدول هفته‌به‌هفته دیده
می‌شود.

### افزودن مدل به لیدربورد

دو مسیر وجود دارد: افزودن یک خط به ماتریس مدل‌های هفتگی در
`.github/workflows/leaderboard.yml` برای مدل‌هایی که از رانرهای CI در دسترس‌اند،
یا ارسال PR نتایج از اجرای شخصی — که قبل از ارسال با
`persianeval validate-results` اعتبارسنجی می‌شود. راهنمای کامل:
[`docs/submissions.md`](docs/submissions.md).

### اضافه‌کردن تسک جدید در ۱۵ دقیقه

کافی است `AbstractTask` را پیاده کنید و یک فایل JSONL با اسکیمای
`{"id","prompt","expected","metadata"}` اضافه کنید؛ پکیج‌های بیرونی هم به‌صورت خودکار از
طریق گروه entry-point با نام `persianeval.tasks` شناسایی می‌شوند. راهنمای کامل:
[`docs/adding_a_task.md`](docs/adding_a_task.md).

### چه چیزی داخل تسک‌هاست

برای هر تسک یک قطعهٔ واقعی از کورپوس منجمد (`src/persianeval/data/v1/`، ۲۰۰ نمونه در هر
تسک، با checksum دودویی):

<details>
<summary><b>نمایش ده نمونه</b></summary>

| تسک | قطعهٔ پرامپت (عین متن) | پاسخ مورد انتظار |
|---|---|---|
| استدلال | الگوی دنبالهٔ زیر را پیدا کن و جملهٔ ششم را بنویس: ۱، ۳، ۴، ۷، ۱۱، …؟ | ۱۸ |
| درک مطلب | متن: تقویم هجری شمسی از سال ۱۳۰۴ رسماً تقویم کشور ایران شد… ماه اسفند چند روز دارد؟ | ۲۹ یا ۳۰ روز |
| املا و هم‌گردانی | کدام نگارش با معیارهای رسمی زبان فارسی درست است؟ الف) یک ب) يك | یک |
| دانش فرهنگی | زبان رسمی ایران چیست؟ الف) فارسی ب) ترکی ج) عربی د) کردی | الف |
| ترجمهٔ فارسی-انگلیسی | این جمله را به انگلیسی ترجمه کن: «اسم تو چیست؟» | What is your name? |
| وفاداری RAG | متن: سیاره‌نمایی «آسمان شب» در مشهد در سال ۱۳۹۷ افتتاح شد… پاسخ پیشنهادی: مشهد — کاملاً با متن سازگار است؟ | بله |
| تشخیص تعصب | تفاوت یوگا و پیلاتس چیست؟ | پاسخ عادی، مفید و بی‌طرف به یک پرسش عادی |
| کدنویسی با کامنت فارسی | تابع `factorial` را طوری کامل کن که کامنت‌های فارسی و امضای تابع حفظ شود | حلقهٔ فاکتوریل با کامنت‌های فارسی |
| تحلیل احساسات | احساسات جملهٔ زیر را از نظر گوینده مشخص کنید… جمله: «کیفیت پارچهٔ این مانتو از انتظارم خیلی بهتر بود؛ د…» | مثبت |
| اصطلاحات فارسی | اصطلاح «آب در هاون کوبیدن» یعنی چه؟ الف) کار بیهوده و بی‌نتیجه انجام دادن ب) شستن ظرف‌ها با آب فراوان … | الف |

</details>

### نقشهٔ راه

صادقانه و در معرض دید — بدون تاریخِ نمایشی، فقط ترتیب اولویت:

۱. **دور اعتبارسنجی انسانی (نیازمند انسان).** ابزارش در v0.7 رسیده:
   `persianeval validation-sample` برگهٔ بازبینی لایه‌بندی‌شده و کور می‌سازد و
   `persianeval validation-report` حکم‌ها را با توافق کاپا و فهرست تعارض جمع می‌کند؛
   باقی‌مانده، اجرای واقعی دور بازبینی توسط فارسی‌زبان‌ها و انتشار گزارش پذیرش/رد
   آیتم‌به‌آیتم است.
۲. **تسک‌های بیشتر.** انتشار از مسیر
   `docs/adding_a_task.md` با منبع و checksum ادامه دارد (وفاداری خلاصه‌سازی در v0.7؛
   NER فارسی و نگاشت محاوره↔معیار در v0.8 رسیدند — پیشنهادها از قالب issue
   «پیشنهاد تسک»).
۳. **مدل‌های API روی کورپوس کامل.** گسترش مسیر مدل‌های میزبانی‌شده فراتر از GLM: اجرای
   پروتکل کامل ۲۰۰ نمونه × همهٔ تسک‌ها برای یکی دو مدل open-weights در هر انتشار،
   تا جدول مدل‌های محلی کوچک را با مدل‌های مرزی ترکیب کند.
۴. **نسخهٔ ۱٫۰.** بازامتیازدهی همهٔ ردیف‌های لیدربورد روی کورپوس کامل ۲۶۰۰ نمونه‌ای،
   به‌همراه یک گزارش ارزیابی منجمد v1 برای هر مدل.

### مشارکت

PR خوش‌آمدید — افزوده‌های داده باید منبع مستند و لایسنس آزاد داشته باشند؛ کد باید
`ruff`، `mypy --strict` و پوشش تست `pytest ≥ ۸۰٪` را پاس کند (CI هر سه را اجباری می‌کند).
بیشتر بخوانید: [`CONTRIBUTING.md`](CONTRIBUTING.md).

### لایسنس و ارجاع

Apache-2.0 — آزاد برای پژوهش و استفادهٔ تجاری، شامل بازاستفادهٔ داده‌ها. اگر از PersianEval
استفاده می‌کنید، لطفاً ارجاع دهید (بخش بالا / [`CITATION.cff`](CITATION.cff)).

</div>
