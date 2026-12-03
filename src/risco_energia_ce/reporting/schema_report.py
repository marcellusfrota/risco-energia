"""Relatório da F0.2: diff de esquema 2025 x 2026 e unidade de observação."""

import json
from dataclasses import asdict
from typing import Any

from risco_energia_ce.normalization.schema_map import CORRESPONDENCES
from risco_energia_ce.profiling.audit import SchemaAudit
from risco_energia_ce.profiling.columns import ColumnProfile
from risco_energia_ce.reporting.sources_report import format_bytes


def _n(value: int | None) -> str:
    return "—" if value is None else f"{value:,}".replace(",", ".")


def _pct(part: int, whole: int) -> str:
    return "—" if whole == 0 else f"{100 * part / whole:.1f}%".replace(".", ",")


def _top(col: ColumnProfile, limit: int = 6) -> str:
    if not col.top_values:
        if col.min_value is not None:
            return f"faixa {col.min_value} … {col.max_value}"
        return f"(alta cardinalidade; comprimento {col.min_length}–{col.max_length})"
    shown = [f"`{(v.value or '∅').strip()}` ({_n(v.count)})" for v in col.top_values[:limit]]
    extra = len(col.top_values) - limit
    return ", ".join(shown) + (f", +{extra}" if extra > 0 else "")


def render_schema_report(audit: SchemaAudit) -> str:
    y_old, y_new = audit.years[0].year, audit.years[1].year
    lines: list[str] = [
        f"# F0.2 — Diff de esquema {y_old} × {y_new} e unidade de observação",
        "",
        "Gerado por `risco profile-interruptions`. Escopo: interrupções da Enel CE "
        "(CNPJ 07047251000170) e inspeção de esquema da BDGD. Números com classe "
        "`CONFIRMADO_EM_DADOS` salvo indicação contrária. Este relatório não mede taxa de "
        "match por registro nem por evento (F0.4).",
        "",
        "## 1. Arquivos usados",
        "",
        "| Recurso | Tamanho | sha256 | Acesso |",
        "|---|---|---|---|",
    ]
    records = [y.raw for y in audit.years] + ([audit.bdgd.record] if audit.bdgd else [])
    for r in records:
        lines.append(
            f"| {r.name} | {format_bytes(r.size_bytes)} | `{r.sha256[:16]}…` | {r.downloaded_at} |"
        )

    lines += [
        "",
        "## 2. Duplicação no arquivo nacional",
        "",
        "| Ano | Linhas | Linhas distintas | Razão |",
        "|---|---|---|---|",
    ]
    for y in audit.years:
        rows, distinct = audit.national_rows[y.year]
        ratio = f"{rows / distinct:.3f}".replace(".", ",") if distinct else "—"
        lines.append(f"| {y.year} | {_n(rows)} | {_n(distinct)} | {ratio} |")
    lines += [
        "",
        "Linhas distintas contadas por hash de todas as colunas. Duplicatas exatas são "
        "removidas na extração (regra em `ingestion/interruptions.py`).",
        "",
        "## 3. Extração da Enel CE",
        "",
        "| Ano | Lidas | Outras distribuidoras | Duplicatas exatas removidas | Mantidas |",
        "|---|---|---|---|---|",
    ]
    for y in audit.years:
        ec = y.extract_counts
        lines.append(
            f"| {y.year} | {_n(ec.rows_read)} | {_n(ec.rows_other_distributors)} | "
            f"{_n(ec.exact_duplicates_removed)} | {_n(ec.rows_kept)} |"
        )
    lines += ["", "Invariante conferida: lidas = outras + duplicatas + mantidas.", ""]

    d = audit.diff
    lines += [
        "## 4. Diff de esquema (arquivos brutos)",
        "",
        f"- Colunas em {y_old}: {len(audit.raw_schemas[y_old])}; em {y_new}: "
        f"{len(audit.raw_schemas[y_new])}; em comum (mesmo nome): {len(d.common)}.",
        f"- Só em {y_old}: " + ", ".join(f"`{c}`" for c in d.only_old),
        f"- Só em {y_new}: " + ", ".join(f"`{c}`" for c in d.only_new),
        "- Mudança de tipo em colunas comuns: "
        + (
            ", ".join(f"`{t.name}` {t.old_type} → {t.new_type}" for t in d.type_changes)
            or "nenhuma"
        ),
        "",
        "### Correspondência de conceitos",
        "",
        f"| Conceito | {y_old} | {y_new} | Evidência | Observação |",
        "|---|---|---|---|---|",
    ]
    for c in CORRESPONDENCES:
        lines.append(
            f"| {c.concept} | {c.column_2025 or '—'} | {c.column_2026 or '—'} | "
            f"`{c.evidence.value}` | {c.note} |"
        )

    u_old, u_new = audit.units[y_old], audit.units[y_new]
    lines += [
        "",
        "## 5. Unidade de observação (o que é uma linha)",
        "",
        f"| Métrica | {y_old} | {y_new} |",
        "|---|---|---|",
    ]
    rows_spec: list[tuple[str, Any, Any]] = [
        ("Linhas (após extração)", u_old.rows, u_new.rows),
        ("Ids de linha distintos", u_old.row_key_distinct, u_new.row_key_distinct),
        ("Grupos (ordens)", u_old.orders, u_new.orders),
        ("Grupos com 1 linha", u_old.orders_single_row, u_new.orders_single_row),
        ("Grupos com >1 linha", u_old.orders_multi_row, u_new.orders_multi_row),
        (
            "… mesmo início, fins diferentes",
            u_old.multi_row_same_start_different_end,
            u_new.multi_row_same_start_different_end,
        ),
        (
            "… mais de um alimentador",
            u_old.multi_row_multiple_feeders,
            u_new.multi_row_multiple_feeders,
        ),
        ("Alimentadores distintos", u_old.feeders_distinct, u_new.feeders_distinct),
        ("Alimentador ausente", u_old.feeder_missing, u_new.feeder_missing),
        (
            "Alimentador fora do padrão AAA99XX",
            u_old.feeder_pattern_mismatch,
            u_new.feeder_pattern_mismatch,
        ),
        ("Fim antes do início", u_old.end_before_start, u_new.end_before_start),
        ("Duração zero", u_old.zero_duration, u_new.zero_duration),
        ("Consumidores afetados = 0", u_old.affected_zero, u_new.affected_zero),
        ("Consumidores afetados = 1", u_old.affected_one, u_new.affected_one),
    ]
    for label, a, b in rows_spec:
        lines.append(f"| {label} | {_n(a)} | {_n(b)} |")
    lines.append(f"| Primeiro início | {u_old.start_min} | {u_new.start_min} |")
    lines.append(f"| Último início | {u_old.start_max} | {u_new.start_max} |")
    for year, unit in ((y_old, u_old), (y_new, u_new)):
        parts = ", ".join(
            f"{t.strip()}: {_n(n)} ({_pct(n, unit.rows)})" for t, n in unit.type_counts.items()
        )
        lines.append(f"\nTipo em {year}: {parts}.")

    lines += [
        "",
        "### Leitura proposta (`HIPÓTESE`, a validar no Checkpoint B)",
        "",
        "- Uma linha é um **trecho de interrupção**: uma ordem, num alimentador e conjunto, "
        "com início e fim próprios. Ordens com várias linhas são sobretudo restauração em "
        "etapas (mesmo início, fins diferentes) e, em poucos casos, vários alimentadores.",
        "- Somar linhas conta trechos, não eventos. A contagem de eventos deve agrupar por "
        "ordem (2025: `NumOrdemInterrupcao`; 2026: prefixo de `CodInterrupcao`), regra a "
        "detalhar e testar na F0.3.",
        "- Cerca de metade das linhas afeta 1 consumidor (medidor, ramal): são interrupções "
        "individuais, que dizem pouco sobre o risco de uma área. O peso por consumidores "
        "afetados precisa entrar na definição do rótulo.",
        "",
    ]

    if audit.bdgd:
        b = audit.bdgd
        ov = b.feeder_overlap
        lines += [
            "## 6. BDGD (inspeção de esquema)",
            "",
            f"Arquivo `{b.record.name}`, lido direto do zip pelo GDAL. {len(b.layers)} camadas.",
            "",
            "| Camada | Geometria | Registros | CRS | Campos |",
            "|---|---|---|---|---|",
        ]
        for info in b.key_layers:
            lines.append(
                f"| {info.name} | {info.geometry_type or 'tabela'} | {_n(info.features)} | "
                f"{info.crs or '—'} | {len(info.fields)} |"
            )
        ctmt = next((i for i in b.key_layers if i.name == "CTMT"), None)
        ssdmt = next((i for i in b.key_layers if i.name == "SSDMT"), None)
        if ctmt:
            lines += [
                "",
                "Campos de CTMT: " + ", ".join(f"`{f}`" for f in ctmt.fields[:12]) + ", …",
            ]
        if ssdmt:
            lines += ["", "Campos de SSDMT: " + ", ".join(f"`{f}`" for f in ssdmt.fields)]
        lines += [
            "",
            "### Prévia de chave: códigos de alimentador × `CTMT.COD_ID`",
            "",
            f"- Códigos distintos nas interrupções ({y_old} + {y_new}): "
            f"{_n(ov.interruption_codes)}",
            f"- Presentes em `CTMT.COD_ID`: {_n(ov.in_both)} "
            f"({_pct(ov.in_both, ov.interruption_codes)})",
            "- Ausentes: " + (", ".join(f"`{c}`" for c in ov.only_interruptions) or "nenhum"),
            f"- Circuitos da BDGD sem nenhuma interrupção registrada: {_n(ov.only_bdgd)} de "
            f"{_n(ov.bdgd_codes)}",
            "",
            "Contagem por **código distinto**, comparação exata sem normalização. Não é taxa "
            "de match por registro ou evento, nem prova de que o código tem a mesma semântica "
            "nos dois lados: isso é a F0.4.",
            "",
        ]

    lines += ["## 7. Inventário de colunas (Enel CE, após extração)", ""]
    for y in audit.years:
        p = audit.profiles[y.year]
        lines += [
            f"### {y.year} — {_n(p.row_count)} linhas",
            "",
            "| Coluna | Tipo | Nulos | Distintos (aprox.) | Valores |",
            "|---|---|---|---|---|",
        ]
        for col in p.columns:
            lines.append(
                f"| `{col.name}` | {col.dtype} | {_n(col.null_count)} | "
                f"{_n(col.distinct_approx)} | {_top(col)} |"
            )
        lines.append("")
    return "\n".join(lines)


def inventory_json(audit: SchemaAudit) -> str:
    payload = {
        "profiles": {str(year): asdict(p) for year, p in sorted(audit.profiles.items())},
        "raw_schemas": {str(y): s for y, s in sorted(audit.raw_schemas.items())},
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False)
