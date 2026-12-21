# اصلاحات زنجیره Build و Installer

این یادداشت تغییرات اعمال‌شده روی سورس را ثبت می‌کند.

## تغییرات

- خطای `collect_all()` برای هر وابستگی اجباری در `GlassTranslator.spec` اکنون با نام پکیج گزارش می‌شود؛ بنابراین خطای جمع‌آوری در گزارش PyInstaller مبهم نمی‌ماند.
- خطاهای Metadata اجباری Paddle/PaddleX/PaddleOCR و OCR-core با نام Distribution گزارش می‌شوند. شکست Metadata وابستگی‌های اختیاری به‌صورت Warning ثبت می‌شود.
- شکست Collection مربوط به WGCapture دیگر به‌تنهایی Spec را متوقف نمی‌کند. چون WGCapture اختیاری است، تست Frozen مربوط به Capture در `build.py` تصمیم می‌گیرد که بسته با WGCapture معتبر است یا باید مسیر بازسازی MSS-only اجرا شود. در حالت `--require-wgcapture` شکست تست همچنان Build را متوقف می‌کند.
- `BUILD_ENVIRONMENT.lock.txt` از فهرست Excludes در Inno Setup خارج شده و همراه Installer نصب می‌شود.
- `build_installer.bat` قبل از اجرای Inno Setup وجود فایل Lock را نیز بررسی می‌کند.
- خطاهای اجرای Worker مستقل NLLB اکنون Exit code، Stdout و Stderr را در گزارش Build نمایش می‌دهند.
- تست‌های قراردادی برای این رفتارها اضافه شده‌اند.

## مواردی که عمداً تغییر نکردند

- `MERGE`, `EXE` و `COLLECT` در Spec بازنویسی نشده‌اند؛ بدون گزارش Build واقعی ویندوز، تغییر این ساختار ریسک غیرضروری دارد.
- آزمون NLLB در `build_checks.py` و حلقه چهارگانه Runtime در `build.py` حفظ شده‌اند؛ هر Mode در پردازش مستقل اجرا می‌شود.
- نسخه‌های بازه‌ای `requirements.txt` به نسخه‌های دقیق حدسی تبدیل نشده‌اند. فایل `BUILD_ENVIRONMENT.lock.txt` خروجی، Snapshot محیط واقعاً نصب‌شده است و در وضعیت فعلی ورودی نصب مجدد نیست. برای ساخت Lock ورودی قابل‌تکرار، ابتدا باید یک Build سالم روی Windows x64 / CPython 3.11 تأیید و نسخه‌های حل‌شده همان محیط تثبیت شوند.

## اعتبارسنجی انجام‌شده

- `python -m compileall -q glass_translator main.py packaging tests`
- `python -m unittest discover -s tests -q`
- نتیجه: 234 تست موفق.

## اعتبارسنجی انجام‌نشده

این محیط Linux است؛ بنابراین PyInstaller Windows، DLLهای Windows، اجرای EXE نهایی و کامپایل Inno Setup در اینجا اجرا نشده‌اند. موفقیت این تست‌های سورس به‌معنای تأیید Build واقعی ویندوز نیست. پس از اجرای `packaging\build_windows.bat` روی Windows x64، باید `release\build.log` و خروجی‌های `dist\GlassTranslator` بررسی شوند.
