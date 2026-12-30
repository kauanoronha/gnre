"""Cliente da db2-api + descoberta das colunas das tabelas do CISS."""
import httpx

from . import config as cfg

_sql_key = cfg.DB2_API_SQL_KEY
_cols_cache: dict[str, list[dict]] = {}

LOB_TYPES = {"CLOB", "DBCLOB", "XML", "LONG VARCHAR", "BLOB"}
DATE_PREFERIDAS = ["DTEMISSAO", "DTMOVIMENTO", "DATAEMISSAO", "DTAUTORIZACAO", "DTRECEBIMENTO"]


class Db2Error(RuntimeError):
    pass


def _rows(payload) -> list[dict]:
    """Aceita lista de dicts, {data|rows|result|results: [...]} ou {columns, rows}."""
    cols = None
    if isinstance(payload, dict):
        cols = payload.get("columns")
        for k in ("data", "rows", "result", "results"):
            if isinstance(payload.get(k), list):
                payload = payload[k]
                break
    if not isinstance(payload, list):
        raise Db2Error(f"Resposta da db2-api em formato inesperado: {str(payload)[:300]}")
    out = []
    for r in payload:
        if isinstance(r, (list, tuple)) and cols:
            r = dict(zip(cols, r))
        if not isinstance(r, dict):
            raise Db2Error(f"Linha em formato inesperado: {str(r)[:200]}")
        out.append({str(k).upper(): v for k, v in r.items()})
    return out


def query(sql: str) -> list[dict]:
    global _sql_key
    headers = {}
    if cfg.DB2_API_AUTH_HEADER:
        headers[cfg.DB2_API_AUTH_HEADER] = cfg.DB2_API_AUTH_VALUE
    try:
        with httpx.Client(timeout=cfg.DB2_API_TIMEOUT) as c:
            r = c.post(cfg.DB2_API_URL, json={_sql_key: sql}, headers=headers)
            if r.status_code == 422:
                # FastAPI informa o campo que faltou: adota esse nome e repete uma vez
                try:
                    faltando = [d["loc"][-1] for d in r.json()["detail"] if "missing" in d.get("type", "")]
                except Exception:
                    faltando = []
                if len(faltando) == 1 and faltando[0] != _sql_key:
                    _sql_key = faltando[0]
                    r = c.post(cfg.DB2_API_URL, json={_sql_key: sql}, headers=headers)
    except httpx.HTTPError as e:
        raise Db2Error(f"Falha ao chamar a db2-api em {cfg.DB2_API_URL}: {e}") from e
    if r.status_code >= 400:
        raise Db2Error(f"db2-api respondeu {r.status_code}: {r.text[:500]}")
    return _rows(r.json())


def colunas(tabela: str) -> list[dict]:
    if tabela not in _cols_cache:
        _cols_cache[tabela] = query(
            "SELECT COLNAME, TYPENAME FROM SYSCAT.COLUMNS "
            f"WHERE TABSCHEMA = '{cfg.SCHEMA}' AND TABNAME = '{tabela}' ORDER BY COLNO"
        )
    return _cols_cache[tabela]


def _nomes(tabela: str) -> dict[str, str]:
    return {c["COLNAME"].strip().upper(): c["TYPENAME"].strip().upper() for c in colunas(tabela)}


def mapa() -> dict:
    """Resolve coluna do XML, expressao de data e coluna de DIFAL da EAF."""
    xml_cols, eaf_cols = _nomes(cfg.TAB_XML), _nomes(cfg.TAB_EAF)
    if not xml_cols:
        raise Db2Error(f"{cfg.SCHEMA}.{cfg.TAB_XML} nao encontrada em SYSCAT.COLUMNS")

    xml_col = cfg.NFE_XML_COL
    if not xml_col:
        cand = [c for c, t in xml_cols.items() if t in LOB_TYPES] or [c for c in xml_cols if "XML" in c]
        if not cand:
            raise Db2Error("Nao achei a coluna do XML; defina NFE_XML_COL no .env")
        xml_col = next((c for c in cand if "XML" in c), cand[0])

    join = ""
    date_expr = cfg.NFE_DATE_EXPR
    if not date_expr:
        col = next((c for c in DATE_PREFERIDAS if c in xml_cols), None)
        if col:
            date_expr = f"x.{col}"
        else:
            on = "n.IDPLANILHA = x.IDPLANILHA"
            if "IDEMPRESA" in xml_cols:
                on += " AND n.IDEMPRESA = x.IDEMPRESA"
            join = f" JOIN {cfg.SCHEMA}.NOTAS n ON {on}"
            date_expr = "n.DTMOVIMENTO"

    difal = cfg.EAF_DIFAL_COL or next((c for c in eaf_cols if c.startswith("VALICMSINTERESTADUA")), "")
    # Coluna do tipo XML precisa ser serializada para trafegar como texto
    xml_expr = f"XMLSERIALIZE(x.{xml_col} AS CLOB(2M))" if xml_cols.get(xml_col) == "XML" else f"x.{xml_col}"
    return {"xml_col": xml_col, "xml_expr": xml_expr, "date_expr": date_expr, "join": join,
            "eaf_difal_col": difal, "sql_key": _sql_key,
            "emp_xml": "IDEMPRESA" in xml_cols, "emp_eaf": "IDEMPRESA" in eaf_cols,
            "cancel_col": "DADOSXMLCANCELAMENTO" if "DADOSXMLCANCELAMENTO" in xml_cols else ""}


def notas_periodo(de: str, ate: str, empresas: list[int] | None = None) -> list[dict]:
    m = mapa()
    where = f"DATE({m['date_expr']}) BETWEEN '{de}' AND '{ate}'"
    if empresas and m["emp_xml"]:
        where += f" AND x.IDEMPRESA IN ({','.join(str(int(e)) for e in empresas)})"
    if m["cancel_col"]:
        where += f" AND x.{m['cancel_col']} IS NULL"  # fora as canceladas
    if cfg.NFE_EXTRA_WHERE:
        where += f" AND ({cfg.NFE_EXTRA_WHERE})"
    return query(
        f"SELECT {'x.IDEMPRESA' if m['emp_xml'] else '0 AS IDEMPRESA'}, x.IDPLANILHA, "
        f"DATE({m['date_expr']}) AS DIA, {m['xml_expr']} AS XML "
        f"FROM {cfg.SCHEMA}.{cfg.TAB_XML} x{m['join']} WHERE {where}"
    )


def difal_eaf(ids: list[int]) -> dict[tuple[int, int], float]:
    """Soma do DIFAL por (IDEMPRESA, IDPLANILHA)."""
    m = mapa()
    col = m["eaf_difal_col"]
    emp = "IDEMPRESA" if m["emp_eaf"] and m["emp_xml"] else "0"
    grp = "IDEMPRESA, IDPLANILHA" if emp != "0" else "IDPLANILHA"
    out: dict[tuple[int, int], float] = {}
    if not col:
        return out
    for i in range(0, len(ids), 500):
        lote = ",".join(str(int(x)) for x in ids[i:i + 500])
        for r in query(
            f"SELECT {emp} AS IDEMPRESA, IDPLANILHA, SUM({col}) AS V FROM {cfg.SCHEMA}.{cfg.TAB_EAF} "
            f"WHERE IDPLANILHA IN ({lote}) GROUP BY {grp} HAVING SUM({col}) > 0"
        ):
            out[(int(r["IDEMPRESA"]), int(r["IDPLANILHA"]))] = round(float(r["V"]), 2)
    return out


def contas_bancarias(empresas: list[int] | None = None) -> list[dict]:
    """Contas correntes ativas do banco da remessa, de DBA.CONTA_BANCARIA."""
    bancos = ",".join(str(int(b)) for b in cfg.REMESSA_BANCOS)
    where = [f"IDBANCO IN ({bancos})", "COALESCE(FLAGINATIVO,'F') = 'F'",
             "COALESCE(TIPOCTABANCARIA,'C') = 'C'"]
    if empresas:
        where.append(f"IDEMPRESATITULAR IN ({','.join(str(int(e)) for e in empresas)})")
    linhas = query(
        "SELECT IDCTABANCARIA, IDBANCO, AGENCIA, DIGITOAGENCIA, NUMCTABANCARIA, DIGITOCONTABANCARIA, "
        "TITULARCTABANCARIA, CNPJCPFTITULARCTABANCARIA, IDEMPRESATITULAR, POSTO "
        f"FROM {cfg.SCHEMA}.{cfg.TAB_CONTA} WHERE {' AND '.join(where)} "
        "ORDER BY IDEMPRESATITULAR, IDCTABANCARIA"
    )
    out = []
    for r in linhas:
        lim = lambda c: str(r.get(c) or "").strip()
        out.append({
            "id": int(r["IDCTABANCARIA"]), "banco": int(r["IDBANCO"]),
            "agencia": lim("AGENCIA"), "conta": lim("NUMCTABANCARIA"), "dac": lim("DIGITOCONTABANCARIA"),
            "dac_agencia": lim("DIGITOAGENCIA"), "posto": lim("POSTO"),
            "nome": lim("TITULARCTABANCARIA"), "cnpj": lim("CNPJCPFTITULARCTABANCARIA"),
            "idempresa": int(r["IDEMPRESATITULAR"]) if r.get("IDEMPRESATITULAR") is not None else None,
        })
    return out
