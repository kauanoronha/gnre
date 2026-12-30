"""Remessa CNAB 240 do Sicredi (banco 748) para tributo com codigo de barras.

Baseado no Manual de Pagamentos CNAB 240 do Sicredi: tipo de servico 22
(pagamento de contas, tributos e impostos) e forma de lancamento 11 (com codigo
de barras), detalhe no segmento O. Diferente do Itau, o campo do codigo de
barras tem 44 posicoes, nao 48, e o segmento B e opcional.

O manual nao cita GNRE em nenhum ponto: ele trata de tributo com codigo de
barras em geral. Confirme com o Sicredi antes de usar em producao.
"""
from datetime import datetime

from . import config as cfg
from .cnab import RemessaError, alfa, barras44, checar_conta, dig, dt, num, reg, val

BANCO = "748"
NOME_BANCO = "SICREDI"


def _conv() -> str:
    c = dig(cfg.SICREDI_CONVENIO) or cfg.SICREDI_CONVENIO.strip()
    if not c:
        raise RemessaError("SICREDI_CONVENIO nao configurado; o Sicredi exige o codigo do "
                           "convenio no header (posicoes 033-052). Peca o numero ao gerente.")
    return c


def _agencia(conta: dict) -> tuple[str, str | None]:
    """Agencia em 5 posicoes. O cadastro do CISS as vezes junta agencia e posto."""
    bruto = dig(conta.get("agencia"))
    if len(bruto) > 5:
        return num(bruto[:4], 5), (f"A agencia da conta esta cadastrada como {bruto} no CISS, com mais de "
                                   f"5 digitos. Usei {bruto[:4]} e descartei o resto, que parece ser o posto. "
                                   "Confira com o Sicredi antes de transmitir.")
    return num(bruto, 5), None


def _header_arquivo(c: dict, agora: datetime, nsa: int) -> str:
    ag, _ = _agencia(c)
    return reg(
        "header de arquivo",
        BANCO, "0000", "0", " " * 9,
        "2", num(c["cnpj"], 14), alfa(_conv(), 20),
        ag, alfa(c.get("dac_agencia"), 1), num(c["conta"], 12), alfa(c["dac"], 1), " ",
        alfa(c["nome"], 30), alfa(NOME_BANCO, 30), " " * 10,
        "1", agora.strftime("%d%m%Y"), agora.strftime("%H%M%S"),
        num(nsa, 6), num(cfg.SICREDI_VERSAO_ARQUIVO, 3), num(cfg.SICREDI_DENSIDADE, 5),
        " " * 20, " " * 20, " " * 29,
    )


def _header_lote(c: dict, lote: int) -> str:
    ag, _ = _agencia(c)
    return reg(
        "header de lote",
        BANCO, num(lote, 4), "1", "C",
        num(cfg.SICREDI_TIPO_SERVICO, 2), num(cfg.SICREDI_FORMA_PAGAMENTO, 2),
        num(cfg.SICREDI_VERSAO_LOTE, 3), " ",
        "2", num(c["cnpj"], 14), alfa(_conv(), 20),
        ag, alfa(c.get("dac_agencia"), 1), num(c["conta"], 12), alfa(c["dac"], 1), " ",
        alfa(c["nome"], 30), " " * 40,
        alfa(c.get("endereco"), 30), num(c.get("numero"), 5), alfa(c.get("complemento"), 15),
        alfa(c.get("cidade"), 20), num(dig(c.get("cep"))[:5], 5), num(dig(c.get("cep"))[5:8], 3),
        alfa(c.get("uf"), 2), " " * 8, " " * 10,
    )


def _segmento_o(lote: int, seq: int, guia: dict, dia_pgto: str) -> str:
    r, n = guia["resposta"], guia["nota"]
    return reg(
        "segmento O",
        BANCO, num(lote, 4), "3", num(seq, 5), "O", "0", "00",
        barras44(guia),                                     # 018-061, 44 posicoes
        alfa(f"GNRE {n.get('uf','')} {n.get('tipo','')} NF {n.get('numero','')}", 30),
        dt(r.get("DataVencimento") or dia_pgto),            # 092-099
        dt(dia_pgto),                                       # 100-107
        val(r["Valor"], 15),                                # 108-122
        alfa(f"{n.get('idplanilha','')}-{n.get('receita','')}", 20),   # 123-142 seu numero
        " " * 20,                                           # 143-162 nosso numero (retorno)
        " " * 68, " " * 10,
    )


def _trailer_lote(lote: int, qtd_detalhes: int, soma: float) -> str:
    return reg(
        "trailer de lote",
        BANCO, num(lote, 4), "5", " " * 9,
        num(qtd_detalhes + 2, 6), val(soma, 18), "0" * 18, "0" * 6,
        " " * 165, " " * 10,
    )


def _trailer_arquivo(qtd_lotes: int, qtd_registros: int) -> str:
    return reg(
        "trailer de arquivo",
        BANCO, "9999", "9", " " * 9,
        num(qtd_lotes, 6), num(qtd_registros, 6), "0" * 6, " " * 205,
    )


def gerar(guias: dict[str, dict], conta: dict, dia_pgto: str, agora: datetime,
          nome: str, nsa: int = 1) -> tuple[str, dict]:
    if not guias:
        raise RemessaError("nenhuma guia valida para a remessa")
    checar_conta(conta)
    _, aviso_ag = _agencia(conta)

    itens = sorted(guias.items())
    linhas = [_header_arquivo(conta, agora, nsa), _header_lote(conta, 1)]
    soma = 0.0
    for seq, (ident, g) in enumerate(itens, start=1):
        linhas.append(_segmento_o(1, seq, g, dia_pgto))
        soma += float(g["resposta"]["Valor"])
    linhas.append(_trailer_lote(1, len(itens), soma))
    linhas.append(_trailer_arquivo(1, len(linhas) + 1))

    resumo = {
        "arquivo": nome, "banco": BANCO, "nome_banco": NOME_BANCO,
        "segmento": "O", "forma_pagamento": cfg.SICREDI_FORMA_PAGAMENTO, "nsa": nsa,
        "teste": any(g.get("ambiente") != 1 for g in guias.values()),
        "data_pagamento": dia_pgto,
        "conta": {"id": conta.get("id"), "agencia": conta["agencia"], "conta": conta["conta"],
                  "dac": conta["dac"], "nome": conta["nome"], "cnpj": conta["cnpj"]},
        "qtd": len(itens), "total": round(soma, 2), "ids": [i for i, _ in itens],
        "gerado_em": agora.isoformat(timespec="seconds"),
        "avisos": [a for a in [aviso_ag] if a],
    }
    return cfg.ITAU_QUEBRA_LINHA.join(linhas) + cfg.ITAU_QUEBRA_LINHA, resumo
