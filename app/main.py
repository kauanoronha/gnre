from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import auth
from . import brasilnfe as bn
from . import config as cfg
from . import db2, nfe, remessa as rem, retorno as ret, store

TZ = ZoneInfo("America/Sao_Paulo")
app = FastAPI(title="Painel GNRE", dependencies=[Depends(auth.exigir_login)])
ANALISE: dict[str, dict] = {}  # id -> item da ultima analise


def hoje() -> str:
    return datetime.now(TZ).date().isoformat()


class Periodo(BaseModel):
    de: str | None = None
    ate: str | None = None
    grupo: str | None = None


class Ids(BaseModel):
    ids: list[str]


class RemessaReq(BaseModel):
    ids: list[str]
    data_pagamento: str | None = None
    contas: dict[str, int] = {}    # {grupo: IDCTABANCARIA}; so precisa quando o grupo tem mais de uma conta
    refazer: bool = False          # inclui guia que ja foi para uma remessa


def grupo_de(emp: int) -> str:
    for nome, ids in cfg.GRUPOS.items():
        if emp in ids:
            return nome
    return "sem grupo"


def _item(emp: int, idp: int, dia: str, n: dict, tipo: str, receita: str, valor: float, fcp: float,
          avisos: list[str]) -> dict:
    ident = f"GNRE-{emp}-{idp}-{receita}"
    return {
        "id": ident, "idempresa": emp, "grupo": grupo_de(emp), "idplanilha": idp, "dia": dia, "tipo": tipo, "receita": receita,
        "valor": valor, "fcp": fcp, "total": round(valor + fcp, 2), "avisos": avisos,
        "chave": n["chave"], "numero": n["numero"], "serie": n["serie"], "emissao": n["emissao"],
        "emit_cnpj": n["emit_cnpj"], "emit_nome": n.get("emit_nome"), "emit_uf": n.get("emit_uf"),
        "emit_endereco": n.get("emit_endereco"), "emit_numero": n.get("emit_numero"),
        "emit_compl": n.get("emit_compl"), "emit_cidade": n.get("emit_cidade"), "emit_cep": n.get("emit_cep"),
        "uf": n["dest_uf"], "dest_nome": n["dest_nome"],
        "dest_doc": n["dest_doc"], "dest_ie": n["dest_ie"], "dest_cmun": n["dest_cmun"],
        "guia": store.get(ident),
    }


@app.post("/api/analisar")
def analisar(body: Periodo):
    try:
        de = date.fromisoformat(body.de) if body.de else date.fromisoformat(hoje())
        ate = date.fromisoformat(body.ate) if body.ate else de
    except ValueError:
        raise HTTPException(400, "data invalida (use AAAA-MM-DD)")
    if ate < de:
        de, ate = ate, de
    if (ate - de).days > 30:
        raise HTTPException(400, "periodo maior que 31 dias; a consulta le o XML de cada NF-e do intervalo")
    if body.grupo and body.grupo not in cfg.GRUPOS:
        raise HTTPException(400, f"grupo desconhecido: {body.grupo}")
    empresas = cfg.GRUPOS.get(body.grupo) if body.grupo else None
    try:
        linhas = db2.notas_periodo(de.isoformat(), ate.isoformat(), empresas)
        eaf = db2.difal_eaf(sorted({int(r["IDPLANILHA"]) for r in linhas}))
        mapa = db2.mapa()
    except db2.Db2Error as e:
        raise HTTPException(502, str(e))

    itens, avisos, lidas = [], [], 0
    if not mapa["eaf_difal_col"]:
        avisos.append("Coluna de DIFAL da EAF nao identificada; usando so o XML (defina EAF_DIFAL_COL).")
    for r in linhas:
        emp, idp = int(r.get("IDEMPRESA") or 0), int(r["IDPLANILHA"])
        dia_nota = str(r.get("DIA") or "")[:10]
        try:
            n = nfe.parse(r["XML"])
        except Exception as e:
            avisos.append(f"Planilha {idp}: XML ilegivel ({e})")
            continue
        if n["modelo"] != "55" or n["tp_nf"] != "1" or (n["cstat"] and n["cstat"] not in ("100", "150")):
            continue
        lidas += 1
        v_eaf = eaf.get((emp, idp), 0.0)

        if n["v_difal"] > 0 or n["v_fcp_difal"] > 0 or v_eaf > 0:
            av, valor = [], n["v_difal"]
            if valor == 0 and n["v_fcp_difal"] == 0:
                valor = v_eaf
                av.append("Valor veio da EAF; XML sem vICMSUFDest. Conferir.")
            elif v_eaf > 0 and abs(v_eaf - valor) > 0.01:
                av.append(f"EAF ({v_eaf:.2f}) difere do XML ({valor:.2f}); usando o XML.")
            itens.append(_item(emp, idp, dia_nota, n, "DIFAL", cfg.RECEITA_DIFAL, valor, n["v_fcp_difal"], av))

        if n["v_st"] + n["v_fcp_st"] > 0 and n["dest_uf"] and n["dest_uf"] != n["emit_uf"]:
            if n["emit_iest"]:
                avisos.append(f"NF {n['numero']}: ST para {n['dest_uf']} ignorada, emitente tem IE-ST "
                              f"({n['emit_iest']}) e recolhe por apuracao.")
            else:
                itens.append(_item(emp, idp, dia_nota, n, "ICMS-ST", cfg.RECEITA_ST, n["v_st"], n["v_fcp_st"], []))

    ANALISE.clear()
    ANALISE.update({i["id"]: i for i in itens})
    if not empresas:
        avisos.append("Analise sem grupo: a lista mistura empresas e a remessa sai em um arquivo por grupo.")
    return {"de": de.isoformat(), "ate": ate.isoformat(), "grupo": body.grupo,
            "ambiente": cfg.TIPO_AMBIENTE, "notas_lidas": lidas, "itens": itens, "avisos": avisos}


def _registrar(item: dict, resp: dict, anterior: dict | None = None) -> dict:
    st = resp.get("status")
    reg = {
        "situacao": store.SITUACAO.get(st, "erro"),
        "mensagem": bn.erros_txt(resp) or "; ".join(resp.get("avisos") or []),
        "id_guia": resp.get("Id") or (anterior or {}).get("id_guia"),
        "ambiente": cfg.TIPO_AMBIENTE,
        "enviado_em": (anterior or {}).get("enviado_em") or datetime.now(TZ).isoformat(timespec="seconds"),
        "atualizado_em": datetime.now(TZ).isoformat(timespec="seconds"),
        "nota": {k: item.get(k) for k in ("idempresa", "grupo", "idplanilha", "dia", "chave", "numero", "serie", "emissao",
                                          "emit_cnpj", "emit_nome", "emit_endereco", "emit_numero", "emit_compl",
                                          "emit_cidade", "emit_cep", "emit_uf", "uf",
                                          "dest_nome", "dest_doc", "tipo", "receita", "valor", "fcp")},
        "resposta": resp,
    }
    return store.put(item["id"], reg)


def _erro(ident: str, msg: str) -> dict:
    return {"id": ident, "guia": {"situacao": "erro", "mensagem": msg}}


@app.post("/api/gerar")
def gerar(body: Ids):
    out = []
    for ident in body.ids:
        item = ANALISE.get(ident)
        if not item:
            out.append(_erro(ident, "Item fora da ultima analise; analise o dia novamente."))
            continue
        atual = store.get(ident)
        if atual and atual["situacao"] in ("gerada", "processando") and atual.get("ambiente") == cfg.TIPO_AMBIENTE:
            out.append({"id": ident, "guia": atual})  # nunca gera em duplicidade
            continue
        try:
            tk = bn.token(item["emit_cnpj"])
            payload = bn.montar(item, bn.regras(item["uf"], item["receita"], tk), hoje())
            guia = _registrar(item, bn.enviar(payload, tk))
            out.append({"id": ident, "guia": guia})
        except bn.GnreError as e:
            out.append(_erro(ident, str(e)))
    return {"resultados": out}


@app.post("/api/consultar")
def consultar(body: Ids):
    out = []
    for ident in body.ids:
        atual = store.get(ident)
        if not atual:
            continue
        if atual["situacao"] == "processando":
            try:
                resp = bn.consultar(ident, atual.get("id_guia"), bn.token(atual["nota"]["emit_cnpj"]))
                if resp.get("status") in (1, 2, 3):
                    atual = _registrar({**atual["nota"], "id": ident}, resp, atual)
            except bn.GnreError as e:
                atual = {**atual, "mensagem": str(e)}
        out.append({"id": ident, "guia": atual})
    return {"resultados": out}


@app.post("/api/remessa")
def remessa(body: RemessaReq):
    """Monta o arquivo CNAB 240 do Itau com as guias escolhidas. Nao paga nada:
    o arquivo e importado e autorizado por voce no Itau."""
    try:
        dia = date.fromisoformat(body.data_pagamento).isoformat() if body.data_pagamento else hoje()
    except ValueError:
        raise HTTPException(400, "data de pagamento invalida (use AAAA-MM-DD)")
    if dia < hoje():
        raise HTTPException(400, "data de pagamento nao pode ser anterior a hoje")

    por_grupo: dict[str, dict] = {}
    recusadas = []
    for ident in body.ids:
        g = store.get(ident)
        try:
            devolvida = (g or {}).get("pagamento", {}).get("situacao") == "devolvida"
            if g and g.get("em_remessa") and not body.refazer and not devolvida:
                raise rem.RemessaError(f"ja esta na remessa {g['em_remessa']}")
            rem.checar(g, dia)
            grupo = g["nota"].get("grupo") or grupo_de(int(g["nota"].get("idempresa") or 0))
            por_grupo.setdefault(grupo, {})[ident] = g
        except rem.RemessaError as e:
            recusadas.append({"id": ident, "motivo": str(e)})

    if not por_grupo:
        raise HTTPException(400, "nenhuma guia entrou na remessa: "
                            + "; ".join(f"{r['id']}: {r['motivo']}" for r in recusadas))

    agora = datetime.now(TZ)
    arquivos, avisos = [], []
    # Um arquivo por grupo: cada grupo debita da sua propria conta.
    for grupo, guias in sorted(por_grupo.items()):
        conta = _conta_do_grupo(grupo, body.contas.get(grupo))
        conta, aviso = _com_endereco(conta, guias)
        if aviso:
            avisos.append(aviso)
        teste = any(g.get("ambiente") != 1 for g in guias.values())
        banco = str(conta.get("banco") or "")
        try:
            nsa = store.proximo_nsa(banco)
            if rem.modulo(banco) is rem.sicredi and cfg.SICREDI_CONVENIO:
                nome = store.proximo_nome_sicredi(cfg.SICREDI_CONVENIO, agora)
            else:
                nome = store.proximo_nome("T" if teste else "G", agora.strftime("%m%d"))
            conteudo, resumo = rem.gerar(guias, conta, dia, agora, nome, nsa)
        except rem.RemessaError as e:
            raise HTTPException(400, f"{grupo}: {e}")
        resumo["grupo"] = grupo
        avisos.extend(resumo.pop("avisos", []) or [])
        # arquivo de teste nao marca as guias: da para repetir a homologacao quantas vezes precisar
        store.salvar_remessa(resumo["arquivo"], conteudo, [] if resumo["teste"] else list(guias), resumo)
        arquivos.append(resumo)

    return {"data_pagamento": dia, "arquivos": arquivos, "recusadas": recusadas, "avisos": avisos,
            "qtd": sum(a["qtd"] for a in arquivos), "total": round(sum(a["total"] for a in arquivos), 2)}


@app.get("/api/remessa/{nome}")
def baixar_remessa(nome: str):
    p = store.remessa_path(Path(nome).name)
    if not p.exists():
        raise HTTPException(404, "remessa nao encontrada")
    return FileResponse(p, media_type="text/plain", filename=p.name)


@app.post("/api/retorno")
async def importar_retorno(arquivo: UploadFile = File(...)):
    """Le o arquivo retorno do Itau e marca em cada guia o que o banco respondeu."""
    try:
        dados = ret.ler(await arquivo.read())
    except ret.RetornoError as e:
        raise HTTPException(400, str(e))
    guias = store.todos()
    casados, soltos = ret.casar(dados["registros"], guias, dados["conta"]["conta"])
    agora = datetime.now(TZ).isoformat(timespec="seconds")
    store.registrar_pagamentos({
        i: {**r, "arquivo": arquivo.filename, "importado_em": agora} for i, r in casados.items()
    })
    por_situacao: dict[str, dict] = {}
    for r in dados["registros"]:
        d = por_situacao.setdefault(r["situacao"], {"qtd": 0, "total": 0.0})
        d["qtd"] += 1
        d["total"] = round(d["total"] + r["valor"], 2)
    return {
        "arquivo": arquivo.filename, "conta": dados["conta"],
        "registros": len(dados["registros"]), "casados": len(casados),
        "por_situacao": por_situacao,
        "nao_encontrados": [{"seu_numero": r["seu_numero"], "descricao": r["descricao"],
                             "valor": r["valor"], "mensagem": r["mensagem"]} for r in soltos],
        "detalhes": [{"id": i, **{k: r[k] for k in ("situacao", "mensagem", "valor", "valor_pago",
                                                     "data_pagamento", "nosso_numero")}}
                     for i, r in casados.items()],
    }


@app.get("/api/pdf/{ident}")
def pdf(ident: str):
    p = store.pdf_path(Path(ident).name)
    if not p.exists():
        raise HTTPException(404, "PDF nao disponivel")
    return FileResponse(p, media_type="application/pdf", filename=p.name)


@app.get("/api/saude")
def saude():
    return {"ok": True}


@app.get("/api/eu")
def eu(request: Request):
    u = auth.usuario(request)
    return {**u, "sair_url": cfg.AUTH_SAIR_URL if cfg.AUTH_ATIVO else None}


@app.get("/api/grupos")
def grupos():
    return [{"nome": n, "empresas": ids} for n, ids in cfg.GRUPOS.items()]


def _rotulo(c: dict) -> str:
    return f"{rem.nome_banco(c.get('banco'))} - Ag {c['agencia']} / {c['conta']}-{c['dac']} - {c['nome']}"


@app.get("/api/contas")
def contas(grupo: str | None = None):
    if grupo and grupo not in cfg.GRUPOS:
        raise HTTPException(400, f"grupo desconhecido: {grupo}")
    try:
        lista = db2.contas_bancarias(cfg.GRUPOS.get(grupo) if grupo else None)
    except db2.Db2Error as e:
        raise HTTPException(502, str(e))
    for c in lista:
        c["grupo"] = grupo_de(c["idempresa"]) if c["idempresa"] else "sem grupo"
        c["rotulo"] = _rotulo(c)
    return lista


def _conta_do_grupo(grupo: str, escolhida: int | None) -> dict:
    """Conta debitada do grupo: a escolhida, ou a unica cadastrada."""
    try:
        lista = db2.contas_bancarias(cfg.GRUPOS.get(grupo))
    except db2.Db2Error as e:
        raise HTTPException(502, str(e))
    if escolhida:
        c = next((x for x in lista if x["id"] == escolhida), None)
        if not c:
            raise HTTPException(400, f"conta {escolhida} nao esta entre as contas de '{grupo}'")
        return c
    if not lista:
        raise HTTPException(400, f"'{grupo}' nao tem conta corrente ativa nos bancos "
                                 f"{', '.join(cfg.REMESSA_BANCOS)} em {cfg.SCHEMA}.{cfg.TAB_CONTA}")
    if len(lista) > 1:
        raise HTTPException(400, f"'{grupo}' tem {len(lista)} contas; escolha uma: "
                            + "; ".join(f"{c['id']} = {_rotulo(c)}" for c in lista))
    return lista[0]


def _com_endereco(conta: dict, guias: dict) -> tuple[dict, str | None]:
    """Endereco do header de lote: o do emitente titular da conta; senao, o do .env."""
    for g in guias.values():
        n = g["nota"]
        if n.get("emit_endereco") and _so_digitos(n.get("emit_cnpj")) == _so_digitos(conta["cnpj"]):
            return {**conta, "endereco": n["emit_endereco"], "numero": n.get("emit_numero"),
                    "complemento": n.get("emit_compl"), "cidade": n.get("emit_cidade"),
                    "cep": n.get("emit_cep"), "uf": n.get("emit_uf")}, None
    c = {**conta, **cfg.ITAU_ENDERECO_RESERVA}
    aviso = None
    if not c.get("endereco"):
        aviso = (f"Header de lote sem endereco da empresa (conta {conta['cnpj']}): nenhuma nota do lote "
                 "e desse CNPJ e o .env nao tem ITAU_ENDERECO. Se o Itau recusar, preencha o .env.")
    return c, aviso


def _so_digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


@app.get("/api/diagnostico/contas")
def diagnostico_contas():
    """Colunas e conteudo de dba.CONTA_BANCARIA, para mapear os campos da remessa."""
    try:
        return {"colunas": db2.colunas(cfg.TAB_CONTA),
                "linhas": db2.query(f"SELECT * FROM {cfg.SCHEMA}.{cfg.TAB_CONTA} FETCH FIRST 50 ROWS ONLY")}
    except db2.Db2Error as e:
        raise HTTPException(502, str(e))


@app.get("/api/diagnostico")
def diagnostico():
    try:
        return {"db2_api": cfg.DB2_API_URL, "mapa": db2.mapa(),
                "colunas_xml": db2.colunas(cfg.TAB_XML), "colunas_eaf": db2.colunas(cfg.TAB_EAF),
                "ambiente": cfg.TIPO_AMBIENTE, "token_configurado": bool(cfg.BRASILNFE_TOKEN or cfg.BRASILNFE_TOKENS)}
    except db2.Db2Error as e:
        raise HTTPException(502, str(e))


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")
