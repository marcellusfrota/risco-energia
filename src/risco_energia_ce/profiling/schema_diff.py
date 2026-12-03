"""Diff de esquema entre duas versões de uma tabela."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class TypeChange:
    name: str
    old_type: str
    new_type: str


@dataclass(frozen=True)
class SchemaDiff:
    only_old: list[str]
    only_new: list[str]
    common: list[str]
    type_changes: list[TypeChange]
    # Colunas que só diferem em maiúsculas/minúsculas: provável mesma coluna, a confirmar.
    case_only_renames: list[tuple[str, str]]
    order_changed: bool


def diff_schemas(old: Sequence[tuple[str, str]], new: Sequence[tuple[str, str]]) -> SchemaDiff:
    """Compara (nome, tipo) de duas versões. Não tenta adivinhar renomeações semânticas."""
    old_types = dict(old)
    new_types = dict(new)
    common = [name for name, _ in old if name in new_types]
    only_old = [name for name, _ in old if name not in new_types]
    only_new = [name for name, _ in new if name not in old_types]

    new_by_lower: dict[str, list[str]] = {}
    for name in only_new:
        new_by_lower.setdefault(name.lower(), []).append(name)
    case_only = [
        (name, new_by_lower[name.lower()][0])
        for name in only_old
        if len(new_by_lower.get(name.lower(), [])) == 1
    ]
    type_changes = [
        TypeChange(name, old_types[name], new_types[name])
        for name in common
        if old_types[name] != new_types[name]
    ]
    order_old = [n for n, _ in old if n in new_types]
    order_new = [n for n, _ in new if n in old_types]
    return SchemaDiff(
        only_old=only_old,
        only_new=only_new,
        common=common,
        type_changes=type_changes,
        case_only_renames=case_only,
        order_changed=order_old != order_new,
    )
