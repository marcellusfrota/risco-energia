"""Extrai da BDGD a tabela de circuitos de média tensão (CTMT) com atributos agregados."""

import logging
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from risco_energia_ce.profiling.bdgd import read_columns

logger = logging.getLogger(__name__)


def build_circuit_table(gdb_zip: Path, out_path: Path) -> int:
    """Uma linha por CTMT, com contagens de segmentos (SSDMT) e transformadores (UNTRMT).

    `conjunto` é o conjunto dos segmentos do circuito; na BDGD 2025-12-31 cada circuito
    com segmentos está em um único conjunto (`n_conjuntos` guarda isso para auditoria).
    Circuitos sem segmento em SSDMT ficam com `n_segmentos = 0`: não têm geometria de MT.
    """
    ctmt = read_columns(gdb_zip, "CTMT", ["COD_ID", "NOME", "SUB"])
    ssdmt = read_columns(gdb_zip, "SSDMT", ["CTMT", "CONJ", "ARE_LOC"])
    untrmt = read_columns(gdb_zip, "UNTRMT", ["CTMT"])

    segments = Counter(ssdmt["CTMT"])
    urban = Counter(
        ct for ct, area in zip(ssdmt["CTMT"], ssdmt["ARE_LOC"], strict=True) if area == "UB"
    )
    conj_by_circuit: dict[str, Counter[str]] = {}
    for ct, cj in zip(ssdmt["CTMT"], ssdmt["CONJ"], strict=True):
        conj_by_circuit.setdefault(ct, Counter())[cj] += 1
    transformers = Counter(untrmt["CTMT"])

    codes = ctmt["COD_ID"]
    order = sorted(range(len(codes)), key=lambda i: codes[i])

    def most_common(code: str) -> str | None:
        counter = conj_by_circuit.get(code)
        return counter.most_common(1)[0][0] if counter else None

    table = pa.table(
        {
            "COD_ID": [codes[i] for i in order],
            "NOME": [ctmt["NOME"][i] for i in order],
            "SUB": [ctmt["SUB"][i] for i in order],
            "n_segmentos": [segments.get(codes[i], 0) for i in order],
            "n_segmentos_urbanos": [urban.get(codes[i], 0) for i in order],
            "conjunto": [most_common(codes[i]) for i in order],
            "n_conjuntos": [len(conj_by_circuit.get(codes[i], ())) for i in order],
            "n_transformadores": [transformers.get(codes[i], 0) for i in order],
        }
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out_path, compression="zstd")
    logger.info(
        "bdgd.circuits rows=%d with_segments=%d orphan_segment_refs=%d",
        table.num_rows,
        sum(1 for c in codes if segments.get(c)),
        sum(n for c, n in segments.items() if c not in set(codes)),
    )
    return int(table.num_rows)
