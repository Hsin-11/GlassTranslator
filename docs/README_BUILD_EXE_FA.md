# ساخت EXE برای Glass Translator 0.4.29

## پیش‌نیازها

- Windows 10/11 x64
- Python 3.11 x64 و Python Launcher
- اتصال اینترنت برای نصب بسته‌ها و دریافت مدل‌ها

## ساخت

1. تمام سورس را در یک پوشه استخراج کن.
2. `scripts\build_windows_exe.bat` را اجرا کن.
3. اسکریپت محیط مجازی `.venv` می‌سازد و PaddlePaddle CPU، وابستگی‌های اصلی و PyInstaller را نصب می‌کند.
4. نصب WGCapture اختیاری است؛ اگر نصب نشود، MSS fallback استفاده می‌شود.
5. نصب CTranslate2 از `requirements-nllb.txt` نیز امتحان می‌شود. اگر نصب موفق باشد، Runtime موتور NLLB در خروجی PyInstaller جمع‌آوری می‌شود؛ اگر نشود، نسخه بدون موتور NLLB ساخته می‌شود.
6. تست‌های خودکار اجرا می‌شوند و PyInstaller خروجی onedir را در `dist\GlassTranslator` می‌سازد.
7. در پایان یک ZIP قابل‌انتقال ایجاد می‌شود.

## وزن مدل‌ها

- وزن‌های PP-OCRv6 در اولین اجرای OCR دریافت می‌شوند.
- وزن‌های Marian در اولین استفاده یا با `scripts\download_offline_model.bat` دریافت می‌شوند.
- وزن‌های NLLB داخل EXE نیستند؛ از تنظیمات برنامه با امکان ادامه دانلود و اعتبارسنجی SHA-256 دریافت می‌شوند. حجم دانلود حدود ۶۳۰ مگابایت برای Fast و ۱٫۴ گیگابایت برای Quality 1.3B است.
- وزن‌های NLLB Fast و Quality تحت مجوز CC-BY-NC-4.0 هستند و فقط برای استفاده غیرتجاری مجازند.

## نیازمندی NLLB روی ویندوز

CTranslate2 برای Python 3.11 x64 نصب می‌شود. در زمان اجرا، NLLB در یک فرایند جدا از برنامه اصلی اجرا می‌شود تا Runtime بومی PaddleOCR و CTranslate2 در یک فرایند بارگذاری نشوند. گزارش فنی پردازش NLLB در `logs\nllb_worker.log` ذخیره می‌شود. اگر خطای DLL همچنان در پردازش مستقل رخ داد، Microsoft Visual C++ 2015–2022 Redistributable نسخه x64 را نصب کن و فایل گزارش را برای بررسی نگه دار. در نسخه‌ای که بدون CTranslate2 ساخته شود، گزینه NLLB در دسترس نخواهد بود؛ سایر موتورهای ترجمه کار می‌کنند.

## نکته‌های Capture و Overlay

- Backend اختیاری WGCapture از Windows.Graphics.Capture برای دریافت فریم پنجره بازی استفاده می‌کند؛ MSS جایگزین است.
- پنجره ترجمه click-through و بدون فوکوس است و کادر تیره را در محل متن اصلی نمایش می‌دهد.
- بعضی بازی‌های DRM/محافظت‌شده و Fullscreen Exclusive ممکن است Capture یا Overlay را محدود کنند.

## تست

```bat
scripts\test_windows.bat
```

ساخت موفق در PyInstaller به‌تنهایی جای تست واقعی روی ویندوز و بازی هدف را نمی‌گیرد. CPU، WGC، کلیک‌پذیری بازی، Overlay و موتورهای ترجمه را پس از ساخت آزمایش کن.
