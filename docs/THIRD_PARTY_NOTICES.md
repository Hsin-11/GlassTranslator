# Third-party notices

## WindowTranslator

This project adapts the general design of a separate transparent, non-activating, click-through translation overlay and target-window tracking inspired by **WindowTranslator** by Freeesia. The relevant behavior has been reimplemented in Python/PySide6; no WindowTranslator source file has been copied verbatim into this project.

Project: https://github.com/Freeesia/WindowTranslator
License: MIT

Copyright (c) 2023 Freeesia

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## WGCapture Python package

Optional dependency: `wgcapture==0.2.0` from https://pypi.org/project/wgcapture/ and https://github.com/spartan3661/WGCapture . It provides Python access to Windows.Graphics.Capture for per-window image acquisition. It is installed separately from `requirements-wgcapture.txt`; MSS remains the fallback if it is unavailable.
License: MIT
Copyright © 2025 Zongyu Carnes.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

The WGCapture package is not vendored into this source ZIP; this notice is included for the optional PyInstaller distribution when the dependency is installed.

## CTranslate2 (optional NLLB runtime)

Optional runtime dependency: `ctranslate2==4.9.3` from https://github.com/OpenNMT/CTranslate2 and https://pypi.org/project/ctranslate2/ . It is installed only when the user requests the optional NLLB offline engine or when a distributable is built with that runtime present.
License: MIT. See the upstream CTranslate2 repository for the full license text and notices.

## NLLB-200 Distilled 600M model weights (optional download)

The optional NLLB-200 Distilled 600M CTranslate2 INT8 model is downloaded separately from the pinned Hugging Face repository/revision defined in `nllb_model.py`:

- Repository: https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8
- Upstream model family: https://huggingface.co/facebook/nllb-200-distilled-600M
- License: CC-BY-NC-4.0 (Attribution-NonCommercial 4.0 International).

These weights are for non-commercial use only. The model is not bundled with the source archive. The downloader verifies the pinned file sizes and SHA-256 hashes for the large/model-critical files before marking the model installed. Users are responsible for complying with the model's attribution and non-commercial license terms.

## LingoLay project inspiration (no source code copied)

Project reference: https://github.com/keremss7/lingolay . LingoLay is licensed under GPL-3.0. Glass Translator does not include or copy LingoLay source files. Only high-level, independently implemented ideas such as a separate offline model downloader, resumable downloads, integrity verification, and selectable model profiles informed the design. LingoLay is not a runtime dependency of Glass Translator.

CTranslate2 MIT License notice:

Copyright (c) 2020 OpenNMT

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## NLLB-200 model attribution and license reference

Model family authors: Meta AI. Converted CTranslate2 checkpoint repository: JustFrederik. The model weights are distributed under the Creative Commons Attribution-NonCommercial 4.0 International license: https://creativecommons.org/licenses/by-nc/4.0/ . Required attribution information is available from the model cards at the two repository links above. The license forbids use for commercial purposes. The model is downloaded by the user at runtime and is not included in this source archive.


## NLLB-200 Quality 1.3B

- Model source: `JustFrederik/nllb-200-1.3B-ct2-int8`, converted from `facebook/nllb-200-1.3B` to CTranslate2 INT8.
- License: CC-BY-NC-4.0. Non-commercial use only.
- Pinned revision: `130b0414988a40bcd8cbd88404c6dac72d6fcaef`.
