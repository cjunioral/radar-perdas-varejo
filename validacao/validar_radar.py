"""
Compara o que o radar encontrou (radar.ocorrencias) com o gabarito das
anomalias plantadas pelo gerador (dw.gabarito_anomalias).

Mostra, por tipo de problema:
  * plantados  - quantos casos o gerador escondeu nos dados
  * achados    - quantos o radar apontou
  * acertos    - quantos achados batem com o gabarito
  * precisão   - acertos / achados   (quanto do que o radar aponta é real)
  * cobertura  - acertos / plantados (quanto do que existe o radar encontra)

Uso (a partir da raiz do projeto):
    python validacao/validar_radar.py            # banco radar_perdas
    python validacao/validar_radar.py --db outro
"""

import argparse
import csv
import io
import subprocess

# chave que identifica um caso em cada tipo
CHAVES = {
    "codigo_duplicado":  ("loja_id", "produto_id", "produto_relacionado_id"),
    "estoque_parado":    ("loja_id", "produto_id"),
    "perda_oculta":      ("loja_id", "categoria_id"),
    "fornecedor_avaria": ("fornecedor_id", "categoria_id"),
    "loja_avaria":       ("loja_id", "categoria_id"),
}


def consultar(db: str, sql: str) -> list[dict]:
    saida = subprocess.run(
        ["psql", "-X", "-q", "-d", db, "--csv", "-c", sql],
        check=True, capture_output=True, text=True,
    ).stdout
    return list(csv.DictReader(io.StringIO(saida)))


def chave(linha: dict, tipo: str) -> tuple:
    return tuple(linha[c] or "" for c in CHAVES[tipo])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="radar_perdas")
    db = ap.parse_args().db

    gabarito = consultar(db, "SELECT * FROM dw.gabarito_anomalias")
    achados = consultar(db, """
        SELECT * FROM radar.ocorrencias
        WHERE data_ref = (SELECT MAX(data_ref) FROM radar.ocorrencias)""")

    print(f"{'tipo':<20}{'plantados':>10}{'achados':>9}{'acertos':>9}{'precisão':>10}{'cobertura':>11}")
    tot_p = tot_a = tot_ok = 0
    for tipo in CHAVES:
        plantados = {chave(g, tipo) for g in gabarito if g["tipo"] == tipo}
        encontrados = {chave(a, tipo) for a in achados if a["tipo"] == tipo}
        ok = plantados & encontrados
        prec = len(ok) / len(encontrados) if encontrados else 0
        cob = len(ok) / len(plantados) if plantados else 0
        print(f"{tipo:<20}{len(plantados):>10}{len(encontrados):>9}{len(ok):>9}{prec:>10.0%}{cob:>11.0%}")
        for k in sorted(encontrados - plantados):
            print(f"{'':<4}falso alarme: {dict(zip(CHAVES[tipo], k))}")
        for k in sorted(plantados - encontrados):
            print(f"{'':<4}não encontrado: {dict(zip(CHAVES[tipo], k))}")
        tot_p += len(plantados); tot_a += len(encontrados); tot_ok += len(ok)

    print("-" * 69)
    print(f"{'TOTAL':<20}{tot_p:>10}{tot_a:>9}{tot_ok:>9}"
          f"{(tot_ok / tot_a if tot_a else 0):>10.0%}{(tot_ok / tot_p if tot_p else 0):>11.0%}")


if __name__ == "__main__":
    main()
