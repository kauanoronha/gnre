"""Leitura do arquivo retorno do Itau (CNAB 240 SISPAG).

O banco devolve, para cada registro da remessa, ate cinco ocorrencias de dois
digitos nas posicoes 231-240 do segmento O. Sao elas que dizem se o pagamento
saiu. Codigo que o manual nao documenta aqui fica como "desconhecida": e melhor
mostrar o codigo cru do que supor que foi pago.
"""
import re
from datetime import date

# Codigos confirmados no manual tecnico do SISPAG (nota 8).
OCORRENCIAS = {
    "00": ("paga", "Pagamento efetuado"),
    "BD": ("agendada", "Pagamento agendado"),
    "BE": ("agendada", "Pagamento agendado, forma alterada para OP"),
    "RJ": ("devolvida", "Registro rejeitado pelo banco"),
    "RS": ("agendada", "Disponivel para antecipacao no risco sacado"),
}
# Pior primeiro: uma linha com varias ocorrencias vale pela mais grave.
PRIORIDADE = ["devolvida", "desconhecida", "agendada", "paga"]


class RetornoError(RuntimeError):
    pass


def _f(linha: str, a: int, b: int) -> str:
    return linha[a - 1:b]


def _data(v: str) -> str | None:
    v = v.strip()
    if not re.fullmatch(r"\d{8}", v) or v == "0" * 8:
        return None
    try:
        return date(int(v[4:]), int(v[2:4]), int(v[:2])).isoformat()
    except ValueError:
        return None


def ler(conteudo: bytes | str) -> dict:
    """Devolve {'conta': {...}, 'registros': [...]} a partir do arquivo retorno."""
    texto = conteudo.decode("latin-1") if isinstance(conteudo, bytes) else conteudo
    linhas = [l.rstrip("\r\n") for l in texto.splitlines() if l.strip()]
    if not linhas:
        raise RetornoError("arquivo vazio")
    if len(linhas[0]) != 240:
        raise RetornoError(f"nao parece CNAB 240: a primeira linha tem {len(linhas[0])} posicoes")

    cab = linhas[0]
    if _f(cab, 143, 143) != "2":
        raise RetornoError("esse arquivo nao e um retorno (posicao 143 deveria ser 2); "
                           "parece a propria remessa que voce enviou")
    conta = {
        "banco": _f(cab, 1, 3), "cnpj": _f(cab, 19, 32).strip(),
        "agencia": _f(cab, 53, 57).lstrip("0"), "conta": _f(cab, 59, 70).lstrip("0"),
        "dac": _f(cab, 72, 72), "nome": _f(cab, 73, 102).strip(),
        "gerado_em": _data(_f(cab, 144, 151)),
    }

    registros = []
    for l in linhas:
        if len(l) != 240 or _f(l, 8, 8) != "3" or _f(l, 14, 14) != "O":
            continue
        brutas = _f(l, 231, 240)
        codigos = [brutas[i:i + 2] for i in range(0, 10, 2)]
        codigos = [c for c in codigos if c.strip()]
        situacoes, textos = [], []
        for c in codigos:
            sit, txt = OCORRENCIAS.get(c, ("desconhecida", f"ocorrencia {c} nao mapeada"))
            situacoes.append(sit)
            textos.append(f"{c} - {txt}")
        situacao = next((s for s in PRIORIDADE if s in situacoes), "desconhecida" if codigos else "sem_ocorrencia")
        registros.append({
            "seu_numero": _f(l, 175, 194).strip(),
            "nosso_numero": _f(l, 216, 230).strip(),
            "descricao": _f(l, 66, 95).strip(),
            "vencimento": _data(_f(l, 96, 103)),
            "data_pagamento": _data(_f(l, 137, 144)),
            "valor": int(_f(l, 122, 136) or 0) / 100,
            "valor_pago": int(_f(l, 145, 159) or 0) / 100,
            "codigos": codigos,
            "situacao": situacao,
            "mensagem": "; ".join(textos) or "sem ocorrencia informada",
        })
    if not registros:
        raise RetornoError("nenhum registro de pagamento (segmento O) no arquivo")
    return {"conta": conta, "registros": registros}


def casar(registros: list[dict], guias: dict, conta: str = "") -> tuple[dict, list]:
    """Liga cada registro a uma guia pelo 'seu numero' (IDPLANILHA-receita).

    Quando o mesmo numero existe em mais de uma empresa, desempata pela conta da
    remessa em que a guia entrou. Devolve ({ident: registro}, nao_encontrados).
    """
    indice: dict[str, list[str]] = {}
    for ident, g in guias.items():
        n = g.get("nota") or {}
        chave = f"{n.get('idplanilha')}-{n.get('receita')}"
        indice.setdefault(chave, []).append(ident)

    casados, soltos = {}, []
    for r in registros:
        cands = indice.get(r["seu_numero"], [])
        if len(cands) > 1:
            cands = [i for i in cands if any(
                str((rem.get("conta") or {}).get("conta", "")).lstrip("0") == conta
                for rem in (guias[i].get("remessas") or []))] or cands
        if not cands:
            soltos.append(r)
        else:
            casados[cands[0]] = r
    return casados, soltos
