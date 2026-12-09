"""
Compara o que o radar encontrou (radar.ocorrencias) com o gabarito das
anomalias plantadas pelo gerador (dw.gabarito_anomalias).

Mostra, por tipo de problema:
  * plantados  - quantos casos o gerador escondeu nos dados
  * achados    - quantos o radar apontou
  * acertos    - quantos achados batem com o gabarito
  * precisao   - acertos / achados   (quanto do que o radar aponta é real)
  * cobertura  - acertos / plantados (quanto do que existe o radar encontra)

Uso (a partir da raiz do projeto):
    python validacao/validar_radar.py            # banco radar_perdas
    python validacao/validar_radar.py --db outro
"""

import argparse
import io
import subprocess

import pandas as pd

# colunas que identificam um caso em cada tipo
CHAVES = {
    "codigo_duplicado":  ["loja_id", "produto_id", "produto_relacionado_id"],
    "estoque_parado":    ["loja_id", "produto_id"],
    "perda_oculta":      ["loja_id", "categoria_id"],
    "fornecedor_avaria": ["fornecedor_id", "categoria_id"],
    "loja_avaria":       ["loja_id", "categoria_id"],
}
COLUNAS_ID = ["loja_id", "produto_id", "produto_relacionado_id", "categoria_id", "fornecedor_id"]


def consultar(db: str, sql: str) -> pd.DataFrame:
    """Roda a consulta no psql e devolve um DataFrame (ids como inteiro com nulo)."""
    saida = subprocess.run(
        ["psql", "-X", "-q", "-d", db, "--csv", "-c", sql],
        check=True, capture_output=True, text=True,
    ).stdout
    df = pd.read_csv(io.StringIO(saida))
    for col in COLUNAS_ID:
        if col in df.columns:
            df[col] = df[col].astype("Int64")
    return df


def comparar(gabarito: pd.DataFrame, achados: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devolve o placar por tipo e a lista de divergências (falsos alarmes e não encontrados)."""
    placar, divergencias = [], []
    for tipo, chave in CHAVES.items():
        g = gabarito.loc[gabarito["tipo"] == tipo, chave].drop_duplicates()
        a = achados.loc[achados["tipo"] == tipo, chave].drop_duplicates()
        cruz = g.merge(a, on=chave, how="outer", indicator=True)
        acertos = int((cruz["_merge"] == "both").sum())
        placar.append({
            "tipo": tipo,
            "plantados": len(g),
            "achados": len(a),
            "acertos": acertos,
            "precisao": acertos / len(a) if len(a) else 0.0,
            "cobertura": acertos / len(g) if len(g) else 0.0,
        })
        fora = cruz[cruz["_merge"] != "both"].copy()
        if not fora.empty:
            fora["situacao"] = fora["_merge"].map({"left_only": "não encontrado",
                                                   "right_only": "falso alarme"})
            fora.insert(0, "tipo", tipo)
            divergencias.append(fora.drop(columns="_merge"))

    placar = pd.DataFrame(placar)
    total = placar[["plantados", "achados", "acertos"]].sum()
    placar.loc[len(placar)] = {
        "tipo": "TOTAL", **total.to_dict(),
        "precisao": total["acertos"] / total["achados"] if total["achados"] else 0.0,
        "cobertura": total["acertos"] / total["plantados"] if total["plantados"] else 0.0,
    }
    div = pd.concat(divergencias, ignore_index=True) if divergencias else pd.DataFrame()
    return placar, div


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="radar_perdas")
    db = ap.parse_args().db

    gabarito = consultar(db, "SELECT * FROM dw.gabarito_anomalias")
    achados = consultar(db, """
        SELECT * FROM radar.ocorrencias
        WHERE data_ref = (SELECT MAX(data_ref) FROM radar.ocorrencias)""")

    placar, div = comparar(gabarito, achados)

    exibir = placar.copy()
    exibir["precisao"] = exibir["precisao"].map("{:.0%}".format)
    exibir["cobertura"] = exibir["cobertura"].map("{:.0%}".format)
    print(exibir.to_string(index=False))

    if not div.empty:
        print("\nDivergências:")
        print(div.to_string(index=False))

    print(f"\nValor total apontado pelo radar: R$ {achados['valor'].sum():,.2f}"
          .replace(",", "X").replace(".", ",").replace("X", "."))


if __name__ == "__main__":
    main()
