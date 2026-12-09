-- =====================================================================
-- Radar de Perdas no Varejo - modelo de dados (PostgreSQL 14+)
-- Camadas:
--   dw     : dimensões e fatos (modelo estrela)
--   radar  : regras de detecção (views) e tabela de ocorrências
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- similaridade de texto (radar de códigos)

DROP SCHEMA IF EXISTS radar CASCADE;
DROP SCHEMA IF EXISTS dw    CASCADE;
CREATE SCHEMA dw;
CREATE SCHEMA radar;

-- ---------------------------------------------------------------------
-- Dimensões
-- ---------------------------------------------------------------------
CREATE TABLE dw.dim_loja (
    loja_id      INTEGER PRIMARY KEY,
    nome         TEXT    NOT NULL,
    bairro       TEXT,
    porte        NUMERIC(4,2)
);

CREATE TABLE dw.dim_categoria (
    categoria_id   INTEGER PRIMARY KEY,
    nome           TEXT    NOT NULL,
    perecivel      CHAR(1) NOT NULL CHECK (perecivel IN ('S','N')),
    vida_util_dias INTEGER
);

CREATE TABLE dw.dim_fornecedor (
    fornecedor_id INTEGER PRIMARY KEY,
    nome          TEXT NOT NULL
);

CREATE TABLE dw.dim_produto (
    produto_id     INTEGER PRIMARY KEY,
    descricao      TEXT    NOT NULL,
    categoria_id   INTEGER NOT NULL REFERENCES dw.dim_categoria,
    fornecedor_id  INTEGER NOT NULL REFERENCES dw.dim_fornecedor,
    custo_base     NUMERIC(12,4),
    preco_base     NUMERIC(12,2),
    vida_util_dias INTEGER,
    ativo          CHAR(1)
);

CREATE TABLE dw.dim_operacao (
    operacao_id INTEGER PRIMARY KEY,
    codigo      INTEGER NOT NULL,          -- código no estilo CGO do ERP
    descricao   TEXT    NOT NULL,
    tipo        CHAR(1) NOT NULL CHECK (tipo IN ('E','S')),
    grupo       TEXT    NOT NULL           -- COMPRA, VENDA, AVARIA, INVENTARIO...
);

-- calendário: preenchido a partir das datas dos movimentos (script 03)
CREATE TABLE dw.dim_data (
    data        DATE PRIMARY KEY,
    ano         INTEGER,
    mes         INTEGER,
    ano_mes     TEXT,
    dia_semana  INTEGER,       -- 1 = segunda ... 7 = domingo
    nome_dia    TEXT,
    fim_semana  BOOLEAN
);

-- ---------------------------------------------------------------------
-- Fatos
-- ---------------------------------------------------------------------
CREATE TABLE dw.fato_saldo_inicial (
    loja_id    INTEGER REFERENCES dw.dim_loja,
    produto_id INTEGER REFERENCES dw.dim_produto,
    quantidade NUMERIC(14,3) NOT NULL,
    PRIMARY KEY (loja_id, produto_id)
);

CREATE TABLE dw.fato_movimento_estoque (
    movimento_id   BIGINT PRIMARY KEY,
    data           DATE    NOT NULL,
    loja_id        INTEGER NOT NULL REFERENCES dw.dim_loja,
    produto_id     INTEGER NOT NULL REFERENCES dw.dim_produto,
    operacao_id    INTEGER NOT NULL REFERENCES dw.dim_operacao,
    quantidade     NUMERIC(14,3) NOT NULL,
    custo_unitario NUMERIC(12,4),
    valor_custo    NUMERIC(14,2),
    valor_venda    NUMERIC(14,2),
    fornecedor_id  INTEGER REFERENCES dw.dim_fornecedor
);

CREATE INDEX ix_mov_loja_prod_data ON dw.fato_movimento_estoque (loja_id, produto_id, data);
CREATE INDEX ix_mov_data           ON dw.fato_movimento_estoque (data);
CREATE INDEX ix_mov_operacao       ON dw.fato_movimento_estoque (operacao_id);

-- gabarito das anomalias plantadas pelo gerador (só para validar o radar)
CREATE TABLE dw.gabarito_anomalias (
    tipo                   TEXT,
    loja_id                INTEGER,
    produto_id             INTEGER,
    produto_relacionado_id INTEGER,
    categoria_id           INTEGER,
    fornecedor_id          INTEGER,
    detalhe                TEXT
);
