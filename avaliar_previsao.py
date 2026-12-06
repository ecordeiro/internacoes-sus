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
        candidatos = grade_classica(True)
    else:
        candidatos = grade_classica(False)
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


def prever_prophet(serie: pd.Series, passos: int, mensal: bool, ajuste: dict | None = None) -> np.ndarray:
    from prophet import Prophet

    ajuste = ajuste or {}
    crescimento = ajuste.get("growth", "linear")
    valores = serie.to_numpy(dtype=float)
    em_log = ajuste.get("escala") == "log"
    if em_log:
        if np.any(valores <= 0):
            raise ValueError("A escala log pede uma série positiva")
        valores = np.log(valores)
    quadro = pd.DataFrame({"ds": serie.index, "y": valores})
    if crescimento == "logistic":
        topo = float(quadro["y"].max())
        piso = float(quadro["y"].min())
        limite = topo * float(ajuste.get("cap_mult", 1.2))
        if limite <= topo:
            limite = topo + 1.0
        chao = piso * float(ajuste.get("floor_frac", 0.0))
        if chao >= piso:
            chao = piso - 1.0
        quadro["cap"] = limite
        quadro["floor"] = chao
    modelo = Prophet(
        growth=crescimento,
        yearly_seasonality=bool(mensal and ajuste.get("yearly_seasonality", True)),
        weekly_seasonality=False,
        daily_seasonality=False,
        uncertainty_samples=0,
        changepoint_prior_scale=float(ajuste.get("changepoint_prior_scale", 0.05)),
        seasonality_prior_scale=float(ajuste.get("seasonality_prior_scale", 10.0)),
        seasonality_mode=ajuste.get("seasonality_mode", "additive"),
        n_changepoints=int(ajuste.get("n_changepoints", 25)),
        changepoint_range=float(ajuste.get("changepoint_range", 0.8)),
    )
    modelo.fit(quadro)
    futuro = modelo.make_future_dataframe(periods=passos, freq="MS" if mensal else "YS", include_history=False)
    if crescimento == "logistic":
        futuro["cap"] = float(quadro["cap"].iloc[0])
        futuro["floor"] = float(quadro["floor"].iloc[0])
    previsto = modelo.predict(futuro)["yhat"].to_numpy(dtype=float)
    if em_log:
        previsto = np.exp(previsto)
    phi = ajuste.get("phi")
    if phi is not None and float(phi) < 0.999 and len(previsto) > 1:
        passo = float(previsto[1] - previsto[0])
        nivel = float(serie.iloc[-1])
        horizontes = np.arange(1, len(previsto) + 1)
        amortecido = float(phi)
        previsto = nivel + passo * (1 - amortecido**horizontes) / (1 - amortecido)
    return np.clip(previsto, 0, None)


def inteiros(valores) -> list[int]:
    return [int(round(float(item))) for item in valores]


def erro_medio(previsto, real) -> int:
    return int(round(float(np.mean(np.abs(np.asarray(previsto, dtype=float) - np.asarray(real, dtype=float))))))


def raiz_erro(previsto, real) -> int:
    diferenca = np.asarray(previsto, dtype=float) - np.asarray(real, dtype=float)
    if diferenca.size == 0 or not np.all(np.isfinite(diferenca)):
        raise ValueError("RMSE sem previsão finita")
    return int(round(float(np.sqrt(np.mean(np.square(diferenca))))))


def melhor_de(erros: dict[str, int]) -> str:
    return min(erros, key=lambda nome: (erros[nome], PRIORIDADE.index(nome)))


def grade_classica(sazonal: bool) -> list[tuple]:
    if sazonal:
        return [((p, 1, q), (P, 1, Q, 12)) for p in (0, 1) for q in (0, 1) for P in (0, 1) for Q in (0, 1)]
    return [((p, d, q), (0, 0, 0, 0)) for p in (0, 1, 2) for d in (0, 1) for q in (0, 1, 2)]


PADRAO_LSTM = {"hidden": 64, "lr": 0.001, "epocas": 80}
PADRAO_TFT = {"hidden": 32, "lr": 0.001, "epocas": 25, "dropout": 0.1}


def rede_igual(ajuste: dict | None, padrao: dict) -> bool:
    if not ajuste:
        return True
    for chave, valor in padrao.items():
        atual = ajuste.get(chave, valor)
        if isinstance(valor, float):
            if abs(float(atual) - valor) > 1e-12:
                return False
        elif atual != valor:
            return False
    return True


def sufixo_rede(ajuste: dict | None, padrao: dict) -> str:
    if rede_igual(ajuste, padrao):
        return ""
    partes = [f"{chave}{ajuste[chave]}" for chave in sorted(ajuste)]
    return "_" + "_".join(partes).replace(".", "p")


def carregar_otimizacao() -> dict:
    caminho = Path("dados/otimizacao.json")
    if not caminho.exists():
        return {}
    return json.loads(caminho.read_text(encoding="utf-8"))


def ordem_salva(bloco: dict | None) -> tuple | None:
    if not bloco or "ordem" not in bloco:
        return None
    return tuple(bloco["ordem"]), tuple(bloco["sazonal"])


def nome_ordem(ordem: tuple, sazonal_ordem: tuple, sazonal: bool) -> str:
    base = f"({ordem[0]}, {ordem[1]}, {ordem[2]})"
    if not sazonal:
        return f"ARIMA{base}"
    return f"SARIMA{base}({sazonal_ordem[0]}, {sazonal_ordem[1]}, {sazonal_ordem[2]}, 12)"


def _ler_rede(caminho: Path) -> pd.DataFrame:
    quadro = pd.read_parquet(caminho)
    quadro.index = pd.to_datetime(quadro.index)
    return quadro


def neural_mensal(treino: pd.DataFrame, corte: str, inicio: str, nome: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    from modelos_serie import estender, prever_lstm, prever_tft

    salvo = carregar_otimizacao().get(nome) or {}
    ajuste_lstm = salvo.get("lstm")
    ajuste_tft = salvo.get("tft")
    destino_lstm = CACHE / f"previsao_{nome}_lstm{sufixo_rede(ajuste_lstm, PADRAO_LSTM)}.parquet"
    destino_tft = CACHE / f"previsao_{nome}_tft{sufixo_rede(ajuste_tft, PADRAO_TFT)}.parquet"
    if destino_tft.exists() and destino_lstm.exists():
        print(f"{nome}: reusando o teste neural", flush=True)
        return _ler_rede(destino_tft), _ler_rede(destino_lstm)
    painel, futuro = estender(treino, inicio)
    CACHE.mkdir(exist_ok=True)
    if destino_lstm.exists():
        lstm = _ler_rede(destino_lstm)
    else:
        print(f"{nome}: treinando LSTM sem o último ano {ajuste_lstm or PADRAO_LSTM}", flush=True)
        lstm = prever_lstm(painel, futuro, corte, ajuste=ajuste_lstm)
        lstm.to_parquet(destino_lstm)
    if destino_tft.exists():
        tft = _ler_rede(destino_tft)
    else:
        print(f"{nome}: treinando TFT sem o último ano {ajuste_tft or PADRAO_TFT}", flush=True)
        tft = prever_tft(painel, futuro, corte, ajuste=ajuste_tft)
        tft.to_parquet(destino_tft)
    return tft, lstm


def neural_anual(treino: pd.DataFrame, nome: str, ajuste_lstm: dict | None = None, ajuste_tft: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    import baixo_peso as bp

    destino_lstm = CACHE / f"{nome}_lstm{sufixo_rede(ajuste_lstm, PADRAO_LSTM)}.parquet"
    destino_tft = CACHE / f"{nome}_tft{sufixo_rede(ajuste_tft, PADRAO_TFT)}.parquet"
    if destino_tft.exists() and destino_lstm.exists():
        print(f"{nome}: reusando o teste neural", flush=True)
        return _ler_rede(destino_tft), _ler_rede(destino_lstm)
    antigo = (bp.CORTE, bp.INICIO_FUTURO, bp.HORIZONTE)
    bp.CORTE = "2021-01-01"
    bp.INICIO_FUTURO = "2022-01-01"
    bp.HORIZONTE = 3
    try:
        print(f"{nome}: treinando LSTM e TFT sem 2022 a 2024", flush=True)
        painel, futuro = bp.estender(treino)
        if destino_lstm.exists():
            lstm = _ler_rede(destino_lstm)
        else:
            print(f"{nome}: treinando LSTM {ajuste_lstm or PADRAO_LSTM}", flush=True)
            lstm = bp.prever_lstm(painel, futuro, ajuste_lstm)
            CACHE.mkdir(exist_ok=True)
            lstm.to_parquet(destino_lstm)
        if destino_tft.exists():
            tft = _ler_rede(destino_tft)
        else:
            print(f"{nome}: treinando TFT {ajuste_tft or PADRAO_TFT}", flush=True)
            tft = bp.prever_tft(painel, futuro, ajuste_tft)
            CACHE.mkdir(exist_ok=True)
            tft.to_parquet(destino_tft)
    finally:
        bp.CORTE, bp.INICIO_FUTURO, bp.HORIZONTE = antigo
    return tft, lstm


def avaliar_mensal(caminho: Path, nome: str, passos_fora: int = 12) -> None:
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    quadro = painel_mensal(dados["estados"], dados["meses"])
    treino = quadro.iloc[:-passos_fora]
    real = quadro.iloc[-passos_fora:]
    brasil = treino.sum(axis=1)
    salvo = carregar_otimizacao().get(nome)
    escolhida = ordem_salva(salvo)
    if escolhida:
        ordem, sazonal_ordem = escolhida
        print(f"{nome}: usando a ordem já otimizada {nome_ordem(ordem, sazonal_ordem, True)}", flush=True)
    else:
        ordem, sazonal_ordem = escolher_ordem(brasil, sazonal=True)
        print(f"{nome}: {nome_ordem(ordem, sazonal_ordem, True)}", flush=True)
    ajuste = (salvo or {}).get("prophet")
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
            prophet = prever_prophet(serie, passos_fora, mensal=True, ajuste=ajuste)
        except Exception as exc:
            print(f"{nome} {sigla} Prophet do teste falhou: {exc}", flush=True)
            prophet = anterior
        pares = {
            "ano_anterior": anterior,
            "sarima": classico,
            "prophet": prophet,
            "lstm": lstm_teste[sigla].iloc[:passos_fora],
            "tft": tft_teste[sigla].iloc[:passos_fora],
        }
        erros = {nome: erro_medio(previsto, observado) for nome, previsto in pares.items()}
        rmses = {nome: raiz_erro(previsto, observado) for nome, previsto in pares.items()}
        try:
            futuro_classico = prever_sarima(quadro[sigla], 12, ordem, sazonal_ordem)
        except Exception as exc:
            print(f"{nome} {sigla} SARIMA futuro falhou: {exc}", flush=True)
            futuro_classico = quadro[sigla].iloc[-12:].to_numpy()
        try:
            futuro_prophet = prever_prophet(quadro[sigla], 12, mensal=True, ajuste=ajuste)
        except Exception as exc:
            print(f"{nome} {sigla} Prophet futuro falhou: {exc}", flush=True)
            futuro_prophet = quadro[sigla].iloc[-12:].to_numpy()
        estado["sarima"] = inteiros(futuro_classico)
        estado["prophet"] = inteiros(futuro_prophet)
        estado["erro"] = erros
        estado["rmse"] = rmses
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
        salvo = carregar_otimizacao().get("baixo_peso", {}).get(quebra)
        escolhida = ordem_salva(salvo)
        if escolhida:
            ordem, sazonal_ordem = escolhida
            print(f"baixo peso {quebra}: usando a ordem já otimizada {nome_ordem(ordem, sazonal_ordem, False)}", flush=True)
        else:
            ordem, sazonal_ordem = escolher_ordem(treino["BR"], sazonal=False)
            print(f"baixo peso {quebra}: {nome_ordem(ordem, sazonal_ordem, False)}", flush=True)
        ajuste = (salvo or {}).get("prophet")
        tft_teste, lstm_teste = neural_anual(treino, f"baixo_{quebra}", (salvo or {}).get("lstm"), (salvo or {}).get("tft"))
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
                prophet = prever_prophet(treino[sigla], 3, mensal=False, ajuste=ajuste)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} Prophet do teste falhou: {exc}", flush=True)
                prophet = anterior
            pares = {
                "ano_anterior": anterior,
                "sarima": classico,
                "prophet": prophet,
                "lstm": lstm_teste[sigla].iloc[:3],
                "tft": tft_teste[sigla].iloc[:3],
            }
            erros = {nome: erro_medio(previsto, observado) for nome, previsto in pares.items()}
            rmses = {nome: raiz_erro(previsto, observado) for nome, previsto in pares.items()}
            try:
                futuro_classico = prever_sarima(quadro[sigla], 10, ordem, sazonal_ordem)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} ARIMA futuro falhou: {exc}", flush=True)
                futuro_classico = np.full(10, float(quadro[sigla].iloc[-1]))
            try:
                futuro_prophet = prever_prophet(quadro[sigla], 10, mensal=False, ajuste=ajuste)
            except Exception as exc:
                print(f"baixo {quebra} {sigla} Prophet futuro falhou: {exc}", flush=True)
                futuro_prophet = np.full(10, float(quadro[sigla].iloc[-1]))
            estado["sarima"] = inteiros(futuro_classico)
            estado["prophet"] = inteiros(futuro_prophet)
            estado["erro"] = erros
            estado["rmse"] = rmses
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
