"""Remessa CNAB 240 (SISPAG Itau) para pagamento de GNRE com codigo de barras.

Baseado no Manual Tecnico SISPAG - Layout CNAB 240 do Itau:
  header de lote com tipo de pagamento 22 (tributos) e forma de pagamento 91
  (GNRE e tributos com codigo de barras); detalhe no segmento O, que no Itau
  leva as 48 posicoes da linha digitavel (e nao as 44 do codigo de barras).

O painel so monta o arquivo. Quem importa e autoriza o pagamento e voce, no Itau.
"""
import unicodedata
from datetime import date, datetime

from . import config as cfg

BANCO = "341"
NOME_BANCO = "BANCO ITAU SA"
VERSAO_ARQUIVO = cfg.ITAU_VERSAO_ARQUIVO
VERSAO_LOTE = cfg.ITAU_VERSAO_LOTE
TIPO_PAGAMENTO = cfg.ITAU_TIPO_PAGAMENTO   # 22 = tributos
SEGMENTO = cfg.ITAU_SEGMENTO
FORMA_PAGAMENTO = cfg.ITAU_FORMA_PAGAMENTO_N if SEGMENTO == "N" else cfg.ITAU_FORMA_PAGAMENTO


from .cnab import (RemessaError, alfa as _alfa, barras44, checar, checar_conta,  # noqa: F401
                   dig as _dig, dt as _dt, linha48, num as _num, reg as _reg, val as _val)

# --- montagem ----------------------------------------------------------------
def _header_arquivo(c: dict, agora: datetime) -> str:
    return _reg(
        "header de arquivo",
        BANCO, "0000", "0", " " * 6, _num(VERSAO_ARQUIVO, 3),
        "2", _num(c["cnpj"], 14), " " * 20,
        _num(c["agencia"], 5), " ", _num(c["conta"], 12), " ", _num(c["dac"], 1),
        _alfa(c["nome"], 30), _alfa(NOME_BANCO, 30), " " * 10,
        "1", agora.strftime("%d%m%Y"), agora.strftime("%H%M%S"),
        "0" * 9, "0" * 5, " " * 69,
    )


def _header_lote(c: dict, lote: int) -> str:
    return _reg(
        "header de lote",
        BANCO, _num(lote, 4), "1", "C", _num(TIPO_PAGAMENTO, 2), _num(FORMA_PAGAMENTO, 2),
        _num(VERSAO_LOTE, 3), " ",
        "2", _num(c["cnpj"], 14), " " * 20,
        _num(c["agencia"], 5), " ", _num(c["conta"], 12), " ", _num(c["dac"], 1),
        _alfa(c["nome"], 30), " " * 30, " " * 10,
        _alfa(c.get("endereco"), 30), _num(c.get("numero"), 5), _alfa(c.get("complemento"), 15),
        _alfa(c.get("cidade"), 20), _num(c.get("cep"), 8), _alfa(c.get("uf"), 2),
        " " * 8, " " * 10,
    )


def _segmento_o(lote: int, seq: int, guia: dict, dia_pgto: str) -> str:
    r, n = guia["resposta"], guia["nota"]
    # Nota do manual: o numero da NF e exigido na GNRE de substituicao tributaria
    # por operacao; nas demais receitas o campo vai zerado.
    nf = _num(n.get("numero"), 9) if str(n.get("receita")) == cfg.RECEITA_ST else "0" * 9
    return _reg(
        "segmento O",
        BANCO, _num(lote, 4), "3", _num(seq, 5), "O", "000",
        linha48(guia),
        _alfa(f"GNRE {n.get('uf','')} {n.get('tipo','')} NF {n.get('numero','')}", 30),
        _dt(r.get("DataVencimento") or dia_pgto),
        "REA", "0" * 15, _val(r["Valor"], 15), _dt(dia_pgto),
        "0" * 15, " " * 3, nf, " " * 3,
        _alfa(f"{n.get('idplanilha','')}-{n.get('receita','')}", 20),
        " " * 21, " " * 15, " " * 10,
    )


def _segmento_n(lote: int, seq: int, guia: dict, dia_pgto: str) -> str:
    """Detalhe no segmento N, no registro de GARE-SP ICMS do Anexo C (tributo 05).

    Nao ha layout de GNRE no segmento N, nem no manual do Itau nem no padrao
    FEBRABAN: o segmento N e "tributos sem codigo de barras" e cobre GPS, DARF,
    DARF Simples, GARE-SP, IPVA, DPVAT e FGTS. Este registro e a aproximacao
    mais proxima e existe para o teste pedido pelo banco. Tres limites que o
    layout impoe e que nenhum preenchimento resolve:
      - a receita da GNRE tem 6 digitos (100102) e o campo tem 4;
      - nao ha campo de UF favorecida, entao a GNRE de outro estado nao se
        identifica;
      - o codigo de barras nao e transmitido.
    """
    r, n = guia["resposta"], guia["nota"]
    valor = float(r["Valor"])
    receita = cfg.ITAU_RECEITA_N or _dig(n.get("receita"))[-4:]
    emissao = str(n.get("emissao") or dia_pgto)[:10]
    return _reg(
        "segmento N",
        BANCO, _num(lote, 4), "3", _num(seq, 5), "N", "000",
        _num(cfg.ITAU_TRIBUTO_N, 2),            # 018-019 identificacao do tributo
        _num(receita, 4),                        # 020-023 codigo da receita
        "2",                                     # 024    tipo de inscricao: CNPJ
        _num(n.get("emit_cnpj"), 14),            # 025-038 inscricao do contribuinte
        _num(cfg.ITAU_INSCRICAO_ESTADUAL, 12),   # 039-050 inscricao estadual
        "0" * 13,                                # 051-063 divida ativa
        f"{emissao[5:7]}{emissao[:4]}",          # 064-069 referencia MMAAAA
        "0" * 13,                                # 070-082 parcela
        _val(valor, 14),                         # 083-096 valor da receita
        "0" * 14,                                # 097-110 juros
        "0" * 14,                                # 111-124 multa
        _val(valor, 14),                         # 125-138 valor do pagamento
        _dt(r.get("DataVencimento") or dia_pgto),  # 139-146 vencimento
        _dt(dia_pgto),                           # 147-154 data de pagamento
        " " * 11,                                # 155-165 complemento
        _alfa(n.get("emit_nome") or n.get("emit_cnpj"), 30),  # 166-195 nome do contribuinte
        _alfa(f"{n.get('idplanilha','')}-{n.get('receita','')}", 20),  # 196-215 seu numero
        " " * 15,                                # 216-230 nosso numero (retorno)
        " " * 10,                                # 231-240 ocorrencias (retorno)
    )


def _detalhe(lote: int, seq: int, guia: dict, dia_pgto: str) -> str:
    return (_segmento_n if SEGMENTO == "N" else _segmento_o)(lote, seq, guia, dia_pgto)


def _trailer_lote(lote: int, qtd_detalhes: int, soma: float) -> str:
    return _reg(
        "trailer de lote",
        BANCO, _num(lote, 4), "5", " " * 9,
        _num(qtd_detalhes + 2, 6), _val(soma, 18), "0" * 15,
        " " * 174, " " * 10,
    )


def _trailer_arquivo(qtd_lotes: int, qtd_registros: int) -> str:
    return _reg(
        "trailer de arquivo",
        BANCO, "9999", "9", " " * 9, _num(qtd_lotes, 6), _num(qtd_registros, 6), " " * 211,
    )


def gerar(guias: dict[str, dict], conta: dict, dia_pgto: str, agora: datetime,
          nome: str) -> tuple[str, dict]:
    """Um arquivo com um lote, debitado da conta informada.

    guias = {ident: registro do store}; conta = linha de DBA.CONTA_BANCARIA ja
    normalizada, com o endereco da empresa titular.
    """
    if not guias:
        raise RemessaError("nenhuma guia valida para a remessa")
    checar_conta(conta)

    itens = sorted(guias.items())
    linhas = [_header_arquivo(conta, agora), _header_lote(conta, 1)]
    soma = 0.0
    for seq, (ident, g) in enumerate(itens, start=1):
        linhas.append(_detalhe(1, seq, g, dia_pgto))
        soma += float(g["resposta"]["Valor"])
    linhas.append(_trailer_lote(1, len(itens), soma))
    linhas.append(_trailer_arquivo(1, len(linhas) + 1))

    resumo = {
        "arquivo": nome,
        "banco": BANCO, "nome_banco": "ITAU", "avisos": [],
        "segmento": SEGMENTO,
        "forma_pagamento": FORMA_PAGAMENTO,
        "teste": any(g.get("ambiente") != 1 for g in guias.values()),
        "data_pagamento": dia_pgto,
        "conta": {"id": conta.get("id"), "agencia": conta["agencia"], "conta": conta["conta"],
                  "dac": conta["dac"], "nome": conta["nome"], "cnpj": conta["cnpj"]},
        "qtd": len(itens), "total": round(soma, 2), "ids": [i for i, _ in itens],
        "gerado_em": agora.isoformat(timespec="seconds"),
    }
    return cfg.ITAU_QUEBRA_LINHA.join(linhas) + cfg.ITAU_QUEBRA_LINHA, resumo
