# Deploy do painel GNRE na VPS

Painel em https://gnre.lojaototal.com.br, atras do Traefik com login pelo Authentik,
no mesmo padrao do projeto `supply`. Usa a `db2-api` que ja roda na VPS.

| | |
|---|---|
| VPS | 1220030, srv1220030.hstgr.cloud, 212.85.11.74 |
| Rede | `n8n_default` (a mesma do Traefik, da db2-api e do Authentik) |
| Certificado | resolver `mytlschallenge` |
| Login | forward auth no outpost do Authentik (`authentik-server-1:9000`) |
| db2-api | `http://db2-api:8088/query` |
| Dados | volume `gnre_dados` em `/srv/data` (guias, PDFs e remessas) |

## 1. DNS

Criar `gnre.lojaototal.com.br` apontando para **212.85.11.74**, no mesmo lugar onde
`supply.lojaototal.com.br` esta apontado (a zona nao esta na Hostinger).
Conferir antes de subir: `dig +short gnre.lojaototal.com.br`

## 2. Repositorio

Na pasta do projeto, no Mac:

    git init && git add . && git commit -m "painel GNRE"
    git remote add origin <url do repositorio>
    git push -u origin main

`.gitignore` ja deixa de fora `.env`, `deploy/.env`, `data/`, `contas.json` e
`diagnostico.json` — os dois ultimos tem dados bancarios e estrutura do CISS.

## 3. Na VPS

    ssh root@212.85.11.74
    git clone <url do repositorio> /docker/gnre
    cd /docker/gnre

Copiar o `deploy/.env` do Mac (ele nao vai no repositorio):

    scp deploy/.env root@212.85.11.74:/docker/gnre/deploy/.env

Subir:

    cd /docker/gnre && docker compose -f deploy/docker-compose.yml up -d --build

## 4. Authentik

O forward auth usa o outpost embutido. No Authentik, criar um Provider do tipo
**Proxy** (modo Forward auth, single application) com `https://gnre.lojaototal.com.br`,
uma Application ligada a ele, e incluir essa Application no outpost `authentik Embedded Outpost`.
Sem politica de grupo, qualquer usuario autenticado entra. Para restringir depois,
preencher `AUTH_GRUPO` no `deploy/.env` e tambem amarrar a politica no Authentik.

## 5. Conferir

    curl -s -o /dev/null -w "%{http_code}\n" https://gnre.lojaototal.com.br/   # 302 para o login
    docker compose -f deploy/docker-compose.yml ps
    docker compose -f deploy/docker-compose.yml logs -f painel

No navegador, logar e abrir `/api/diagnostico`: ele mostra qual coluna de XML, qual
expressao de data e qual coluna de DIFAL o painel escolheu contra a db2-api da VPS.

## Retorno do Itau

Depois de importar a remessa no SISPAG, o Itau disponibiliza um arquivo retorno
(.RET). No painel, "Importar retorno do Itau" le esse arquivo e marca cada guia
com o que o banco respondeu, pelas ocorrencias nas posicoes 231-240 do segmento O:

| Codigo | Situacao no painel |
|---|---|
| 00 | Paga |
| BD, BE | Agendada |
| RS | Agendada (risco sacado) |
| RJ | Devolvida pelo banco |
| outro | mostrado cru, como "ocorrencia XX nao mapeada" |

Um codigo que o manual nao documenta aqui nunca vira "paga": aparece o codigo
como veio, para ninguem dar baixa no que o banco nao pagou.

As guias sao ligadas pelo campo "seu numero" (IDPLANILHA-receita). Guia paga ou
agendada fica travada. Guia devolvida volta a poder entrar numa nova remessa.

## Atualizar

    cd /docker/gnre && git pull && docker compose -f deploy/docker-compose.yml up -d --build

## Seguranca

O painel so aceita `X-authentik-*` quando o pedido traz o cabecalho `X-Gnre-Proxy`
com o valor de `AUTH_SEGREDO_PROXY`, que so o Traefik injeta. Sem isso, outro
container da rede `n8n_default` poderia se passar por um usuario logado.
Se `AUTH_MODO=authentik` e o segredo estiver vazio, o painel se recusa a subir.
