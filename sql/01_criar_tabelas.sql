-- =============================================================================
-- Radar Legislativo — modelo de dados (PostgreSQL / Supabase)
-- Esquema estrela simples: 2 dimensões (quem) + 4 fatos (o que aconteceu).
-- "IF NOT EXISTS": pode rodar quantas vezes quiser sem erro.
-- =============================================================================

-- ---------- DIMENSÕES --------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_partidos (
    id_partido      INTEGER PRIMARY KEY,
    sigla           TEXT NOT NULL,
    nome            TEXT
);

CREATE TABLE IF NOT EXISTS dim_deputados (
    id_deputado     INTEGER PRIMARY KEY,
    nome            TEXT NOT NULL,
    sigla_partido   TEXT,
    id_partido      INTEGER,            -- sem FK: a API só lista partidos com bancada ATUAL
    sigla_uf        CHAR(2),
    url_foto        TEXT,
    email           TEXT
);

-- ---------- FATOS ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fato_proposicoes (
    id_proposicao       INTEGER PRIMARY KEY,
    sigla_tipo          TEXT NOT NULL,      -- PL, PLP, PEC, MPV, PDL
    cod_tipo            INTEGER,
    numero              INTEGER,
    ano                 INTEGER,
    ementa              TEXT NOT NULL,      -- insumo da camada de IA (Etapa 4)
    data_apresentacao   TIMESTAMP NOT NULL,
    tema                TEXT,               -- preenchido na Etapa 4 (IA)
    tema_similaridade   REAL,               -- "confiança" da classificação (Etapa 4)
    alerta              BOOLEAN DEFAULT FALSE, -- tema crítico confirmado (Etapa 4) -> n8n dispara aviso
    alerta_enviado      BOOLEAN DEFAULT FALSE, -- n8n marca TRUE depois de avisar (não repete o aviso)
    carregado_em        TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS fato_votacoes (
    id_votacao              TEXT PRIMARY KEY,   -- ex.: '2515534-69' (não é número!)
    data                    DATE NOT NULL,
    data_hora_registro      TIMESTAMP,
    sigla_orgao             TEXT NOT NULL,      -- PLEN = Plenário; o resto são comissões
    descricao               TEXT,
    aprovacao               SMALLINT,           -- 1 aprovada, 0 rejeitada, NULL sem resultado
    id_proposicao_objeto    INTEGER             -- sem FK: pode ser proposição antiga/de outro tipo
);

CREATE TABLE IF NOT EXISTS fato_votos (
    id_votacao          TEXT    NOT NULL REFERENCES fato_votacoes (id_votacao),
    id_deputado         INTEGER NOT NULL REFERENCES dim_deputados (id_deputado),
    tipo_voto           TEXT    NOT NULL,       -- Sim, Não, Obstrução, Abstenção, Artigo 17
    sigla_partido       TEXT,                   -- partido NO MOMENTO do voto
    data_registro_voto  TIMESTAMP,
    PRIMARY KEY (id_votacao, id_deputado)       -- 1 voto por deputado por votação
);

CREATE TABLE IF NOT EXISTS fato_despesas (
    chave_despesa       TEXT PRIMARY KEY,       -- deputado-documento-parcela-valor (chave natural)
    id_deputado         INTEGER NOT NULL REFERENCES dim_deputados (id_deputado),
    ano                 SMALLINT NOT NULL,
    mes                 SMALLINT NOT NULL,
    tipo_despesa        TEXT NOT NULL,
    cod_documento       TEXT,
    tipo_documento      TEXT,
    data_documento      DATE,
    valor_documento     NUMERIC(12,2) NOT NULL CHECK (valor_documento > 0),  -- valor gasto
    valor_liquido       NUMERIC(12,2),          -- guardado como veio (sinal invertido na API)
    valor_glosa         NUMERIC(12,2),
    nome_fornecedor     TEXT,
    cnpj_cpf_fornecedor TEXT,
    url_documento       TEXT,
    parcela             INTEGER
);

-- ---------- ÍNDICES (consultas mais rápidas nos filtros mais comuns) ----------
CREATE INDEX IF NOT EXISTS ix_proposicoes_data ON fato_proposicoes (data_apresentacao);
CREATE INDEX IF NOT EXISTS ix_proposicoes_tema ON fato_proposicoes (tema);
CREATE INDEX IF NOT EXISTS ix_votacoes_data    ON fato_votacoes (data);
CREATE INDEX IF NOT EXISTS ix_despesas_dep_mes ON fato_despesas (id_deputado, ano, mes);
