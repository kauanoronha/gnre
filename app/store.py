"""Registro local das guias (JSON + PDFs) ate existir a gravacao em banco.

Evita gerar a mesma guia duas vezes e preserva o retorno entre reinicios.
A troca por banco e so reimplementar get/put.
"""
import base64
import json
import threading

from . import config as cfg

_lock = threading.Lock()
_arq = cfg.DATA_DIR / "guias.json"
_pdf = cfg.DATA_DIR / "pdf"
_rem = cfg.DATA_DIR / "remessas"
_nsa = cfg.DATA_DIR / "nsa.json"
SITUACAO = {1: "gerada", 2: "rejeitada", 3: "processando"}


def _load() -> dict:
    return json.loads(_arq.read_text("utf-8")) if _arq.exists() else {}


def get(ident: str) -> dict | None:
    with _lock:
        return _load().get(ident)


def todos() -> dict:
    with _lock:
        return _load()


def pdf_path(ident: str):
    return _pdf / f"{ident}.pdf"


def put(ident: str, registro: dict) -> dict:
    """registro = campos proprios + 'resposta' (retorno bruto da Brasil NFe)."""
    resp = registro.get("resposta") or {}
    b64 = resp.pop("Base64Pdf", None)
    with _lock:
        _pdf.mkdir(parents=True, exist_ok=True)
        if b64:
            pdf_path(ident).write_bytes(base64.b64decode(b64))
        registro["tem_pdf"] = pdf_path(ident).exists()
        todos_ = _load()
        todos_[ident] = registro
        tmp = _arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(todos_, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(_arq)
    return registro


def remessa_path(nome: str):
    return _rem / nome


def proximo_nome(prefixo: str, mmdd: str) -> str:
    """Nome no formato 8.3 que o Itau exige: 8 para o nome, 3 para a extensao.

    prefixo + MMDD + sequencial de 3 digitos, ex.: G1229001.REM (G = producao, T = teste).
    """
    base = f"{prefixo}{mmdd}"
    existentes = {x.name.upper() for x in _rem.glob("*.REM")} if _rem.exists() else set()
    for n in range(1, 1000):
        nome = f"{base}{n:03d}.REM"
        if nome not in existentes:
            return nome
    raise RuntimeError(f"mais de 999 remessas com o prefixo {base}")


def salvar_remessa(nome: str, conteudo: str, ids: list[str], resumo: dict) -> dict:
    """Grava o arquivo e marca as guias, para a mesma guia nao ir em duas remessas."""
    with _lock:
        _rem.mkdir(parents=True, exist_ok=True)
        destino = remessa_path(nome)
        if destino.exists():
            raise FileExistsError(f"a remessa {nome} ja existe")
        destino.write_text(conteudo, "latin-1")
        todos_ = _load()
        for i in ids:
            if i in todos_:
                todos_[i].setdefault("remessas", []).append(resumo)
                todos_[i]["em_remessa"] = nome
        tmp = _arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(todos_, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(_arq)
    return resumo


def registrar_pagamentos(mapa: dict[str, dict]) -> int:
    """mapa = {ident: registro do retorno}. Guarda o ultimo e o historico."""
    with _lock:
        todos_ = _load()
        n = 0
        for ident, info in mapa.items():
            if ident in todos_:
                todos_[ident]["pagamento"] = info
                todos_[ident].setdefault("pagamentos", []).append(info)
                n += 1
        tmp = _arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(todos_, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(_arq)
    return n


def proximo_nsa(banco: str) -> int:
    """Numero sequencial do arquivo, por banco. O Sicredi exige no header."""
    with _lock:
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        d = json.loads(_nsa.read_text("utf-8")) if _nsa.exists() else {}
        n = int(d.get(str(banco), 0)) + 1
        d[str(banco)] = n
        _nsa.write_text(json.dumps(d), "utf-8")
    return n


MESES = "123456789OND"


def proximo_nome_sicredi(convenio: str, agora) -> str:
    """CCCCDDSS.REM com convenio de 4+ digitos; CCCDDMSS.REM com 3."""
    c = "".join(x for x in str(convenio) if x.isdigit())
    dia = agora.strftime("%d")
    base = f"{c[:4]}{dia}" if len(c) >= 4 else f"{c.zfill(3)}{dia}{MESES[agora.month - 1]}"
    existentes = {x.name.upper() for x in _rem.glob("*.REM")} if _rem.exists() else set()
    for n in range(0, 100):
        nome = f"{base}{n:02d}.REM"
        if nome not in existentes:
            return nome
    raise RuntimeError(f"mais de 100 remessas no dia com o prefixo {base}")
