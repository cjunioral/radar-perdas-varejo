-- =====================================================================
-- Views de consumo do Power BI
-- =====================================================================
CREATE OR REPLACE VIEW dw.vw_pbi_movimento AS
SELECT m.movimento_id,
       m.data,
       m.loja_id,
       m.produto_id,
       m.operacao_id,
       o.grupo,
       o.tipo,
       m.quantidade,
       m.valor_custo,
       COALESCE(m.valor_venda, 0)              AS valor_venda,
       CASE o.tipo WHEN 'E' THEN 1 ELSE -1 END AS sinal
FROM dw.fato_movimento_estoque m
JOIN dw.dim_operacao o USING (operacao_id);