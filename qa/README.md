# 离线验证与合成材料

`samples/` 的三份材料不是实际证件，只用于演示。已随包提供，不需生成。加密保护验证使用 `edge_cases/` 中的合成文件，不要用真实证件做测试。

- 普通启动与自检：从包根执行 `python start.py --check`。
- HTTP、PDF、照片和不可达预算：从包根执行 `python qa/verify.py`，需要本机已有 Poppler、Tesseract 英文数据和 NumPy。结果在未跟踪的 `qa/results/` 下。
- 浏览器实际下载：`python qa/verify_browser.py <临时证据目录>`，额外需要 Python Playwright 与 Chromium；可设 `BUDGET_CHROMIUM` 指定本机 Chromium。
- `make_samples.py` 为开发用样例生成器，使用 Pillow、ReportLab、NumPy、PyMuPDF 和脚本指定的本地字体。不会下载外部材料。
