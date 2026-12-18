# گزارش ممیزی مهندسی Glass Translator 0.4.30

**مبنای بررسی:** `GlassTranslator-0.4.30-NLLB13B-fix1.zip`  
**نسخه استخراج‌شده از `VERSION`:** `0.4.30`  
**تاریخ ممیزی:** 2026-12-18  
**وضعیت:** اصلاحات سورس و تست‌های قابل‌اجرای محیط حاضر انجام شده‌اند؛ تأیید نهایی Windows و انتشار هنوز انجام نشده است.

> این گزارش ادعای کشف همه باگ‌های ممکن را ندارد. سطح اطمینان هر نتیجه به منبع و نوع تست محدود است.

## A. خلاصه مدیریتی

آرشیو دریافتی شامل 151 فایل واقعی پروژه (172 رکورد ZIP با احتساب مسیرهای پوشه) است. فایل `VERSION` مقدار `0.4.30` را تعیین می‌کند. ساختار سورس شامل بسته اصلی `glass_translator/`، پوشه‌های `packaging/`، `scripts/`، `tests/` و `docs/` است.

سه ایراد قابل‌بازتولید در قراردادهای آماده‌سازی/دانلود شناسایی و اصلاح شدند:

1. مسیر ساخت Installer به فایل VC++ Redistributable نیاز داشت، اما آرشیو آن فایل را نداشت و اسکریپت ساخت آن را آماده نمی‌کرد.
2. Setup سورس ادعا می‌کرد مدل OCR در نخستین شروع برنامه دریافت می‌شود، درحالی‌که Runtime فقط مدل‌های محلی را اعتبارسنجی می‌کند و شبکه را فراخوانی نمی‌کند.
3. دانلود NLLB در وضعیت HTTP 416 می‌توانست همان Range نامعتبر را دوباره درخواست کند؛ همچنین فایل موقت کامل و معتبر پس از قطع فرایند بازیابی نمی‌شد.

پس از اصلاح و افزودن Regression Test، اجرای `compileall` موفق و **262 تست از 262 تست موفق** بود. این نتیجه به معنی تأیید Build یا Runtime ویندوز نیست.

**آمادگی انتشار:** سورس از نظر تست‌های قابل‌اجرا در محیط ممیزی پایدار است، اما برای اعلام Release نهایی هنوز به Build ویندوز، آزمون Native DLL، اجرای OCR/NLLB واقعی، Inno Setup و تست Clean Machine نیاز است. وضعیت فعلی را «آماده برای مرحله اعتبارسنجی Windows» ارزیابی می‌کنم، نه «آماده انتشار نهایی».

## B. دامنه، ورودی و محدودیت‌های منشأ

- ورودی اصلی همین ZIP بود؛ فایل اولیه بدون تغییر نگه داشته شد.
- آرشیو شامل پوشه `.git` نیست. در نتیجه `git status`، شاخه فعال، Commit، Tag، تغییرات Stage/Untracked و تطبیق دقیق این ZIP با HEAD مخزن آنلاین قابل بررسی نبود.
- هیچ Commit، Push، Release یا تغییر از راه دور در GitHub انجام نشد.
- چون آرشیو `.git` ندارد، این گزارش درباره سلامت Working Tree مخزن Git اظهار نظر نمی‌کند.
- محیط اجرای ممیزی Linux x86_64 با Python `3.13.5` بود؛ Build هدف پروژه Windows x64 و CPython `3.11` است.

## C. نقشه معماری استخراج‌شده از سورس

| لایه | فایل/مسیر | نقش قابل مشاهده |
|---|---|---|
| نقطه ورود | `main.py` | شروع برنامه و مسیردهی اجرای اصلی/Worker |
| هماهنگ‌کننده برنامه | `glass_translator/app.py` | `AppController`، چرخه Start/Stop، مدیریت Workerها، زمان‌بندی ترجمه، وضعیت Overlay و خاموش‌سازی |
| تنظیمات | `glass_translator/config.py` | پیش‌فرض‌ها، مهاجرت تنظیمات و ذخیره `settings.json` در مسیر داده کاربر یا حالت Portable |
| OCR و Capture | `glass_translator/ocr/worker.py` | Worker مبتنی بر QThread، ساخت PaddleOCR، دریافت فریم از Capture و بازیابی خطا |
| مدل‌های OCR | `glass_translator/ocr/models.py` | تعیین مسیر و اعتبارسنجی مدل‌های محلی Tiny/Small/Medium؛ Runtime عمداً دانلود شبکه‌ای ندارد |
| صف ترجمه/نمایش | `glass_translator/core/translation_buffer.py` | صف FIFO دیالوگ‌های شناسایی‌شده و صف مستقل نمایش ترجمه |
| مسیریاب ترجمه | `glass_translator/translation/router.py` | انتخاب و فراخوانی موتورهای آنلاین، Google Cloud، LM Studio، Marian و NLLB |
| NLLB Client | `glass_translator/translation/nllb_client.py` | اجرای Worker جداگانه، ارسال درخواست/خواندن پاسخ و مدیریت خاموش‌سازی |
| NLLB Worker | `glass_translator/translation/nllb_worker.py` | پروتکل JSON Lines، گزارش خطا در stderr و self-check |
| دانلود مدل NLLB | `glass_translator/translation/nllb_model.py` | دانلود نسخه پین‌شده، ادامه دانلود و اعتبارسنجی اندازه/SHA-256 |
| آماده‌سازی مدل OCR | `packaging/prepare_ocr_models.py` | دریافت شش Artifact از منابع پین‌شده و ساخت Manifest مبتنی بر هش |
| بسته‌بندی | `packaging/build.py`, `packaging/GlassTranslator.spec` | ساخت محیط Windows، کنترل وابستگی، ساخت دو EXE، Smoke Check، Manifest و ZIP |
| Installer | `packaging/build_installer.bat`, `packaging/installer/GlassTranslator.iss` | نصب اختیاری Onedir و آماده‌سازی پیش‌نیاز VC Runtime |

### چرخه داده به‌صورت خلاصه

Capture فریم را دریافت می‌کند؛ صف فریم محدود است تا Capture در صورت کندشدن OCR متوقف نماند. OCR متن را شناسایی و تثبیت می‌کند؛ دیالوگ‌های معتبر وارد صف FIFO ترجمه می‌شوند. نتیجه ترجمه در صف مستقل نمایش قرار می‌گیرد و همراه مختصات متن اصلی Overlay می‌شود. برای NLLB، درخواست از طریق Process مستقل و JSONL به Worker منتقل می‌شود؛ این جداسازی در سورس و تست‌های قرارداد Worker وجود دارد.

## D. یافته‌ها و اصلاحات

| شناسه | شدت | مسیر | شرح، علت ریشه‌ای و نتیجه |
|---|---|---|---|
| GLT-001 | High | `packaging/installer/GlassTranslator.iss`, `packaging/build_installer.bat` | فایل `vc_redist.x64.exe` در آرشیو وجود نداشت، ولی Inno Setup آن را با `dontcopy` در Installer تعبیه و در مرحله نصب Extract می‌کند. Build Installer روی محیط فاقد فایل متوقف می‌شد. اسکریپت `scripts/prepare_vcredist.ps1` اضافه شد تا نسخه x64 را از URL رسمی Microsoft دریافت، اندازه را کنترل و امضای Authenticode و نام امضاکننده را بررسی کند؛ `build_installer.bat` قبل از ISCC آن را اجرا می‌کند. تست قرارداد اضافه شد. **اجرای واقعی PowerShell و Inno در Windows هنوز انجام نشده است.** |
| GLT-002 | High | `scripts/setup_windows.bat`, `glass_translator/ocr/models.py`, `packaging/prepare_ocr_models.py` | Runtime مدل محلی می‌خواهد و از شبکه دانلود نمی‌کند، اما پیام Setup وعده دانلود در اولین شروع OCR می‌داد. بنابراین نصب سورس تازه بدون مدل‌های محلی با خطای کمبود مدل روبه‌رو می‌شد. Setup اکنون `packaging/prepare_ocr_models.py` را اجرا می‌کند و هر شش جزء مدل Tiny/Small/Medium را پیش از شروع برنامه دریافت و بررسی می‌کند؛ هر جزء شامل سه فایل اصلی مدل است. `PyYAML` نیز به `requirements.txt` اضافه شد، چون اسکریپت آماده‌سازی برای اعتبارسنجی Manifest از YAML استفاده می‌کند. تست قرارداد اضافه شد. **دریافت واقعی مدل‌ها در Windows در این محیط انجام نشده است.** |
| GLT-003 | Medium | `glass_translator/translation/nllb_model.py` | اگر درخواست Range با HTTP 416 رد می‌شد، فایل `.part` حذف نمی‌شد و همان Offset تکرار می‌شد. همچنین فایل `.part` کامل و دارای اندازه/هش درست پس از توقف فرایند دوباره دانلود می‌شد. اکنون فایل موقت کامل و معتبر به‌صورت اتمیک ارتقا می‌یابد و در HTTP 416 فایل موقت حذف می‌شود تا تلاش بعدی از صفر شروع شود. دو تست Regression اضافه شد و موفق بودند. |
| GLT-004 | Medium | `packaging/requirements-windows.lock.txt`, `packaging/build.py` | فایل Lock مخصوص Windows در ZIP وجود ندارد. سورس آن را پس از نخستین حل موفق وابستگی‌ها روی Windows ایجاد می‌کند؛ مستندات نیز ثبت آن در Git را پس از بازبینی لازم می‌دانند. این فایل از روی Linux یا با حدس تولید نشد. **اقدام لازم:** اولین Build موفق Windows را اجرا، فایل تولیدشده را بازبینی و در Commit بعدی ثبت کنید تا Buildهای بعدی دقیقاً همان نسخه‌ها را نصب کنند. |
| GLT-005 | Medium | `glass_translator/config.py` | مقدار `google_api_key` در `settings.json` به‌صورت متن ساده ذخیره می‌شود. این مورد در بررسی کد تأیید شد. در این اصلاحات تغییری اعمال نشد، چون مهاجرت به DPAPI/Windows Credential Manager بر قرارداد ذخیره‌سازی و ارتقای تنظیمات اثر دارد و باید با مالک پروژه تصمیم‌گیری شود. از ارسال `settings.json` یا لاگ‌های حاوی کلید خودداری شود. |
| GLT-006 | Low | `SECURITY.md`, GitHub repository settings | فایل اولیه مسیر تماس خصوصی مؤثر یا نشانی مشخصی نداشت. متن امنیتی اصلاح شد تا وابستگی به قابلیت Private vulnerability reporting در GitHub شفاف باشد. **فعال بودن این قابلیت از روی سورس قابل اثبات نیست** و مالک باید آن را در تنظیمات مخزن فعال کند یا نشانی امنیتی معتبر اضافه کند. |
| GLT-007 | Informational | `LICENSE`, `README.md` | مجوز مستقل سورس در فایل `LICENSE` تعیین نشده است. README نیز این موضوع را اعلام می‌کند. مجوز MIT/GPL یا هر مجوز دیگری بدون تأیید مالک اضافه نشد. |
| GLT-008 | Informational | `.git/` | ZIP فاقد Git metadata است؛ بنابراین شاخه، Commit، Tag و تغییرات محلی قابل بررسی نبودند. برای بستن این بخش باید ZIP/Clone دقیقاً به Commit موردنظر مخزن متصل و مقایسه شود. |
| GLT-009 | Informational | `.github/workflows/build-windows-release.yml`, `packaging/build_installer.bat` | Workflow انتشار فعلی Portable ZIP را می‌سازد و Artifact می‌کند؛ Installer از مسیر اختیاری و جداگانه Inno Setup ساخته می‌شود. این تفکیک در README حفظ شده است. اگر انتظار انتشار خودکار Installer نیز وجود دارد، باید مرحله نصب Inno و کامپایل Installer در Workflow Windows اضافه شود و مستقل تست گردد. |

## E. فایل‌های تغییرکرده

فهرست نهایی تغییرات در ZIP اصلاح‌شده نیز با محتوای فایل‌ها قابل مقایسه است. تغییرات اصلی:

- `glass_translator/translation/nllb_model.py` — بازیابی `.part` و پاسخ 416.
- `tests/test_nllb_model.py` — تست‌های Regression دانلود.
- `scripts/prepare_vcredist.ps1` — دریافت و بررسی امضای VC Runtime از Microsoft.
- `packaging/build_installer.bat` — اجرای پیش‌نیاز قبل از Inno Setup.
- `scripts/setup_windows.bat` — دریافت و اعتبارسنجی مدل‌های OCR در نصب سورس.
- `requirements.txt` — افزودن PyYAML.
- `tests/test_packaging_contracts.py` — قراردادهای Installer و Setup مدل OCR.
- `README.md`, `README_EN.md`, `docs/README_FA.md`, `docs/START_HERE_FA.md`, `docs/README_BUILD_EXE_FA.md` — هماهنگی روش Setup، نسخه و مسیرها.
- `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/PULL_REQUEST_TEMPLATE.md` — تکمیل قالب‌های گزارش و PR.
- `.github/workflows/build-windows-release.yml` — حذف مسیر Cache وابسته به Lockای که در ZIP اولیه وجود نداشت و فقط پس از Build ایجاد می‌شود.
- `.github/dependabot.yml`, `.github/workflows/codeql.yml` — پیکربندی به‌روزرسانی وابستگی‌ها و تحلیل CodeQL.
- `SECURITY.md` — شفاف‌سازی مسیر گزارش خصوصی و پیش‌نیاز تنظیمات GitHub.
- `docs/releases/RELEASE_NOTES_v0.4.30_FA.md` — یادداشت انتشار فارسی ممیزی.
- `docs/AUDIT_REPORT_FA_0.4.30.md` — همین گزارش.

## F. تست‌ها و اعتبارسنجی

| فرمان/آزمون | محیط | نتیجه | محدودیت |
|---|---|---|---|
| `python -m compileall -q .` | Linux x86_64 / Python 3.13.5 | Pass | Syntax را بررسی می‌کند؛ Import/Runtime ویندوز را تأیید نمی‌کند. |
| `python -m unittest discover -s tests -v` | Linux x86_64 / Python 3.13.5 | **262 Passed / 0 Failed** | تست‌های واحد/قرارداد؛ جایگزین OCR، UI، Native DLL و بازی واقعی نیست. |
| `test_downloader_discards_rejected_range_and_restarts_from_zero` | Unit Test با پاسخ شبیه‌سازی‌شده | Pass | شبکه واقعی Hugging Face تست نشده است. |
| `test_downloader_promotes_complete_valid_partial_file_without_network` | Unit Test با فایل موقت و هش آزمایشی | Pass | رفتار واقعی روی دیسک ویندوز تست نشده است. |
| تست قرارداد Setup OCR | Unit Test بررسی فایل‌ها و مسیرها | Pass | `.bat` و دانلود واقعی مدل روی Windows اجرا نشده‌اند. |
| تست قرارداد Installer VC Runtime | Unit Test بررسی ترتیب اسکریپت/وجود فایل PowerShell | Pass | Authenticode واقعی، elevation و Inno Setup اجرا نشده‌اند. |
| `python packaging/build.py --help` | Linux / Python 3.13.5 | Pass | فرمان Help است؛ Build را اجرا نمی‌کند. |
| `python -m pip check` | محیط سراسری میزبان | Fail، غیرمرتبط با پروژه | محیط میزبان `moviepy 2.2.1` دارد که `Pillow<12` می‌خواهد، ولی Pillow نصب‌شده `12.3.0` است. این تعارض از محیط جهانی است؛ از آن نمی‌توان ناسازگاری فایل‌های Requirements پروژه را نتیجه گرفت. |

## G. Build، Installer و Runtime Windows

| بخش | وضعیت ممیزی |
|---|---|
| PyInstaller Spec | ساختار دو Analysis/Executable و قرارداد Worker بررسی استاتیک شد؛ Build واقعی اجرا نشد. |
| Worker مستقل NLLB | مسیر اجرایی و پروتکل JSONL در سورس/تست‌ها بررسی شد؛ فایل EXE تولیدشده اجرا نشد. |
| CTranslate2 / Tokenizers DLL | نیاز به Runtime ویندوز مشخص است؛ واردسازی Native در Windows تمیز انجام نشد. |
| VC++ Redistributable | دریافت رسمی و Authenticode در PowerShell افزوده شد؛ اجرا در Windows تأیید نشده است. |
| PaddleOCR / PaddleX | پین‌های وابستگی و مسیر مدل‌های محلی بررسی شدند؛ inference واقعی اجرا نشد. |
| مدل‌های PP-OCRv6 | اسکریپت دانلود، revision و هش بررسی استاتیک شد؛ شش جزء مدل (هر جزء دارای سه فایل اصلی؛ در مجموع ۱۸ فایل اصلی به‌علاوه Manifest) واقعاً دانلود و با PaddleOCR بارگذاری نشدند. |
| NLLB Fast 600M / Quality 1.3B | Manifest، روش دریافت و تست‌های قرارداد بررسی شدند؛ وزن‌ها در این نشست دانلود و inference واقعی اجرا نشدند. |
| Portable ZIP | ساختار و تست‌های Manifest/Checksum سورس بررسی شد؛ ZIP واقعی Build ویندوز ساخته نشد. |
| Installer | اسکریپت Inno و وابستگی VC Runtime بررسی استاتیک شدند؛ ISCC نصب/اجرا و Uninstall انجام نشد. |
| Clean Machine | هیچ آزمون Windows تمیز، بدون Python/مدل، آفلاین، Cache خراب، مسیر فارسی یا پس از Restart اجرا نشد. |

## H. استانداردهای مخزن GitHub

| مورد | وضعیت در ZIP / اصلاح |
|---|---|
| README فارسی | موجود؛ روش Setup سورس و لینک نسخه ممیزی‌شده به‌روزرسانی شد. |
| README انگلیسی | موجود؛ Clone واقعی و آماده‌سازی مدل OCR توضیح داده شد. |
| CONTRIBUTING | موجود؛ فرمان‌های توسعه و الزامات PR دارد. |
| SECURITY | موجود؛ اصلاح شد، ولی مسیر خصوصی باید در تنظیمات GitHub فعال شود یا تماس رسمی اضافه شود. |
| LICENSE | موجود نیست؛ نیازمند تصمیم مالک. |
| CODE_OF_CONDUCT | موجود نیست؛ در این مرحله بدون سیاست مورد تأیید مالک ایجاد نشد. |
| Release Notes | یادداشت نسخه انگلیسی موجود؛ یادداشت فارسی ممیزی افزوده شد. |
| Bug Report | قالب موجود/تکمیل شد: نسخه، Windows، نوع نصب، سخت‌افزار، مراحل، انتظار، واقعیت، لاگ و فایل/تصویر. |
| Feature Request | قالب موجود بود. |
| Pull Request | قالب افزوده شد: هدف، علت، فایل‌ها، تست، سازگاری و مستندات. |
| CI Tests | Workflow ویندوز برای Python 3.11، Compile و Unit Test موجود بود. |
| Windows Build Workflow | Workflow ساخت Portable موجود است؛ ساخت Installer خودکار نیست. |
| Dependabot | فایل پیکربندی pip و GitHub Actions افزوده شد؛ فعال‌شدن واقعی باید در مخزن بررسی شود. |
| CodeQL | Workflow تحلیل Python افزوده شد؛ اجرای موفق و بارگذاری گزارش در GitHub هنوز رخ نداده است. |
| Secret Scanning | فقط بررسی ایستای الگوهای رایج در فایل‌های موجود انجام شد و تطابق آشکار پیدا نشد؛ این معادل Secret Scanning کامل GitHub نیست. |
| Branch Protection | تنظیمات سمت GitHub از ZIP قابل بررسی نیست. |

## I. پژوهش وابستگی و منابع رسمی

- مستندات رسمی CTranslate2 می‌گویند Wheelهای Windows x64 پشتیبانی می‌شوند و Visual C++ Runtime در Windows لازم است: [CTranslate2 Installation](https://opennmt.net/CTranslate2/installation.html).
- Microsoft نشانی دائمی x64 Redistributable را `https://aka.ms/vc14/vc_redist.x64.exe` معرفی می‌کند: [Latest Supported Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- مستندات PaddleOCR 3.x حداقل PaddlePaddle 3.0 را برای اجرای PaddlePaddle لازم می‌دانند و نمونه نصب CPU با `paddlepaddle==3.2.0` ارائه می‌کنند: [PaddleOCR Quick Start](https://www.paddleocr.ai/main/en/quick_start.html) و [PaddlePaddle Installation](https://www.paddleocr.ai/latest/en/version3.x/paddlepaddle_installation.html).
- مستندات رسمی PaddleOCR نسخه 3.8.0 را در بخش به‌روزرسانی‌ها ثبت کرده‌اند: [PaddleOCR Updates](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/update/update.en.md). ردیف کامل ماتریس سازگاری PaddleX برای 3.8.0 از صفحات بررسی‌شده به دست نیامد؛ به همین دلیل سازگاری دقیق PaddleOCR/PaddleX 3.8.0 در این گزارش به‌عنوان اجرای عملی تأییدشده اعلام نمی‌شود.

## J. اقدامات لازم پیش از Release

1. اجرای `scripts\setup_windows.bat` روی Windows 10/11 x64 و تأیید دریافت شش جزء مدل OCR (۱۸ فایل اصلی مدل به‌علاوه Manifest) و راه‌اندازی UI.
2. اجرای `packaging\build_windows.bat` در Windows 11 / CPython 3.11 x64؛ بازبینی و Commit کردن `packaging\requirements-windows.lock.txt` تولیدشده.
3. اجرای Smoke Test واقعی دو EXE؛ بررسی Load DLLهای CTranslate2، Tokenizers، Paddle و Qt.
4. تست هر دو مدل NLLB (Fast و Quality) در Process بسته‌بندی‌شده و کنترل ترجمه واقعی English→Persian.
5. ساخت Installer با Inno Setup؛ بررسی دانلود/امضای VC Runtime، نصب با و بدون Runtime از قبل نصب‌شده، اجرای برنامه، Uninstall و Restart.
6. آزمون Clean Machine شامل اینترنت/بدون اینترنت، Cache ناقص، مجوز محدود، مسیر دارای فاصله و حروف فارسی و اجرای Portable از مسیر قابل‌نوشتن.
7. فعال‌کردن Private vulnerability reporting یا ثبت نشانی امنیتی؛ تصمیم‌گیری درباره مجوز سورس و سیاست CODE_OF_CONDUCT.
8. تطبیق این آرشیو با Commit واقعی مخزن GitHub و اجرای Workflowهای Tests، Build و CodeQL در همان Commit.

**نتیجه نهایی:** اصلاحات سورس و Regression Tests این بسته موفق‌اند؛ اما نسخه 0.4.30 در این مرحله هنوز Release-validated برای Windows محسوب نمی‌شود.
