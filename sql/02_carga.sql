-- =====================================================================
-- Carga dos CSVs gerados em ./dados
-- Rodar com psql a partir da raiz do projeto (os caminhos são relativos):
--   psql -d radar_perdas -f sql/02_carga.sql
-- =====================================================================
\set ON_ERROR_STOP on

TRUNCATE dw.fato_movimento_estoque, dw.fato_saldo_inicial, dw.gabarito_anomalias,
         dw.dim_produto, dw.dim_operacao, dw.dim_fornecedor, dw.dim_categoria, dw.dim_loja CASCADE;

\copy dw.dim_loja FROM 'dados/lojas.csv' WITH (FORMAT csv, HEADER true)

\copy dw.dim_categoria FROM 'dados/categorias.csv' WITH (FORMAT csv, HEADER true)

\copy dw.dim_fornecedor FROM 'dados/fornecedores.csv' WITH (FORMAT csv, HEADER true)

\copy dw.dim_produto FROM 'dados/produtos.csv' WITH (FORMAT csv, HEADER true)

\copy dw.dim_operacao FROM 'dados/operacoes.csv' WITH (FORMAT csv, HEADER true)

\copy dw.fato_saldo_inicial FROM 'dados/saldo_inicial.csv' WITH (FORMAT csv, HEADER true)

\copy dw.fato_movimento_estoque FROM 'dados/movimentos_estoque.csv' WITH (FORMAT csv, HEADER true, NULL '')

\copy dw.gabarito_anomalias FROM 'dados/gabarito_anomalias.csv' WITH (FORMAT csv, HEADER true, NULL '')

-- calendário a partir do período dos movimentos
TRUNCATE dw.dim_data;
INSERT INTO dw.dim_data
SELECT d::date,
       EXTRACT(YEAR  FROM d)::int,
       EXTRACT(MONTH FROM d)::int,
       TO_CHAR(d, 'YYYY-MM'),
       EXTRACT(ISODOW FROM d)::int,
       (ARRAY['seg','ter','qua','qui','sex','sab','dom'])[EXTRACT(ISODOW FROM d)::int],
       EXTRACT(ISODOW FROM d) IN (6, 7)
FROM generate_series((SELECT MIN(data) FROM dw.fato_movimento_estoque),
                     (SELECT MAX(data) FROM dw.fato_movimento_estoque),
                     interval '1 day') AS d;

ANALYZE;

SELECT 'movimentos' AS tabela, COUNT(*) FROM dw.fato_movimento_estoque
UNION ALL SELECT 'produtos', COUNT(*) FROM dw.dim_produto
UNION ALL SELECT 'dias', COUNT(*) FROM dw.dim_data;
