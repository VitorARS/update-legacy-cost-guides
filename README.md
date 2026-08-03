# Update Legacy Cost Guides

Apply editorial updates to **legacy category** Cost Guides without reimporting the whole guide.

## Why this exists

Cost Guides are produced in two layers:

1. **Categories** — broad guides (painting, pest control, etc.), often older / legacy
2. **Services** — more specific guides that belong to a category

When a new service ships, content usually goes back to the category guide to add links, tweak copy so links read naturally, or remove outdated links. Re-running today’s full importer on those legacy category guides is risky (formats changed). This tool diffs the editorial Docs edit against the published payload and patches **only what changed**.

## How it works (concepts)

1. Content keeps an **original** Docs tab and an **updated** tab (same doc or copy) with the editorial edits.
2. You pass both tab URLs plus the cost guide **slug** (e.g. `painting`).
3. The tool loads the current published **payload** from the content spreadsheet (row matching that slug).
4. It diffs original vs updated, converts changed snippets into payload widgets (`costField`, `references`, etc.), and writes a patched payload locally for review / paste-back.

```
Docs (original tab) ─┐
                     ├─► diff → convert → apply ─► outputs/{slug}.payload.updated.txt
Docs (updated tab)  ─┤
Spreadsheet payload ─┘  (lookup by slug)
```

## Setup

**Requirements:** Python 3.12+ recommended, access to the Cost Guide Docs and content spreadsheet via a Google service account.

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` in the project root:

```bash
GOOGLE_SHEETS_SERVICE_ACCOUNT_EMAIL=your-sa@project.iam.gserviceaccount.com
GOOGLE_SHEETS_CREDENTIALS_JSON='{"type":"service_account",...}'
```

Share the Docs and the [content spreadsheet](https://docs.google.com/spreadsheets/d/1EO6xwS7VfT1fuUF7SfxdfCGDCz9MF-NxjApx7kCJzBg) with that service account (read access is enough for this pipeline).

Payload lookup: sheet **Cost Guide Content**, column **H** = slug → column **F** = `content_markdown`.

## Usage

### Typical run (Docs URLs + slug)

```bash
.venv/bin/python main.py \
  --original 'https://docs.google.com/document/d/DOC_ID/edit?tab=t.0' \
  --updated 'https://docs.google.com/document/d/DOC_ID/edit?tab=t.UPDATED_TAB' \
  --slug painting \
  --resolve context
```

| Flag | Meaning |
| --- | --- |
| `--original` | Docs URL of the unchanged tab (`?tab=…`) or a local `.md` path |
| `--updated` | Docs URL of the edited tab or local `.md` |
| `--slug` | Cost guide slug (spreadsheet column H) |
| `--resolve` | `strict` (default) or `context` — how to map Docs price variables to payload `costField`s |
| `--payload` | Optional local payload file (skips Sheets) |
| `-o` / `--output-dir` | Output directory (default: `outputs/`) |

**`--resolve context`** is usually what you want for legacy guides: if a Docs price slug doesn’t exist in the payload under the same name, the tool tries to find the matching paragraph and reuse the payload’s variable name safely.

### Outputs

Under `outputs/` (names use the slug; context mode adds `.context` on some files):

| File | Purpose |
| --- | --- |
| `{slug}.payload.updated.txt` | Patched payload to review / publish |
| `{slug}.payload.original.txt` | Copy of the payload from the sheet |
| `{slug}.hunks.json` | Diff hunks + converted lines |
| `{slug}.errors.json` | Price-var issues that need a manual look |
| `{slug}.apply.json` | What was applied vs skipped |
| `{slug}.remaps*.json` | Context remaps (Docs slug → payload variable), when using `--resolve context` |
| `{slug}.diff`, `*.original.md`, `*.updated.md` | Debug / review |

Exit code `0` if everything applied cleanly; non-zero if there are conversion errors or skipped hunks (e.g. table rows that live as `{table …}` tokens in the payload).

### Local files only (no Google)

```bash
.venv/bin/python main.py \
  --original inputs/pest-control-original.md \
  --updated inputs/pest-control-updated.md \
  --payload inputs/pest-control-payload.txt \
  --slug pest-control \
  --resolve context
```

## Project layout

```
main.py           # CLI entrypoint
src/              # diff, Docs→markdown, price vars, apply, Google clients
inputs/           # sample local Docs/payload pairs
references/       # format examples (Docs vs published payload)
outputs/          # generated artifacts (gitignored)
AGENTS.md         # deeper agent/dev notes
```

## License / ownership

Internal tooling for homeyou Cost Guide editorial updates.
