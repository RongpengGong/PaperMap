# PaperMap

**本地文献库、PDF 阅读器和研究写作工具，适用于 macOS 和 Windows。** 在 PaperMap 里，你可以从一篇新论文开始，把值得引用的原句和图表留在研究问题下。几个月后写稿，仍能从一句话回到当时读过的那一页。

**下载桌面版**　[Mac · Apple Silicon](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-macOS-AppleSilicon.zip) · [Mac · Intel](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-macOS-Intel.zip) · [Windows](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-Windows.zip)

[English](README.en.md) · [使用指南](docs/USAGE.md) · [版本更新](https://github.com/RongpengGong/PaperMap/releases) · [报告问题](https://github.com/RongpengGong/PaperMap/issues)

![PaperMap 桌面阅读器。左侧是 Scanpy 论文的 PDF，右侧是包含结论、研究问题和方法的中文卡片。](docs/assets/screenshots/reader-zh.jpg)

*读方法论文时，把 PDF 和卡片并排打开。想追问某个结论，可以选中原文问 AI；值得在稿件中引用的段落，可以连同页码保存为证据。*

## 找到值得读的论文

- **把已有文献带进来。** 拖入 PDF，监听下载目录或 Zotero 的 `storage` 文件夹，也可以粘贴 DOI、PMID、PMCID、arXiv 编号或一段参考文献，或导入 BibTeX、RIS。PaperMap 识别重复文献，寻找开放获取全文。暂时拿不到 PDF 的论文也能先收录，之后再补文件。
- **看懂一篇新论文为什么出现在这里。** 新文献追踪覆盖 OpenAlex、PubMed、bioRxiv 和 medRxiv。每张卡说明它引用了哪篇库内论文、命中了哪个研究缺口或关注项。**推荐分**用于排序；启用 AI 视角后，还会显示独立的 **0–10 分 AI 评分**和理由。换个研究问题，同一篇论文值得读的原因也会不同。
- **先试读，再收进正式库。** 在「试读区」读 PDF、记笔记、做标注，决定收录时一起带进正式文献库。积累了许多候选时，可按当前视角预览低于门槛的论文，再确认移入「不感兴趣」。

## 读原文、看图，留下能找回的证据

| 阅读时遇到的问题 | 在 PaperMap 里怎么做 |
| --- | --- |
| 这篇到底研究了什么？ | 论文卡片把研究问题、设计、样本、方法、发现和局限放在同一页。可以编辑卡片、查看历史版本，或用阅读技能另做一次精读。 |
| 这段英文或这张图怎么理解？ | 原文和译文逐段对照，全文翻译中断后可续跑。可划词翻译、就选区或图片问 AI，并沿回答里的页码回查。在 macOS 上，扫描 PDF 可用本机 OCR 辅助阅读。 |
| 这句话能不能支撑我的判断？ | 把原句或图表区域摘到研究问题下，标记「支持」「相反」或「待核对」。并排比较多篇论文的样本、方法和局限；预印本更新为正式版后，还能核对旧摘录的位置。 |
| 我记得有张图，但想不起出自哪篇？ | 在图片库按图型、图注、学科或分组筛选。打开图片即可回到原文，必要时跨页重新框选。收藏时写下想借鉴的细节，再导出参考图板。 |
| 几篇论文是不是用了同一批数据？ | 按 GEO、SRA 等数据登录号查看相关论文，区分研究产生与复用的数据，再回原文核实队列是否重叠。资源表可导出 CSV。 |

![Scanpy 图 1 的图片详情。原图旁显示图注、图型标签、收藏、重新框选和返回原文的入口。](docs/assets/screenshots/figures-zh.jpg)

*论文截图和图 1 来自 Wolf、Angerer 与 Theis 的 [Scanpy 论文](https://doi.org/10.1186/s13059-017-1382-0)（2018，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)）。截图使用独立示例库，右侧论文卡片为演示整理。*

## 让多篇论文回答同一个问题

**从单篇到学科。** 每篇论文可以同时属于多个方法和主题。知识地图连接学科、论文、研究问题和库内引用；学科页汇集代表文献、常用工具、方法进展和相互矛盾的发现。你可以独立创建学习手册，标记 Markdown 段落，合并学科或手册，也能撤销合并。

**从证据到下一步。** 先记下一个缺口，例如「这一结果有没有在独立队列复现？」。新论文到来时，可以对照旧证据，查看它改变了哪项判断，再决定是否采纳更新。按项目查看日、周、月回顾，可把未决问题、阅读积压和本周摘录整理成组会大纲。

**按项目查找。** 一个课题可以关联研究问题、分组、学科、单篇论文和跨论文的随笔。同一篇论文可以服务于多个项目；全库问答和智能体小队也可以把范围限定在其中一个项目。

<details>
<summary>查看示例库的知识地图</summary>

![知识地图中，紫色研究问题「如何处理单细胞数据中的零计数？」连到单细胞转录组学科，灰色论文节点连到各自的方法学。](docs/assets/screenshots/map-zh.jpg)

</details>

## 写稿时逐句核对引用

在「写作」里选定一组论文，按主题生成带出处的段落，缺失的证据单独列出。已有稿件也能从这里接上：将 Word 文档交给「引用核对」，PaperMap 会把稿件中的句子与库内被引论文匹配，列出支持、部分支持、未找到依据或相反的结果。点原句和页码回到 PDF，自己决定保留表述、缩小结论还是换一篇引用。

写作结果可导出为 Word 或 Markdown，参考文献可导出 BibTeX 或 RIS。

## AI 小队、会议室与工作台

| 什么时候用 | 可以交给它什么 |
| --- | --- |
| **智能体小队** · 需要一份有出处的交付物 | 指定课题综述、证据核对、新文献分诊或单篇深读。队长拆任务，成员检索和精读，质疑员检查结论。你可以给不同角色选模型、设置预算、查看进度，再决定采纳哪些提议。 |
| **会议室** · 需要来回讨论 | 为组会或文献 Seminar 选论文、学科、手册等材料，会前与队长商量名单和分工。讨论中可点名、单独交办或开子会议，让结论逐级汇总。下次打开同一场记录，可以继续讨论和修改总结。 |
| **工作台（预览）** · 需要处理项目文件 | 选择本机项目文件夹，让另行安装的外部 AI 引擎读取、分析或修改文件，同时只读查询文献库。每轮提问前创建快照，可以按文件或按整轮撤销。 |

![会议室提供周常复盘、课题组会、文献 Seminar、实验设计讨论、论文写作会和自由讨论。](docs/assets/screenshots/rooms-zh.jpg)

## 安装后先试一篇

1. **安装。** Mac 退出旧版，解压后将 `PaperMap.app` 移入「应用程序」，更新时选择替换。Windows 解压整个 ZIP，在文件夹中运行 `PaperMap.exe`，桌面窗口需要 Edge WebView2。[安装说明](docs/USAGE.md#安装)
2. **打开一篇论文。** 拖入自己的 PDF；想先看看效果，可点「导入示例论文」，把六篇开放获取论文加入单独分组。
3. **试用 AI 阅读。** 在「设置 → AI 服务 → 模型与账号」连接支持的订阅或 API，测试连接后打开论文卡片。读一段原文，再选中它提问，或保存第一条证据笔记。界面支持简中、繁中、英文、德文，卡片等生成内容的语言可单独设置。

**手机和平板配对。** 已有 Android 或鸿蒙配套客户端的用户，可在同一 Wi-Fi 下扫描桌面端「手机配对」二维码。按授予的权限下载论文离线读、同步摘录和阅读进度、整理标记，或把模型任务交给电脑。GitHub Releases 目前提供上述三个桌面包。

## 数据、模型与扩展

- **本机资料。** PDF、卡片、译文和笔记保存在知识库文件夹，Markdown 可以直接用 Obsidian 等编辑器打开；索引和应用状态存入 SQLite。支持数据库备份，也可把知识库同步到自己选择的磁盘或云盘文件夹。
- **模型与费用。** 可连接支持的 ChatGPT、Claude、Antigravity 订阅，或使用 DeepSeek、OpenAI、Anthropic 等 API 和兼容端点。使用远程模型或翻译服务时，相关文本或图片会发给所选服务商；工作台处理的文件会交给所选引擎。费用取决于服务商和模型，可在应用内查看用量、设置预算。
- **接入自己的工具。** 命令行 `papermap query` 和本机只读 MCP 接口能查询论文、原文段落和证据；插件接口可扩展应用。命令、授权和配置见[使用指南](docs/USAGE.md)。

<details>
<summary><b>从源码运行与开发</b></summary>

需要 Python 3.10 或更高版本。在激活的虚拟环境中运行：

```bash
git clone https://github.com/RongpengGong/PaperMap.git
cd PaperMap
python -m pip install -e ".[dev,desktop]"
papermap
```

运行测试用 `python -m pytest -q`，单独启动网页界面用 `papermap serve --port 8799`。打包时安装 `.[build]`，在目标平台运行 `python packaging/build.py`。[开发与使用说明](docs/USAGE.md)

</details>

## 赞助

PaperMap 是利用业余时间开发的个人项目，免费开源。如果它帮你省下了时间，欢迎请作者喝杯咖啡，支持后续开发 ☕

<table align="center">
  <tr>
    <td align="center"><img src="docs/assets/sponsor/wechat.png" alt="微信支付" width="200"><br><sub>微信支付</sub></td>
    <td align="center"><img src="docs/assets/sponsor/alipay.jpg" alt="支付宝" width="200"><br><sub>支付宝</sub></td>
    <td align="center"><img src="docs/assets/sponsor/paypal.jpg" alt="PayPal" width="200"><br><sub>PayPal</sub></td>
  </tr>
</table>

---

## 致谢

* 元数据来自 [Crossref](https://www.crossref.org/) 与 [OpenAlex](https://openalex.org/)；新文献来自 OpenAlex、[PubMed](https://pubmed.ncbi.nlm.nih.gov/) 与 [bioRxiv / medRxiv](https://www.biorxiv.org/)；开放获取全文来自 [PMC Open Access](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/)。
* PDF 解析使用 [PyMuPDF](https://pymupdf.readthedocs.io/)，笔记编辑器基于 [Tiptap](https://tiptap.dev/)，桌面窗口基于 [pywebview](https://pywebview.flowrl.com/)。
* 感谢 [Claude](https://claude.ai)（Anthropic）在开发中的协助。

## 开源许可证

见 [LICENSE](LICENSE)。第三方组件及其许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
