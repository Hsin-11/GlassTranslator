# Third-party notices

This file records known third-party software and model notices for the Glass Translator distribution. The release builder also records the exact resolved Python distributions in `BUILD_ENVIRONMENT.lock.txt`. Before public redistribution, review the licenses and notice requirements of all bundled binary wheels and transitive dependencies.

## WindowTranslator

This project adapts the general design of a separate transparent, non-activating, click-through translation overlay and target-window tracking inspired by **WindowTranslator** by Freeesia. The relevant behavior has been reimplemented in Python/PySide6; no WindowTranslator source file has been copied verbatim into this project.

Project: https://github.com/Freeesia/WindowTranslator  
License: MIT  
Copyright (c) 2023 Freeesia

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## WGCapture Python package

Optional dependency: `wgcapture==0.2.0` from https://pypi.org/project/wgcapture/ and https://github.com/spartan3661/WGCapture . It provides Python access to Windows.Graphics.Capture for per-window image acquisition. MSS remains the fallback if it is unavailable.  
License: MIT  
Copyright © 2025 Zongyu Carnes.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## CTranslate2

Runtime dependency for the full Windows release: `ctranslate2==4.9.3` from https://github.com/OpenNMT/CTranslate2 and https://pypi.org/project/ctranslate2/ . The CTranslate2 library is MIT-licensed. See upstream for the full license text and notices. This library license does not override the separate license terms of any model weights used with it.

Copyright (c) 2020 OpenNMT

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## NLLB-200 model weights

NLLB-200 Distilled 600M and Quality 1.3B CTranslate2 INT8 weights are downloaded separately from the pinned Hugging Face repositories/revisions defined by the project. The upstream model family is from Meta AI.

- License: CC-BY-NC-4.0 (Attribution-NonCommercial 4.0 International).
- The license forbids commercial use of these model weights.
- Model weights are not bundled in the source archive or standard executable package.
- Users are responsible for complying with attribution and non-commercial license terms.

## LingoLay project inspiration (no source code copied)

Project reference: https://github.com/keremss7/lingolay . LingoLay is licensed under GPL-3.0. Glass Translator does not include or copy LingoLay source files. Only high-level, independently implemented packaging and distribution ideas informed the release design. LingoLay is not a runtime dependency of Glass Translator.

## Application project license

The source package does not declare a project-level `LICENSE` file. No license has been invented or added as part of this packaging work. The project owner must choose and add the application license before public redistribution of the source under explicit terms.
