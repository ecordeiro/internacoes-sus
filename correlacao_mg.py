"""Correlação cruzada das séries do SUS em Minas Gerais.

A série usada é o desvio contra o mesmo mês do ano anterior.
Atraso positivo: a primeira série antecipa a segunda.
A leitura principal tira março de 2020 a dezembro de 2022.
"""

import json
from pathlib import Path

import pandas as pd

from quebras import CACHE

MESES = pd.date_range("2008-07-01", "2026-07-01", freq="MS")
CHOQUE_INICIO = pd.Timestamp("2020-03-01")
CHOQUE_FIM = pd.Timestamp("2022-12-01")
LAGS = range(-6, 7)
PARES = [
    ("Respiratório", "J189 pneumonia", "Com UTI"),
    ("Respiratório", "J189 pneumonia", "Óbito"),
    ("Respiratório", "J159 pneumonia bacteriana", "Com UTI"),
    ("Respiratório", "J159 pneumonia bacteriana", "Óbito"),
    ("Septicemia", "A419 septicemia", "Óbito"),
    ("Coração", "I500 insuficiência cardíaca", "I509 insuficiência cardíaca"),
    ("Coração", "I500 insuficiência cardíaca", "I200 angina instável"),
    ("Coração", "I500 insuficiência cardíaca", "I219 infarto"),
    ("Coração", "I509 insuficiência cardíaca", "I200 angina instável"),
    ("Coração", "I509 insuficiência cardíaca", "I219 infarto"),
    ("Coração", "I200 angina instável", "I219 infarto"),
    ("Caráter", "Urgência", "Eletiva"),
    ("Parto", "O800 parto normal", "O829 cesariana"),
    ("Parto", "O809 parto normal", "O829 cesariana"),
]


def series_mg() -> dict[str, pd.Series]:
    quadro = pd.read_parquet("dados/quebras.parquet")
    quadro["mes"] = pd.to_datetime(quadro["mes"])
    mineiro = quadro.loc[quadro["uf"].eq("MG")]
    saida = {}
    for grupo, fatia in mineiro.groupby("grupo"):
        serie = fatia.groupby("mes")["internacoes"].sum()
        saida[str(grupo)] = serie.reindex(MESES, fill_value=0).astype(float)
    return saida


def desvio_anual(serie: pd.Series) -> pd.Series:
    return serie - serie.shift(12)


def correlacao(esquerda: pd.Series, direita: pd.Series, atraso: int, sem_choque: bool) -> tuple[float, int]:
    base_esq = esquerda.mask(choque(esquerda.index)) if sem_choque else esquerda
    base_dir = direita.mask(choque(direita.index)) if sem_choque else direita
    par = pd.DataFrame({"esquerda": base_esq, "direita": base_dir.shift(-atraso)}).dropna()
    if len(par) < 24 or par["esquerda"].std() == 0 or par["direita"].std() == 0:
        return float("nan"), int(len(par))
    return float(par["esquerda"].corr(par["direita"])), int(len(par))


def choque(indice: pd.DatetimeIndex) -> pd.Series:
    return pd.Series((indice >= CHOQUE_INICIO) & (indice <= CHOQUE_FIM), index=indice)


def autocorr(serie: pd.Series, sem_choque: bool) -> float:
    valor, _ = correlacao(serie, serie, 1, sem_choque)
    return valor


def sobreposicao() -> dict[str, int]:
    arquivos = sorted(Path(CACHE).glob("RDMG*.parquet"))
    totais = {chave: 0 for chave in ("j189", "j189_uti", "j189_obito", "j159", "j159_uti", "j159_obito", "a419", "a419_obito")}
    for caminho in arquivos:
        bruto = pd.read_parquet(caminho, columns=["IDENT", "DT_INTER", "DIAG_PRINC", "MORTE", "UTI_MES_TO"])
        ident = bruto["IDENT"].astype(str).str.strip().str.lstrip("0")
        base = bruto.loc[ident.eq("1")].copy()
        mes = base["DT_INTER"].astype(str).str.slice(0, 6)
        base = base.loc[mes.between("200807", "202607")]
        if base.empty:
            continue
        codigo = base["DIAG_PRINC"].astype(str).str.strip().str.upper().str.replace(r"\.0$", "", regex=True)
        uti = pd.to_numeric(base["UTI_MES_TO"], errors="coerce").fillna(0).gt(0)
        obito = base["MORTE"].astype(str).str.strip().eq("1")
        for sigla, chave in (("J189", "j189"), ("J159", "j159"), ("A419", "a419")):
            marca = codigo.eq(sigla)
            totais[chave] += int(marca.sum())
            if chave != "a419":
                totais[f"{chave}_uti"] += int((marca & uti).sum())
            totais[f"{chave}_obito"] += int((marca & obito).sum())
    return totais


def main() -> None:
    bruto = series_mg()
    desvios = {nome: desvio_anual(serie) for nome, serie in bruto.items()}
    pares = []
    for familia, esquerda, direita in PARES:
        dx = desvios[esquerda]
        dy = desvios[direita]
        estavel = {str(k): round(correlacao(dx, dy, k, True)[0], 3) for k in LAGS}
        cheio = {str(k): round(correlacao(dx, dy, k, False)[0], 3) for k in LAGS}
        _, n_estavel = correlacao(dx, dy, 0, True)
        _, n_cheio = correlacao(dx, dy, 0, False)
        nivel, _ = correlacao(bruto[esquerda], bruto[direita], 0, False)
        curto = {k: estavel[str(k)] for k in range(-2, 3)}
        pico = max(curto, key=lambda k: abs(curto[k]))
        pares.append({
            "familia": familia,
            "esquerda": esquerda,
            "direita": direita,
            "media_esquerda": round(float(bruto[esquerda].mean()), 1),
            "media_direita": round(float(bruto[direita].mean()), 1),
            "n_estavel": n_estavel,
            "n_cheio": n_cheio,
            "r_nivel": round(nivel, 3),
            "estavel": estavel,
            "cheio": cheio,
            "pico_curto": pico,
            "r_pico": curto[pico],
        })
    acf = {
        nome: round(autocorr(desvios[nome], True), 3)
        for nome in sorted({lado for _, esq, dire in PARES for lado in (esq, dire)})
    }
    resultado = {"pares": pares, "acf1": acf, "sobreposicao": sobreposicao()}
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
