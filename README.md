# Radar Legislativo — inteligência legislativa automatizada com IA

> Projeto Integrador da Fase 1 — Pós Tech em Engenharia de Dados & IA (Xperiun)
> Pipeline ETL de ponta a ponta sobre a API de Dados Abertos da Câmara dos Deputados, com classificação temática por
> **embeddings** e **alertas automáticos no Telegram**.

**O problema não é falta de dado. É falta de engenharia de dados.**
A consultoria fictícia *Bússola Pública* vende um relatório legislativo semanal a R$ 15 mil/mês por cliente, montado à
mão por dois analistas lendo o site da Câmara. Sem base de dados, sem histórico, classificação inconsistente, alertas
dependentes da memória de alguém e nenhum indicador medido.

Este projeto substitui esse processo por um pipeline que **roda sozinho às 06h** e entrega, às 07h, no celular do
analista, as proposições novas dos temas críticos do cliente.

![Alerta no Telegram](docs/img/telegram_alerta.jpg)

---

## Resultado (janela de 30 dias: 09/11 a 08/12/2026)

| Tabela | Registros |
|---|---|
| Proposições (PL, PLP, PEC, MPV, PDL) | 746 |
| Votações (Plenário + comissões) | 1.881 |
| Votos nominais (21 votações) | 9.442 |
| Despesas da cota parlamentar | 6.656 |
| Deputados / partidos | 517 / 21 |

- **Filtro de relevância:** ~2.800 proposições/semana entram na Câmara, mas só ~100 mudam a lei (PL, PLP, PEC, MPV, PDL).
  O filtro corta **> 95% do volume** e do custo de IA.
- **IA:** 746 proposições classificadas em 13 temas em ~100 s, **custo R$ 0,00** (modelo local).
- **Alertas:** 17 proposições críticas no mês (16 de internet/IA/plataformas digitais, 1 religiosa).
- **Exemplos de perguntas de negócio respondidas** (SQL em [`sql/02_consultas_negocio.sql`](sql/02_consultas_negocio.sql)):
  - O PL foi o partido que mais votou no Plenário (1.781 votos), mas com só **47,6% de "Sim"**; PT, PSD e Republicanos ficaram acima de 70%.
  - **"Divulgação da atividade parlamentar"** é o maior gasto da cota: **R$ 4,97 milhões** em 30 dias — quase 4× o segundo colocado.

---

## Arquitetura

```mermaid
flowchart LR
    API["API Dados Abertos<br/>Câmara dos Deputados"] -->|requests + paginação<br/>retry/backoff| RAW["data/raw/AAAA-MM-DD<br/>JSON bruto"]
    RAW -->|Pandas<br/>17 validações| TRANS["6 tabelas<br/>fato/dimensão"]
    TRANS -->|upsert idempotente<br/>SQLAlchemy| DB[("Supabase<br/>PostgreSQL 17")]
    DB -->|ementas| IA["Embeddings locais<br/>multilingual-e5-large"]
    IA -->|tema + alerta| DB
    subgraph Windows["Agendador do Windows — 06:00"]
        RAW
        TRANS
        IA
    end
    subgraph N8N["n8n (Docker) — 07:00"]
        Q["Buscar alertas novos"] --> TG["Telegram"]
        M["Monitor: pipeline rodou?"] -->|falhou| TG
    end
    DB --> Q
    DB --> M
```

**Por que duas peças de orquestração?** O n8n roda num container Linux isolado e não enxerga o Python nem o modelo de
IA (2,2 GB) do host. O trabalho pesado (extração, carga, IA) roda no host pelo Agendador do Windows; o n8n faz o que faz
melhor: **entrega** (Telegram) e **monitoramento** (avisa se o pipeline das 06h não rodou ou falhou, lendo a tabela
`execucoes_pipeline`).

![Workflow no n8n](docs/img/n8n_Fluxo_radar_legislativo.jpg)

---

## Modelo de dados (esquema estrela)

DDL completo em [`sql/01_criar_tabelas.sql`](sql/01_criar_tabelas.sql).

```mermaid
erDiagram
    dim_partidos ||..o{ dim_deputados : "id_partido (sem FK)"
    dim_deputados ||--o{ fato_votos : id_deputado
    dim_deputados ||--o{ fato_despesas : id_deputado
    fato_votacoes ||--o{ fato_votos : id_votacao
    fato_proposicoes ||..o{ fato_votacoes : "id_proposicao_objeto (sem FK)"
    fato_proposicoes {
        int id_proposicao PK
        text sigla_tipo
        text ementa
        timestamp data_apresentacao
        text tema "IA"
        real tema_similaridade "IA"
        bool alerta "IA"
        bool alerta_enviado "n8n"
    }
    fato_votacoes {
        text id_votacao PK
        date data
        text sigla_orgao
        smallint aprovacao
    }
    fato_votos {
        text id_votacao PK
        int id_deputado PK
        text tipo_voto
        text sigla_partido "no momento do voto"
    }
    fato_despesas {
        text chave_despesa PK
        int id_deputado FK
        numeric valor_documento "CHECK > 0"
        text tipo_despesa
    }
    dim_deputados {
        int id_deputado PK
        text nome
        text sigla_partido
        char sigla_uf
    }
    dim_partidos {
        int id_partido PK
        text sigla
    }
```

---

## Decisões de engenharia (e por quê)

| Decisão | Por quê |
|---|---|
| **Salvar o JSON bruto antes de transformar** | Se a transformação quebrar, não se chama a API de novo. Na prática: o Supabase pausou por inatividade no meio do projeto; a extração de 6,5 min já estava salva e só a carga foi refeita. |
| **Filtrar só PL, PLP, PEC, MPV, PDL** | Requerimentos e emendas são ~95% do volume e não interessam ao cliente; menos volume = menos custo de IA. |
| **Retry com backoff exponencial (2/4/8/16 s); 404 não repete** | A API devolveu respostas vazias e erros 5xx durante os testes. Erro temporário merece nova tentativa; recurso inexistente (404) não. |
| **Despesas em paralelo (5 threads)** | 512 deputados × meses × páginas: ~10 min em fila → ~1 min. Não 50 threads: API pública, não sobrecarregar. |
| **`valor_documento` como valor gasto, não `valor_liquido`** | Em ~95% das despesas o `valorLiquido` vem com **sinal invertido** (= −valorDocumento), em 2024, 2025 e 2026. Aplicar "valores positivos" cegamente descartaria 99,97% dos dados. |
| **Dimensão de deputados completada com quem votou** | A API só lista deputados em exercício; suplentes que votaram e saíram deixariam votos "órfãos" (a FK recusaria). |
| **Upsert (`INSERT … ON CONFLICT DO UPDATE`) via tabela staging, em transação** | Carga **idempotente**: rodar 2× não duplica nada — essencial numa rotina diária. |
| **Sem FK em `id_partido` e `id_proposicao_objeto`** | A API só lista partidos com bancada atual; votações citam proposições antigas/de outros tipos fora da janela. |
| **Embeddings locais (multilingual-e5-large) em vez da OpenAI** | Custo zero, sem chave de API para vazar, sem limite de uso; o código isola a geração de embeddings numa função — trocar para `text-embedding-3-small` é reescrever 3 linhas. |
| **Alerta híbrido: embedding + limiar + palavra do tema** | O embedding sozinho gerava falsos alarmes (ver abaixo). Duas checagens independentes: recall mantido, falsos alarmes zerados no gabarito. |
| **Tabela `execucoes_pipeline`** | Monitoramento: o n8n avisa no Telegram se o pipeline não rodou ou falhou. |
| **Row Level Security + `REVOKE` de `anon`/`authenticated` + usuário só-leitura** | O Supabase expõe o schema `public` numa API REST automática; sem RLS, quem tivesse a chave pública poderia alterar os dados. O avaliador recebe um usuário com 3 travas (read-only, só `SELECT`, política RLS de leitura). |
| **Segredos só no `.env`; credenciais do n8n importadas por stdin** | Nenhuma senha/token no código, no Git ou em ficheiro temporário. |

---

## Camada de IA — classificação temática por embeddings (Caminho A)

Um *embedding* transforma texto num vetor de 1.024 números que representa o **significado**. Comparando, pela
**similaridade de cosseno**, o vetor da ementa com o vetor de frases que descrevem cada tema, o tema mais parecido vence.

### Os "prompts" da camada de IA: frases por tema
Num modelo de embeddings o equivalente ao prompt é **o texto que descreve cada classe**. Versão final
(13 temas, 3–8 frases cada) em [`src/ia_temas.py`](src/ia_temas.py). Os dois temas **críticos** (geram alerta):

| Tema crítico | Frases (resumo) |
|---|---|
| Religião e liberdade religiosa | igrejas e templos; liberdade de culto e crença; imunidade tributária de templos; entidades religiosas; intolerância religiosa e profanação; ensino religioso e escolas confessionais; líderes religiosos; fé e turismo religioso |
| Internet e conteúdo digital | redes sociais e plataformas; criadores de conteúdo; moderação de conteúdo; desinformação; IA e algoritmos; dados pessoais e LGPD; crimes cibernéticos; Marco Civil da Internet |

### Como chegamos lá (iterações medidas)
| Versão | Problema observado |
|---|---|
| e5-**small** + 1 descrição longa por tema | Notas grudadas entre 0,86 e 0,90; "Direitos sociais" engoliu 71 de 137; 17 falsos alarmes de religião |
| + limpeza do juridiquês (`Altera a Lei nº 9.394, de … , para` → só o que vem depois) | Ementas ficam parecidas entre si por causa do texto jurídico padrão |
| + **centralização** (subtrai a média dos vetores das ementas) | Remove o "comum a todas"; notas passam a se espalhar (0,04–0,55) |
| e5-**large** + **frases curtas** por tema | Descrição longa "atrai" tudo; frases curtas são mais precisas → distribuição coerente |
| + **alerta híbrido** | Ver avaliação |

### Avaliação com gabarito
- 180 dias de proposições (3.844); 31 candidatas a "religião" rotuladas à mão (20 realmente religiosas) + 400 aleatórias.

| Método | Religiosas encontradas (recall) | Falsos alarmes |
|---|---|---|
| Só embedding, limiar 0,15 | 19/20 (95%) | 6 |
| **Híbrido** (embedding + limiar 0,15 + palavra do tema) | **19/20 (95%)** | **0** |

**Falsos alarmes didáticos que o híbrido bloqueia:** um projeto sobre **data centers** caiu em "Religião" porque
"ISS de **Qualquer Natureza**" se parece com "templos **de qualquer culto**"; "ensino de **Libras**" teve nota 0,30 em religião.

**Limitações conhecidas (honestas):**
- O gabarito foi montado a partir de palavras-chave → a precisão estimada é otimista, e ementas religiosas sem essas
  palavras não foram medidas.
- Manifestações culturais-religiosas com nota baixa (ex.: "Romaria do Divino Pai Eterno", 0,12) ficam abaixo do limiar.
- Um PL de cigarros eletrônicos (nota 0,15, no limite) gerou alerta de "conteúdo digital" por citar "publicidade/dispositivos eletrônicos".

**Custo de IA:** R$ 0,00. 746 ementas em ~100 s numa CPU comum. Para comparação, o mesmo volume com
`text-embedding-3-small` da OpenAI custaria frações de centavo — a escolha do modelo local foi por **zero dependência
de chave/cartão**, não por economia.

---

## Como rodar

**Pré-requisitos:** Python 3.11+, PostgreSQL (Supabase gratuito), Docker com n8n (opcional), bot do Telegram (opcional).

```bash
git clone <este-repositório> && cd radar-legislativo
python -m venv .venv            # no Windows com caminho longo: crie o venv fora (ex.: D:\venvs\radar)
.venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
copy .env.exemplo .env          # preencha DATABASE_URL (e TELEGRAM_BOT_TOKEN, se for usar alertas)
```

```bash
python src/pipeline.py --dias 30   # carga inicial: extração + transformação + carga + IA
python src/pipeline.py --dias 2    # rotina diária (é o que o Agendador roda às 06:00 via rodar_pipeline.bat)
```

Cada etapa também roda sozinha: `src/extracao.py --dias 7`, `src/transformacao.py` (gera CSVs em `data/processed/` para
conferência), `src/carga.py`, `src/ia_temas.py`.

**n8n:** importe [`n8n/radar_alertas_telegram.json`](n8n/radar_alertas_telegram.json), crie as credenciais
*Postgres* (Supabase, Session pooler, SSL) e *Telegram* (token do @BotFather), troque `SEU_CHAT_ID` e ative.

**Banco em modo leitura:** ver seção *Acesso ao banco* abaixo.

---

## Estrutura

```
radar-legislativo/
├── src/
│   ├── extracao.py        # Etapa 2 — API -> JSON bruto (paginação, retry, paralelismo)
│   ├── transformacao.py   # Etapa 3a — Pandas: 17 validações, modelo fato/dimensão
│   ├── carga.py           # Etapa 3b — upsert idempotente no PostgreSQL
│   ├── ia_temas.py        # Etapa 4 — embeddings, temas, alerta híbrido
│   └── pipeline.py        # tudo junto + registro em execucoes_pipeline
├── sql/                   # DDL e consultas de negócio
├── n8n/                   # workflow exportado
├── notebooks/             # Etapa 1 — exploração da API
├── docs/                  # imagens do README e apresentação
├── rodar_pipeline.bat     # chamado pelo Agendador do Windows às 06:00
├── requirements.txt
└── .env.exemplo           # modelo de variáveis (o .env real nunca vai para o Git)
```

---

## Acesso ao banco

Banco PostgreSQL (Supabase) com **usuário somente leitura** — pode consultar à vontade, não consegue alterar nada
(transação read-only + permissão só de `SELECT` + Row Level Security).

| Campo | Valor |
|---|---|
| Host | `aws-1-sa-east-1.pooler.supabase.com` |
| Porta | `5432` |
| Banco | `postgres` |
| Usuário | `leitor_radar.urjujkonmbqkefaexyau` |
| Senha | `yLGe9MKk0WO0ErardDgnZccs` |
| SSL | obrigatório (`require`) |

String de conexão (DBeaver, pgAdmin, Power BI, Python):
```
postgresql://leitor_radar.urjujkonmbqkefaexyau:yLGe9MKk0WO0ErardDgnZccs@aws-1-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=require
```
Consultas prontas em [`sql/02_consultas_negocio.sql`](sql/02_consultas_negocio.sql).

> Observação: no plano gratuito o Supabase pausa o projeto após 7 dias sem uso. A rotina diária mantém o banco ativo;
> se encontrar o banco pausado, avise o autor.

---

## Próximos passos

1. **Resumo executivo por LLM (Caminho B)** só para as proposições em alerta: poucas por dia → custo desprezível, e o
   alerta chega com "o que muda na prática" em 3 linhas.
2. **Painel** (Power BI ou Metabase) sobre o Supabase: proposições por tema/semana, gastos por partido/UF.
3. **Relatório semanal por e-mail** no n8n com as 5 proposições mais relevantes de cada cliente.
4. **Temas por cliente**: cada cliente define os seus temas críticos (tabela `clientes_temas`).
5. **Tramitação**: acompanhar o andamento das proposições em alerta (`/proposicoes/{id}/tramitacoes`).

---

*Dados: [API de Dados Abertos da Câmara dos Deputados](https://dadosabertos.camara.leg.br/swagger/api.html) — dado público.*
