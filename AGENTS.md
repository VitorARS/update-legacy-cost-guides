# Update Legacy Cost Guides

Pipeline em Python para aplicar edições editoriais em Cost Guides de **categoria** (conteúdo legado), sem reimportar o guide inteiro.

## Contexto

- Cost Guides são gerados por AI: primeiro **categorias** (mais abrangentes), depois **serviços**.
- Todo serviço pertence a uma categoria. Ao criar um serviço, costuma-se voltar no Cost Guide da categoria para edições editoriais (ex.: incluir link do serviço, ajustar parágrafo para o link ficar natural, remover outro link).
- O conteúdo das categorias é **legado**: não usar o importador atual do produto (padrões mudaram; reimportar o guide todo é arriscado e complicado).

## Abordagem

1. Conteúdo edita no Google Docs: documento **original** + documento **editado** (cópia com as mudanças).
2. O sistema recebe os dois Docs, faz o **diff** e identifica onde houve edição.
3. Processa e converte **somente** os trechos alterados para o formato/payload final.
4. Objetivo: atualizar só o que mudou, sem assumir a bronca de reimportar o guide completo.

## Stack

- Python 3 (`venv` em `.venv/`)
- Google APIs: Docs + Sheets (service account via `.env`)
- Deps em `requirements.txt`

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`.env` precisa de:

- `GOOGLE_SHEETS_CREDENTIALS_JSON` — JSON da service account
- `GOOGLE_SHEETS_SERVICE_ACCOUNT_EMAIL` — email da SA (doc)

A SA precisa de acesso de leitura ao Docs e à planilha de conteúdo.

## Workflow (Docs URL + slug)

Inputs:

1. URL do Docs **original** (`?tab=…`)
2. URL do Docs **updated** (`?tab=…`)
3. **slug** do cost guide

O **payload** atual é lido da planilha  
`https://docs.google.com/spreadsheets/d/1EO6xwS7VfT1fuUF7SfxdfCGDCz9MF-NxjApx7kCJzBg`  
aba `Cost Guide Content`: filtra coluna **H** pela slug → valor da coluna **F** (`content_markdown`).

```bash
.venv/bin/python main.py \
  --original 'https://docs.google.com/document/d/…/edit?tab=t.0' \
  --updated 'https://docs.google.com/document/d/…/edit?tab=t.xxx' \
  --slug painting
```

Gera em `outputs/`:

- `{slug}.payload.updated.txt` — payload com hunks aplicados
- `{slug}.payload.original.txt` — payload da planilha (cópia)
- `{slug}.hunks.json` / `{slug}.errors.json` / `{slug}.apply.json`
- `{slug}.diff`, `{slug}.original.md`, `{slug}.updated.md` (debug)

### Conversões inline nos hunks

| Docs | Payload |
| --- | --- |
| `[7]` (inline) / `\[7\]` | `{references value="7"}` |
| `$roach\_pest\_control.min` / `$roach_pest_control.min` | `{costField …}` via lookup no payload |

**Footnotes:** citação inline → `{references value="N"}` (não mexe em linhas de bibliografia que começam com `[N]`).

**Variáveis de preço** (`$slug.modifier`):

1. Normalizar slug: `\_` / `_` → `-`
2. Buscar `variable="<slug>"` no payload → pegar `type`
3. Se achar: trocar pelo widget `{costField …}`
4. Se não achar: **erro** (mapeamento manual)

Hunks sem erro de conversão são aplicados no payload (find/replace do bloco original convertido). Inserts e blocos não encontrados ficam em `apply.json` como skipped.

Apply também tenta:

- match **normalizado** (bold/lista `*` vs `3.` / links) quando o texto exato não bate
- **move** de seção (insert + delete pareados) com âncora no `after_context`
- linhas de tabela Docs vs `{table …}` no payload → skip `table_row_not_in_payload` (ainda sem expandir tabela)

### Resolve de variáveis de preço: `--resolve`

- `strict` (default): slug Docs normalizado deve existir como `variable="…"` no payload; senão **erro**.
- `context`: se o slug não existir, tenta remapear com segurança:
  1. Extrai trechos **plain text** do parágrafo original (sem `$vars`, links, footnotes).
  2. Faz CTRL+F desses trechos nos parágrafos do payload (também “plain”, ignorando widgets).
  3. No parágrafo encontrado, exige **exatamente 1** slug `variable=` (min/max/average não contam à parte).
  4. 0 ou >1 variável → **erro**; 1 → usa esse slug/type do payload.

```bash
.venv/bin/python main.py --slug painting --resolve context
```

## Referências de formato

Exemplos em `references/`:

| Arquivo | O que é |
| --- | --- |
| `painting-cost-guide-docs.md` | Export/representação do Google Docs (formato editorial legado) |
| `painting-payload.txt` | Mesmo conteúdo já convertido para o payload de publicação |

### Docs (editorial) → Payload (publicação) — padrões observados

O Docs inclui metadados de SEO no topo (Title Tag, Meta Description, H1, Excerpt, keywords, TOC) que **não** aparecem no body do payload. O body começa no chart/intro.

| No Docs | No payload |
| --- | --- |
| `[graph type="…"]` … `[/graph]` (com tabela/campos internos) | `{chart type="…"}` |
| Tabelas markdown de serviço/labor | `{table type="…" tableType="table-1"}` |
| `### Key Takeaways` + bullets | `{keyTakeaways}` |
| `\[1\]` / `[1]` inline | `{references value="1"}` |
| Seção `## References` | `{references}` + lista numerada |
| `$painting_cost.min` (placeholders `$var.field`) | `{costField type="…" variable="…" value="min\|max\|average"}` |
| Anos literais (`2025`) em vários pontos | `%YEAR%` |
| — (ausente no Docs de exemplo) | `{readmore}`, `{faq}` |

Notas:

- Links markdown (`[texto](url)`) em geral se mantêm.
- Nomes de variável **não** são só snake_case → kebab-case: há remapeamento (ex.: `$interior_wall_painting` → `interior-house-painting`; `$exterior_house_painting` → `paint-house-exterior`).
- O `type` do `costField` depende do contexto/chart/tabela (`average-cost-chart`, `type-of-service`, `general`, `labor`, etc.).

## Status

Workflow remoto: Docs (tabs) + payload via Sheets por slug. Teste `painting` gera outputs locais. Próximo: melhorar apply de inserts/reorders e mapeamento de slugs divergentes.
