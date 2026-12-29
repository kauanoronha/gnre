"""Login pelo Authentik, via forward auth no Traefik.

Depois do login o outpost do Authentik devolve os cabecalhos X-authentik-*, e o
Traefik injeta um cabecalho secreto que so ele conhece. Sem esse segredo o pedido
nao passa: assim nenhum outro container da mesma rede se passa pelo proxy nem
forja um usuario.
"""
from fastapi import HTTPException, Request

from . import config as cfg

LIVRES = {"/api/saude"}  # healthcheck do container, que nao passa pelo Traefik


def exigir_login(request: Request) -> None:
    if request.url.path in LIVRES:
        return
    if not cfg.AUTH_ATIVO:
        request.state.usuario = {"nome": "", "email": "", "grupos": [], "login": False}
        return
    if request.headers.get(cfg.AUTH_HEADER_PROXY) != cfg.AUTH_SEGREDO_PROXY:
        raise HTTPException(403, "pedido fora do proxy")
    nome = (request.headers.get("x-authentik-username") or "").strip()
    if not nome:
        raise HTTPException(401, "sem login do Authentik")
    brutos = (request.headers.get("x-authentik-groups") or "").replace(",", "|")
    grupos = [g.strip() for g in brutos.split("|") if g.strip()]
    if cfg.AUTH_GRUPO and cfg.AUTH_GRUPO not in grupos:
        raise HTTPException(403, f"acesso restrito ao grupo {cfg.AUTH_GRUPO}")
    request.state.usuario = {
        "nome": (request.headers.get("x-authentik-name") or nome).strip(),
        "usuario": nome,
        "email": (request.headers.get("x-authentik-email") or "").strip(),
        "grupos": grupos,
        "login": True,
    }


def usuario(request: Request) -> dict:
    return getattr(request.state, "usuario", {"nome": "", "grupos": [], "login": False})
