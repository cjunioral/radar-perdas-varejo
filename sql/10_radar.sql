-- =====================================================================
-- RADAR DE PERDAS - regras de detecção
-- Cada regra é uma view. A função radar.atualizar() grava todas as
-- ocorrências do dia na tabela radar.ocorrencias (histórico).
-- Janela de análise: 90 dias até a data de referência (último movimento).
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. CÓDIGO DUPLICADO
-- Mesmo item físico com dois códigos: um só recebe compra (e é zerado
-- no inventário) e o outro só vende (e é "corrigido" com sobra no
-- inventário). As duas pontas se anulam: não é perda real, é erro de cadastro.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW radar.vw_codigo_duplicado AS
WITH base AS (
    SELECT r.*, p.descricao, p.categoria_id, c.custo_atual,
           split_part(p.descricao, ' ', 1) AS palavra1
    FROM dw.vw_resumo_loja_produto r
    JOIN dw.dim_produto    p USING (produto_id)
    JOIN dw.vw_custo_atual c USING (produto_id)
),
recebe AS (   -- A: comprou nos últimos 90 dias e não vendeu
    SELECT * FROM base
    WHERE COALESCE(compra_90d, 0) > 0 AND COALESCE(venda_90d, 0) = 0
),
vende AS (    -- B: vendeu e foi corrigido com sobra de inventário
    SELECT * FROM base
    WHERE COALESCE(venda_90d, 0) > 0 AND COALESCE(inv_entrada_90d, 0) > 0
)
SELECT a.loja_id,
       a.produto_id                    AS produto_recebe,
       a.descricao                     AS descricao_recebe,
       b.produto_id                    AS produto_vende,
       b.descricao                     AS descricao_vende,
       a.categoria_id,
       a.compra_90d,
       a.inv_saida_90d,
       b.venda_90d,
       b.inv_entrada_90d,
       ROUND(similarity(a.descricao, b.descricao)::numeric, 2)          AS similaridade,
       LEAST(COALESCE(a.inv_saida_90d,0), COALESCE(b.inv_entrada_90d,0)) AS qtd_que_se_anula,
       ROUND(LEAST(COALESCE(a.inv_saida_90d,0), COALESCE(b.inv_entrada_90d,0)) * a.custo_atual, 2)
                                                                         AS valor_que_se_anula
FROM recebe a
JOIN vende  b
  ON  b.loja_id      = a.loja_id
  AND b.categoria_id = a.categoria_id
  AND b.palavra1     = a.palavra1
  AND b.produto_id  <> a.produto_id
WHERE similarity(a.descricao, b.descricao) >= 0.40;

-- ---------------------------------------------------------------------
-- 2. ESTOQUE PARADO
-- Saldo positivo, sem venda e sem compra há 60 dias ou mais.
-- (quem recebe compra e não vende cai na regra 1, não aqui)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW radar.vw_estoque_parado AS
WITH ref AS (SELECT data_ref FROM dw.vw_data_referencia)
SELECT s.loja_id,
       s.produto_id,
       p.descricao,
       p.categoria_id,
       s.saldo,
       r.ultima_venda,
       r.ultima_compra,
       ref.data_ref - COALESCE(r.ultima_venda, DATE '1900-01-01') AS dias_sem_venda,
       ROUND(s.saldo * c.custo_atual, 2)                          AS valor_parado
FROM dw.vw_saldo_atual s
JOIN dw.dim_produto p USING (produto_id)
JOIN dw.vw_custo_atual c USING (produto_id)
LEFT JOIN dw.vw_resumo_loja_produto r
       ON r.loja_id = s.loja_id AND r.produto_id = s.produto_id
CROSS JOIN ref
WHERE s.saldo > 0
  AND COALESCE(r.ultima_venda,  DATE '1900-01-01') <= ref.data_ref - 60
  AND COALESCE(r.ultima_compra, DATE '1900-01-01') <= ref.data_ref - 60;

-- ---------------------------------------------------------------------
-- 3. QUEBRA DE INVENTÁRIO FORA DO PADRÃO (perda oculta)
-- Quebra líquida de inventário (falta - sobra) sobre o custo vendido, por
-- loja x categoria, comparada com as outras lojas na mesma categoria.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW radar.vw_quebra_inventario AS
WITH ref AS (SELECT data_ref FROM dw.vw_data_referencia),
lc AS (
    SELECT m.loja_id, p.categoria_id,
           -SUM(m.valor_sinal) FILTER (WHERE m.grupo = 'INVENTARIO') AS quebra_liquida,
           SUM(m.valor_custo)  FILTER (WHERE m.grupo = 'VENDA')      AS custo_vendido
    FROM dw.vw_movimento m
    JOIN dw.dim_produto p USING (produto_id)
    CROSS JOIN ref
    WHERE m.data > ref.data_ref - 90
    GROUP BY m.loja_id, p.categoria_id
),
taxa AS (
    SELECT *, COALESCE(quebra_liquida, 0) / NULLIF(custo_vendido, 0) AS pct_quebra
    FROM lc
),
comp AS (   -- média das OUTRAS lojas na mesma categoria
    SELECT t.*,
           (SELECT SUM(COALESCE(o.quebra_liquida,0)) / NULLIF(SUM(o.custo_vendido),0)
              FROM taxa o
             WHERE o.categoria_id = t.categoria_id AND o.loja_id <> t.loja_id) AS pct_outras_lojas
    FROM taxa t
)
SELECT loja_id, categoria_id,
       ROUND(quebra_liquida, 2)            AS quebra_liquida,
       ROUND(custo_vendido, 2)             AS custo_vendido,
       ROUND(100 * pct_quebra, 2)          AS pct_quebra,
       ROUND(100 * pct_outras_lojas, 2)    AS pct_outras_lojas,
       ROUND(pct_quebra / NULLIF(pct_outras_lojas, 0), 1) AS vezes_a_media,
       ROUND(quebra_liquida - pct_outras_lojas * custo_vendido, 2) AS valor_acima_do_padrao
FROM comp
WHERE pct_quebra >= 2 * pct_outras_lojas
  AND quebra_liquida - pct_outras_lojas * custo_vendido >= 1000;

-- ---------------------------------------------------------------------
-- 4. AVARIA FORA DO PADRÃO POR FORNECEDOR
-- Avaria sobre compra do fornecedor x outros fornecedores da categoria.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW radar.vw_avaria_fornecedor AS
WITH ref AS (SELECT data_ref FROM dw.vw_data_referencia),
fc AS (
    SELECT p.fornecedor_id, p.categoria_id,
           SUM(m.valor_custo) FILTER (WHERE m.grupo = 'AVARIA') AS avaria,
           SUM(m.valor_custo) FILTER (WHERE m.grupo = 'COMPRA') AS compra
    FROM dw.vw_movimento m
    JOIN dw.dim_produto p USING (produto_id)
    CROSS JOIN ref
    WHERE m.data > ref.data_ref - 90
    GROUP BY p.fornecedor_id, p.categoria_id
),
comp AS (
    SELECT f.*,
           COALESCE(f.avaria,0) / NULLIF(f.compra,0) AS pct_avaria,
           (SELECT SUM(COALESCE(o.avaria,0)) / NULLIF(SUM(o.compra),0)
              FROM fc o
             WHERE o.categoria_id = f.categoria_id AND o.fornecedor_id <> f.fornecedor_id) AS pct_outros
    FROM fc f
)
SELECT fornecedor_id, categoria_id,
       ROUND(avaria, 2)                 AS avaria,
       ROUND(compra, 2)                 AS compra,
       ROUND(100 * pct_avaria, 2)       AS pct_avaria,
       ROUND(100 * pct_outros, 2)       AS pct_outros_fornecedores,
       ROUND(pct_avaria / NULLIF(pct_outros,0), 1) AS vezes_a_media,
       ROUND(avaria - pct_outros * compra, 2)      AS valor_acima_do_padrao
FROM comp
WHERE pct_avaria >= 1.8 * pct_outros
  AND avaria - pct_outros * compra >= 1000;

-- ---------------------------------------------------------------------
-- 5. AVARIA FORA DO PADRÃO POR LOJA
-- Avaria sobre custo vendido da loja x outras lojas, por categoria.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW radar.vw_avaria_loja AS
WITH ref AS (SELECT data_ref FROM dw.vw_data_referencia),
lc AS (
    SELECT m.loja_id, p.categoria_id,
           SUM(m.valor_custo) FILTER (WHERE m.grupo = 'AVARIA') AS avaria,
           SUM(m.valor_custo) FILTER (WHERE m.grupo = 'VENDA')  AS custo_vendido
    FROM dw.vw_movimento m
    JOIN dw.dim_produto p USING (produto_id)
    CROSS JOIN ref
    WHERE m.data > ref.data_ref - 90
    GROUP BY m.loja_id, p.categoria_id
),
comp AS (
    SELECT l.*,
           COALESCE(l.avaria,0) / NULLIF(l.custo_vendido,0) AS pct_avaria,
           (SELECT SUM(COALESCE(o.avaria,0)) / NULLIF(SUM(o.custo_vendido),0)
              FROM lc o
             WHERE o.categoria_id = l.categoria_id AND o.loja_id <> l.loja_id) AS pct_outras
    FROM lc l
)
SELECT loja_id, categoria_id,
       ROUND(avaria, 2)                AS avaria,
       ROUND(custo_vendido, 2)         AS custo_vendido,
       ROUND(100 * pct_avaria, 2)      AS pct_avaria,
       ROUND(100 * pct_outras, 2)      AS pct_outras_lojas,
       ROUND(pct_avaria / NULLIF(pct_outras,0), 1) AS vezes_a_media,
       ROUND(avaria - pct_outras * custo_vendido, 2) AS valor_acima_do_padrao
FROM comp
WHERE pct_avaria >= 1.8 * pct_outras
  AND avaria - pct_outras * custo_vendido >= 1000;

-- ---------------------------------------------------------------------
-- Tabela única de ocorrências (histórico) + função de atualização
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS radar.ocorrencias (
    data_ref               DATE     NOT NULL,
    tipo                   TEXT     NOT NULL,
    loja_id                INTEGER,
    produto_id             INTEGER,
    produto_relacionado_id INTEGER,
    categoria_id           INTEGER,
    fornecedor_id          INTEGER,
    valor                  NUMERIC(14,2),
    detalhe                TEXT,
    gerado_em              TIMESTAMP DEFAULT now()
);

CREATE OR REPLACE FUNCTION radar.atualizar() RETURNS INTEGER
LANGUAGE plpgsql AS $$
DECLARE
    v_ref  DATE;
    v_qtd  INTEGER;
BEGIN
    SELECT data_ref INTO v_ref FROM dw.vw_data_referencia;
    DELETE FROM radar.ocorrencias WHERE data_ref = v_ref;   -- permite rodar de novo no mesmo dia

    INSERT INTO radar.ocorrencias (data_ref, tipo, loja_id, produto_id, produto_relacionado_id,
                                   categoria_id, fornecedor_id, valor, detalhe)
    SELECT v_ref, 'codigo_duplicado', loja_id, produto_recebe, produto_vende, categoria_id, NULL::integer,
           valor_que_se_anula,
           format('%s recebe compra e %s vende; %s un se anulam no inventario (similaridade %s)',
                  descricao_recebe, descricao_vende, qtd_que_se_anula, similaridade)
    FROM radar.vw_codigo_duplicado
    UNION ALL
    SELECT v_ref, 'estoque_parado', loja_id, produto_id, NULL::integer, categoria_id, NULL::integer,
           valor_parado,
           format('%s: saldo %s, %s dias sem venda', descricao, saldo, dias_sem_venda)
    FROM radar.vw_estoque_parado
    UNION ALL
    SELECT v_ref, 'perda_oculta', loja_id, NULL, NULL, categoria_id, NULL,
           valor_acima_do_padrao,
           format('quebra de inventario %s%% do custo vendido (outras lojas %s%%, %sx)',
                  pct_quebra, pct_outras_lojas, vezes_a_media)
    FROM radar.vw_quebra_inventario
    UNION ALL
    SELECT v_ref, 'fornecedor_avaria', NULL, NULL, NULL, categoria_id, fornecedor_id,
           valor_acima_do_padrao,
           format('avaria %s%% da compra (outros fornecedores %s%%, %sx)',
                  pct_avaria, pct_outros_fornecedores, vezes_a_media)
    FROM radar.vw_avaria_fornecedor
    UNION ALL
    SELECT v_ref, 'loja_avaria', loja_id, NULL, NULL, categoria_id, NULL,
           valor_acima_do_padrao,
           format('avaria %s%% do custo vendido (outras lojas %s%%, %sx)',
                  pct_avaria, pct_outras_lojas, vezes_a_media)
    FROM radar.vw_avaria_loja;

    GET DIAGNOSTICS v_qtd = ROW_COUNT;
    RETURN v_qtd;
END;
$$;
