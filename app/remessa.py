"""Escolhe o layout de remessa pelo banco da conta debitada."""
from datetime import datetime

from .cnab import RemessaError, checar, checar_conta  # noqa: F401
from . import itau, sicredi

BANCOS = {itau.BANCO: itau, sicredi.BANCO: sicredi}
NOMES = {itau.BANCO: "Itau", sicredi.BANCO: "Sicredi"}


def modulo(banco) -> object:
    b = str(banco or "").strip().lstrip("0").rjust(3, "0")
    if b not in BANCOS:
        raise RemessaError(f"banco {banco} sem layout de remessa; ha suporte para "
                           + " e ".join(f"{k} ({v})" for k, v in NOMES.items()))
    return BANCOS[b]


def nome_banco(banco) -> str:
    return NOMES.get(str(banco or "").strip().lstrip("0").rjust(3, "0"), f"banco {banco}")


def gerar(guias: dict, conta: dict, dia_pgto: str, agora: datetime, nome: str,
          nsa: int = 1) -> tuple[str, dict]:
    m = modulo(conta.get("banco"))
    if m is sicredi:
        return m.gerar(guias, conta, dia_pgto, agora, nome, nsa)
    return m.gerar(guias, conta, dia_pgto, agora, nome)
