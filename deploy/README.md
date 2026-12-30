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

## Bancos

A conta escolhida decide o layout. Aparecem para escolha as contas correntes
ativas dos bancos de REMESSA_BANCOS (padrao 341 e 748) em DBA.CONTA_BANCARIA,
dentro do grupo analisado.

| | Itau (341) | Sicredi (748) |
|---|---|---|
| Tipo de servico | 22 | 22 |
| Forma de lancamento | 91 | 11 |
| Segmento | O | O |
| Codigo de barras | 48 posicoes (linha digitavel) | 44 posicoes |
| Versao arquivo / lote | 080 / 030 | 082 / 042 |
| NSA no header | nao usa | posicoes 158-163 |
| Nome do arquivo | G+MMDD+seq | convenio + dia + seq |

O Sicredi exige o codigo do convenio no header (posicoes 033-052): preencha
SICREDI_CONVENIO, senao a remessa e recusada antes de gerar. O manual do
Sicredi nao cita GNRE: ele trata de tributo com codigo de barras em geral, e
so define 44 posicoes para o codigo de barras. Confirme com o Sicredi antes de
usar em producao.

Se a agencia estiver cadastrada no CISS junto com o posto (ex.: 066311), o
painel usa os 4 primeiros digitos e avisa na tela.

## Teste com segmento N

Por padrao o detalhe sai no segmento O, que e o documentado para tributo com
codigo de barras e que o Itau ja aceitou (retorno SB29126B, ocorrencia BD,
pagamento agendado). Para o teste pedido pelo suporte do banco:

    ITAU_SEGMENTO=N

Isso troca o detalhe para o segmento N e a forma de pagamento do header de lote
para 22. Nao existe layout de GNRE no segmento N, nem no Anexo C do manual do
Itau (que cobre GPS 01, DARF 02, DARF Simples 03, GARE-SP ICMS 05, IPVA 07,
DPVAT 08 e FGTS 11) nem no padrao FEBRABAN, onde o segmento N e definido como
"tributos sem codigo de barras". O registro usado e o de GARE-SP ICMS
(tributo 05), que e o mais proximo de uma guia estadual de ICMS.

Tres limites vem do proprio layout e nenhum preenchimento resolve:

- a receita da GNRE tem 6 digitos (100102) e o campo tem 4, entao vai truncada;
- nao ha campo de UF favorecida, entao uma GNRE de outro estado nao se identifica;
- o codigo de barras nao e transmitido, porque o segmento N e justamente o dos
  tributos sem codigo de barras.

Ajustes: ITAU_TRIBUTO_N (05), ITAU_FORMA_PAGAMENTO_N (22), ITAU_RECEITA_N
(vazio = ultimos 4 digitos) e ITAU_INSCRICAO_ESTADUAL.

Para voltar ao que funciona: ITAU_SEGMENTO=O.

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
