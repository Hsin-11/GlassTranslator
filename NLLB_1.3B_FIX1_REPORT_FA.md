# گزارش اصلاح هدفمند NLLB 1.3B — Fix 1

نسخه پایه: GlassTranslator 0.4.30  
دامنه تغییر: فقط اعتبارسنجی فایل‌های مدل Quality 1.3B و تشخیص مرحله خطای NLLB.

## تغییرات

### 1. اعتبارسنجی SHA-256 مدل Quality

در `glass_translator/translation/nllb_model.py` برای فایل‌های زیر Hash مرجع ثبت شد:

- `model.bin`: `45f1c00ec0c4ffc7f0342e0b49524424674f28b1acdb5d5ff098f9af10498e6e`
- `tokenizer.json`: `e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665`

در نتیجه، فایل Quality فقط با حجم ظاهراً صحیح به‌عنوان مدل معتبر پذیرفته نمی‌شود. بررسی Hash برای Quality با Cache مبتنی بر مسیر، اندازه و زمان تغییر فایل انجام می‌شود تا فایل 1.3 گیگابایتی در هر بار Refresh مجدداً Hash نشود.

مدل Fast 600M از نظر سیاست بررسی Hash در زمان `model_is_installed` تغییر نکرده است.

### 2. تفکیک خطاهای بارگذاری و ترجمه

در `glass_translator/translation/nllb.py` مدیریت خطا به مراحل مستقل تقسیم شد:

- `[NLLB_CT2_IMPORT]`: Import کتابخانه CTranslate2
- `[NLLB_TOKENIZERS_IMPORT]`: Import کتابخانه Tokenizers
- `[NLLB_TOKENIZER_LOAD]`: خواندن و ساخت Tokenizer از `tokenizer.json`
- `[NLLB_CT2_MODEL_LOAD]`: بارگذاری وزن‌ها و ساخت `ctranslate2.Translator`
- `[NLLB_INFERENCE]`: اجرای ترجمه با مدل بارگذاری‌شده

متن خطا اکنون نوع Exception و مسیر مدل/Tokenizer را نیز نشان می‌دهد. در خطاهایی که متن آن‌ها به کمبود حافظه اشاره کند، راهنمای احتمالی RAM/Virtual Memory افزوده می‌شود.

### 3. مواردی که عمداً تغییر نکردند

- منطق مدل Fast 600M و پارامترهای آن
- `beam_size`، `max_decoding_length` و تعداد Threadها
- معماری Worker مستقل و پروتکل JSONL
- هسته OCR و پروفایل‌های Tiny/Small/Medium
- Build pipeline و Inno Setup

## تست‌های اجراشده

محیط آزمون این بسته: Linux، Python 3.13.5؛ بدون نصب `ctranslate2` و `tokenizers` واقعی و بدون فایل وزن مدل‌ها.

- تست‌های NLLB و Worker پیش از اصلاح: 22 مورد موفق
- کل مجموعه تست پس از اصلاح: **258 passed, 4 subtests passed**
- `compileall` برای سورس و تست‌ها: موفق

تست‌های جدید، خطای Tokenizer، خطای ساخت Translator و خطای Inference را با Doubleهای آزمایشی به‌صورت مستقل بررسی می‌کنند. این تست‌ها تست اجرای واقعی مدل نیستند.

## محدودیت و گام تأیید روی Windows

این Fix علت ریشه‌ای شکست قبلی را هنوز اثبات نمی‌کند؛ چون فایل مدل دانلودشده از Windows Sandbox و `nllb_worker.log` در اختیار نبود و اجرای Windows/CTranslate2 واقعی در این محیط ممکن نیست.

گام بعدی: این سورس را در محیط Windows با همان روش Build موفق قبلی Build کنید، سپس مدل Quality 1.3B را انتخاب و یک متن کوتاه را ترجمه کنید. اگر شکست تکرار شد، فایل زیر را از File Explorer باز کرده و ارسال کنید:

`%APPDATA%\GlassTranslator\logs\nllb_worker.log`

در صورت سالم بودن فایل‌های موجود، اعتبارسنجی Hash از دانلود مجدد جلوگیری می‌کند. در صورت مغایرت Hash، مدل به‌عنوان نصب معتبر پذیرفته نمی‌شود و دریافت مجدد فایل ناسالم لازم خواهد بود.

**وضعیت نهایی:** اصلاحات تشخیصی و اعتبارسنجی انجام و تست‌های خودکار موفق شده‌اند؛ اجرای واقعی NLLB 1.3B روی Windows هنوز تأیید نشده است.
