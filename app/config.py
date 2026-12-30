import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _json(name: str) -> dict:
    raw = os.getenv(name, "").strip()
    return json.loads(raw) if raw else {}


# --- db2-api ---------------------------------------------------------------
DB2_API_URL = os.getenv("DB2_API_URL", "http://localhost:8000/query")
DB2_API_SQL_KEY = os.getenv("DB2_API_SQL_KEY", "sql")  # nome do campo do body; auto-corrige em 422
DB2_API_AUTH_HEADER = os.getenv("DB2_API_AUTH_HEADER", "")  # ex.: X-API-Key
DB2_API_AUTH_VALUE = os.getenv("DB2_API_AUTH_VALUE", "")
DB2_API_TIMEOUT = float(os.getenv("DB2_API_TIMEOUT", "120"))

# --- CISS ------------------------------------------------------------------
SCHEMA = os.getenv("CISS_SCHEMA", "DBA")
TAB_XML = os.getenv("CISS_TAB_XML", "NOTA_FISCAL_ELETRONICA_XML")
TAB_EAF = os.getenv("CISS_TAB_EAF", "ESTOQUE_ANALITICO_FISCAL")
TAB_CONTA = os.getenv("CISS_TAB_CONTA", "CONTA_BANCARIA")
# Vazios = descoberta automatica via SYSCAT.COLUMNS (ver /api/diagnostico)
NFE_XML_COL = os.getenv("NFE_XML_COL", "").upper()
NFE_DATE_EXPR = os.getenv("NFE_DATE_EXPR", "")  # ex.: x.DTEMISSAO  (alias x = tabela do XML)
NFE_EXTRA_WHERE = os.getenv("NFE_EXTRA_WHERE", "")  # ex.: x.IDEMPRESA IN (1,2)
EAF_DIFAL_COL = os.getenv("EAF_DIFAL_COL", "").upper()

# --- Brasil NFe --------------------------------------------------------------
BRASILNFE_URL = os.getenv("BRASILNFE_URL", "https://api.brasilnfe.com.br/services/fiscal").rstrip("/")
BRASILNFE_TOKEN = os.getenv("BRASILNFE_TOKEN", "")
BRASILNFE_TOKENS = _json("BRASILNFE_TOKENS")  # {"cnpj_emitente": "token"} quando ha mais de uma empresa
TIPO_AMBIENTE = int(os.getenv("GNRE_TIPO_AMBIENTE", "2"))  # 1 producao, 2 homologacao

def _faixa(spec) -> list[int]:
    """'1-7' / '1,2,3' / [1,2,3] -> lista de idempresa."""
    if isinstance(spec, list):
        return [int(x) for x in spec]
    out: list[int] = []
    for parte in str(spec).split(","):
        parte = parte.strip()
        if "-" in parte:
            ini, fim = parte.split("-", 1)
            out += list(range(int(ini), int(fim) + 1))
        elif parte:
            out.append(int(parte))
    return out


# Empresas que podem ir juntas numa remessa. Cada grupo tem seu CNPJ e sua conta.
GRUPOS = {nome: _faixa(v) for nome, v in
          (_json("GNRE_GRUPOS") or {"Empresas 1-7": "1-7", "Empresas 8-11": "8-11"}).items()}

RECEITA_DIFAL = os.getenv("GNRE_RECEITA_DIFAL", "100102")
RECEITA_ST = os.getenv("GNRE_RECEITA_ST", "100099")
# Ajustes por UF/receita mesclados no item enviado. Ex.:
# {"MT:100102": {"DetalhamentoReceita": "000055"}, "*:100099": {"Produto": "20"}}
GNRE_OVERRIDES = _json("GNRE_OVERRIDES")

# --- Itau (remessa CNAB 240 SISPAG) -----------------------------------------
# Agencia/conta/DAC/CNPJ vem de DBA.CONTA_BANCARIA. Aqui fica so o endereco de reserva,
# usado quando o emitente da nota nao for o titular da conta escolhida.
ITAU_ENDERECO_RESERVA = {
    "endereco": os.getenv("ITAU_ENDERECO", ""),
    "numero": os.getenv("ITAU_NUMERO", ""),
    "complemento": os.getenv("ITAU_COMPLEMENTO", ""),
    "cidade": os.getenv("ITAU_CIDADE", ""),
    "cep": os.getenv("ITAU_CEP", ""),
    "uf": os.getenv("ITAU_UF", ""),
}
# Bancos cujas contas aparecem para escolha (IDBANCO em DBA.CONTA_BANCARIA)
REMESSA_BANCOS = [b.strip() for b in os.getenv("REMESSA_BANCOS", "341,748").split(",") if b.strip()]
ITAU_IDBANCO = os.getenv("ITAU_IDBANCO", "341")

# --- Sicredi (banco 748) ---
SICREDI_CONVENIO = os.getenv("SICREDI_CONVENIO", "")   # obrigatorio; peca ao gerente
SICREDI_TIPO_SERVICO = os.getenv("SICREDI_TIPO_SERVICO", "22")
SICREDI_FORMA_PAGAMENTO = os.getenv("SICREDI_FORMA_PAGAMENTO", "11")
SICREDI_VERSAO_ARQUIVO = os.getenv("SICREDI_VERSAO_ARQUIVO", "082")
SICREDI_VERSAO_LOTE = os.getenv("SICREDI_VERSAO_LOTE", "042")
SICREDI_DENSIDADE = os.getenv("SICREDI_DENSIDADE", "01600")
# Segmento do detalhe. "O" (padrao) e o documentado para tributo com codigo de
# barras. "N" e um teste pedido pelo suporte do Itau: nao existe layout de GNRE
# no Anexo C nem no FEBRABAN, entao usa o registro de GARE-SP ICMS (tributo 05),
# que e o mais proximo. Ver deploy/README.md.
ITAU_SEGMENTO = os.getenv("ITAU_SEGMENTO", "O").strip().upper()
ITAU_FORMA_PAGAMENTO_N = os.getenv("ITAU_FORMA_PAGAMENTO_N", "22")  # 22 = GARE-SP ICMS
ITAU_TRIBUTO_N = os.getenv("ITAU_TRIBUTO_N", "05")                  # 05 = GARE-SP ICMS no Anexo C
ITAU_RECEITA_N = os.getenv("ITAU_RECEITA_N", "")   # vazio = ultimos 4 digitos da receita da GNRE
ITAU_INSCRICAO_ESTADUAL = os.getenv("ITAU_INSCRICAO_ESTADUAL", "")  # do contribuinte, se o banco exigir
ITAU_VERSAO_ARQUIVO = os.getenv("ITAU_VERSAO_ARQUIVO", "080")
ITAU_VERSAO_LOTE = os.getenv("ITAU_VERSAO_LOTE", "030")
ITAU_TIPO_PAGAMENTO = os.getenv("ITAU_TIPO_PAGAMENTO", "22")   # 22 = tributos
ITAU_FORMA_PAGAMENTO = os.getenv("ITAU_FORMA_PAGAMENTO", "91")  # 91 = GNRE/tributo com codigo de barras
ITAU_QUEBRA_LINHA = "\n" if os.getenv("ITAU_QUEBRA_LINHA", "CRLF").upper() == "LF" else "\r\n"
# So para conferir o layout: deixa guia de homologacao entrar no arquivo (nome com TESTE-).
ITAU_PERMITIR_HOMOLOGACAO = os.getenv("ITAU_PERMITIR_HOMOLOGACAO", "0") == "1"

# --- Login (Authentik via forward auth do Traefik) ---------------------------
AUTH_MODO = os.getenv("AUTH_MODO", "").strip().lower()   # "authentik" liga; vazio = sem login (local)
AUTH_ATIVO = AUTH_MODO == "authentik"
AUTH_HEADER_PROXY = os.getenv("AUTH_HEADER_PROXY", "X-Gnre-Proxy")
AUTH_SEGREDO_PROXY = os.getenv("AUTH_SEGREDO_PROXY", "")
AUTH_GRUPO = os.getenv("AUTH_GRUPO", "").strip()         # vazio = qualquer usuario autenticado
AUTH_SAIR_URL = os.getenv("AUTH_SAIR_URL", "/outpost.goauthentik.io/sign_out")

if AUTH_ATIVO and not AUTH_SEGREDO_PROXY:
    raise RuntimeError(
        "AUTH_MODO=authentik exige AUTH_SEGREDO_PROXY. Sem ele o painel aceitaria "
        "cabecalhos X-authentik-* de qualquer container da rede. Gere com: openssl rand -hex 32"
    )

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
