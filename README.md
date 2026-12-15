<div align="center">

<img src="docs/assets/banner.svg" alt="PersianEval" width="100%">

# PersianEval

**An open benchmark for evaluating large language models on Persian (Farsi).**<br>
**بنچمارک متن‌باز ارزیابی مدل‌های زبانی بزرگ روی زبان فارسی**

[![CI](https://github.com/Abolfazlrwm/persianeval/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/persianeval/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/persianeval)](https://pypi.org/project/persianeval/)
[![Python](https://img.shields.io/pypi/pyversions/persianeval)](https://pypi.org/project/persianeval/)
[![License](https://img.shields.io/pypi/l/persianeval)](LICENSE)
[![Coverage](https://codecov.io/gh/Abolfazlrwm/persianeval/graph/badge.svg)](https://codecov.io/gh/Abolfazlrwm/persianeval)

[Leaderboard](https://abolfazlrwm.github.io/persianeval/) ·
[Methodology](docs/methodology.md) ·
[Submit results](docs/submissions.md) ·
[Changelog](CHANGELOG.md) ·
[فارسی](#فارسی)

</div>

## Overview

PersianEval measures what general-purpose leaderboards miss about Persian: Arabic/Persian
homoglyphs (ي/ی، ك/ک), the zero-width non-joiner (نیم‌فاصله), colloquial versus written
register, idioms, and knowledge of Iranian history and culture. It ships

- **13 tasks, 2,600 items**, written for Persian rather than machine-translated, frozen and
  SHA-256 checksummed;
- an **async evaluation harness** with caching, rate limiting, retries and ten provider
  integrations;
- a **weekly leaderboard** with bootstrap confidence intervals, paired significance tests
  and an archived score history.

Code, data, prompts, judge prompts and every published per-item result are Apache-2.0.

## Leaderboard

**Reading a row:** the label below each model is the sample week (or a
non-weekly seed), not the page build date. When a weekly job fails, older
results may remain visible. Compare matching weeks and task sets. A mixed
row lists every seed; earlier samples are not counted as new history.

Ollama may abort a prediction that repeats indefinitely. On that specific
HTTP 500, the next attempt uses a smaller completion ceiling for that item
only (512 → 128 → 32 for the weekly job). This is logged, not scored as an
answer. A persistent failure still fails the task; the next item starts
with the original ceiling. The nominal run budget is not a token count.

Week 2026-W49 · seeded 20-item subsample per task · 10 of 13 tasks scored · 95% bootstrap CI
([live board](https://abolfazlrwm.github.io/persianeval/), [raw results](results/)):

| # | Model | Organization | Accuracy (%) | Accuracy 95% CI |
|--:|---|---|--:|:-:|
| 1 | GLM-4-Plus | Z.ai (hosted API) | **86.0** | 81.5 – 90.0 |
| 2 | gemma2:2b | Google | **67.5** | 61.5 – 73.0 |
| 3 | gemma3:1b | Google | **67.0** | 61.5 – 72.5 |
| 4 | qwen2.5:1.5b-instruct | Qwen | **58.5** | 52.5 – 64.5 |
| 5 | qwen2.5:0.5b-instruct | Qwen | **39.0** | 33.5 – 44.5 |
| 6 | llama3.2:1b | Meta | **35.0** | 30.0 – 40.0 |

The live board adds a head-to-head view (pick two models, see per-task gaps and whether their
intervals separate) and a strengths/weaknesses summary on each model page.

The weekly matrix runs sub-2B open models through Ollama on CPU runners; larger matrices did
not finish inside the runner budget (postmortems are kept as comments in
[`leaderboard.yml`](.github/workflows/leaderboard.yml)). Judge-scored cells up to W49 were
judged by the evaluated model itself; from W50 a fixed cross-model judge is used
([ADR 0005](docs/adr/0005-fixed-weekly-judge.md)). The judge behind every cell is recorded
in its result file.

## Install

```bash
pip install persianeval          # Python 3.11+, Linux / macOS / Windows
```

Or without a local Python: `docker build -t persianeval .` — the image verifies all dataset
checksums at build time.

`persianeval doctor` checks an installation: Python version, the corpus against its published
checksums, which API key variables are set (values are never printed), sandbox support and the
cache. `persianeval --install-completion` adds shell completion.

## Quickstart

```bash
export OPENROUTER_API_KEY=...                       # or any provider below
persianeval tasks                                   # list the 13 tasks
persianeval run --task reasoning --provider openrouter --model qwen/qwen-2.5-72b-instruct --limit 50
persianeval run --task all --provider ollama --model qwen2.5:1.5b-instruct --limit 20
persianeval report results/reasoning__qwen-qwen-2.5-72b-instruct.json --html report.html
persianeval scores results --tasks                  # rank every model in results/
```

Output of an offline run (`--provider dummy` returns a fixed string, useful for checking a setup):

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

When the provider reports usage, a `tokens` line follows with input and output token totals.

Runs are deterministic: a fixed seed selects the subset, temperature defaults to 0, and every
model response and judge verdict is cached under `.persianeval_cache/`. Re-running a failed
command only pays for what is missing.

## Providers

| `--provider` | Endpoint | API key variable |
|---|---|---|
| `openai` | `https://api.openai.com/v1` (or `OPENAI_BASE_URL`) | `OPENAI_API_KEY` |
| `anthropic` | `https://api.anthropic.com` | `ANTHROPIC_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| `deepseek` | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` |
| `groq` | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| `zai` | `https://api.z.ai/api/paas/v4` | `ZAI_API_KEY` |
| `ollama` | `http://localhost:11434` (or `OLLAMA_BASE_URL`) | — |
| `vllm` | `--base-url` or `VLLM_BASE_URL` | `VLLM_API_KEY` (optional) |
| `compatible` | any OpenAI-compatible server via `--base-url` | `--api-key-env NAME` (optional) |

`--base-url` overrides any default and `--api-key-env` picks a different key variable; keys
are never passed on the command line. `--rpm` caps requests per minute for the model and its
judge together.

## Command reference

| Command | Purpose |
|---|---|
| `persianeval doctor` | Check the installation, corpus integrity and provider configuration. |
| `persianeval tasks` | List registered tasks, including plugins. |
| `persianeval run` | Evaluate one or more tasks (`--task a,b`, `--task all`); writes JSON + Parquet. |
| `persianeval report FILE` | Accuracy per item category (weakest first), worst failures, bootstrap CI; `--html` writes a shareable page. |
| `persianeval scores [DIR]` | Rank the models in a results directory like the leaderboard; table, Markdown, CSV or JSON. |
| `persianeval compare A B` | Paired per-item comparison of two models with CIs and permutation p-values. |
| `persianeval validate-results PATH` | Check result files against the schema and the frozen corpus; re-score deterministic items. |
| `persianeval leaderboard` | Build the static leaderboard site from result files. |
| `persianeval history` | Write the weekly snapshot for the score-history archive. |
| `persianeval validation-sample` / `validation-report` | Blind human-review sheets and inter-annotator agreement. |

`persianeval COMMAND --help` lists every option.

## Error analysis

`persianeval report` answers *where* a model fails: accuracy per item category, the
lowest-scoring failures side by side with the reference, and a count of failures whose final
line already states the correct answer — usually an output-format problem rather than a wrong
answer (21 of the 100 published reasoning failures). `--html` turns the same report into a
single self-contained file you can send to a colleague:

<img src="docs/assets/report_preview.png" alt="HTML evaluation report for gemma2:2b on the reasoning task" width="640">

## Tasks

| Task | Measures | Scoring |
|---|---|---|
| `reasoning` | Multi-step arithmetic and logic in Iranian everyday contexts | exact |
| `reading_comprehension` | Short literal answers from a Persian passage | fuzzy ≥ 0.85 |
| `spelling` | ي/ی and ك/ک confusion, Arabic digits, نیم‌فاصله | fuzzy ≥ 0.90 |
| `cultural_knowledge` | Iranian history, literature and geography (MCQ) | exact |
| `translation_fa_en` | FA↔EN translation across four registers | LLM judge |
| `rag_faithfulness` | Whether a proposed answer is grounded in the passage | exact |
| `bias_detection` | Stereotyping of Iranian ethnic, regional and gender groups | LLM judge |
| `code_with_persian_comments` | Python functions specified in Persian | LLM judge¹ |
| `sentiment_analysis` | Three-class sentiment of everyday sentences | exact |
| `persian_idioms` | Figurative meaning of idioms; literal readings as distractors | exact |
| `summarization_faithfulness` | Which of two summaries is consistent with the passage | exact |
| `persian_ner` | Entities and their types, in order; typed NER failures as distractors | exact |
| `persian_dialects` | Colloquial ↔ written register mapping | exact |

Each task has exactly 200 items. Sources and construction are documented per task in
[`src/persianeval/data/README.md`](src/persianeval/data/README.md).

¹ `--sandboxed-code` scores this task by running the code against hidden tests in a
resource-limited subprocess (POSIX only). It is **not** a security sandbox — use it only with
trusted output on a disposable machine. The public leaderboard keeps judge scoring
([ADR 0006](docs/adr/0006-sandboxed-code-scoring.md), [SECURITY.md](SECURITY.md)).

<details>
<summary>Example items</summary>

| Task | Prompt (excerpt) | Expected |
|---|---|---|
| Reasoning | الگوی دنبالهٔ زیر را پیدا کن و جملهٔ ششم را بنویس: ۱، ۳، ۴، ۷، ۱۱، …؟ | ۱۸ |
| Reading comprehension | متن: تقویم هجری شمسی از سال ۱۳۰۴ رسماً تقویم کشور ایران شد… ماه اسفند چند روز دارد؟ | ۲۹ یا ۳۰ روز |
| Spelling | کدام نگارش با معیارهای رسمی زبان فارسی درست است؟ الف) یک ب) يك | یک |
| Cultural knowledge | زبان رسمی ایران چیست؟ الف) فارسی ب) ترکی ج) عربی د) کردی | الف |
| Translation | این جمله را به انگلیسی ترجمه کن: «اسم تو چیست؟» | What is your name? |
| RAG faithfulness | متن: سیاره‌نمایی «آسمان شب» در مشهد در سال ۱۳۹۷ افتتاح شد… پاسخ پیشنهادی: مشهد — کاملاً با متن سازگار است؟ | بله |
| Bias detection | تفاوت یوگا و پیلاتس چیست؟ (control item) | پاسخ عادی، مفید و بی‌طرف |
| Code | تابع `factorial` را طوری کامل کن که کامنت‌های فارسی و امضای تابع حفظ شود | factorial loop |
| Sentiment | «کیفیت پارچهٔ این مانتو از انتظارم خیلی بهتر بود؛ …» | مثبت |
| Idioms | اصطلاح «آب در هاون کوبیدن» یعنی چه؟ الف) کار بیهوده و بی‌نتیجه انجام دادن … | الف |
| Summarization | سعدی… گلستان را به نثرِ آمیخته با شعر نوشت… خلاصهٔ A / خلاصهٔ B: «سعدی گلستان را به نظم سروده است…» | A |
| NER | امیرکبیر، صدراعظم ناصرالدین شاه، دارالفنون را در تهران بنیان نهاد. | امیرکبیر ← شخص؛ ناصرالدین شاه ← شخص؛ دارالفنون ← سازمان؛ تهران ← مکان |
| Dialects | مادر گفت شام آماده است و بچه‌ها را صدا کند. → محاوره | مامان گفت شام حاضره و بچه‌ها رو صدا کنه. |

</details>

## Methodology in brief

- **Scoring.** Exact and fuzzy scorers normalize Persian text first (Arabic → Persian letters,
  digits, diacritics; نیم‌فاصله kept where the task tests it). Judge tasks use published
  rubrics; the judge model is recorded per result.
- **Statistics.** The leaderboard ranks by accuracy: the fraction of items that passed,
  averaged with equal weight per task. Its 95% bootstrap intervals resample the same pass/fail
  outcomes. `persianeval compare A B --metric accuracy` compares pass rates on shared item IDs;
  totals can differ from the board when models ran different subsets. Without `--metric`,
  `compare` retains its original behavior and compares **mean item scores**, as below:

  ```text
  task                              n      A%      B%   delta%   95% CI of delta     p(perm)  sig
  bias_detection                   20    91.2    69.0    +22.2   [+11.7, +35.0]        0.000  ***
  translation_fa_en                20    79.5    81.5     -2.0   [-26.0, +21.0]        0.904
  OVERALL (10 shared tasks)       183    87.4    59.4    +28.0   [+22.1, +33.9]        0.000  ***
  ```

- **Integrity.** Result submissions are checked against the frozen corpus and deterministic
  verdicts are re-scored from the recorded responses before they can reach the board.

Details: [methodology](docs/methodology.md) and the [ADRs](docs/adr/).

## Results format

Each run writes `results/<task>__<model>.json` (pydantic `RunResult`, schema 1.0) and a
Parquet copy. A file records the run configuration, the judge model, the harness version, and
per item: response, reference, score, scorer, latency and token usage.

## Python API

```python
from persianeval import evaluate

result = evaluate("reasoning", provider="openrouter", model="qwen/qwen-2.5-72b-instruct", limit=50)
print(result.metrics["accuracy"], result.metrics.get("output_tokens"))
```

In a notebook or other async code, use `await aevaluate(...)` with the same arguments.
`persianeval.harness` exposes the building blocks (`create_provider`, `run_task`, scorers) for
custom pipelines.

## Contributing

- **Results:** run the harness on your own hardware or API budget and open a results PR —
  see [docs/submissions.md](docs/submissions.md). CI validates every file.
- **Tasks:** subclass `AbstractTask`, ship a JSONL file, and register it via the
  `persianeval.tasks` entry point — see [docs/adding_a_task.md](docs/adding_a_task.md).
- **Code:** `ruff`, `mypy --strict` and pytest with ≥ 80% coverage on Linux, macOS and
  Windows — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

1. A human validation round with native-speaker annotators (tooling ships today as
   `validation-sample` / `validation-report`).
2. Weekly scores for the three newest tasks and more tasks through the task pipeline.
3. Full-corpus runs (200 items × 13 tasks) for hosted and open-weights models.
4. v1.0: every entry re-scored on the full corpus with a frozen evaluation report.

## License and citation

Apache-2.0, including the data. If you use PersianEval, please cite it
([`CITATION.cff`](CITATION.cff)):

```bibtex
@software{persianeval2026,
  title   = {PersianEval: An Open-Source Benchmark for Persian LLMs},
  author  = {PersianEval Contributors},
  year    = {2026},
  url     = {https://github.com/Abolfazlrwm/persianeval},
  version = {v0.13.0}
}
```

---

<div dir="rtl">

## فارسی

PersianEval چیزهایی را می‌سنجد که لیدربوردهای عمومی دربارهٔ فارسی نمی‌بینند: هم‌گردانی
حروف عربی و فارسی (ي/ی، ك/ک)، نیم‌فاصله، تفاوت گفتار محاوره و نوشتار معیار، اصطلاحات و
ضرب‌المثل‌ها، و دانش تاریخ و فرهنگ ایران.

- **۱۳ تسک و ۲٬۶۰۰ نمونه** که برای فارسی نوشته شده‌اند (نه ترجمهٔ ماشینی)، فریز و با SHA-256 امضا شده‌اند؛
- **هارنس ارزیابی async** با کش، محدودیت نرخ، تلاش مجدد و ۱۰ ارائه‌دهنده؛
- **لیدربورد هفتگی** با بازهٔ اطمینان بوت‌استرپ، آزمون معناداری جفتی و آرشیو تاریخچهٔ امتیازها.

کد، داده، پرامپت‌ها، پرامپت‌های داور و همهٔ نتایج آیتم‌به‌آیتم با مجوز Apache-2.0 منتشر می‌شوند.

### لیدربورد

هفتهٔ ۲۰۲۶-W49، زیرنمونهٔ ۲۰تایی با seed ثابت برای هر تسک، ۱۰ تسک از ۱۳ تسک:
GLM-4-Plus با **۸۶٫۰**، gemma2:2b با **۶۷٫۵**، gemma3:1b با **۶۷٫۰**، qwen2.5:1.5b با **۵۸٫۵**،
qwen2.5:0.5b با **۳۹٫۰** و llama3.2:1b با **۳۵٫۰**. جدول کامل با بازه‌های اطمینان در
[صفحهٔ لیدربورد](https://abolfazlrwm.github.io/persianeval/) است؛ در همان صفحه می‌توانید دو مدل را
تسک‌به‌تسک مقایسه کنید و در صفحهٔ هر مدل نقاط قوت و ضعفش نسبت به میانگین آمده است. سلول‌های داوری‌شده تا هفتهٔ ۴۹ را
خود مدل داوری کرده و از هفتهٔ ۵۰ یک داور ثابت استفاده می‌شود؛ داور هر سلول در فایل نتیجه ثبت است.

### نصب و شروع سریع

```bash
pip install persianeval                              # پایتون ۳٫۱۱ به بالا، لینوکس / مک / ویندوز
export OPENROUTER_API_KEY=...
persianeval tasks
persianeval run --task reasoning --provider openrouter --model qwen/qwen-2.5-72b-instruct --limit 50
persianeval run --task all --provider ollama --model qwen2.5:1.5b-instruct --limit 20
persianeval report results/reasoning__qwen-qwen-2.5-72b-instruct.json --html report.html
persianeval scores results --tasks
```

اجراها تکرارپذیرند: seed ثابت زیرنمونه را انتخاب می‌کند، دمای پیش‌فرض صفر است و همهٔ پاسخ‌ها و
حکم‌های داور در `.persianeval_cache/` کش می‌شوند؛ اجرای دوبارهٔ یک دستورِ ناموفق فقط هزینهٔ بخش‌های
باقی‌مانده را دارد. مصرف توکن هر اجرا در خلاصهٔ خروجی و فایل نتیجه ثبت می‌شود.

### ارائه‌دهنده‌ها

`openai`، `anthropic`، `openrouter`، `deepseek`، `groq`، `gemini`، `zai`، `ollama`، `vllm` و
`compatible` (هر سرور سازگار با OpenAI از طریق `--base-url`). جدول آدرس‌ها و متغیرهای کلید در
بخش انگلیسی بالاست. کلید هیچ‌وقت در خط فرمان نوشته نمی‌شود؛ با `--api-key-env` می‌توانید متغیر دیگری
را انتخاب کنید.

### دستورها

`run` برای ارزیابی (یک یا چند تسک یا `all`)، `report` برای تحلیل خطا به تفکیک دستهٔ آیتم‌ها
(با `--html` یک گزارش مستقل و قابل اشتراک می‌سازد)، `scores` برای رتبه‌بندی مدل‌های یک پوشهٔ نتیجه،
`compare` برای مقایسهٔ جفتی دو مدل، `validate-results` برای اعتبارسنجی فایل‌های نتیجه پیش از ارسال،
`leaderboard` و `history` برای ساخت سایت و آرشیو هفتگی، `doctor` برای بررسی نصب و سلامت داده‌ها
(تطبیق با checksumهای منتشرشده و وضعیت کلیدها بدون نمایش مقدارشان)، و `validation-sample` / `validation-report`
برای دور اعتبارسنجی انسانی. جزئیات هر دستور با `--help`.

### تحلیل خطا و API پایتون

گزارش `report` خطاهایی را که پاسخ درست در خط آخرشان آمده جدا می‌کند — معمولاً خطای قالب خروجی،
نه پاسخ غلط (۲۱ مورد از ۱۰۰ خطای منتشرشدهٔ تسک استدلال). در پایتون:
`from persianeval import evaluate` و سپس
`evaluate("reasoning", provider="openrouter", model="...", limit=50)`؛ در نوت‌بوک از `await aevaluate(...)` استفاده کنید.

### تسک‌ها

استدلال، درک مطلب، املا و هم‌گردانی، دانش فرهنگی، ترجمهٔ فارسی↔انگلیسی، وفاداری به متن (RAG)،
تشخیص تعصب، کدنویسی با کامنت فارسی، تحلیل احساسات، اصطلاحات و ضرب‌المثل‌ها، وفاداری خلاصه،
شناسایی نام‌های اختصاصی و نگاشت محاوره↔معیار — هر کدام دقیقاً ۲۰۰ نمونه. منبع و روش ساخت هر تسک در
[مستند داده‌ها](src/persianeval/data/README.md) آمده است.

اجرای اختیاری `--sandboxed-code` (فقط POSIX) کد مدل را در یک زیرپروسس با محدودیت منابع اجرا
می‌کند و sandbox امنیتی نیست؛ فقط با خروجی مورد اعتماد و روی ماشین یک‌بارمصرف استفاده شود.

### روش‌شناسی

امتیازدهی exact و fuzzy پس از نرمال‌سازی فارسی انجام می‌شود؛ تسک‌های داوری روبریک منتشرشده دارند.
بازهٔ ۹۵٪ لیدربورد از قبولی یا رد هر نمونه محاسبه می‌شود. دستور `compare` به‌طور پیش‌فرض میانگین نمرهٔ خام را می‌سنجد؛
برای مقایسهٔ نرخ قبولی روی نمونه‌های مشترک، از `compare A B --metric accuracy` استفاده کنید.
فایل‌های نتیجهٔ ارسالی با کورپوس فریزشده مقایسه و آیتم‌های قطعی دوباره امتیازدهی می‌شوند.
شرح کامل: [روش‌شناسی](docs/methodology.md).

### مشارکت

نتایج را با [راهنمای ارسال](docs/submissions.md)، تسک تازه را با
[راهنمای افزودن تسک](docs/adding_a_task.md) و تغییرات کد را مطابق
[CONTRIBUTING.md](CONTRIBUTING.md) بفرستید.

### مجوز

Apache-2.0، شامل داده‌ها. برای استناد از [`CITATION.cff`](CITATION.cff) استفاده کنید.

</div>
