"""Relatório da C2 para a chuva diária dos postos da FUNCEME."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n, pct


def _km(q: dict[str, Any]) -> str:
    if not q.get("n"):
        return "—"
    return ", ".join(
        f"{k}={q[k]:.1f}".replace(".", ",") for k in ("p10", "p25", "p50", "p75", "p90")
    )


def _coverage_rows(coverage: dict[str, Any], label_key: str) -> list[str]:
    lines = []
    for name, sc in coverage.items():
        cov = sc["resumo"]
        cells = [
            f"{frac(cov['ate_km'][km]['circuitos'], cov['circuitos'])} circuitos; "
            f"{pct(cov['ate_km'][km]['uc'], cov['uc_total'])} das UCs"
            for km in ("10", "25", "50")
        ]
        lines.append(
            f"| {name} | {n(sc[label_key])} | {_km(cov['dist_km'])} | " + " | ".join(cells) + " |"
        )
    return lines


def render_funceme_report(p: dict[str, Any]) -> str:
    snap, c = p["retrato"], p["contagens"]
    start, end = p["periodo"]["inicio"], p["periodo"]["fim_exclusivo"]
    lines = [
        "# C2 — Chuva diária dos postos pluviométricos da FUNCEME",
        "",
        "Gerado por `risco funceme-rain` a partir do retrato registrado em "
        "`config/funceme_chuva.json`. Condição C2 do Gate F0 (SPECS §6.0): cobertura por "
        "circuito e disponibilidade no instante da previsão. Decisão D-009.",
        "",
        "## 1. Proveniência",
        "",
        "| Item | Valor |",
        "|---|---|",
        f"| Arquivo | {snap['url']} |",
        f"| Descoberto em | {snap['descoberto_em']} |",
        f"| Acesso (UTC) | {snap['acesso']} |",
        f"| Last-Modified do servidor | {snap['last_modified'] or '—'} |",
        f"| Tamanho | {n(snap['bytes'])} bytes; {n(snap['membros_zip'])} membros |",
        f"| sha256 | `{snap['sha256']}` |",
        f"| Dia do retrato (hora local) | {p['dia_do_retrato']} |",
        "",
        "- Caminho até o arquivo (`CONFIRMADO_EM_DADOS` em 2026-11-30): `www.funceme.br` "
        "redireciona (http) para o portal https://www.ce.gov.br/funceme/, que lista o "
        "Calendário de Chuvas (https://chuvas.funceme.br); o script do app cita o arquivo. "
        "Por https, `www.funceme.br` entrega um certificado autoassinado de ingress Kubernetes.",
        "- TLS (verificado em 2026-12-01): os servidores da FUNCEME usados aqui (`chuvas`, "
        "`cdn`) enviam a cadeia completa (Let's Encrypt) e passam na verificação padrão. Só o "
        'portal `www.ce.gov.br` omite o intermediário "Amazon RSA 2048 M01", fixado por '
        "sha256 em `config/certs/` para quando for preciso acessá-lo (`sources/tls.py`). Um "
        "registro anterior atribuía a falha também à FUNCEME: era um antivírus local "
        "interceptando HTTPS.",
        "- Licença e termos de uso: não encontrados (`NÃO_VERIFICADO`). O bruto não é "
        "redistribuído; relatórios trazem só agregados.",
    ]
    if snap.get("nota"):
        lines.append(f"- Nota do registro: {snap['nota']}")

    lines += [
        "",
        "## 2. Conteúdo e contagens (`CONFIRMADO_EM_DADOS`)",
        "",
        "Um `.txt` por posto (UTF-8, `;`), uma linha por mês, colunas `Dia1`…`Dia31`. "
        "Células de dia lidas = descartadas + mantidas (invariante conferido no código).",
        "",
        "| Contagem | Valor |",
        "|---|---|",
        f"| Arquivos no zip (vazios) | {n(c['arquivos'])} ({n(c['arquivos_vazios'])}) |",
        f"| Postos com dados | {n(c['postos'])} |",
        f"| Postos sem coordenada válida (fora do Ceará, ex.: 0, 0) | "
        f"{n(c['postos_coordenada_invalida'])} |",
        f"| Linhas (posto × mês) | {n(c['linhas_mes'])} |",
        f"| Células de dia lidas (linhas × 31) | {n(c['celulas_dia'])} |",
        f"| Descartadas: data inexistente (ex.: 30/02) | {n(c['descartadas_data_inexistente'])}"
        f" (sem o código 888: {n(c['inexistentes_sem_codigo_888'])}) |",
        f"| Mantidas: valor válido | {n(c['mantidas_validas'])} |",
        f"| Mantidas como ausentes: 999 | {n(c['mantidas_ausentes_999'])} |",
        f"| Mantidas como ausentes: 888 em data válida | {n(c['mantidas_ausentes_888'])} |",
        f"| Mantidas como ausentes: não numérico | {n(c['mantidas_ausentes_nao_numericas'])} |",
        f"| Mantidas como ausentes: fora da faixa (< 0 ou ≥ 888) | "
        f"{n(c['mantidas_ausentes_fora_da_faixa'])} |",
        f"| Meses sem ausência: `Total` ≠ soma dos dias (tolerância 0,15 mm) | "
        f"{frac(c['meses_total_inconsistente'], c['meses_sem_ausencia'])} |",
        "",
        "Leitura dos códigos (sem dicionário oficial): 888 marca dia inexistente; 999 só "
        "ocorre em datas válidas e é tratado como ausente (`HIPÓTESE` forte, sustentada pela "
        "coerência de `Total` nos meses sem 999).",
    ]

    conv = p["convencao"]
    lines += [
        "",
        "## 3. Convenção de horário",
        "",
        f"Uma nota oficial da FUNCEME ({conv['fonte']}) lista os maiores acumulados da janela "
        f"**{conv['janela_da_nota']}**. Valores no arquivo, por dia:",
        "",
        "| Município | Posto | mm na nota | Dia anterior | Fim da janela | Dia seguinte "
        "| Confere em |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in conv["registros"]:
        if r.get("posto_id") is None:
            lines.append(
                f"| {r['municipio']} | {r['posto']} | {n(r['mm_nota'])} | — | — | — | "
                f"{r['situacao']} |"
            )
            continue
        vals = [n(v) for v in r["valores"].values()]
        lines.append(
            f"| {r['municipio']} | {r['posto']} | {n(r['mm_nota'])} | "
            + " | ".join(vals)
            + f" | {r['dia_que_confere'] or 'nenhum dia'} |"
        )
    lines += [
        "",
        f"**{conv['conferem_no_dia_do_fim_da_janela']} de {conv['total']}** registros "
        f"conferem no dia {conv['fim_da_janela']}, o fim da janela. Logo, o valor do dia D é a "
        "chuva das 7h de D−1 às 7h de D (`CONFIRMADO_EM_DADOS` para esses postos; "
        "`HIPÓTESE` estender a toda a rede).",
        "",
        "**Regra de vazamento** (SPECS §2.3): com `as_of` às 00:00 do dia D, uma feature de "
        "chuva só pode usar leituras do arquivo até o dia D−1 (janela que termina às 7h de "
        "D−1). A leitura do dia D termina às 7h de D, depois do `as_of`.",
    ]

    groups = p["postos_por_completude"]
    lines += [
        "",
        f"## 4. Completude em [{start}, {end})",
        "",
        f"Denominador: {n(groups['dias_periodo'])} dias por posto (dias sem linha contam "
        "como ausentes).",
        "",
        "| Completude do posto no período | Postos |",
        "|---|---|",
        f"| Algum dia válido | {n(groups['algum'])} |",
        f"| ≥ 50% | {n(groups['50'])} |",
        f"| ≥ 90% | {n(groups['90'])} |",
        f"| ≥ 99% | {n(groups['99'])} |",
        "",
        f"Postos da rede de cobertura (≥ {p['completude_minima']:.0%}, coordenada válida) "
        f"em Fortaleza: {n(p['fortaleza_na_rede'])}.",
        "",
        "| Mês | Postos com dado | Dias válidos / posto-dias desses postos |",
        "|---|---|---|",
    ]
    for m in p["por_mes"]:
        lines.append(
            f"| {m['mes']} | {n(m['postos_com_dado'])} | "
            f"{frac(m['dias_validos'], m['posto_dias'])} |"
        )

    lines += [
        "",
        "## 5. Distância de cada circuito ao posto mais próximo",
        "",
        "Envoltória do circuito (F0.5) até o posto mais próximo; ponderação por unidades "
        "consumidoras da BDGD.",
        "",
        "| Cenário | Postos | Distância (km) | ≤ 10 km | ≤ 25 km | ≤ 50 km |",
        "|---|---|---|---|---|---|",
        *_coverage_rows(p["cobertura"], "postos"),
    ]
    if p.get("inmet_referencia"):
        lines += _coverage_rows(p["inmet_referencia"], "estacoes")
        lines.append("")
        lines.append(
            "A última linha é o INMET, de `reports/c2_meteorologia.json`: estações 'Operante' "
            "de todo o país (a mais próxima de um circuito pode estar em estado vizinho)."
        )

    curve = p["disponibilidade"]
    lines += [
        "",
        "## 6. Disponibilidade no retrato",
        "",
        f"Retrato de {p['dia_do_retrato']} ({snap['acesso']} UTC). Para cada dia, quantos "
        "postos da rede de cobertura já tinham valor válido. Um único retrato mede o atraso "
        "daquele dia; generalizar é `HIPÓTESE` até haver retratos de vários dias.",
        "",
        "| Dia do arquivo | Dias antes do retrato | Postos com valor |",
        "|---|---|---|",
    ]
    for r in curve:
        lines.append(
            f"| {r['data']} | {r['dias_antes_do_retrato']} | "
            f"{frac(r['postos_com_valor'], r['rede'])} |"
        )
    lines += [
        "",
        "Leitura para a Fase 1: com `as_of` às 00:00 de D+1, a leitura mais recente permitida "
        "é a do dia D. A linha do dia do retrato (0 dias antes, baixado à tarde) é um limite "
        "inferior para o que estaria disponível à meia-noite seguinte; a cobertura por "
        'circuito desses postos está na seção 5 ("Postos que já tinham o dia do retrato"). '
        "Features de chuva no regime operacional (SPECS §6.4.1) devem usar só postos que "
        "publicam a tempo; o regime oráculo pode usar a rede completa.",
        "",
        "## 7. Limitações",
        "",
        "- Só chuva acumulada em 24 h. Vento e raios não estão neste arquivo. A API das "
        "estações automáticas da FUNCEME (`api1.funceme.br`, rotas lidas do script de "
        "https://pcd.funceme.br) ainda não foi sondada (`NÃO_VERIFICADO`).",
        "- Licença não encontrada; ver seção 1.",
        "- Disponibilidade medida num único retrato; ver seção 6.",
        "- Posição do posto é a declarada no arquivo; não foi conferida em campo.",
        "",
    ]
    return "\n".join(lines)
