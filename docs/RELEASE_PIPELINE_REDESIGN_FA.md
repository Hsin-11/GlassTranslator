# گزارش بازطراحی Build و Packaging در Glass Translator

## محدوده تغییرات

این بازطراحی روی سورس `GlassTranslator-main-fixed(1).zip` انجام شده است. رابط گرافیکی، تنظیمات، مسیرهای ترجمه و Worker مستقل NLLB عمداً بازنویسی نشده‌اند؛ تغییرات روی آماده‌سازی مدل OCR، Runtime و انتشار متمرکز است.

## تغییرات پیاده‌سازی‌شده

### ۱. مدل‌های محلی PP-OCRv6

- ماژول `glass_translator/ocr/models.py` مسیر محلی مدل‌ها را در حالت سورس و PyInstaller مشخص می‌کند.
- پروفایل‌های برنامه به شکل زیر نگاشت می‌شوند: `fast → tiny`، `balanced → small` و `accurate → medium`.
- هر پروفایل دو مجموعه مدل مستقل Detector و Recognizer دارد؛ در نتیجه بسته به شش جزء مدل نیاز دارد.
- وجود `inference.json`، `inference.pdiparams` و `inference.yml` کنترل می‌شود.
- `model_manifest.json` برای هر فایل SHA-256 ثبت می‌کند و پیش از بسته‌بندی و پس از کپی به Staging دوباره بررسی می‌شود.
- در اجرای برنامه، مسیرهای `text_detection_model_dir` و `text_recognition_model_dir` به PaddleOCR داده می‌شوند. اگر مدل محلی موجود یا سالم نباشد، برنامه با خطای روشن متوقف می‌شود؛ دانلود خودکار و fallback شبکه‌ای مجاز نیست.

### ۲. دریافت و اعتبارسنجی مدل‌ها

اسکریپت `packaging/prepare_ocr_models.py` شش مخزن رسمی PaddlePaddle روی Hugging Face را در Commit SHAهای کامل و ثابت‌شده دریافت می‌کند. این اسکریپت:

- پیش از دریافت، API مخزن و لینک هر فایل را بررسی می‌کند.
- Revision درخواستی را با شناسه Commit برگشتی تطبیق می‌دهد.
- اندازه فایل دریافتی را با Metadata مخزن مقایسه می‌کند.
- فایل‌های پیکربندی غیرخالی را مستقل از حداقل اندازه وزن‌ها اعتبارسنجی می‌کند؛ `inference.yml` رسمی Tiny Detector فقط ۸۸۳ بایت است و با parser واقعی YAML و `Global.model_name` کنترل می‌شود.
- در صورت موجود بودن، LFS SHA-256 یا Git blob hash را بررسی می‌کند.
- فایل را ابتدا در فایل موقت `.part` می‌نویسد و تنها پس از دریافت کامل و اعتبارسنجی به نام نهایی منتقل می‌کند.
- پیش‌بررسی HEAD را بدون دنبال‌کردن Redirect انجام می‌دهد؛ بنابراین به Timeout یک CDN در مرحله HEAD وابسته نیست. GET واقعی Redirect را دنبال کرده و وضعیت CDN را تأیید می‌کند.
- دانلود وزن‌ها از Timeout اتصال/خواندن ۳۰/۶۰۰ ثانیه، حداکثر پنج تلاش و Backoff افزایشی استفاده می‌کند.
- در قطع ارتباط، بخش دریافت‌شده در فایل `.part` حفظ و با HTTP Range ادامه داده می‌شود؛ در Build بعدی نیز فایل‌های کامل فقط پس از تطبیق اندازه و Hash با Metadata همان Revision مجدداً استفاده می‌شوند.
- Cache ناقص هرگز Manifest معتبر ندارد؛ Manifest تنها پس از تکمیل و اعتبارسنجی هر شش مدل نوشته می‌شود. در نتیجه Build با فایل ناقص متوقف می‌ماند اما داده سالم قبلی برای ادامه دانلود حفظ می‌شود.

مخزن‌های استفاده‌شده:

| سطح | Detector | Recognizer |
|---|---|---|
| Tiny | `PaddlePaddle/PP-OCRv6_tiny_det` | `PaddlePaddle/PP-OCRv6_tiny_rec` |
| Small | `PaddlePaddle/PP-OCRv6_small_det` | `PaddlePaddle/PP-OCRv6_small_rec` |
| Medium | `PaddlePaddle/PP-OCRv6_medium_det` | `PaddlePaddle/PP-OCRv6_medium_rec` |

مدل‌ها در زمان ساخت به `build/ocr-models` Cache می‌شوند و Spec آن‌ها را در `GlassTranslator/_internal/models/ocr` قرار می‌دهد. فایل وزن مدل عمداً در سورس Git نگهداری نمی‌شود؛ Build ویندوزی آن‌ها را از Commitهای ثابت‌شده دریافت می‌کند.

### ۳. PyInstaller و DLLها

- فایل `packaging/GlassTranslator.spec` وجود Manifest مدل را ورودی اجباری Build می‌داند.
- کل درخت مدل‌ها به‌عنوان Data داخل `_internal/models/ocr` جمع‌آوری می‌شود.
- `PySide6` به جمع‌آوری‌های اجباری اضافه شده است.
- برای Qt، Paddle، OpenCV، ONNX Runtime، CTranslate2 و Shapely جمع‌آوری DLLهای پویا نیز انجام می‌شود.
- Metadata توزیع‌های موردنیاز PaddleX OCR Core به‌صورت اجباری کپی می‌شود.
- `glass_translator.ocr.models` در Hidden Imports ثبت شده است.
- ساختار Onedir و Worker جداگانه NLLB حفظ شده؛ تنها فایل EXE برای توزیع کافی نیست و پوشه `_internal` باید همراه برنامه باشد.

### ۴. محیط وابستگی و Build قابل تکرار

- `packaging/build_windows.bat` به‌صورت پیش‌فرض `.venv-build` قبلی را حذف و محیط CPython 3.11 x64 تازه می‌سازد. گزینه `--reuse-env` فقط برای عیب‌یابی آگاهانه است.
- نصب مجدد وابستگی‌ها از `--upgrade` استفاده نمی‌کند.
- پس از اولین حل موفق وابستگی‌ها، `packaging/requirements-windows.lock.txt` با نسخه دقیق پکیج‌های نصب‌شده تولید می‌شود. این فایل باید بازبینی و در Git ثبت شود تا Buildهای بعدی همان مجموعه نسخه‌ها را نصب کنند.
- در Buildهای بعدی، قفل ثبت‌شده استفاده می‌شود. به‌روزرسانی عمدی آن با `--refresh-dependency-lock` انجام می‌شود.
- نسخه PaddlePaddle و PyInstaller در پروژه همچنان کنترل و اعتبارسنجی می‌شوند.

**محدودیت مهم:** در ZIP اولیه قفل کامل Windows وجود نداشت. بنابراین نخستین Build قفل را در همان محیط Windows تولید می‌کند؛ تنها پس از ثبت آن در Git می‌توان بازتولید دقیق همان محیط را بین Buildهای بعدی انتظار داشت. قفل Windows از محیط Linux فعلی جعل یا تولید نشده است.

### ۵. آزمون Runtime و Installer

- `glass_translator/build_checks.py` دیگر به Import اکتفا نمی‌کند.
- آزمون OCR مدل محلی را از Manifest بررسی می‌کند، Native dependencies و Metadata OCR Core را بارگذاری می‌کند و هر سه مدل را با تصویر آزمایشی به inference واقعی می‌رساند.
- در طول آزمون OCR اتصال شبکه در سطح Socket مسدود می‌شود؛ هر تلاش برای دریافت آنلاین باید آزمون را Fail کند.
- هر یک از آزمون‌های Base، Qt، OCR و NLLB در فرایند Frozen مستقل اجرا می‌شوند.
- Worker مستقل NLLB نیز با پیام‌های JSONL واقعی Self-check و Shutdown می‌شود.
- Installer تنها در صورت وجود دو EXE، پوشه `_internal`، Manifest مدل OCR و قفل محیط Staging اجازه شروع کامپایل می‌گیرد.
- Inno Setup همان Staging تأییدشده را بدون ساخت مجدد Runtime نصب می‌کند.

## روش Build در Windows

در Windows x64 با CPython 3.11 x64، از مسیر کوتاه مثل `C:\GT\GlassTranslator`:

```bat
packaging\build_windows.bat
```

پس از اولین Build موفق، فایل `packaging\requirements-windows.lock.txt` را بازبینی و به Git اضافه کن. سپس Buildهای بعدی از همان قفل استفاده خواهند کرد.

برای دریافت مجدد و بررسی از ابتدا تمام مدل‌ها:

```bat
packaging\build_windows.bat --refresh-ocr-models
```

برای حل دوباره نسخه وابستگی‌ها و تولید قفل جدید:

```bat
packaging\build_windows.bat --refresh-dependency-lock
```

پس از موفقیت کامل Build و آزمون‌های Frozen، برای ساخت Installer، Inno Setup 6 را نصب و اجرا کن:

```bat
packaging\build_installer.bat
```

## نتایج آزمون در محیط فعلی

| بررسی | نتیجه |
|---|---|
| Compile فایل‌های Python تغییرکرده | موفق |
| Compile نحوی PyInstaller SPEC | موفق |
| مجموعه Unit Tests پروژه در بازطراحی اولیه | ۲۴۰ از ۲۴۰ موفق |
| تست Manifest و SHA-256 مدل‌ها با Fixtureهای محلی | موفق |
| اجرای واقعی دانلود شش مدل از Hugging Face | اجرا نشده؛ دسترسی شبکه از محیط فعلی موجود نبود |
| Build واقعی PyInstaller روی Windows x64 | اجرا نشده؛ محیط فعلی Linux است |
| بارگذاری واقعی DLLهای Windows و OCR inference در EXE | اجرا نشده؛ فقط روی بسته Frozen ویندوزی قابل تأیید است |
| اجرای برنامه در Windows تمیز بدون Python نصب‌شده و بدون اتصال اینترنت | اجرا نشده؛ به VM/Windows واقعی نیاز دارد |
| کامپایل و نصب واقعی Inno Setup | اجرا نشده؛ نیازمند Windows و Inno Setup 6 است |

بنابراین این تحویل شامل سورس اصلاح‌شده و Pipeline آماده آزمون Windows است؛ **به‌معنای تحویل EXE یا Installer ویندوزیِ ساخته و تأییدشده نیست.** گزارش `release/build.log` از اولین اجرای Windows مبنای تشخیص هر خطای واقعی باقی‌مانده خواهد بود.

## منابع رسمی فنی

- مستندات PaddleOCR 3.x برای پارامترهای مسیر محلی مدل: https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/OCR.en.md
- مجموعه رسمی مدل‌های PP-OCRv6: https://huggingface.co/collections/PaddlePaddle/pp-ocrv6


## اصلاح Timeout و ادامه دانلود CDN

پس از مشاهده Timeout در `us.aws.cdn.hf.co`، مشخص شد این میزبان یکی از CDNهای رسمی Hugging Face است، نه نام یک لینک خراب. پیش‌بررسی HEAD اکنون Redirect را دنبال نمی‌کند و فقط مسیر resolve در Hub را بررسی می‌کند؛ GET واقعی دسترس‌پذیری CDN را می‌سنجد. برای دانلود بزرگ نیز Timeout خواندن افزایش یافته، پنج تلاش با Backoff افزایشی تعریف شده و انتقال قطع‌شده با HTTP Range از فایل `.part` ادامه می‌یابد. فایل‌های کاملِ تأییدشده بین اجراهای Build باقی می‌مانند.

آزمون‌های جدید، Timeout مرحله HEAD، پاسخ Redirect، قطع ارتباط در میانه فایل، ادامه دریافت از Offset قبلی و استفاده مجدد از Cache محلی را پوشش می‌دهند.
