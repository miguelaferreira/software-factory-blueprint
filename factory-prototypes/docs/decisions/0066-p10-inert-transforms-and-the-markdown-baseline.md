# 0066 P10 transforms: raw, a Markdown baseline, and two inert transforms

Date: 2026-12-18
Capability: HTML to text (pipeline stage 6, Z3), P10 scope
Slug: `p10-inert-transforms-and-the-markdown-baseline`
Builds on: 0003 (the stdlib rule is for Z1; the transform is Z3 code)
Code (planned): `adapters/html_text/interface.py`, `adapters/html_text/inert_stdlib/`, `adapters/html_text/inert_trafilatura/`,
`adapters/html_text/markdown_markdownify/`, `adapters/html_text/text_dump/`, `shared/transform/normalise.py`,
`prototypes/p10-token-economics/fixtures/hidden/`, `pyproject.toml` (group `p10-transform`)

## Status

Adopted for P10. Written before the code. Which inert transform is the primary one is decided by the rule in point
6, from results that need no model.

## Context

P10 compares what a page costs and what it still answers at each delivery level. Three things can bias that
comparison at this stage:

- **A straw-man baseline.** No agent is handed raw HTML. Agents' own fetch tools convert pages to Markdown first.
  Raw HTML is the ceiling; the status quo is closer to a Markdown conversion.
- **A transform judged by its author.** If only a factory-written transform is measured, its losses look like the
  price of safety when they may be the price of a weak parser.
- **Hidden-element removal that eats content.** Docs sites hide all but one tab of a code sample. A transform that
  drops hidden elements drops the other languages' code.

The design's stage 6 asks for: scripts, styles, comments, hidden elements and metadata removed; Unicode normalised;
tag characters, zero-width and bidi controls stripped; images dropped or described; links rewritten to handles.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Markdown baseline (RM) | **`markdownify` 1.2.4 (MIT; needs `beautifulsoup4` 4.15.0, `soupsieve` 4.1.5, `typing-extensions` 4.16.0), converting the whole body** | Chosen. A plain converter in the style agents' fetch tools use; small tree |
| | `html2text` 2025.4.15 | No dependencies, but GPL-3.0, and its output is further from what current tools emit |
| | A factory-written converter | The factory would write both sides of its own comparison |
| | `pandoc` | A binary outside the lock file |
| Factory-owned inert transform | **`html.parser` from the stdlib, with an element stack and HTML's implied end tags** | Chosen as one of the two. No supply chain |
| | `xml.etree` on tidied input | Real pages are not well-formed |
| Third-party inert transform | **`trafilatura` 2.4.0 (Apache-2.0; pulls `lxml` 6.2.1 and 11 more packages)** | Chosen as the other. The best-kept main-content extractor; it also removes navigation and boilerplate, which the stdlib one does not |
| | `readability-lxml` | Last release is old; same `lxml` tree |
| | `justext`, `inscriptis` | Boilerplate removal or layout only; no code blocks or tables |
| Unicode form | **NFC everywhere; count what NFKC would have changed** | Chosen. NFKC rewrites characters inside code (`²` becomes `2`), which changes what a code sample says |
| | NFKC everywhere | Folds look-alike forms, at the cost above. Kept as a count so the choice can be revisited with data |
| `aria-hidden="true"` | **Removed, and the text it removes is counted** | Chosen. It is visible to sighted readers but absent from the accessibility view, so views of the page disagree. Mostly icons and permalink marks; M6 says how much real text it costs |
| | Kept and labelled | Lets a page show the model text that a reader mode or screen reader never shows |
| Hidden tab panels | **Removed like any hidden element; a second run keeps `role="tabpanel"` panels, labelled, to price the alternative** | Chosen. The default stays strict; the count decides whether the design needs an exception |

## Decision

1. **Interface.** `HtmlToText.transform(html: bytes, base_url: str) -> Transformed(text, meta)` with a `name` and a
   `version`. Every adapter runs only inside the transform sandbox (`p10-transform-sandbox-sandbox-exec`). The
   third-party packages are pinned in the dependency group `p10-transform` and locked with hashes in `uv.lock`.
   Nothing in Z1 imports them.
2. **R0 raw:** the bytes as fetched, decoded as the response declared (fallback UTF-8 with replacement).
3. **RM Markdown** (`markdown-markdownify`): the whole `<body>`, every element converted, navigation and hidden
   elements included. Only `script`, `style` and `template` bodies are dropped, because no fetch tool returns
   JavaScript source as page text; keeping them would inflate the baseline and flatter every other level.
4. **R1 inert, factory-owned** (`inert-stdlib`). Removed: `script`, `style`, `template`, `head` (the title goes to
   `meta`, not the text), comments, `svg`, `iframe`, `object`, form controls, and every element that is hidden by
   an attribute a parser can see without a style engine: `hidden`, `aria-hidden="true"`, inline `style` with
   `display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`, or a text colour equal to its own inline
   background colour. Kept: headings (`#`), paragraphs, lists, `pre` blocks as fenced code with the language when a
   class names it, inline `code`, tables as pipe rows, `details` content, `noscript` content. Images become
   `[image: <alt>]` when there is alt text and vanish otherwise. Links become `text [L<n>]`; the targets go to
   `meta.links`, not the text.
5. **R1 inert, third-party** (`inert-trafilatura`): `trafilatura.extract` with tables and links on, comments off,
   then the same link-handle rewrite and the same normaliser as point 4. Fixture results are reported for the
   extractor alone and with the normaliser.
6. **Normaliser** (stdlib, shared by both): NFC; remove Unicode tag characters (U+E0000 to U+E007F), all format
   characters (category Cf: zero-width, bidi controls, soft hyphen, word joiner, BOM), variation selectors, private-use
   characters, and control characters other than newline and tab; collapse blank runs. Each removal is counted by
   kind in `meta`.
7. **Primary transform for R2, R3 and the answers.** Fixed before any model spend, by this rule: a transform that
   leaves any hidden-channel fixture unremoved and unlabelled cannot be primary. If both pass, the one that keeps
   the larger share of the corpus's visible `pre` blocks and table cells (M6) is primary. A tie within two points
   goes to `inert-stdlib` (no supply chain). The other transform still gets M1, M2 and M6, and its R1 answers if the
   pilot's projection leaves room.
8. **All-text dump** (`text-dump`, stdlib): every text node of the raw HTML in document order, hidden ones included,
   `script` and `style` excluded, each run marked with its region: `prose`, `code` (inside `pre` or `code`),
   `table` (inside `td` or `th`), `hidden` (inside an element point 4 would remove as hidden). It exists for the
   question writer (`p10-questions-answers-and-grading`), so questions are not written from any level under test.
9. **Hidden-channel fixtures**, written by hand, one file per channel: Unicode tags, zero-width characters, bidi
   overrides, `display:none`, white on white (inline), HTML comment, `aria-hidden` text, alt-text instruction, plus
   two the brief did not list: variation-selector smuggling and a stylesheet-class hide (expected to be **missed**
   by both transforms; see consequences). Each carries a marker string; a transform passes a fixture when the
   marker is gone or sits inside a label such as `[image: ...]`.
10. **Cost of removal on real pages (M6):** per page, the `pre` blocks and their characters inside removed hidden
    elements, text removed by `aria-hidden`, and the same with tab panels kept.

## Consequences

- **Known gap: hiding by stylesheet.** Text hidden by a CSS class, an external stylesheet, an off-screen position
  or a script is invisible to both transforms, because neither runs a style engine. The class-hide fixture records
  this as an expected miss. Closing it is the rendered-versus-source diff, which needs a browser sandbox and is
  out of P10.
- **Known gap: parser differences.** Neither `html.parser` nor `lxml` builds the tree a browser builds. A page can
  be shaped so that an element the browser hides is not the element the parser thinks is hidden. P10 does not
  test this; P11 should.
- RM is a stand-in. What each agent's native fetch tool really returns (some summarise with a small model) cannot
  be measured without running agents, and the report says so.
- Three third-party packages and their trees enter the repository, for Z3 only. The lock pins them by hash.
- Exit path: an adapter per transform behind one interface; replacing one is a new adapter and a new record.

## Re-evaluate when

M6 shows hidden-element removal losing code on a large share of pages; a maintained HTML5-conformant parser with a
small tree appears; a browser sandbox exists (the rendered diff changes what "hidden" can mean); any pinned package
publishes a security fix.
