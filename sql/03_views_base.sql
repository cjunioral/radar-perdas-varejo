-- =====================================================================
-- Views de apoio
-- =====================================================================

-- data de referência do radar = último dia com movimento
CREATE OR REPLACE VIEW dw.vw_data_referencia AS
SELECT MAX(data) AS data_ref FROM dw.fato_movimento_estoque;

-- movimento com sinal (+ entrada / - saída) e grupo da operação
CREATE OR REPLACE VIEW dw.vw_movimento AS
SELECT m.*,
       o.codigo  AS codigo_operacao,
       o.grupo,
       o.tipo,
       CASE o.tipo WHEN 'E' THEN 1 ELSE -1 END * m.quantidade  AS qtd_sinal,
       CASE o.tipo WHEN 'E' THEN 1 ELSE -1 END * m.valor_custo AS valor_sinal
FROM dw.fato_movimento_estoque m
JOIN dw.dim_operacao o USING (operacao_id);

-- saldo atual do sistema por loja x produto (saldo inicial + movimentos)
CREATE OR REPLACE VIEW dw.vw_saldo_atual AS
SELECT COALESCE(s.loja_id, m.loja_id)       AS loja_id,
       COALESCE(s.produto_id, m.produto_id) AS produto_id,
       COALESCE(s.quantidade, 0) + COALESCE(m.qtd, 0) AS saldo
FROM dw.fato_saldo_inicial s
FULL JOIN (SELECT loja_id, produto_id, SUM(qtd_sinal) AS qtd
           FROM dw.vw_movimento GROUP BY loja_id, produto_id) m
  ON m.loja_id = s.loja_id AND m.produto_id = s.produto_id;

-- resumo por loja x produto nos últimos 90 dias + datas de última compra/venda
CREATE OR REPLACE VIEW dw.vw_resumo_loja_produto AS
WITH ref AS (SELECT data_ref FROM dw.vw_data_referencia)
SELECT m.loja_id,
       m.produto_id,
       SUM(m.quantidade) FILTER (WHERE m.grupo = 'COMPRA'     AND m.data > ref.data_ref - 90) AS compra_90d,
       SUM(m.quantidade) FILTER (WHERE m.grupo = 'VENDA'      AND m.data > ref.data_ref - 90) AS venda_90d,
       SUM(m.quantidade) FILTER (WHERE m.grupo = 'INVENTARIO' AND m.tipo = 'E' AND m.data > ref.data_ref - 90) AS inv_entrada_90d,
       SUM(m.quantidade) FILTER (WHERE m.grupo = 'INVENTARIO' AND m.tipo = 'S' AND m.data > ref.data_ref - 90) AS inv_saida_90d,
       MAX(m.data) FILTER (WHERE m.grupo = 'COMPRA') AS ultima_compra,
       MAX(m.data) FILTER (WHERE m.grupo = 'VENDA')  AS ultima_venda
FROM dw.vw_movimento m CROSS JOIN ref
GROUP BY m.loja_id, m.produto_id;

-- custo atual do produto (último custo de compra; se não houver, custo base)
CREATE OR REPLACE VIEW dw.vw_custo_atual AS
SELECT p.produto_id,
       COALESCE((SELECT m.custo_unitario
                   FROM dw.fato_movimento_estoque m
                  WHERE m.produto_id = p.produto_id
                  ORDER BY m.data DESC, m.movimento_id DESC
                  LIMIT 1), p.custo_base) AS custo_atual
FROM dw.dim_produto p;
