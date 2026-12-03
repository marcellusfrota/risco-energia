"""Relatório de acessibilidade das fontes (aceite da F0.1)."""

from risco_energia_ce.sources.models import ManifestResource, Selection, SourcesManifest


def format_bytes(value: int | None) -> str:
    """Tamanho em unidades decimais (1 GB = 10^9 bytes), com vírgula decimal."""
    if value is None:
        return "?"
    for unit, factor in (("GB", 10**9), ("MB", 10**6), ("kB", 10**3)):
        if value >= factor:
            return f"{value / factor:.2f} {unit}".replace(".", ",")
    return f"{value} B"


def total_bytes(manifest: SourcesManifest, selections: set[Selection]) -> tuple[int, int]:
    """Soma dos tamanhos dos recursos nas seleções dadas. Devolve (bytes, recursos sem tamanho)."""
    total = 0
    unknown = 0
    for source in manifest.sources:
        for resource in source.resources:
            if resource.selection not in selections:
                continue
            if resource.size_bytes is None:
                unknown += 1
            else:
                total += resource.size_bytes
    return total, unknown


def _http_cell(resource: ManifestResource) -> str:
    if resource.http is None:
        return "não verificado"
    ranges = "range ok" if resource.http.accept_ranges else "sem range"
    return f"{resource.http.status_code}, {ranges}"


def render_sources_report(manifest: SourcesManifest, free_disk_bytes: int) -> str:
    selected, selected_unknown = total_bytes(manifest, {Selection.SELECTED})
    with_optional, optional_unknown = total_bytes(
        manifest, {Selection.SELECTED, Selection.OPTIONAL}
    )
    budget = manifest.disk_budget_bytes
    lines = [
        "# F0.1 — Inventário e acessibilidade das fontes",
        "",
        f"Gerado em {manifest.generated_at} por `risco discover-sources` "
        f"(versão {manifest.tool_version}). Nenhum arquivo de dados foi baixado nesta etapa: "
        "tamanhos e acessibilidade vêm do catálogo e de requisições HEAD.",
        "",
        "Manifesto completo: [`config/sources.yaml`](../config/sources.yaml).",
        "",
        "## Orçamento de disco",
        "",
        "| Cenário | Tamanho | Orçamento | Situação |",
        "|---|---|---|---|",
    ]
    for label, value, unknown in (
        ("Só selecionados", selected, selected_unknown),
        ("Selecionados + opcionais", with_optional, optional_unknown),
    ):
        status = "dentro" if value <= budget else "**acima**"
        suffix = f" (+{unknown} sem tamanho)" if unknown else ""
        lines.append(
            f"| {label} | {format_bytes(value)}{suffix} | {format_bytes(budget)} | {status} |"
        )
    lines += [
        "",
        f"Espaço livre no disco do projeto no momento da geração: {format_bytes(free_disk_bytes)}.",
        "Os tamanhos são dos arquivos compactados como publicados; extrair um `.gdb.zip` "
        "ocuparia mais espaço. O plano é ler o `.gdb` direto do zip (pyogrio `/vsizip/`), "
        "o que ainda precisa ser testado.",
        "",
    ]
    for source in manifest.sources:
        lines += [
            f"## {source.title}",
            "",
            f"- Identificador: `{source.source_id}`",
            f"- Catálogo: {source.catalog_url}",
            f"- Licença declarada no catálogo: {source.license or 'não informada'}",
            f"- Descoberta: {source.discovery_method}",
            f"- Classe de evidência: `{source.evidence.value}`",
            "",
            "| Recurso | Ano / data ref. | Formato | Seleção | Tamanho | HTTP |",
            "|---|---|---|---|---|---|",
        ]
        for r in source.resources:
            period = r.reference_date or (str(r.year) if r.year else "—")
            lines.append(
                f"| {r.name} | {period} | {r.format} | {r.selection.value} | "
                f"{format_bytes(r.size_bytes)} | {_http_cell(r)} |"
            )
        lines.append("")
        if source.notes:
            lines += ["Observações:", ""]
            lines += [f"- {note}" for note in source.notes]
            lines.append("")
    return "\n".join(lines)
