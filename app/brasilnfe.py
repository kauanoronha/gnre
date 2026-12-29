"""Cliente Brasil NFe (GNRE) + montagem do item conforme as regras da UF."""
import time

import httpx

from . import config as cfg

_cfg_cache: dict[tuple, tuple[float, dict]] = {}


class GnreError(RuntimeError):
    pass


def token(emit_cnpj: str) -> str:
    tk = cfg.BRASILNFE_TOKENS.get(emit_cnpj) or cfg.BRASILNFE_TOKEN
    if not tk:
        raise GnreError(f"Sem token da Brasil NFe para o emitente {emit_cnpj} (BRASILNFE_TOKEN/BRASILNFE_TOKENS)")
    return tk


def _post(rota: str, body: dict, tk: str) -> dict:
    try:
        r = httpx.post(f"{cfg.BRASILNFE_URL}/{rota}", json=body, headers={"Token": tk}, timeout=90)
    except httpx.HTTPError as e:
        raise GnreError(f"Falha de rede em {rota}: {e}") from e
    try:
        data = r.json()
    except ValueError:
        raise GnreError(f"{rota} respondeu {r.status_code}: {r.text[:300]}")
    if r.status_code >= 400 and not isinstance(data, dict):
        raise GnreError(f"{rota} respondeu {r.status_code}: {str(data)[:300]}")
    return data


def regras(uf: str, receita: str, tk: str) -> dict:
    k = (cfg.TIPO_AMBIENTE, uf, receita)
    hit = _cfg_cache.get(k)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    d = _post("ConsultarConfiguracaoGnre", {"TipoAmbiente": cfg.TIPO_AMBIENTE, "Uf": uf, "Receita": receita}, tk)
    rec = next((x for x in d.get("Receitas") or [] if str(x.get("Codigo")) == receita), None)
    if not rec:
        raise GnreError(f"{uf} nao tem a receita {receita} disponivel. {erros_txt(d)}".strip())
    _cfg_cache[k] = (time.time(), rec)
    return rec


def enviar(body: dict, tk: str) -> dict:
    return _post("EnviarGnre", body, tk)


def consultar(ident: str, id_guia, tk: str) -> dict:
    body = {"TipoAmbiente": cfg.TIPO_AMBIENTE, "IncluirPdf": True}
    body.update({"Id": id_guia} if id_guia else {"IdentificadorInterno": ident})
    return _post("ConsultarGnre", body, tk)


def erros_txt(resp: dict) -> str:
    out = []
    for e in resp.get("erros") or []:
        if isinstance(e, dict):
            out.append(" - ".join(str(v) for v in e.values() if v not in (None, "")))
        else:
            out.append(str(e))
    return "; ".join(out)


def _sim(v) -> bool:
    return v is True or (isinstance(v, str) and v.upper() not in ("N", ""))


def _unico(rec: dict, exige: str, lista: str, nome: str):
    if not _sim(rec.get(exige)):
        return None
    ops = rec.get(lista) or []
    if len(ops) == 1:
        return ops[0]["Codigo"]
    raise GnreError(
        f"UF exige {nome} e ha {len(ops)} opcoes ({', '.join(str(o['Codigo']) for o in ops[:8])}); "
        "defina em GNRE_OVERRIDES"
    )


def montar(item: dict, rec: dict, hoje: str) -> dict:
    """item = linha da analise; rec = regra da receita na UF; devolve o body de EnviarGnre."""
    uf, receita = item["uf"], item["receita"]
    ovr = {**cfg.GNRE_OVERRIDES.get(f"*:{receita}", {}), **cfg.GNRE_OVERRIDES.get(f"{uf}:{receita}", {})}
    ano, mes = int(item["emissao"][:4]), int(item["emissao"][5:7])

    it: dict = {"Receita": receita}
    it["DetalhamentoReceita"] = ovr.get("DetalhamentoReceita") or _unico(
        rec, "ExigeDetalhamentoReceita", "DetalhamentosReceita", "detalhamento da receita")
    it["Produto"] = ovr.get("Produto") or _unico(rec, "ExigeProduto", "Produtos", "produto")

    if _sim(rec.get("ExigeDocumentoOrigem")):
        tipos = rec.get("TiposDocumentoOrigem") or []
        chave = next((x for x in tipos if "chave" in str(x.get("Descricao", "")).lower()), None)
        if chave:
            it["TipoDocumentoOrigem"], it["DocumentoOrigem"] = str(chave["Codigo"]), item["chave"]
        elif tipos:
            it["TipoDocumentoOrigem"], it["DocumentoOrigem"] = str(tipos[0]["Codigo"]), item["numero"]
        else:
            raise GnreError("UF exige documento de origem mas nao informou os tipos aceitos")

    if _sim(rec.get("ExigeReferencia")):
        per = 0
        if _sim(rec.get("ExigePeriodo")) and rec.get("Periodos"):
            per = int(rec["Periodos"][0]["Codigo"])
        it["Referencia"] = {"Periodo": per, "Mes": mes, "Ano": ano,
                            "Parcela": 1 if _sim(rec.get("ExigeParcela")) else None}
    if _sim(rec.get("ExigeDataVencimento")):
        it["DataVencimento"] = hoje

    if str(rec.get("ValorExigido", "P")).upper() == "T":
        it["ValorTotal"] = item["valor"]
    else:
        it["ValorPrincipal"] = item["valor"]
    if item["fcp"] > 0:
        # A doc da Brasil NFe envia FCP mesmo com ExigeValorFcp = "N"; se a UF recusar, a rejeicao aparece no painel.
        it["ValorTotalFcp" if "ValorTotal" in it else "ValorPrincipalFcp"] = item["fcp"]

    if _sim(rec.get("ExigeDestinatario")):
        it["Destinatario"] = {"CpfCnpj": item["dest_doc"], "InscricaoEstadual": item["dest_ie"] or None,
                              "RazaoSocial": item["dest_nome"], "CodMunicipio": item["dest_cmun"]}

    extras = []
    for c in rec.get("CamposAdicionais") or []:
        titulo = str(c.get("Titulo", "")).lower()
        if "chave" in titulo:
            extras.append({"Codigo": c["Codigo"], "Valor": item["chave"]})
        elif "emiss" in titulo and c.get("Tipo") == "D":
            extras.append({"Codigo": c["Codigo"], "Valor": item["emissao"]})
        elif str(c["Codigo"]) in (ovr.get("CamposExtras") or {}):
            extras.append({"Codigo": c["Codigo"], "Valor": ovr["CamposExtras"][str(c["Codigo"])]})
        elif c.get("Obrigatorio"):
            raise GnreError(f"Campo extra obrigatorio {c['Codigo']} ({c.get('Titulo')}) sem mapeamento; "
                            "defina em GNRE_OVERRIDES.CamposExtras")
    if extras:
        it["CamposExtras"] = extras
    if ovr.get("Convenio"):
        it["Convenio"] = ovr["Convenio"]

    return {"TipoAmbiente": cfg.TIPO_AMBIENTE, "IdentificadorInterno": item["id"], "UfFavorecida": uf,
            "DataPagamento": hoje, "Itens": [it]}
