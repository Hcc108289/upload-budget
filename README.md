# 上传材料体积检查器 · Upload Budget

**报名网站说“文件太大”，到底该压哪一份？** 填好单份和整批上限，工具会找出超限项。能保留的就保留；必要时才生成压缩副本，不覆盖原件，也不把材料发到网上。

## 试一次

1. 完整解压 v0.1.1 源码 ZIP。在 Windows 双击 `Start.cmd`，或按下方命令启动。先别关终端。
2. 上限填 **单份 2 MB、整批 3 MB**，从 [qa/samples](qa/samples) 把三份合成材料一起拖进去。
3. 点「尝试压到限制内」，再点「下载全部材料 ZIP」。打开副本检查证书第 2 页的小字和印章。

实测 **5,529,826 → 1,907,660 字节**。仅压缩证书第 2 页；简历和示例照片逐字节不变。证书第 1 页的文字仍可选择和复制。

## 安装与运行

需要 Python 3.11+。Windows 的 `Start.cmd` 会检查本机 Python；如缺少依赖，只在输入 Y 后联网下载，安装在解压目录的 `.upload-env`，不改系统 Python。Windows 的 `Check.cmd` 只用合成材料自检，不安装依赖。命令行启动：

```sh
python -m pip install -r requirements.txt
python start.py --check
python start.py
```

浏览器未自动打开时，复制终端显示的本机地址。退出时在终端按 Ctrl+C；只关网页不会停止服务。压缩和下载可离线，PDF 预览需本机 Poppler 或另装 `pypdfium2`，没有预览也可下载检查。

| 环境 | v0.1.1 验证范围 |
| --- | --- |
| Linux / Chromium | 实际解压、启动、浏览器选件、精确字节边界、单件与 ZIP 下载、对照图和文本核验 |
| Windows | 提供双击启动和自检入口；本版 Windows 真机暂未复验 |
| macOS / 其他浏览器 | 未测试 |

## 使用范围

- PDF、JPG、PNG、WebP；PDF 不强行改写签名、密码或表单文件。守住大小不等于通过网站其他审核。压不下去时不输出虚假的达标副本。
- **1 MB = 1,000,000 字节**，刚好等于上限算达标。合计不含 ZIP 包装；如果网站收的是 ZIP，请另看压缩包本身的大小。
- 最多 16 份、单份 32 MiB、整批 80 MiB。程序只监听本机回环地址，异常退出可能留下临时副本；原件元数据不会自动清除。

测试：`python -m unittest discover -s budget_tests`、`python -m unittest discover -s pdf_tests`。端到端验证脚本与样例生成器见 [qa](qa/)。项目原创内容使用 [MIT](LICENSE)，外部依赖见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
