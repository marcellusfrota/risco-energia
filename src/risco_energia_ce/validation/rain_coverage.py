"""C2: completude dos postos da FUNCEME, cobertura por circuito e disponibilidade no retrato.

Tudo descritivo; nenhuma feature é construída aqui. Os denominadores são explícitos.
"""

import unicodedata
from datetime import date, timedelta
from typing import Any

import geopandas as gpd
import pandas as pd

from risco_energia_ce.geo.station_coverage import coverage_summary, nearest_station_distance
from risco_energia_ce.ingestion.funceme_rain import STATUS_OK

# Nota oficial da FUNCEME com os cinco maiores acumulados "entre as 7h de terça-feira (10)
# e as 7h desta quarta-feira (11)" de novembro de 2026. Serve para conferir a que dia do
# arquivo a leitura das 7h é atribuída.
CONVENTION_SOURCE = (
    "https://www.ce.gov.br/funceme/2026/11/11/"
    "cariri-registra-as-maiores-chuvas-do-ceara-nas-ultimas-24-horas/"
)
CONVENTION_WINDOW = "7h de 10/11/2026 às 7h de 11/11/2026"
CONVENTION_WINDOW_END = date(2026, 11, 11)
CONVENTION_RECORDS: tuple[tuple[str, str, float], ...] = (
    ("Caririaçu", "Vila Feitosa", 73.0),
    ("Aurora", "Ingazeira", 66.0),
    ("Várzea Alegre", "Riacho Verde", 56.0),
    ("Várzea Alegre", "Várzea Alegre", 50.0),  # "sede" na nota
    ("Várzea Alegre", "Canindezinho", 46.0),
)


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).upper().strip()


def check_reading_convention(daily: pd.DataFrame, stations: pd.DataFrame) -> dict[str, Any]:
    """Valor de cada registro da nota no dia anterior, no fim da janela e no seguinte."""
    keys = stations.assign(m=stations["municipio"].map(_norm), p=stations["posto"].map(_norm))
    days = [CONVENTION_WINDOW_END + timedelta(days=k) for k in (-1, 0, 1)]
    rows = []
    for municipio, posto, mm in CONVENTION_RECORDS:
        hit = keys[(keys["m"] == _norm(municipio)) & (keys["p"] == _norm(posto))]
        row: dict[str, Any] = {"municipio": municipio, "posto": posto, "mm_nota": mm}
        if len(hit) != 1:
            row["posto_id"] = None
            row["situacao"] = f"{len(hit)} postos com esse nome"
            rows.append(row)
            continue
        pid = int(hit["posto_id"].iloc[0])
        d = daily[(daily["posto_id"] == pid) & daily["data"].isin(days)]
        values = {str(r.data): (None if pd.isna(r.mm) else float(r.mm)) for r in d.itertuples()}
        row["posto_id"] = pid
        row["valores"] = {day.isoformat(): values.get(str(day)) for day in days}
        matches = [day.isoformat() for day in days if values.get(str(day)) == mm]
        row["dia_que_confere"] = matches[0] if len(matches) == 1 else None
        rows.append(row)
    conferem_no_fim = sum(
        r.get("dia_que_confere") == CONVENTION_WINDOW_END.isoformat() for r in rows
    )
    return {
        "fonte": CONVENTION_SOURCE,
        "janela_da_nota": CONVENTION_WINDOW,
        "fim_da_janela": CONVENTION_WINDOW_END.isoformat(),
        "registros": rows,
        "conferem_no_dia_do_fim_da_janela": conferem_no_fim,
        "total": len(rows),
    }


def _in_window(daily: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    return daily[(daily["data"] >= start) & (daily["data"] < end)]


def completeness(daily: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Por posto: dias com valor válido / dias do período (fim exclusivo).

    O denominador é sempre o número de dias do período, mesmo que o arquivo do posto
    não tenha a linha do mês.
    """
    days = (end - start).days
    w = _in_window(daily, start, end)
    valid = w[w["status"] == STATUS_OK].groupby("posto_id").size()
    out = pd.DataFrame({"posto_id": sorted(daily["posto_id"].unique())})
    out["dias_validos"] = out["posto_id"].map(valid).fillna(0).astype(int)
    out["dias_periodo"] = days
    out["completude"] = out["dias_validos"] / days
    return out


def monthly_reporting(daily: pd.DataFrame, start: date, end: date) -> list[dict[str, Any]]:
    """Por mês: postos com ao menos um dia válido e fração de dias válidos entre eles."""
    w = _in_window(daily, start, end).copy()
    w["mes"] = pd.to_datetime(w["data"].astype("datetime64[ms]")).dt.strftime("%Y-%m")
    w["ok"] = w["status"] == STATUS_OK
    active = w[w.groupby(["mes", "posto_id"])["ok"].transform("any")]
    rows = []
    for mes, g in active.groupby("mes", sort=True):
        rows.append(
            {
                "mes": str(mes),
                "postos_com_dado": int(g["posto_id"].nunique()),
                "dias_validos": int(g["ok"].sum()),
                "posto_dias": len(g),
            }
        )
    return rows


def reporting_curve(
    daily: pd.DataFrame, network: pd.Series, snapshot_day: date, days: int = 14
) -> list[dict[str, Any]]:
    """Quantos postos da rede já têm valor válido para cada dia anterior ao retrato.

    Com um único retrato, mede o atraso daquele dia, não a regra geral (`HIPÓTESE`
    generalizar). Denominador: `network`, os postos usados na cobertura.
    """
    ids = set(network.tolist())
    rows = []
    for back in range(days):
        day = snapshot_day - timedelta(days=back)
        d = daily[(daily["data"] == day) & daily["posto_id"].isin(ids)]
        rows.append(
            {
                "data": day.isoformat(),
                "dias_antes_do_retrato": back,
                "postos_com_valor": int((d["status"] == STATUS_OK).sum()),
                "rede": len(ids),
            }
        )
    return rows


def ids_with_value_on(daily: pd.DataFrame, day: date) -> pd.Series:
    """Postos que já tinham valor válido para `day` no retrato."""
    d = daily[(daily["data"] == day) & (daily["status"] == STATUS_OK)]
    return d["posto_id"].drop_duplicates().sort_values(ignore_index=True)


def rain_coverage(
    stations: pd.DataFrame,
    scenarios: dict[str, pd.Series],
    hulls: gpd.GeoDataFrame,
    ucs: pd.DataFrame,
) -> dict[str, dict[str, Any]]:
    """Distância de cada circuito ao posto mais próximo, para cada conjunto de postos.

    Só entram postos com coordenada válida.
    """
    located = stations[stations["coordenada_valida"]]
    result: dict[str, dict[str, Any]] = {}
    for name, ids in scenarios.items():
        st = located[located["posto_id"].isin(set(ids.tolist()))]
        frame = pd.DataFrame(
            {"codigo": st["posto_id"].astype(str), "lat": st["lat"], "lon": st["lon"]}
        )
        result[name] = {
            "postos": len(frame),
            "resumo": coverage_summary(nearest_station_distance(hulls, frame), ucs),
        }
    return result


def network_ids(stations: pd.DataFrame, compl: pd.DataFrame, min_completeness: float) -> pd.Series:
    merged = stations.merge(compl, on="posto_id", how="left")
    keep = merged["coordenada_valida"] & (merged["completude"] >= min_completeness)
    return merged.loc[keep, "posto_id"].sort_values(ignore_index=True)
