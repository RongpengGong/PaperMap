# PaperMap

**A local paper library, PDF reader and research writing tool for macOS and Windows.** Save a passage or figure under the question it helps answer. When you write about that question months later, you can get from a sentence in your draft back to the page you read.

**Download for desktop**　[Mac · Apple Silicon](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-macOS-AppleSilicon.zip) · [Mac · Intel](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-macOS-Intel.zip) · [Windows](https://github.com/RongpengGong/PaperMap/releases/latest/download/PaperMap-Windows.zip)

[中文](README.md) · [User guide](docs/USAGE.en.md) · [Release notes](https://github.com/RongpengGong/PaperMap/releases) · [Report an issue](https://github.com/RongpengGong/PaperMap/issues)

![PaperMap reader showing the Scanpy PDF alongside an English paper card with the takeaway, research question and methods.](docs/assets/screenshots/reader-en.jpg)

*Keep a methods paper open beside its card. Select a passage to ask a question about it, or save the passage and its page number as evidence for your draft.*

## Find papers worth reading

- **Bring in your existing library.** Drop in PDFs, watch a downloads folder or Zotero’s storage folder, paste DOIs, PMIDs, PMCIDs, arXiv IDs or a reference list, or import BibTeX and RIS files. PaperMap detects duplicates and looks for open-access full text. You can keep a paper’s record and attach the PDF later.
- **See why a paper turned up.** Track papers from OpenAlex, PubMed, bioRxiv and medRxiv. A recommendation tells you which paper in your library it cites, which evidence gap it may fill, or what you follow that it matched. The **recommendation score** helps sort the list. An optional **AI score out of 10** comes with a reason tied to the research question you chose.
- **Read before you decide.** In the trial reading area, you can read, annotate and take notes, then keep those materials when you add the paper to your library. To clear a backlog, preview papers below a threshold for the selected AI lens before marking them as uninteresting.

## Read the paper and keep the evidence

| Question while reading | What you can do |
| --- | --- |
| What did the study actually do? | Review its question, design, samples, methods, findings and limitations on an editable card. Revisit an earlier version or run a reading skill for a second interpretation. |
| What does this passage or figure mean? | Read the original alongside a paragraph-aligned translation, translate a selection or ask about a figure. Follow page references in answers back to the PDF. Interrupted translations can resume. On macOS, local OCR helps with scanned pages. |
| Does this result support my claim? | Attach a quotation or figure region to a research question and mark it as supporting, conflicting or awaiting review. Compare samples, methods and limitations across studies. Recheck old excerpts when a preprint gains a published version. |
| Where did I see that figure? | Filter the gallery by plot type, caption, field or collection. Open the source PDF, move to another page and redraw a crop. Save figures with a note about what made them useful, then export a reference board. |
| Are these papers using the same data? | Look up GEO, SRA and other accessions across papers. See which study produced a dataset and which reused it, then check the original cohorts. Export the resource table as CSV. |

![Detail of Figure 1 from Scanpy with its caption, plot types, reference collection and controls to redraw the crop or open the source.](docs/assets/screenshots/figures-en.jpg)

*The PDF and Figure 1 are from the [Scanpy paper by Wolf, Angerer and Theis](https://doi.org/10.1186/s13059-017-1382-0) (2018, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). The screenshots use a separate example library with a card prepared for this walkthrough.*

## Bring several papers to bear on one question

**Build a field guide.** A paper can belong to several methods and topics. The knowledge map connects fields, papers, research questions and citations within your library. A field page brings together representative studies, tools, methodological advances and conflicting findings. Create a standalone handbook, annotate Markdown passages, or merge fields and handbooks with the option to undo.

**Keep track of what would change your mind.** Record a gap such as “Has anyone reproduced this result in an independent cohort?” When a new paper arrives, compare it with the earlier evidence and decide whether to update your judgement. Daily, weekly and monthly recaps can be filtered by project. Bring open questions, recent excerpts and the reading backlog into your next lab meeting.

**Work within a project.** Link research questions, collections, fields, individual papers and cross-paper notes to the same project. A paper can serve several projects. Library Q&A and agent squads can limit their search to just one of them.

<details>
<summary>See the example library’s knowledge map</summary>

![A research question about zero counts connects to the single-cell RNA-seq field. Grey paper nodes connect individual studies to their methods.](docs/assets/screenshots/map-en.jpg)

</details>

## Check the citations in a draft

Choose a set of papers in the writing view and draft a cited passage from their cards. Gaps in the evidence are listed separately. If you already have a Word manuscript, open Citation Check. It matches cited sentences to papers in your library and shows where the source supports, partly supports or contradicts a statement, or where support could not be found. Open the quotation at its page in the PDF before deciding whether to narrow a claim or change its citation.

Export writing as Word or Markdown and references as BibTeX or RIS.

## Agent squads, meetings and the workbench

| What you need | How it works |
| --- | --- |
| **A sourced deliverable → Agent squad** | Assign a topic review, evidence check, new-paper triage or close reading. A lead divides the work, members search and read, and a critic examines the conclusions. Choose models by role, set a budget, follow progress and decide which proposals to accept. |
| **A discussion → Meeting room** | Bring papers, fields or handbooks to a journal club or research group meeting. Agree on the participants and their roles with the chair. Call on a member, delegate a question one-to-one or open a submeeting whose findings come back to the parent discussion. Resume the meeting later and revise its minutes. |
| **Work on project files → Workbench (preview)** | Select local project folders for a separately installed AI engine to read, analyse or edit. It can query your paper library with read-only access. Each prompt starts with a snapshot so you can undo changes to one file or an entire round. |

![The six meeting rooms cover weekly review, research group meetings, literature seminars, experimental design, manuscript workshops and open discussion.](docs/assets/screenshots/rooms-en.jpg)

## Try it with one paper

1. **Install the app.** On macOS, quit the previous version, unzip the download and move PaperMap.app into Applications, replacing the existing copy when upgrading. On Windows, extract the whole ZIP and run PaperMap.exe from the extracted folder. The desktop window requires Edge WebView2. [Installation guide](docs/USAGE.en.md)
2. **Open a paper.** Drag in a PDF or choose **Import sample papers** to add six open-access papers in their own collection.
3. **Try the reading tools.** In Settings → AI services → Models and accounts, connect a supported subscription or API and test the connection. Open a paper card, read a passage, then ask a question about it or save your first evidence note. The interface supports English, German, Simplified Chinese and Traditional Chinese. You can choose a separate language for generated content.

**Phone and tablet pairing.** If you already have the Android or HarmonyOS companion, scan the desktop pairing code on the same Wi-Fi network. Depending on the permissions you grant, you can download papers for offline reading, sync excerpts and reading progress, edit markings or delegate model requests to the computer. GitHub Releases currently distributes the three desktop builds linked above.

## Storage, models and integrations

- **Local files.** PDFs, cards, translations and notes live in your knowledge folder. Markdown files open directly in Obsidian or another editor. SQLite holds the index and application state. Back up the database or sync the library to a drive or cloud folder of your choice.
- **Model access and cost.** Connect supported ChatGPT, Claude or Antigravity subscriptions, or use APIs such as DeepSeek, OpenAI and Anthropic or compatible endpoints. Remote model and translation services receive the text or images needed for the task. Workbench files are processed by your chosen engine. Costs depend on the provider and model. The app includes usage tracking and budget settings.
- **Connect other tools.** The `papermap query` command and a local read-only MCP interface expose papers, source passages and evidence. A plugin interface supports extensions. See the [user guide](docs/USAGE.en.md) for commands, permissions and configuration.

<details>
<summary><b>Run from source and develop</b></summary>

Use Python 3.10 or later. In an activated virtual environment, run

```bash
git clone https://github.com/RongpengGong/PaperMap.git
cd PaperMap
python -m pip install -e ".[dev,desktop]"
papermap
```

Run the tests with `python -m pytest -q` or start the web interface with `papermap serve --port 8799`. To package the desktop app, install `.[build]` and run `python packaging/build.py` on the target platform. [Developer and user guide](docs/USAGE.en.md)

</details>

## Sponsor

PaperMap is a personal side project, free and open source. If it saves you time, you can buy the author a coffee ☕

<table align="center">
  <tr>
    <td align="center"><img src="docs/assets/sponsor/paypal.jpg" alt="PayPal" width="200"><br><sub>PayPal</sub></td>
    <td align="center"><img src="docs/assets/sponsor/wechat.png" alt="WeChat Pay" width="200"><br><sub>WeChat Pay</sub></td>
    <td align="center"><img src="docs/assets/sponsor/alipay.jpg" alt="Alipay" width="200"><br><sub>Alipay</sub></td>
  </tr>
</table>

---

## Acknowledgements

* Metadata from [Crossref](https://www.crossref.org/) and [OpenAlex](https://openalex.org/); new literature from OpenAlex, [PubMed](https://pubmed.ncbi.nlm.nih.gov/) and [bioRxiv / medRxiv](https://www.biorxiv.org/); open-access full text from [PMC Open Access](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/).
* PDF parsing with [PyMuPDF](https://pymupdf.readthedocs.io/), the note editor is built on [Tiptap](https://tiptap.dev/), the desktop window on [pywebview](https://pywebview.flowrl.com/).
* Thanks to [Claude](https://claude.ai) (Anthropic) for help during development.

## License

See [LICENSE](LICENSE). Third-party components and their licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
