"""Erro fora da amostra, mais a previsão SARIMA e Prophet.

No mensal, os últimos 12 meses ficam de fora do treino. No anual, os
últimos 3 anos. A ordem do modelo clássico é escolhida na série do
Brasil, só nesse treino, e repetida nos estados. O gráfico usa o ajuste
feito com a série inteira. O erro não entra nesse ajuste.
"""

import json
import logging
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX

from modelos_serie import prever

logging.getLogger("prophet").setLevel(logging.ERROR)
logging.getLogger("cmdstanpy").setLevel(logging.ERROR)
warnings.filterwarnings("ignore")

CACHE = Path("dados/erro")
PRIORIDADE = ["ano_anterior", "sarima", "prophet", "lstm", "tft"]


def painel_mensal(estados: list[dict], meses: list[str]) -> pd.DataFrame:
    indice = pd.to_datetime([f"{mes}-01" for mes in meses])
    quadro = pd.DataFrame({item["sigla"]: item["observado"] for item in estados}, index=indice, dtype=float)
    return quadro.sort_index()


def painel_anual(estados: list[dict], anos: list[int]) -> pd.DataFrame:
    indice = pd.to_datetime([f"{ano}-01-01" for ano in anos])
    return pd.DataFrame({item["sigla"]: item["observado"] for item in estados}, index=indice, dtype=float)


def escolher_ordem(serie: pd.Series, sazonal: bool) -> tuple:
    melhor = None
    melhor_aic = np.inf
    if sazonal:
        candidatos = [((p, 1, q), (P, 1, Q, 12)) for p in (0, 1) for q in (0, 1) for P in (0, 1) for Q in (0, 1)]
    else:
        candidatos = [((p, d, q), (0, 0, 0, 0)) for p in (0, 1, 2) for d in (0, 1) for q in (0, 1, 2)]
    for ordem, sazonal_ordem in candidatos:
        try:
            ajuste = SARIMAX(
                serie,
                order=ordem,
                seasonal_order=sazonal_ordem,
                enforce_stationarity=False,
                enforce_invertibility=False,
            ).fit(disp=False, maxiter=50)
        except Exception:
            continue
        if np.isfinite(ajuste.aic) and ajuste.aic < melhor_aic:
            melhor_aic = float(ajuste.aic)
            melhor = (ordem, sazonal_ordem)
    if melhor is None:
        raise RuntimeError("Nenhuma ordem clássica convergiu na série do Brasil")
    return melhor


def prever_sarima(serie: pd.Series, passos: int, ordem: tuple, sazonal_ordem: tuple) -> np.ndarray:
    ajuste = SARIMAX(
        serie,
        order=ordem,
        seasonal_order=sazonal_ordem,
        enforce_stationarity=False,
        enforce_invertibility=False,
    ).fit(disp=False, maxiter=100)
    return np.clip(np.asarray(ajuste.forecast(passos), dtype=float), 0, None)


def prever_prophet(serie: pd.Series, passos: int, mensal: bool) -> np.ndarray:
    from prophet import Prophet

    quadro = pd.DataFrame({"ds": serie.index, "y": serie.to_numpy(dtype=float)})
    modelo = Prophet(
        yearly_seasonality=mensal,
        weekly_seasonality=False,
        daily_seasonality=False,
        uncertainty_samples=0,
    )
    modelo.fit(quadro)
    futuro = modelo.make_future_dataframe(periods=passos, freq="MS" if mensal else "YS", include_history=False)
    previsto = modelo.predict(futuro)["yhat"].to_numpy(dtype=float)
    return np.clip(previsto, 0, None)


def inteiros(valores) -> list[int]:
    return [int(round(float(item))) for item in valores]


def erro_medio(previsto, real) -> int:
    return int(round(float(np.mean(np.abs(np.asarray(previsto, dtype=float) - np.asarray(real, dtype=float))))))


def melhor_de(erros: dict[str, int]) -> str:
    return min(erros, key=lambda nome: (erros[nome], PRIORIDADE.index(nome)))


def nome_ordem(ordem: tuple, sazonal_ordem: tuple, sazonal: bool) -> str:
    base = f"({ordem[0]}, {ordem[1]}, {ordem[2]})"
    if not sazonal:
        return f"ARIMA{base}"
    return f"SARIMA{base}({sazonal_ordem[0]}, {sazonal_ordem[1]}, {sazonal_ordem[2]}, 12)"


def neural_mensal(treino: pd.DataFrame, corte: str, inicio: str, nome: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    destino_tft = CACHE / f"previsao_{nome}_tft.parquet"
    destino_lstm = CACHE / f"previsao_{nome}_lstm.parquet"
    if destino_tft.exists() and destino_lstm.exists():
        tft = pd.read_parquet(destino_tft)
        lstm = pd.read_parquet(destino_lstm)
        tft.index = pd.to_datetime(tft.index)
        lstm.index = pd.to_datetime(lstm.index)
        print(f"{nome}: reusando o teste neural", flush=True)
        return tft, lstm
    print(f"{nome}: treinando LSTM e TFT sem o último ano", flush=True)
    tft, lstm = prever(treino, CACHE, nome, corte=corte, inicio_futuro=inicio)
    return tft, lstm


def neural_anual(treino: pd.DataFrame, nome: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    import baixo_peso as bp

    destino_tft = CACHE / f"{nome}_tft.parquet"
    destino_lstm = CACHE / f"{nome}_lstm.parquet"
    if destino_tft.exists() and destino_lstm.exists():
        tft = pd.read_parquet(destino_tft)
        lstm = pd.read_parquet(destino_lstm)
        tft.index = pd.to_datetime(tft.index)
        lstm.index = pd.to_datetime(lstm.index)
        print(f"{nome}: reusando o teste neural", flush=True)
        return tft, lstm
    antigo = (bp.CORTE, bp.INICIO_FUTURO, bp.HORIZONTE)
    bp.CORTE = "2021-01-01"
    bp.INICIO_FUTURO = "2022-01-01"
    bp.HORIZONTE = 3
    try:
        print(f"{nome}: treinando LSTM e TFT sem 2022 a 2024", flush=True)
        painel, futuro = bp.estender(treino)
        lstm = bp.prever_lstm(painel, futuro)
        tft = bp.prever_tft(painel, futuro)
    finally:
        bp.CORTE, bp.INICIO_FUTURO, bp.HORIZONTE = antigo
    CACHE.mkdir(exist_ok=True)
    tft.to_parquet(destino_tft)
    lstm.to_parquet(destino_lstm)
    return tft, lstm


def avaliar_mensal(caminho: Path, nome: str, passos_fora: int = 12) -> None:
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    quadro = painel_mensal(dados["estados"], dados["meses"])
    treino = quadro.iloc[:-passos_fora]
    real = quadro.iloc[-passos_fora:]
    brasil = treino.sum(axis=1)
    ordem, sazonal_ordem = escolher_ordem(brasil, sazonal=True)
    print(f"{nome}: {nome_ordem(ordem, sazonal_ordem, True)}", flush=True)
    corte = treino.index[-1].strftime("%Y-%m-%d")
    inicio = real.index[0].strftime("%Y-%m-%d")
    tft_teste, lstm_teste = neural_mensal(treino, corte, inicio, nome)
    for estado in dados["estados"]:
        sigla = estado["sigla"]
        serie = treino[sigla]
        observado = real[sigla].to_numpy()
        anterior = treino[sigla].iloc[-12:].to_numpy()
        try:
            classico = prever_sarima(serie, passos_fora, ordem, sazonal_ordem)
        except Exception as exc:
            print(f"{nome} {sigla} SARIMA do teste falhou: {exc}", flush=True)
            classico = anterior
        try:
            prophet = prever_prophet(serie, passos_fora, mensal=True)
        except Exception as exc:
            print(f"{nome} {sigla} Prophet do teste falhou: {exc}", flush=True)
            prophet = anterior
        erros = {
            "ano_anterior": erro_medio(anterior, observado),
            "sarima": erro_medio(classico, observado),
            "prophet": erro_medio(prophet, observado),
            "lstm": erro_medio(lstm_teste[sigla].iloc[:passos_fora], observado),
            "tft": erro_medio(tft_teste[sigla].iloc[:passos_fora], observado),
        }
        try:
            futuro_classico = prever_sarima(quadro[sigla], 12, ordem, sazonal_ordem)
        except Exception as exc:
            print(f"{nome} {sigla} SARIMA futuro falhou: {exc}", flush=True)
            futuro_classico = quadro[sigla].iloc[-12:].to_numpy()
        try:
            futuro_prophet = prever_prophet(quadro[sigla], 12, mensal=True)
        except Exception as exc:
            print(f"{nome} {sigla} Prophet futuro falhou: {exc}", flush=True)
            futuro_prophet = quadro[sigla].iloc[-12:].to_numpy()
        estado["sarima"] = inteiros(futuro_classico)
        estado["prophet"] = inteiros(futuro_prophet)
        estado["erro"] = erros
        estado["melhor"] = melhor_de(erros)
        print(f"{nome} {sigla} melhor {estado['melhor']} erro {erros[estado['melhor']]}", flush=True)
    dados["avaliacao"] = {
        "de": dados["meses"][-passos_fora],
        "ate": dados["meses"][-1],
        "ordem": nome_ordem(ordem, sazonal_ordem, True),
        "unidade": "internações por mês",
    }
    caminho.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def avaliar_anual() -> None:
    caminho = Path("docs/dados/baixo_peso.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["avaliacao"] = {}
    for quebra, estados in dados["quebras"].items():
        quadro = painel_anual(estados, dados["anos"])
        treino = quadro.iloc[:-3]
        real = quadro.iloc[-3:]
        ordem, sazonal_ordem = escolher_ordem(treino["BR"], sazonal=False)
        print(f"baixo peso {quebra}: {nome_ordem(ordem, sazonal_ordem, False)}", flush=True)
        tft_teste, lstm_teste = neural_anual(treino, f"baixo_{quebra}")
        for estado in estados:
            sigla = estado["sigla"]
            observado = real[sigla].to_numpy()
            anterior = np.full(3, float(treino[sigla].iloc[-1]))
            try:
                classico = prever_sarima(treino[sigla], 3, ordem, sazonal_ordem)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} ARIMA do teste falhou: {exc}", flush=True)
                classico = anterior
            try:
                prophet = prever_prophet(treino[sigla], 3, mensal=False)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} Prophet do teste falhou: {exc}", flush=True)
                prophet = anterior
            erros = {
                "ano_anterior": erro_medio(anterior, observado),
                "sarima": erro_medio(classico, observado),
                "prophet": erro_medio(prophet, observado),
                "lstm": erro_medio(lstm_teste[sigla].iloc[:3], observado),
                "tft": erro_medio(tft_teste[sigla].iloc[:3], observado),
            }
            try:
                futuro_classico = prever_sarima(quadro[sigla], 10, ordem, sazonal_ordem)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} ARIMA futuro falhou: {exc}", flush=True)
                futuro_classico = np.full(10, float(quadro[sigla].iloc[-1]))
            try:
                futuro_prophet = prever_prophet(quadro[sigla], 10, mensal=False)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} Prophet futuro falhou: {exc}", flush=True)
                futuro_prophet = np.full(10, float(quadro[sigla].iloc[-1]))
            estado["sarima"] = inteiros(futuro_classico)
            estado["prophet"] = inteiros(futuro_prophet)
            estado["erro"] = erros
            estado["melhor"] = melhor_de(erros)
            print(f"baixo {quebra} {sigla} melhor {estado['melhor']} erro {erros[estado['melhor']]}", flush=True)
        dados["avaliacao"][quebra] = {
            "de": 2022,
            "ate": 2024,
            "ordem": nome_ordem(ordem, sazonal_ordem, False),
            "unidade": "nascidos vivos por ano",
        }
    caminho.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    CACHE.mkdir(exist_ok=True)
    avaliar_mensal(Path("docs/dados/previsao.json"), "sus")
    avaliar_mensal(Path("docs/dados/ans.json"), "ans")
    avaliar_anual()


if __name__ == "__main__":
    main()
