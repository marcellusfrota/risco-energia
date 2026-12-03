"""Relatório da F0.5: geografia e granularidade."""

from typing import Any

from risco_energia_ce.geo.granularity import MAPPING_ACCURACY_MIN, REPRESENTABLE_MIN
from risco_energia_ce.reporting.fmt import frac, n

_CLASS_LABEL = {
    "viavel": "**viável**",
    "condicional": "**condicional**",
    "nao_sustentado": "**não sustentado**",
}


def _q(d: dict[str, Any], digits: int = 1, scale: float = 1.0, suffix: str = "") -> str:
    if not d.get("n"):
        return "—"
    parts = []
    for key in ("p10", "p25", "p50", "p75", "p90"):
        value = d[key] * scale
        parts.append(f"{key}={value:.{digits}f}{suffix}".replace(".", ","))
    return f"n={n(d['n'])}; " + ", ".join(parts)


def render_geo_report(e: dict[str, Any]) -> str:
    mun, aff, ov = e["municipio"], e["fracao_afetada"], e["sobreposicao"]
    seg = e["segmentos_vs_conjunto"]
    seg_total = seg["mesmo"] + seg["outro"] + seg["fora"]
    ds, cp = e["distancia_subestacao"], e["conjunto_poligono_vs_segmentos"]
    lines = [
        "# F0.5 — Geografia e granularidade",
        "",
        "Gerado por `risco geo-granularity`. Fontes: BDGD Enel CE 2025-12-31 (SSDMT, CONJ, SUB, "
        "contagens agregadas de UCBT_tab/UCMT_tab por circuito) e trechos 2025–2026. "
        "Nenhuma coordenada ou registro individual de consumidor é usado ou publicado: só "
        "contagens por circuito.",
        "",
        "## 1. Classificação por nível",
        "",
        "| Nível | Classe | Evidência |",
        "|---|---|---|",
    ]
    for c in e["classificacao"]:
        lines.append(f"| {c['nivel']} | {_CLASS_LABEL[c['classe']]} | {c['motivo']} |")
    lines += [
        "",
        "### Critérios (limiares propostos, não fixados pelo SPECS)",
        "",
        f"- Representável: ≥ {REPRESENTABLE_MIN:.0%} dos trechos localizáveis na unidade sem "
        "ambiguidade e com geometria.",
        f"- Mapeamento derivado aceitável (ex.: alimentador → município para 2025): acerto ≥ "
        f"{MAPPING_ACCURACY_MIN:.0%}, medido onde a verdade existe (2026).",
        "- **Condicional** = representável, mas a unidade não descreve a área afetada; "
        "serve para risco agregado com essa ressalva explícita.",
        "",
        "## 2. CRS e validade das geometrias",
        "",
        "| Camada | CRS | Feições | Nulas | Vazias | Inválidas |",
        "|---|---|---|---|---|---|",
    ]
    for v in e["validade"]:
        lines.append(
            f"| {v['layer']} | {v['crs']} | {n(v['features'])} | {n(v['null_geometries'])} | "
            f"{n(v['empty_geometries'])} | {n(v['invalid_geometries'])} |"
        )
    lines += [
        "",
        "Medidas em metros usam SIRGAS 2000 / UTM 24S (EPSG:31984).",
        "",
        "## 3. Tamanho dos circuitos",
        "",
        "A BDGD não tem polígono de circuito; a área é aproximada pela envoltória convexa dos "
        "segmentos de média tensão (limite superior grosseiro da área servida).",
        "",
        f"- Circuitos com geometria: {n(e['circuitos_com_geometria'])}",
        f"- Comprimento da rede MT (km): {_q(e['comprimento_km'])}",
        f"- Envoltória (km²): {_q(e['envoltoria_km2'])}",
        f"- Área dos conjuntos (km²): {_q(e['conj_area_km2'])}",
        f"- Unidades consumidoras por circuito: {_q(e['uc_por_circuito'], 0)}",
        "- UCs em circuitos sem geometria de MT: "
        f"{frac(e['uc_sem_circuito_com_geometria'], e['uc_total'])}",
        "",
        "## 4. Sobreposição entre circuitos",
        "",
        f"- Outras envoltórias que intersectam cada uma: {_q(ov['n_sobrepostos'], 0)}",
        f"- Fração de cada envoltória coberta por outras: {_q(ov['fracao_sobreposta'], 2)}",
        f"- Circuitos com mais da metade da envoltória sobreposta: "
        f"{frac(ov['circuitos_mais_da_metade_sobreposta'], e['circuitos_com_geometria'])}",
        "",
        "Envoltórias sobrepostas significam que um ponto do mapa pode estar perto de vários "
        "circuitos: o circuito não particiona o território.",
        "",
        "## 5. Coerência geométrica: subestações e conjuntos",
        "",
        "### Rede × subestação (CTMT.SUB → polígono SUB)",
        "",
        "Todo alimentador sai de uma subestação; a rede de cada circuito deve tocar o "
        "polígono da própria subestação.",
        "",
        f"- Distância à própria subestação (m): {_q(ds['propria_m'], 0)}",
        f"- Até 1 km da própria: {frac(ds['propria_ate_1km'], ds['circuitos'])}",
        f"- Referência, subestação sorteada (seed 42), até 1 km: "
        f"{frac(ds['sorteada_ate_1km'], ds['circuitos'])}",
        "",
        "### Rede × polígonos de conjunto (CONJ)",
        "",
        "Ponto sobre cada segmento comparado com o polígono `CONJ` em que cai:",
        "",
        f"- No polígono do próprio código de conjunto: {frac(seg['mesmo'], seg_total)}",
        f"- Em polígono de outro código: {frac(seg['outro'], seg_total)}",
        f"- Fora de qualquer polígono: {frac(seg['fora'], seg_total)}",
        "- Conjuntos cujo centróide da rede cai no polígono de mesmo código: "
        f"{frac(cp['concordantes'], cp['total'])}",
        "",
        "**Anomalia (`CONFIRMADO_EM_DADOS`)**: a rede está na posição certa (toca a própria "
        "subestação) e o código de conjunto dos segmentos concorda com o dos registros de "
        "interrupção (F0.4, 99,9%), mas não com o código dos polígonos `CONJ`. A rede de cada "
        "conjunto cai quase toda num único polígono, de outro código e outro nome (ex.: rede "
        "de um município do interior dentro de polígono com nome de bairro de Fortaleza). "
        "Leitura provável (`HIPÓTESE`): identificadores trocados entre os polígonos da "
        "camada `CONJ` nesta versão da BDGD. Consequência: não usar os polígonos `CONJ` "
        "por código; derivar a geometria do conjunto da rede.",
        "",
        "## 6. Quanto de um circuito um evento atinge",
        "",
        "Fração = `afetados_soma` do evento-alimentador ÷ UCs do circuito na BDGD (só não "
        "programados, circuitos com UC > 0).",
        "",
        f"- Eventos-alimentador comparáveis: "
        f"{frac(aff['com_contagem_de_uc'], aff['eventos_alimentador_nao_programados'])}",
        "- Fração do circuito afetada, todos: "
        f"{_q(aff['fracao_do_circuito_afetada'], 2, 100, '%')}",
        f"- Só coletivos (afetados ≥ 2): {_q(aff['fracao_coletivos'], 2, 100, '%')}",
        f"- Até 1% do circuito: {frac(aff['ate_1pct'], aff['com_contagem_de_uc'])}",
        f"- Mais de 10%: {frac(aff['acima_10pct'], aff['com_contagem_de_uc'])}",
        f"- Mais de 50%: {frac(aff['acima_50pct'], aff['com_contagem_de_uc'])}",
        f"- Mais de 100% (inconsistência entre fontes): "
        f"{frac(aff['acima_100pct'], aff['com_contagem_de_uc'])}",
        "",
        "## 7. Município",
        "",
        f"- 2026, trechos com código IBGE válido do CE: "
        f"{frac(mun['codigo_ibge_ce_valido'], mun['trechos_2026'])}; "
        f"{n(mun['municipios_distintos_2026'])} municípios distintos.",
        "- Alimentadores por número de municípios em que registram trechos (2026): "
        + ", ".join(f"{k} mun.: {n(v)}" for k, v in mun["alimentadores_por_n_municipios"].items()),
        "- Acerto do mapeamento alimentador → município dominante (medido em 2026): "
        + frac(
            mun["mapeamento_alimentador_municipio_acerto"],
            mun["mapeamento_alimentador_municipio_den"],
        ),
        f"- Alimentadores de 2025 sem trecho em 2026 (sem município derivável): "
        f"{n(mun['alimentadores_2025_sem_2026'])} de {n(mun['alimentadores_2025'])}, "
        f"{n(mun['trechos_2025_sem_mapeamento'])} trechos.",
        "",
        "## 8. Ressalvas",
        "",
        "- Envoltória convexa superestima a área servida, sobretudo em circuitos rurais longos.",
        "- A BDGD é um retrato de 31/12/2025; a topologia muda durante o ano (manobras, "
        "novos alimentadores).",
        "- UCs por circuito vêm da BDGD; `afetados` vem do registro de interrupção. Frações "
        "acima de 100% indicam que as duas contagens não são diretamente comparáveis em "
        "parte dos casos.",
        "- Mapas: a envoltória de cada circuito está em "
        "`data/processed/circuitos_envoltorias.gpkg` (rede pública, sem dado de consumidor), "
        "para inspeção local.",
        "",
    ]
    return "\n".join(lines)
