"""Relatório da C2: inventário meteorológico (INMET) e cobertura por circuito."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n


def _km(q: dict[str, Any]) -> str:
    if not q.get("n"):
        return "—"
    keys = ("p10", "p25", "p50", "p75", "p90")
    return ", ".join(f"{k}={q[k]:.1f}".replace(".", ",") for k in keys)


def render_weather_report(p: dict[str, Any]) -> str:
    lines = [
        "# C2 — Inventário meteorológico (INMET) e cobertura por circuito",
        "",
        "Gerado por `risco weather-inventory`. Condição C2 do Gate F0 (SPECS §6.0): verificar "
        "cobertura por circuito e disponibilidade no instante da previsão antes de usar "
        "meteorologia como feature.",
        "",
        "## 1. Acesso às fontes",
        "",
        "| Rota | URL | Resultado | Acesso |",
        "|---|---|---|---|",
    ]
    for c in p["catalogos"]:
        lines.append(
            f"| Catálogo de estações ({c['tipo']}) | {c['url']} | HTTP 200, {n(c['estacoes'])} "
            f"estações, sha256 `{c['sha256'][:16]}…` | {c['acesso']} |"
        )
    for pr in p["sondagens"]:
        result = pr["error"] or f"HTTP {pr['status_code']}, {n(pr['bytes_received'])} bytes"
        lines.append(f"| {pr['name']} | {pr['url']} | {result} | {pr['checked_at']} |")

    ce = p["estacoes_ce"]
    lines += [
        "",
        "## 2. Estações do INMET no Ceará (catálogo, situação na data de acesso)",
        "",
        "| Código | Nome | Tipo | Situação | Início de operação |",
        "|---|---|---|---|---|",
    ]
    for s in ce:
        lines.append(
            f"| {s['codigo']} | {s['nome']} | {s['tipo']} | {s['situacao']} | "
            f"{s['inicio_operacao'] or '—'} |"
        )
    lines += [
        "",
        "A situação é a atual do catálogo; o histórico de panes no período 2025–2026 não "
        "está no catálogo (`NÃO_VERIFICADO`).",
        "",
        "## 3. Distância de cada circuito à estação mais próxima",
        "",
        "Distância da envoltória do circuito (F0.5) à estação mais próxima de qualquer UF "
        "(estações de estados vizinhos contam). Ponderação por unidades consumidoras da BDGD.",
        "",
        "| Cenário | Estações | Distância (km) | ≤ 10 km | ≤ 25 km | ≤ 50 km |",
        "|---|---|---|---|---|---|",
    ]
    for name, sc in p["cobertura"].items():
        cov = sc["resumo"]
        cells = []
        for km in ("10", "25", "50"):
            b = cov["ate_km"][km]
            cells.append(
                f"{frac(b['circuitos'], cov['circuitos'])} circuitos; "
                f"{frac(b['uc'], cov['uc_total'])} UCs"
            )
        lines.append(
            f"| {name} | {n(sc['estacoes'])} | {_km(cov['dist_km'])} | " + " | ".join(cells) + " |"
        )
    lines += [
        "",
        "## 4. Conclusão da C2 (parcial)",
        "",
        "- **Dados horários do INMET não foram obtidos**: a rota de observações respondeu sem "
        "conteúdo e o portal de dados históricos recusou a conexão (seção 1). A "
        "disponibilidade no instante da previsão fica `NÃO_VERIFICADO`.",
        "- **A rede do INMET é esparsa para a granularidade de circuito** (seção 3): mesmo que "
        "os dados sejam obtidos, a maioria dos circuitos teria a chuva de uma estação a "
        "dezenas de quilômetros, e não há estação automática listada na capital.",
        "- **C2 não está cumprida.** Os baselines sem meteorologia (SPECS §6.3) não dependem "
        "dela; features meteorológicas ficam bloqueadas até haver uma fonte verificada.",
        "",
        "## 5. FUNCEME",
        "",
        "Interessa pela rede pluviométrica estadual, potencialmente muito mais densa que a do "
        "INMET (`HIPÓTESE`). Resultado do acesso (seção 1, `CONFIRMADO_EM_DADOS` na data):",
        "",
        "- O site responde com o certificado padrão de um controlador de ingress Kubernetes "
        "('Kubernetes Ingress Controller Fake Certificate', emissor 'Acme Co'), não com um "
        "certificado do domínio: configuração do servidor, não bloqueio local. A verificação "
        "TLS não foi desligada, então nenhum dado foi obtido.",
        "- O catálogo de dados abertos do Ceará responde 403 (página 'Acesso Negado') a "
        "clientes automatizados.",
        "- **Atualização (2026-11-30):** o site mudou. `www.funceme.br` por http redireciona "
        "para o portal https://www.ce.gov.br/funceme/, e de lá chega-se à chuva diária dos "
        "postos pluviométricos, agora a fonte da C2 (D-009). Inventário completo em "
        "`reports/c2_funceme_chuva.md`.",
        "",
        "## 6. Outras alternativas a verificar (todas `NÃO_VERIFICADO`)",
        "",
        "| Fonte | Por que interessa | O que verificar |",
        "|---|---|---|",
        "| CEMADEN (federal) | pluviômetros em municípios com risco de desastre | acesso "
        "público aos dados, cobertura no CE |",
        "| Precipitação por satélite de agências públicas (ex.: GPM/IMERG) | cobertura "
        "uniforme em grade, inclusive Fortaleza | latência do produto quase em tempo real, "
        "resolução, licença |",
        "| Descargas atmosféricas (sensores de raios em satélite geoestacionário) | "
        "'descarga atmosférica' é causa frequente | acesso, latência, resolução |",
        "| Arquivo de previsões numéricas oficiais | sem previsão, a meteorologia do próprio "
        "dia é vazamento | arquivo histórico de previsões emitidas antes de `as_of` |",
        "",
        "Se o portal do INMET abrir no seu navegador, a lista de arquivos anuais pode ser "
        "salva e informada; nada aqui depende disso para os baselines.",
        "",
    ]
    return "\n".join(lines)
