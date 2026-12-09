-- =============================================================================
-- Radar Legislativo — perguntas de negócio da Bússola Pública
-- Rodar no SQL Editor do Supabase (ou qualquer cliente PostgreSQL).
-- =============================================================================

-- 1) Quantas proposições de cada tema entraram por semana? (a pergunta que justifica a IA)
SELECT date_trunc('week', data_apresentacao)::date AS semana,
       tema,
       COUNT(*)                                     AS proposicoes,
       SUM(alerta::int)                             AS alertas
FROM fato_proposicoes
GROUP BY 1, 2
ORDER BY 1 DESC, 3 DESC;

-- 2) Proposições em temas críticos (o que vira alerta no Telegram)
SELECT data_apresentacao::date AS data, sigla_tipo, numero, ano, tema,
       ROUND(tema_similaridade::numeric, 2) AS confianca, ementa,
       'https://www.camara.leg.br/propostas-legislativas/' || id_proposicao AS link
FROM fato_proposicoes
WHERE alerta
ORDER BY data_apresentacao DESC;

-- 3) Qual partido teve mais votos "Sim" nas votações nominais de Plenário?
SELECT sigla_partido,
       COUNT(*)                                              AS votos,
       COUNT(*) FILTER (WHERE tipo_voto = 'Sim')             AS sim,
       ROUND(100.0 * COUNT(*) FILTER (WHERE tipo_voto = 'Sim') / COUNT(*), 1) AS pct_sim
FROM fato_votos
GROUP BY sigla_partido
HAVING COUNT(*) >= 100
ORDER BY sim DESC;

-- 4) Qual deputado mais gastou da cota no período, e com o quê?
WITH por_tipo AS (
    SELECT id_deputado, tipo_despesa, SUM(valor_documento) AS valor,
           ROW_NUMBER() OVER (PARTITION BY id_deputado ORDER BY SUM(valor_documento) DESC) AS ordem
    FROM fato_despesas
    GROUP BY 1, 2
)
SELECT d.nome, d.sigla_partido, d.sigla_uf,
       SUM(p.valor)                                     AS total_gasto,
       MAX(p.tipo_despesa) FILTER (WHERE p.ordem = 1)   AS maior_categoria
FROM por_tipo p
JOIN dim_deputados d USING (id_deputado)
GROUP BY d.id_deputado, d.nome, d.sigla_partido, d.sigla_uf
ORDER BY total_gasto DESC
LIMIT 10;

-- 5) Em que a cota parlamentar é gasta?
SELECT tipo_despesa, COUNT(*) AS documentos, SUM(valor_documento) AS total
FROM fato_despesas
GROUP BY 1
ORDER BY total DESC;

-- 6) Qual deputado é mais ativo nas votações nominais? (votos registrados no período)
SELECT d.nome, d.sigla_partido, COUNT(*) AS votos_registrados
FROM fato_votos v
JOIN dim_deputados d USING (id_deputado)
GROUP BY 1, 2
ORDER BY 3 DESC
LIMIT 10;

-- 7) Saúde do pipeline: últimas execuções
SELECT id, executado_em AT TIME ZONE 'America/Sao_Paulo' AS quando, status, dias, duracao_s, erro
FROM execucoes_pipeline
ORDER BY id DESC
LIMIT 10;
