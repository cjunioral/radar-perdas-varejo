# Radar de Perdas no Varejo

Pipeline de dados que **encontra sozinho problemas de estoque que viram "perda" nos relatórios de um supermercado**: código de produto duplicado, estoque parado, furto ou quebra fora do padrão e avaria acima do normal por loja ou fornecedor.

> Os dados são **100% fictícios**, gerados por simulação. Nenhuma informação de empresa real é usada.

---

## O problema

Em supermercado, boa parte do que aparece como **perda** no relatório não é perda de verdade. Um exemplo clássico:

- O coentro chega do fornecedor e a nota entra no código **COENTRO UN**.
- No caixa, ele é vendido no código **COENTRO MAÇO UN**.
- O primeiro código só recebe e o segundo só vende (e fica negativo).
- A cada inventário, o primeiro é zerado (**perda**) e o segundo é corrigido (**sobra**).

O relatório de quebra mostra milhares de reais de perda num produto, e ninguém olha a sobra no outro. O mesmo vale para estoque parado, furto concentrado numa loja ou fornecedor que entrega mercadoria ruim: os sinais estão nos dados, mas espalhados em relatórios diferentes.

O **Radar** junta tudo num modelo só e aplica regras que apontam cada caso, com o **valor em R$** envolvido.

## Resultado

Na simulação padrão (8 lojas, 122 produtos, jan–nov/2026, R$ 88 milhões em vendas, ~460 mil movimentos de estoque), o gerador esconde 30 problemas nos dados. O radar encontra todos, sem falso alarme:

| Regra | Plantados | Achados | Precisão | Cobertura | Valor apontado |
|---|---:|---:|---:|---:|---:|
| Código duplicado | 12 | 12 | 100% | 100% | R$ 210 mil |
| Estoque parado | 14 | 14 | 100% | 100% | R$ 21 mil |
| Perda oculta (quebra de inventário fora do padrão) | 2 | 2 | 100% | 100% | R$ 17 mil |
| Avaria alta por fornecedor | 1 | 1 | 100% | 100% | R$ 59 mil |
| Avaria alta por loja | 1 | 1 | 100% | 100% | R$ 10 mil |

Testado com outras sementes aleatórias (7, 123, 2026): precisão de 100% em todas e cobertura entre 93% e 100%. Os casos não encontrados são de estoque parado que **deixou de existir** porque o produto também sumiu por perda oculta até o fim do período, ou seja, o próprio gabarito ficou desatualizado.

## Arquitetura

```
gerador/gerar_dados.py      Python + NumPy: simula a rede dia a dia
        │                   (estoque do sistema x estoque físico)
        │                   pandas: monta as tabelas e grava os CSVs
        ▼
dados/*.csv                 cadastros, saldo inicial, movimentos, gabarito
        │  psql \copy
        ▼
PostgreSQL
  dw.*      modelo estrela: dim_loja, dim_produto, dim_categoria,
            dim_fornecedor, dim_operacao, dim_data, fato_movimento_estoque
  radar.*   uma view por regra + tabela radar.ocorrencias (histórico)
        │
        ├─► validacao/validar_radar.py   pandas: compara com o gabarito
        └─► Power BI (próxima etapa)
```

### Como a simulação funciona

Para cada loja e produto, dia a dia, o gerador controla **dois estoques**:

- **sistema**: o que o ERP enxerga (compras, vendas, avarias registradas, ajustes de inventário);
- **físico**: o que está na prateleira (sofre também furto e quebra sem registro).

A venda depende do dia da semana e do ciclo do salário (começo do mês vende mais). A loja repõe olhando a prateleira. Uma vez por mês cada categoria passa por inventário rotativo, que conta o físico e lança a diferença no sistema, exatamente como no varejo real.

## Regras do radar

Janela de 90 dias até o último dia com movimento.

| Regra | Lógica (resumo) |
|---|---|
| **Código duplicado** | Na mesma loja e categoria: um produto com compra e **zero venda** + outro com venda e **sobra de inventário**, com descrição parecida (`pg_trgm`). Valor = quantidade que se anula no inventário × custo. |
| **Estoque parado** | Saldo positivo, sem venda **e** sem compra há 60 dias ou mais. Valor = saldo × custo atual. |
| **Perda oculta** | Quebra líquida de inventário ÷ custo vendido, por loja × categoria, ≥ 2× a média das **outras** lojas na mesma categoria. |
| **Avaria por fornecedor** | Avaria ÷ compra do fornecedor ≥ 1,8× a dos outros fornecedores da categoria. |
| **Avaria por loja** | Avaria ÷ custo vendido da loja ≥ 1,8× a das outras lojas na categoria. |

Todas as regras comparam cada caso com **os outros** (leave-one-out), para um caso extremo não puxar a própria média para cima. Cada regra também exige um valor mínimo de R$ 1 mil acima do padrão, para não gerar alerta de centavos.

## Como rodar

Requisitos: Python 3.10+, NumPy, pandas e PostgreSQL 14+ (com a extensão `pg_trgm`, que já vem no pacote *contrib*).

```bash
pip install -r requirements.txt
./executar.sh                 # gera, carrega, roda o radar e valida
```

Ou passo a passo:

```bash
python gerador/gerar_dados.py --seed 42
createdb radar_perdas
psql -d radar_perdas -f sql/01_schema.sql
psql -d radar_perdas -f sql/02_carga.sql      # rodar da raiz do projeto
psql -d radar_perdas -f sql/03_views_base.sql
psql -d radar_perdas -f sql/10_radar.sql
psql -d radar_perdas -c "SELECT radar.atualizar();"
python validacao/validar_radar.py
```

Consultar os achados:

```sql
SELECT tipo, loja_id, produto_id, valor, detalhe
FROM radar.ocorrencias
ORDER BY valor DESC;
```

## Estrutura

```
gerador/gerar_dados.py     simulação e geração dos CSVs
sql/01_schema.sql          modelo estrela (schemas dw e radar)
sql/02_carga.sql           carga dos CSVs e calendário
sql/03_views_base.sql      movimento com sinal, saldo atual, resumo 90 dias, custo atual
sql/10_radar.sql           regras de detecção + função radar.atualizar()
validacao/validar_radar.py precisão e cobertura contra o gabarito (pandas)
executar.sh                roda tudo
```

## Próximos passos

- [ ] Painel no Power BI: visão geral de perdas, lista de ocorrências e histórico do produto
- [ ] Orquestração diária (n8n ou cron) com alerta das ocorrências novas
- [ ] Correção dos valores pela inflação com a API do Banco Central (IPCA alimentos)
- [ ] Regra de previsão de vencimento (estoque × venda/dia × vida útil)

## Tecnologias

Python · pandas · NumPy · PostgreSQL · SQL (CTEs, window, `FILTER`, `pg_trgm`, PL/pgSQL) · modelagem dimensional · Git
