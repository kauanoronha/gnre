# Painel GNRE

Analisa as NF-e do dia no CISS (via db2-api), lista as que exigem GNRE (DIFAL e ICMS-ST interestadual),
gera as guias marcadas na Brasil NFe e devolve linha digitavel, PIX e PDF.

## Rodar

    cp .env.example .env        # preencha BRASILNFE_TOKEN
    python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
    uvicorn app.main:app --port 8010

Abra http://localhost:8010. Antes do primeiro uso confira http://localhost:8010/api/diagnostico:
ele mostra as colunas que o painel escolheu (XML, data, DIFAL da EAF). Se alguma estiver errada,
fixe no .env (NFE_XML_COL, NFE_DATE_EXPR, EAF_DIFAL_COL).

Docker: `docker compose up -d --build` (use DB2_API_URL=http://host.docker.internal:8000/query).

## Regras

- So NF-e modelo 55, de saida, autorizada (cStat 100/150 quando o XML traz protocolo) e sem DADOSXMLCANCELAMENTO.
- DIFAL (receita 100102): vICMSUFDest/vFCPUFDest > 0 no XML ou DIFAL > 0 na EAF. Valor enviado e o do XML.
- ICMS-ST (receita 100099): vST/vFCPST > 0 e UF destino diferente da UF do emitente; ignorada se o emitente tem IEST no XML.
- Uma guia por nota e receita. IdentificadorInterno = GNRE-<IDEMPRESA>-<IDPLANILHA>-<receita>.
- Campos exigidos por UF vem de ConsultarConfiguracaoGnre; excecoes em GNRE_OVERRIDES.
- Guia gerada ou em processamento nunca e reenviada.

## Grupos de empresas

GNRE_GRUPOS define quais IDEMPRESA andam juntas (padrao: 1-7 e 8-11). O grupo e escolhido
antes de analisar o dia, a consulta ao DB2 ja filtra por IDEMPRESA e cada grupo paga da sua
propria conta. Se uma remessa reunir guias dos dois grupos, saem dois arquivos.

## Remessa de pagamento (Itau)

Marque as guias ja geradas, confira a conta e a data em "pagar em" e clique em
"Gerar remessa Itau". O painel monta um arquivo CNAB 240 (SISPAG) e o disponibiliza para
download. Ele nao fala com o banco: quem importa o arquivo e autoriza o pagamento e voce.

A conta debitada vem de DBA.CONTA_BANCARIA (conta corrente ativa, banco ITAU_IDBANCO,
IDEMPRESATITULAR dentro do grupo). O painel lista as contas do grupo e usa a escolhida;
se o grupo so tem uma, usa essa. Agencia, conta, DAC, CNPJ e titular saem da tabela, e o
endereco do header de lote sai do XML da nota cujo emitente e o titular da conta.

Layout: header de lote com tipo de pagamento 22 (tributos) e forma de pagamento 91 (GNRE e
tributos com codigo de barras); detalhe no segmento O. O Itau usa as 48 posicoes da linha
digitavel, nao as 44 do codigo de barras -- o painel envia a linha digitavel da Brasil NFe
e confere que, sem os digitos verificadores, ela reproduz o codigo de barras.
O numero da NF so vai preenchido na receita de ST por operacao, como o manual pede.

Fica de fora da remessa, com o motivo na tela: guia nao gerada, rejeitada ou em processamento,
guia de homologacao, guia vencida (precisa ser gerada de novo), guia sem linha digitavel valida
e guia que ja entrou em outra remessa.

Arquivos em data/remessas/. Cada guia guarda em qual remessa entrou, para nao pagar duas vezes.

## Dados

data/guias.json (retorno de cada guia) e data/pdf/. A gravacao em banco substitui app/store.py.
