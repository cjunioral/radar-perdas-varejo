"""
Gerador de dados fictícios - Radar de Perdas no Varejo
=====================================================

Simula uma rede fictícia de supermercados (8 lojas, ~150 produtos, jan-nov/2026)
dia a dia, controlando dois estoques por produto e loja:

  * estoque do SISTEMA - o que o ERP enxerga (movido por compras, vendas,
    avarias registradas e ajustes de inventário);
  * estoque FÍSICO     - o que realmente está na prateleira (sofre também
    perdas não registradas, como furto e quebra).

Os inventários rotativos mensais contam o físico e lançam a diferença no
sistema, exatamente como acontece no varejo real.

Problemas plantados de propósito (gravados em dados/gabarito_anomalias.csv):
  1. codigo_duplicado  - o mesmo item físico tem dois códigos: a compra entra
                         num código e a venda sai no outro. Cada inventário gera
                         perda num código e sobra no outro.
  2. estoque_parado    - produto que parou de vender numa loja e ficou parado.
  3. perda_oculta      - loja com furto/quebra não registrada acima do normal
                         numa categoria (aparece como quebra de inventário).
  4. fornecedor_avaria - fornecedor cujos produtos têm avaria bem acima da média.
  5. loja_avaria       - loja com avaria bem acima da média numa categoria.

Uso:
    python gerador/gerar_dados.py              # gera em ./dados
    python gerador/gerar_dados.py --saida pasta --seed 7
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Parâmetros gerais
# ---------------------------------------------------------------------------
DATA_INICIO = date(2026, 1, 1)
DATA_FIM = date(2026, 11, 30)
INFLACAO_MENSAL = 0.004  # reajuste médio de custo por mês

# Operações de estoque (códigos fictícios, no estilo dos CGOs de um ERP)
OPERACOES = [
    # id, código, descrição, tipo (E/S), grupo
    (1, 55, "COMPRA PARA COMERCIALIZACAO", "E", "COMPRA"),
    (2, 800, "VENDA PDV (CUPOM FISCAL)", "S", "VENDA"),
    (3, 202, "DEVOLUCAO DE VENDA", "E", "DEVOLUCAO"),
    (4, 552, "PERDA OU QUEBRA - AVARIA", "S", "AVARIA"),
    (5, 401, "INVENTARIO - ENTRADA (SOBRA)", "E", "INVENTARIO"),
    (6, 501, "INVENTARIO - SAIDA (FALTA)", "S", "INVENTARIO"),
]
OP = {grupo_tipo: op_id for op_id, _c, _d, tipo, grupo in OPERACOES for grupo_tipo in [(grupo, tipo)]}

LOJAS = [
    # id, nome, bairro, porte (fator de venda)
    (1, "Loja 01 - Centro", "Centro", 1.45),
    (2, "Loja 02 - Jardim das Flores", "Jardim das Flores", 1.10),
    (3, "Loja 03 - Vila Nova", "Vila Nova", 0.95),
    (4, "Loja 04 - Parque Industrial", "Parque Industrial", 0.70),
    (5, "Loja 05 - Beira Rio", "Beira Rio", 1.20),
    (6, "Loja 06 - Alto da Serra", "Alto da Serra", 0.80),
    (7, "Loja 07 - Bela Vista", "Bela Vista", 1.00),
    (8, "Loja 08 - Santa Luzia", "Santa Luzia", 0.65),
]


@dataclass
class Categoria:
    id: int
    nome: str
    pereciveis: bool
    vida_util_dias: int
    demanda: tuple[float, float]  # faixa de unidades/dia numa loja de porte 1
    preco: tuple[float, float]    # faixa de preço de venda
    avaria_prob: float            # probabilidade diária de lançar avaria
    perda_oculta_prob: float      # prob. diária de perder 1 un sem registro
    itens: list[str] = field(default_factory=list)


CATEGORIAS = [
    Categoria(1, "HORTIFRUTI", True, 5, (12, 60), (2.5, 12), 0.30, 0.10, [
        "TOMATE KG", "BANANA PRATA KG", "BATATA INGLESA KG", "CEBOLA KG",
        "CENOURA KG", "ALFACE CRESPA UN", "COENTRO MACO UN", "CEBOLINHA MACO UN",
        "LARANJA PERA KG", "MACA GALA KG", "MAMAO FORMOSA KG", "LIMAO TAHITI KG",
        "PIMENTAO VERDE KG", "ALHO KG", "ABACAXI PEROLA UN", "ALFACE AMERICANA UN"]),
    Categoria(2, "ACOUGUE", True, 3, (5, 30), (18, 55), 0.22, 0.05, [
        "CARNE BOV ACEM KG", "CARNE BOV PATINHO KG", "CARNE BOV ALCATRA KG",
        "CARNE MOIDA KG", "FRANGO INTEIRO KG", "COXA E SOBRECOXA KG",
        "FILE DE PEITO FRANGO KG", "LINGUICA TOSCANA KG", "BISTECA SUINA KG",
        "COSTELA BOV KG", "FIGADO BOV KG", "CARNE DE SOL KG"]),
    Categoria(3, "FRIOS E LATICINIOS", True, 20, (5, 25), (4, 45), 0.10, 0.05, [
        "QUEIJO MUSSARELA KG", "PRESUNTO COZIDO KG", "MORTADELA KG",
        "IOGURTE NATURAL 170G", "MANTEIGA 200G", "REQUEIJAO 200G",
        "QUEIJO COALHO KG", "LEITE FERMENTADO 6UN", "MARGARINA 500G",
        "BEBIDA LACTEA 1L", "QUEIJO PRATO KG", "PEITO DE PERU KG"]),
    Categoria(4, "PADARIA", True, 2, (20, 80), (1, 18), 0.35, 0.08, [
        "PAO FRANCES KG", "PAO DE FORMA 500G", "BOLO DE MILHO UN",
        "PAO DE LEITE UN", "ROSCA DOCE UN", "PAO DE QUEIJO KG",
        "BOLO DE CHOCOLATE UN", "BISCOITO AMANTEIGADO KG", "PAO INTEGRAL UN",
        "SONHO UN"]),
    Categoria(5, "MERCEARIA", False, 180, (3, 25), (2, 30), 0.03, 0.02, [
        "ARROZ BRANCO T1 5KG", "FEIJAO CARIOCA 1KG", "ACUCAR CRISTAL 1KG",
        "CAFE TORRADO 250G", "OLEO DE SOJA 900ML", "MACARRAO ESPAGUETE 500G",
        "FARINHA DE MANDIOCA 1KG", "LEITE UHT INTEGRAL 1L", "FLOCAO DE MILHO 500G",
        "SAL REFINADO 1KG", "MOLHO DE TOMATE 340G", "BISCOITO CREAM CRACKER 400G",
        "ACHOCOLATADO 400G", "SARDINHA LATA 125G", "MILHO VERDE LATA 200G",
        "AZEITE EXTRA VIRGEM 500ML"]),
    Categoria(6, "BEBIDAS", False, 365, (3, 30), (2.5, 40), 0.03, 0.02, [
        "REFRIGERANTE COLA 2L", "REFRIGERANTE GUARANA 2L", "AGUA MINERAL 500ML",
        "SUCO DE UVA 1L", "CERVEJA PILSEN LATA 350ML", "CERVEJA PILSEN 600ML",
        "ENERGETICO 250ML", "AGUA DE COCO 1L", "VINHO TINTO SECO 750ML",
        "WHISKY 8 ANOS 1L", "VODKA 1L", "CHA GELADO 1,5L"]),
    Categoria(7, "LIMPEZA", False, 720, (2, 14), (2, 35), 0.02, 0.01, [
        "DETERGENTE LIQUIDO 500ML", "SABAO EM PO 1KG", "AGUA SANITARIA 1L",
        "DESINFETANTE 2L", "AMACIANTE 2L", "ESPONJA MULTIUSO 3UN",
        "LIMPADOR MULTIUSO 500ML", "SACO DE LIXO 50L 10UN", "PAPEL TOALHA 2UN",
        "LAVA ROUPAS LIQUIDO 3L"]),
    Categoria(8, "PERFUMARIA", False, 720, (1, 9), (3, 60), 0.02, 0.02, [
        "SABONETE 85G", "SHAMPOO 350ML", "CONDICIONADOR 350ML",
        "CREME DENTAL 90G", "DESODORANTE AEROSOL 150ML", "PAPEL HIGIENICO 12UN",
        "ABSORVENTE 8UN", "FRALDA INFANTIL G 30UN", "APARELHO DE BARBEAR 2UN",
        "PROTETOR SOLAR FPS50 200ML", "ESCOVA DENTAL UN", "HIDRATANTE CORPORAL 400ML"]),
    Categoria(9, "BAZAR", False, 1000, (0.3, 3), (5, 90), 0.01, 0.01, [
        "PILHA AA 4UN", "LAMPADA LED 9W", "FITA ADESIVA UN", "VELA BRANCA 8UN",
        "COPO DESCARTAVEL 100UN", "PANO DE CHAO UN", "ISQUEIRO UN",
        "FOSFORO 10CX", "TOALHA DE ROSTO UN", "PANELA ALUMINIO 20CM"]),
    Categoria(10, "PET", False, 360, (0.5, 6), (6, 120), 0.02, 0.01, [
        "RACAO CAES ADULTO 1KG", "RACAO GATOS 1KG", "AREIA SANITARIA 4KG",
        "PETISCO CAES 65G", "SACHE GATOS 85G", "RACAO CAES 10KG",
        "SHAMPOO PET 500ML", "OSSINHO CAES UN"]),
]

# Códigos duplicados: (item vendido no caixa, segundo código que recebe a compra)
PARES_DUPLICADOS = [
    ("COENTRO MACO UN", "COENTRO UN"),
    ("ALFACE AMERICANA UN", "ALFACE AMERICANA UNID"),
    ("PAO DE QUEIJO KG", "PAO DE QUEIJO GRANEL KG"),
    ("QUEIJO COALHO KG", "QUEIJO COALHO PECA KG"),
]


# ---------------------------------------------------------------------------
# Construção dos cadastros
# ---------------------------------------------------------------------------
def montar_cadastros(rng: np.random.Generator):
    fornecedores = []
    nomes_forn = [
        "Hortifruti Vale Verde", "Frutas do Sertao", "Frigorifico Boa Carne",
        "Avicola Campo Bom", "Laticinios Serra Azul", "Panificadora Trigo Bom",
        "Distribuidora Alfa", "Atacado Nordeste", "Bebidas Litoral",
        "Cervejaria Aurora", "Higiene Total", "Limpa Mais Distribuidora",
        "Bazar Utilidades", "Pet Nutri", "Cerealista Estrela",
    ]
    for i, n in enumerate(nomes_forn, start=1):
        fornecedores.append({"fornecedor_id": i, "nome": n})

    # fornecedores por categoria (o primeiro de cada lista é o principal)
    forn_por_cat = {
        1: [1, 2], 2: [3, 4], 3: [5, 7], 4: [6], 5: [15, 7, 8],
        6: [9, 10, 8], 7: [12, 7], 8: [11, 8], 9: [13], 10: [14],
    }

    produtos = []
    pid = 1001
    nome_para_id = {}
    for cat in CATEGORIAS:
        for nome in cat.itens:
            preco = round(float(rng.uniform(*cat.preco)), 2)
            markup = float(rng.uniform(1.30, 1.60))
            custo = round(preco / markup, 4)
            forn = int(rng.choice(forn_por_cat[cat.id]))
            produtos.append({
                "produto_id": pid, "descricao": nome, "categoria_id": cat.id,
                "fornecedor_id": forn, "custo_base": custo, "preco_base": preco,
                "vida_util_dias": cat.vida_util_dias, "ativo": "S",
            })
            nome_para_id[nome] = pid
            pid += 1

    # segundo código dos pares duplicados (mesmo produto, outro cadastro)
    pid_dup = 9001
    duplicados = {}
    for vendido, recebe in PARES_DUPLICADOS:
        base = next(p for p in produtos if p["descricao"] == vendido)
        produtos.append({**base, "produto_id": pid_dup, "descricao": recebe})
        duplicados[base["produto_id"]] = pid_dup
        nome_para_id[recebe] = pid_dup
        pid_dup += 1

    return fornecedores, produtos, duplicados


# ---------------------------------------------------------------------------
# Simulação
# ---------------------------------------------------------------------------
def fator_dia(d: date) -> float:
    semana = [0.85, 0.80, 0.90, 0.95, 1.10, 1.35, 1.05][d.weekday()]  # seg..dom
    # começo do mês (salário) vende mais, fim de mês vende menos
    mes = 1.15 if d.day <= 7 else (0.88 if d.day >= 24 else 1.0)
    dezembro_like = 1.10 if d.month == 11 and d.day >= 20 else 1.0
    return semana * mes * dezembro_like


def gerar(saida: Path, seed: int = 42) -> None:
    rng = np.random.default_rng(seed)
    saida.mkdir(parents=True, exist_ok=True)

    fornecedores, produtos, duplicados = montar_cadastros(rng)
    cat_por_id = {c.id: c for c in CATEGORIAS}
    prod_por_id = {p["produto_id"]: p for p in produtos}
    dias = [DATA_INICIO + timedelta(n) for n in range((DATA_FIM - DATA_INICIO).days + 1)]

    # --- Anomalias plantadas -------------------------------------------------
    gabarito = []
    lojas_ids = [l[0] for l in LOJAS]

    # 1) códigos duplicados: cada par acontece em 3 lojas sorteadas
    dup_lojas = {}
    for vendido_id, recebe_id in duplicados.items():
        lojas = sorted(rng.choice(lojas_ids, size=3, replace=False).tolist())
        dup_lojas[vendido_id] = set(lojas)
        for l in lojas:
            gabarito.append({"tipo": "codigo_duplicado", "loja_id": l,
                             "produto_id": recebe_id, "produto_relacionado_id": vendido_id,
                             "categoria_id": prod_por_id[vendido_id]["categoria_id"],
                             "fornecedor_id": "",
                             "detalhe": "compra entra no codigo %d e venda sai no %d" % (recebe_id, vendido_id)})

    # 2) estoque parado: 14 pares loja x produto não perecível param de vender
    nao_pereciveis = [p["produto_id"] for p in produtos
                      if not cat_por_id[p["categoria_id"]].pereciveis and p["produto_id"] < 9000]
    parados = {}
    while len(parados) < 14:
        l = int(rng.choice(lojas_ids)); p = int(rng.choice(nao_pereciveis))
        if (l, p) in parados:
            continue
        parou_em = DATA_INICIO + timedelta(int(rng.integers(30, 150)))
        parados[(l, p)] = parou_em
        gabarito.append({"tipo": "estoque_parado", "loja_id": l, "produto_id": p,
                         "produto_relacionado_id": "", "categoria_id": prod_por_id[p]["categoria_id"],
                         "fornecedor_id": "", "detalhe": "sem venda desde %s" % parou_em.isoformat()})

    # 3) perda oculta alta: loja 5 em PERFUMARIA e loja 2 em BEBIDAS
    perda_oculta = {(5, 8): 0.30, (2, 6): 0.25}
    for (l, c), prob in perda_oculta.items():
        gabarito.append({"tipo": "perda_oculta", "loja_id": l, "produto_id": "",
                         "produto_relacionado_id": "", "categoria_id": c, "fornecedor_id": "",
                         "detalhe": "furto/quebra nao registrada (prob. diaria %.2f)" % prob})

    # 4) fornecedor com avaria alta: Frutas do Sertao (id 2)
    forn_avaria = {2: 3.0}
    gabarito.append({"tipo": "fornecedor_avaria", "loja_id": "", "produto_id": "",
                     "produto_relacionado_id": "", "categoria_id": 1, "fornecedor_id": 2,
                     "detalhe": "avaria 3x a media da categoria"})

    # 5) loja com avaria alta: loja 6 em PADARIA
    loja_avaria = {(6, 4): 2.5}
    gabarito.append({"tipo": "loja_avaria", "loja_id": 6, "produto_id": "",
                     "produto_relacionado_id": "", "categoria_id": 4, "fornecedor_id": "",
                     "detalhe": "avaria 2,5x a media da categoria"})

    # --- Simulação dia a dia -------------------------------------------------
    movimentos = []
    saldos_iniciais = []
    mov_id = 0

    def custo_no_dia(p, d):
        meses = (d.year - DATA_INICIO.year) * 12 + d.month - DATA_INICIO.month
        return round(p["custo_base"] * (1 + INFLACAO_MENSAL) ** meses, 4)

    def preco_no_dia(p, d):
        meses = (d.year - DATA_INICIO.year) * 12 + d.month - DATA_INICIO.month
        return round(p["preco_base"] * (1 + INFLACAO_MENSAL) ** meses, 2)

    def lancar(d, loja, prod_id, grupo, tipo, qtd, forn=""):
        nonlocal mov_id
        if qtd <= 0:
            return
        mov_id += 1
        p = prod_por_id[prod_id]
        custo = custo_no_dia(p, d)
        preco = preco_no_dia(p, d) if grupo == "VENDA" else ""
        movimentos.append((mov_id, d.isoformat(), loja, prod_id, OP[(grupo, tipo)], int(qtd),
                           custo, round(custo * qtd, 2),
                           round(preco * qtd, 2) if preco != "" else "", forn))

    for loja_id, _nome, _bairro, porte in LOJAS:
        for p in produtos:
            pid = p["produto_id"]
            if pid >= 9000:
                continue  # o segundo código é simulado junto com o código vendido
            cat = cat_por_id[p["categoria_id"]]
            lam_base = float(rng.uniform(*cat.demanda)) * porte
            lead = 1 if cat.pereciveis else int(rng.integers(2, 5))
            cobertura = 2 if cat.pereciveis else int(rng.integers(10, 21))
            emb = 1 if cat.pereciveis else int(rng.choice([1, 6, 12]))

            dup_id = duplicados.get(pid) if loja_id in dup_lojas.get(pid, set()) else None
            parou_em = parados.get((loja_id, pid))

            fisico = math.ceil(lam_base * (cobertura + lead))
            if parou_em:
                fisico = max(fisico, int(rng.integers(30, 80)))
            sist_vendido = fisico      # sistema do código vendido
            sist_recebe = 0            # sistema do segundo código (se houver)
            saldos_iniciais.append((loja_id, pid, sist_vendido))
            if dup_id:
                saldos_iniciais.append((loja_id, dup_id, 0))

            pedidos = []  # (dia de chegada, quantidade)
            prob_avaria = cat.avaria_prob * forn_avaria.get(p["fornecedor_id"], 1.0) \
                * loja_avaria.get((loja_id, cat.id), 1.0)
            prob_oculta = perda_oculta.get((loja_id, cat.id), cat.perda_oculta_prob)
            dia_inventario = 3 + (cat.id * 3 + loja_id * 2) % 24

            for d in dias:
                # 1. chegada de compras
                chegou = sum(q for dc, q in pedidos if dc == d)
                pedidos = [(dc, q) for dc, q in pedidos if dc != d]
                if chegou:
                    fisico += chegou
                    if dup_id:
                        sist_recebe += chegou
                        lancar(d, loja_id, dup_id, "COMPRA", "E", chegou, p["fornecedor_id"])
                    else:
                        sist_vendido += chegou
                        lancar(d, loja_id, pid, "COMPRA", "E", chegou, p["fornecedor_id"])

                # 2. vendas (limitadas ao físico)
                lam = 0.0 if (parou_em and d >= parou_em) else lam_base * fator_dia(d)
                venda = min(int(rng.poisson(lam)), fisico) if lam > 0 else 0
                if venda:
                    fisico -= venda
                    sist_vendido -= venda
                    lancar(d, loja_id, pid, "VENDA", "S", venda)
                    if rng.random() < 0.01:  # devolução eventual
                        fisico += 1; sist_vendido += 1
                        lancar(d, loja_id, pid, "DEVOLUCAO", "E", 1)

                # 3. avaria registrada
                if fisico > 0 and rng.random() < prob_avaria:
                    q = min(fisico, 1 + int(rng.poisson(max(lam_base * 0.06, 0.3))))
                    fisico -= q
                    sist_vendido -= q  # a avaria é lançada no código que a loja conhece
                    lancar(d, loja_id, pid, "AVARIA", "S", q)

                # 4. perda oculta (furto, quebra, erro) - não gera lançamento
                if fisico > 0 and rng.random() < prob_oculta:
                    q = min(fisico, 1 + int(rng.poisson(max(lam_base * 0.03, 0.2))))
                    fisico -= q

                # 5. inventário rotativo mensal da categoria
                if d.day == dia_inventario:
                    # todo o físico é contado no código vendido (é o que está na etiqueta)
                    dif_vendido = fisico - sist_vendido
                    if dif_vendido > 0:
                        lancar(d, loja_id, pid, "INVENTARIO", "E", dif_vendido)
                    elif dif_vendido < 0:
                        lancar(d, loja_id, pid, "INVENTARIO", "S", -dif_vendido)
                    sist_vendido = fisico
                    if dup_id and sist_recebe != 0:
                        if sist_recebe > 0:
                            lancar(d, loja_id, dup_id, "INVENTARIO", "S", sist_recebe)
                        else:
                            lancar(d, loja_id, dup_id, "INVENTARIO", "E", -sist_recebe)
                        sist_recebe = 0

                # 6. reposição: a loja pede olhando a prateleira (físico)
                pendente = sum(q for _dc, q in pedidos)
                if not parou_em or d < parou_em:
                    alvo = lam_base * (cobertura + lead)
                    if fisico + pendente < lam_base * (lead + 1):
                        q = max(emb, math.ceil((alvo - fisico - pendente) / emb) * emb)
                        pedidos.append((d + timedelta(lead), int(q)))

    # --- Montagem dos DataFrames e gravação ----------------------------------
    df_lojas = pd.DataFrame(LOJAS, columns=["loja_id", "nome", "bairro", "porte"])

    df_categorias = pd.DataFrame(
        [(c.id, c.nome, "S" if c.pereciveis else "N", c.vida_util_dias) for c in CATEGORIAS],
        columns=["categoria_id", "nome", "perecivel", "vida_util_dias"])

    df_fornecedores = pd.DataFrame(fornecedores)[["fornecedor_id", "nome"]]

    df_produtos = pd.DataFrame(produtos)[[
        "produto_id", "descricao", "categoria_id", "fornecedor_id",
        "custo_base", "preco_base", "vida_util_dias", "ativo"]]

    df_operacoes = pd.DataFrame(OPERACOES, columns=["operacao_id", "codigo", "descricao", "tipo", "grupo"])

    df_saldo = pd.DataFrame(saldos_iniciais, columns=["loja_id", "produto_id", "quantidade"])

    df_mov = pd.DataFrame(movimentos, columns=[
        "movimento_id", "data", "loja_id", "produto_id", "operacao_id", "quantidade",
        "custo_unitario", "valor_custo", "valor_venda", "fornecedor_id"])
    # campos vazios ("") viram nulos; fornecedor fica inteiro mesmo com nulos
    df_mov["valor_venda"] = pd.to_numeric(df_mov["valor_venda"].replace("", pd.NA))
    df_mov["fornecedor_id"] = pd.to_numeric(df_mov["fornecedor_id"].replace("", pd.NA)).astype("Int64")

    df_gabarito = pd.DataFrame(gabarito)[[
        "tipo", "loja_id", "produto_id", "produto_relacionado_id",
        "categoria_id", "fornecedor_id", "detalhe"]]
    for col in ["loja_id", "produto_id", "produto_relacionado_id", "categoria_id", "fornecedor_id"]:
        df_gabarito[col] = pd.to_numeric(df_gabarito[col].replace("", pd.NA)).astype("Int64")

    arquivos = {
        "lojas.csv": df_lojas,
        "categorias.csv": df_categorias,
        "fornecedores.csv": df_fornecedores,
        "produtos.csv": df_produtos,
        "operacoes.csv": df_operacoes,
        "saldo_inicial.csv": df_saldo,
        "movimentos_estoque.csv": df_mov,
        "gabarito_anomalias.csv": df_gabarito,
    }
    for nome, df in arquivos.items():
        df.to_csv(saida / nome, index=False, encoding="utf-8", na_rep="", lineterminator="\r\n")

    # --- Resumo ------------------------------------------------------------
    resumo = (df_mov.merge(df_operacoes[["operacao_id", "grupo"]], on="operacao_id")
                    .groupby("grupo")
                    .agg(movimentos=("movimento_id", "count"), valor_custo=("valor_custo", "sum")))
    print(f"Dados gerados em {saida.resolve()}")
    print(f"  lojas: {len(df_lojas)} | produtos: {len(df_produtos)} | fornecedores: {len(df_fornecedores)}")
    print(f"  movimentos: {len(df_mov):,} | anomalias plantadas: {len(df_gabarito)}".replace(",", "."))
    print(f"  venda total: R$ {df_mov['valor_venda'].sum():,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    print(resumo.round(2).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Gera os dados fictícios do Radar de Perdas")
    ap.add_argument("--saida", default=str(Path(__file__).resolve().parent.parent / "dados"))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    gerar(Path(args.saida), args.seed)
