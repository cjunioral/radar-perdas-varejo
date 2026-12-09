#!/usr/bin/env bash
# Roda o projeto inteiro: gera os dados, cria o banco, carrega, roda o radar e valida.
# Uso:  ./executar.sh            (banco radar_perdas, seed 42)
#       DB=meubanco SEED=7 ./executar.sh
set -euo pipefail
cd "$(dirname "$0")"

DB="${DB:-radar_perdas}"
SEED="${SEED:-42}"

echo "1/5 Gerando dados fictícios (seed $SEED)..."
python gerador/gerar_dados.py --seed "$SEED"

echo "2/5 Criando o banco $DB (se não existir) e o modelo..."
psql -X -q -d postgres -tc "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1 \
  || createdb "$DB"
psql -X -q -d "$DB" -v ON_ERROR_STOP=1 -f sql/01_schema.sql

echo "3/5 Carregando os CSVs..."
psql -X -q -d "$DB" -v ON_ERROR_STOP=1 -f sql/02_carga.sql
psql -X -q -d "$DB" -v ON_ERROR_STOP=1 -f sql/03_views_base.sql

echo "4/5 Rodando o radar..."
psql -X -q -d "$DB" -v ON_ERROR_STOP=1 -f sql/10_radar.sql
psql -X -d "$DB" -c "SELECT radar.atualizar() AS ocorrencias_gravadas;"

echo "5/5 Validando contra o gabarito..."
python validacao/validar_radar.py --db "$DB"
