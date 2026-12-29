"""Leitura do XML da NF-e: so o que a GNRE precisa."""
import base64
import gzip
import re
import xml.etree.ElementTree as ET


def _texto(raw) -> str:
    if isinstance(raw, bytes):
        raw = gzip.decompress(raw).decode("utf-8", "replace") if raw[:2] == b"\x1f\x8b" else raw.decode("utf-8", "replace")
    raw = (raw or "").strip().lstrip("﻿")
    if raw.startswith("<"):
        return raw
    try:  # base64 (com ou sem gzip)
        return _texto(base64.b64decode(raw, validate=True))
    except Exception:
        raise ValueError("conteudo nao e XML")


def _f(el, path) -> float:
    v = el.findtext(path) if el is not None else None
    return float(v) if v else 0.0


def parse(raw) -> dict:
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", _texto(raw))
    root = ET.fromstring(xml)
    inf = root if root.tag == "infNFe" else root.find(".//infNFe")
    if inf is None:
        raise ValueError("XML sem infNFe")
    ide, emit, dest, tot = inf.find("ide"), inf.find("emit"), inf.find("dest"), inf.find("total/ICMSTot")
    t = lambda el, p: (el.findtext(p) or "").strip() if el is not None else ""
    return {
        "chave": re.sub(r"\D", "", inf.get("Id", "")),
        "modelo": t(ide, "mod"),
        "numero": t(ide, "nNF"),
        "serie": t(ide, "serie"),
        "emissao": t(ide, "dhEmi")[:10] or t(ide, "dEmi"),
        "tp_nf": t(ide, "tpNF"),
        "cstat": (root.findtext(".//protNFe/infProt/cStat") or "").strip(),
        "emit_cnpj": t(emit, "CNPJ"),
        "emit_nome": t(emit, "xNome"),
        "emit_endereco": t(emit, "enderEmit/xLgr"),
        "emit_numero": t(emit, "enderEmit/nro"),
        "emit_compl": t(emit, "enderEmit/xCpl"),
        "emit_cidade": t(emit, "enderEmit/xMun"),
        "emit_cep": t(emit, "enderEmit/CEP"),
        "emit_uf": t(emit, "enderEmit/UF"),
        "emit_iest": t(emit, "IEST"),
        "dest_doc": t(dest, "CNPJ") or t(dest, "CPF"),
        "dest_nome": t(dest, "xNome"),
        "dest_ie": t(dest, "IE"),
        "dest_cmun": t(dest, "enderDest/cMun"),
        "dest_uf": t(dest, "enderDest/UF"),
        "v_difal": round(_f(tot, "vICMSUFDest"), 2),
        "v_fcp_difal": round(_f(tot, "vFCPUFDest"), 2),
        "v_st": round(_f(tot, "vST"), 2),
        "v_fcp_st": round(_f(tot, "vFCPST"), 2),
    }
