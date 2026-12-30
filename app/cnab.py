"""Primitivas comuns aos arquivos de remessa CNAB 240.

Cada banco tem seu modulo com as posicoes dos registros; aqui ficam os
formatadores de campo e as conferencias que valem para todos.
"""
import unicodedata
from datetime import date

from . import config as cfg


class RemessaError(RuntimeError):
    pass


def dig(v) -> str:
    return "".join(c for c in str(v if v is not None else "") if c.isdigit())


def alfa(v, n: int) -> str:
    s = unicodedata.normalize("NFKD", str(v if v is not None else "")).encode("ascii", "ignore").decode()
    s = "".join(c if 32 <= ord(c) < 127 else " " for c in s).upper()
    return s[:n].ljust(n)


def num(v, n: int) -> str:
    return dig(v)[-n:].zfill(n)


def val(v, n: int) -> str:
    s = str(int(round(float(v or 0) * 100)))
    if len(s) > n:
        raise RemessaError(f"valor {v} nao cabe em {n} posicoes")
    return s.zfill(n)


def dt(v) -> str:
    """AAAA-MM-DD (ou ISO com hora) -> DDMMAAAA."""
    return date.fromisoformat(str(v)[:10]).strftime("%d%m%Y")


def reg(nome: str, *partes: str) -> str:
    linha = "".join(partes)
    if len(linha) != 240:
        raise RemessaError(f"{nome} saiu com {len(linha)} posicoes (esperado 240)")
    return linha


# --- conta debitada ----------------------------------------------------------
CAMPOS_CONTA = ("cnpj", "nome", "agencia", "conta", "dac")


def checar_conta(c: dict) -> dict:
    falta = [k for k in CAMPOS_CONTA if not str(c.get(k) or "").strip()]
    if falta:
        raise RemessaError(f"conta bancaria sem {', '.join(falta)}; corrija o cadastro no CISS")
    return c


# --- codigo de barras da guia ------------------------------------------------
def linha48(guia: dict) -> str:
    """Linha digitavel de 48 digitos, conferida contra o codigo de barras de 44."""
    r = guia.get("resposta") or {}
    ld, cb = dig(r.get("LinhaDigitavel")), dig(r.get("CodigoBarras"))
    if len(ld) != 48:
        raise RemessaError(f"linha digitavel com {len(ld)} digitos (esperado 48); "
                           "consulte a guia de novo na Brasil NFe")
    if cb and "".join(ld[i * 12:i * 12 + 11] for i in range(4)) != cb:
        raise RemessaError("linha digitavel nao confere com o codigo de barras da guia")
    return ld


def barras44(guia: dict) -> str:
    """Codigo de barras de 44 digitos: o da guia, ou derivado da linha digitavel."""
    r = guia.get("resposta") or {}
    cb, ld = dig(r.get("CodigoBarras")), dig(r.get("LinhaDigitavel"))
    derivado = "".join(ld[i * 12:i * 12 + 11] for i in range(4)) if len(ld) == 48 else ""
    if len(cb) == 44:
        if derivado and derivado != cb:
            raise RemessaError("codigo de barras nao confere com a linha digitavel da guia")
        return cb
    if derivado:
        return derivado
    raise RemessaError(f"guia sem codigo de barras de 44 digitos (tem {len(cb)})")


# --- a guia pode ir para a remessa? -----------------------------------------
def checar(guia: dict | None, dia_pgto: str) -> None:
    if not guia:
        raise RemessaError("guia ainda nao gerada")
    if guia.get("situacao") != "gerada":
        raise RemessaError(f"guia esta '{guia.get('situacao')}'; so entra na remessa a guia gerada")
    if guia.get("ambiente") != 1 and not cfg.ITAU_PERMITIR_HOMOLOGACAO:
        raise RemessaError("guia de homologacao nao pode ser paga")
    r = guia.get("resposta") or {}
    if not float(r.get("Valor") or 0) > 0:
        raise RemessaError("guia sem valor")
    limite = str(r.get("DataLimitePagamento") or r.get("DataVencimento") or "")[:10]
    if limite and limite < dia_pgto and guia.get("ambiente") == 1:
        raise RemessaError(f"guia venceu em {limite[8:10]}/{limite[5:7]}/{limite[:4]}; "
                           "gere uma guia nova antes de pagar")
    barras44(guia)
