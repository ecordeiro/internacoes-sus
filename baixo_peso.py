"""Nascidos vivos com baixo peso, RIPSA FRP.7.02, e a previsão de dez anos.

A série é a contagem anual, de 2000 a 2024, somando os municípios do
estado. O LSTM parte do último ano e aprende a correção. O TFT usa o
histórico de 5 anos e o número do ano. Com 25 anos e horizonte de 10,
a memória cabe em 5.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from lightning.pytorch import Trainer
from pytorch_forecasting import TemporalFusionTransformer, TimeSeriesDataSet
from pytorch_forecasting.data import GroupNormalizer
from pytorch_forecasting.metrics import QuantileLoss

from datasus import UFS
from modelos_serie import LSTMInternacoes, treinar_lstm
from publicar_pagina import NOMES

ORIGEM = Path("dados/RIPSA_-_Propor_o_de_nascidos_vivos_com_baixo_peso_ao_nascer_por_idade_gestacional_no_momento_do_parto_FRP.7.02.csv")
AGREGADO = Path("dados/baixo_peso_uf.parquet")
MODELOS = Path("dados/baixo_peso")
SAIDA = Path("docs/dados/baixo_peso.json")
JANELA = 5
HORIZONTE = 10
SEMENTE = 42
CORTE = "2024-01-01"
INICIO_FUTURO = "2025-01-01"
COLUNAS = {
    "numerador_numero_nv_baixo_peso": "num_total",
    "numerador_numero_nv_baixo_peso_pre_termo": "num_pre",
    "numerador_numero_nv_baixo_peso_a_termo": "num_termo",
    "numerador_numero_nv_baixo_peso_pos_termo": "num_pos",
    "denominador_numero_nv_pre_termo": "den_pre",
    "denominador_numero_nv_a_termo": "den_termo",
    "denominador_numero_nv_pos_termo": "den_pos",
    "demoninador_numero_de_nascidos_vivos": "den_total",
}
QUEBRAS = {
    "total": "num_total",
    "pre_termo": "num_pre",
    "a_termo": "num_termo",
    "pos_termo": "num_pos",
}


class EscalaSerie:
    def __init__(self, base: pd.DataFrame):
        self.media = base.mean()
        self.desvio = base.std().clip(lower=1e-6)

    def aplicar(self, valores: pd.DataFrame) -> pd.DataFrame:
        return (valores - self.media) / self.desvio

    def desfazer(self, serie: str, valores: np.ndarray) -> np.ndarray:
        return valores * float(self.desvio[serie]) + float(self.media[serie])


def agregar(reusar: bool = True) -> pd.DataFrame:
    if reusar and AGREGADO.exists():
        return pd.read_parquet(AGREGADO)
    if not ORIGEM.exists():
        raise FileNotFoundError(ORIGEM)
    partes = []
    nomes = list(COLUNAS)
    for pedaco in pd.read_csv(ORIGEM, usecols=nomes + ["ANO", "SIGLAUF"], chunksize=400_000):
        pedaco = pedaco.rename(columns=COLUNAS)
        partes.append(pedaco.groupby(["ANO", "SIGLAUF"], as_index=False)[list(COLUNAS.values())].sum())
    quadro = pd.concat(partes, ignore_index=True)
    quadro = quadro.groupby(["ANO", "SIGLAUF"], as_index=False)[list(COLUNAS.values())].sum()
    AGREGADO.parent.mkdir(exist_ok=True)
    quadro.to_parquet(AGREGADO, index=False)
    return quadro


def contagem(quadro: pd.DataFrame, coluna: str) -> pd.DataFrame:
    anos = pd.date_range("2000-01-01", "2024-01-01", freq="YS")
    brasil = quadro.groupby("ANO")[coluna].sum().sort_index()
    estados = {"BR": pd.Series(brasil.to_numpy(dtype=float), index=anos)}
    for uf in UFS:
        fatia = quadro.loc[quadro["SIGLAUF"].eq(uf)].sort_values("ANO")
        if len(fatia) != len(anos):
            raise ValueError(f"{uf} não tem os 25 anos em {coluna}")
        estados[uf] = pd.Series(fatia[coluna].to_numpy(dtype=float), index=anos)
    return pd.DataFrame(estados)


def estender(fechada: pd.DataFrame) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    futuro = pd.date_range(INICIO_FUTURO, periods=HORIZONTE, freq="YS")
    ultimo = fechada.iloc[[-1]].to_numpy()
    lugar = pd.DataFrame(np.repeat(ultimo, HORIZONTE, axis=0), index=futuro, columns=fechada.columns)
    return pd.concat([fechada, lugar]), futuro


def eixo_ano(indice: pd.DatetimeIndex) -> np.ndarray:
    ano = (indice.year.to_numpy().astype(np.float32) - 2012.0) / 22.0
    return np.column_stack([ano, np.zeros_like(ano)])


def montar_janelas(escalado: pd.DataFrame, t_inicial: int, t_final: int):
    cal = eixo_ano(escalado.index)
    matriz = escalado.to_numpy(dtype=np.float32)
    passados, futuros, saidas, series = [], [], [], []
    for coluna, serie in enumerate(escalado.columns):
        valores = matriz[:, coluna]
        for t in range(t_inicial, t_final + 1):
            quantidade = valores[t - JANELA : t][:, None]
            passados.append(np.hstack([quantidade, cal[t - JANELA : t]]))
            meses = np.arange(t, t + HORIZONTE)
            ancora = np.full((HORIZONTE, 1), valores[t - 1], dtype=np.float32)
            futuros.append(np.hstack([ancora, cal[meses]]))
            saidas.append(valores[meses])
            series.append(serie)
    return (
        torch.tensor(np.stack(passados), dtype=torch.float32),
        torch.tensor(np.stack(futuros), dtype=torch.float32),
        torch.tensor(np.stack(saidas), dtype=torch.float32),
        series,
    )


def prever_lstm(painel: pd.DataFrame, futuro: pd.DatetimeIndex, ajuste: dict | None = None) -> pd.DataFrame:
    ajuste = ajuste or {}
    torch.manual_seed(SEMENTE)
    treino = painel.loc[:CORTE]
    escala = EscalaSerie(treino)
    escalado = escala.aplicar(painel)
    inicio = len(treino)
    passado, futuro_x, y, _ = montar_janelas(escalado, JANELA, inicio - HORIZONTE)
    modelo = treinar_lstm(
        passado,
        futuro_x,
        y,
        epocas=int(ajuste.get("epocas", 80)),
        lr=float(ajuste.get("lr", 1e-3)),
        hidden=int(ajuste.get("hidden", 64)),
    )
    p_teste, f_teste, _, series = montar_janelas(escalado, inicio, inicio)
    with torch.no_grad():
        previsto = modelo(p_teste, f_teste).numpy()
    quadro = pd.DataFrame(index=futuro, columns=list(painel.columns), dtype=float)
    for i, serie in enumerate(series):
        quadro[serie] = np.clip(escala.desfazer(serie, previsto[i]), 0, None)
    return quadro


def prever_tft(painel: pd.DataFrame, futuro: pd.DatetimeIndex, ajuste: dict | None = None) -> pd.DataFrame:
    ajuste = ajuste or {}
    torch.manual_seed(SEMENTE)
    hidden = int(ajuste.get("hidden", 32))
    continuo = int(ajuste.get("hidden_continuous", min(16, hidden)))
    longo = painel.copy()
    longo.columns.name = "serie"
    longo = longo.stack().rename("valor").reset_index()
    longo.columns = ["ano", "serie", "valor"]
    longo = longo.sort_values(["serie", "ano"])
    longo["ano_num"] = longo["ano"].dt.year.astype(float)
    longo["time_idx"] = longo.groupby("serie").cumcount()
    corte_idx = int(longo.loc[longo["ano"] == pd.Timestamp(CORTE), "time_idx"].iloc[0])
    treino = TimeSeriesDataSet(
        longo[longo.time_idx <= corte_idx],
        time_idx="time_idx",
        target="valor",
        group_ids=["serie"],
        max_encoder_length=JANELA,
        min_encoder_length=JANELA,
        max_prediction_length=HORIZONTE,
        min_prediction_length=HORIZONTE,
        time_varying_known_reals=["ano_num"],
        time_varying_unknown_reals=["valor"],
        target_normalizer=GroupNormalizer(groups=["serie"]),
        add_relative_time_idx=True,
        add_target_scales=True,
        add_encoder_length=True,
        randomize_length=False,
    )
    teste = TimeSeriesDataSet.from_dataset(treino, longo, predict=True, stop_randomization=True)
    modelo = TemporalFusionTransformer.from_dataset(
        treino,
        learning_rate=float(ajuste.get("lr", 1e-3)),
        hidden_size=hidden,
        attention_head_size=1,
        dropout=float(ajuste.get("dropout", 0.1)),
        hidden_continuous_size=continuo,
        loss=QuantileLoss(),
    )
    Trainer(
        max_epochs=int(ajuste.get("epocas", 25)),
        accelerator="cpu",
        gradient_clip_val=0.1,
        enable_model_summary=False,
        logger=False,
        enable_checkpointing=False,
        enable_progress_bar=True,
        num_sanity_val_steps=0,
    ).fit(modelo, train_dataloaders=treino.to_dataloader(train=True, batch_size=64, num_workers=0))
    saida = modelo.predict(
        teste.to_dataloader(train=False, batch_size=64, num_workers=0),
        mode="prediction",
        return_index=True,
        trainer_kwargs={"logger": False, "enable_progress_bar": False},
    )
    valores = saida.output.detach().numpy()
    quadro = pd.DataFrame(index=futuro, columns=list(painel.columns), dtype=float)
    for i, serie in enumerate(saida.index["serie"]):
        quadro[serie] = np.clip(valores[i], 0, None)
    return quadro


def lista(valores: pd.Series) -> list[int]:
    return [int(round(float(item))) for item in valores.to_numpy()]


def gravar(quadro: pd.DataFrame, paineis: dict[str, tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]]) -> None:
    ordem = ["BR", *UFS]
    nomes = {"BR": "Brasil", **NOMES}
    quebras = {}
    for nome, (observado, tft, lstm) in paineis.items():
        estados = []
        for sigla in ordem:
            repetido = np.full(HORIZONTE, float(observado[sigla].iloc[-1]))
            estados.append({
                "sigla": sigla,
                "nome": nomes[sigla],
                "observado": lista(observado[sigla]),
                "tft": lista(tft[sigla]),
                "lstm": lista(lstm[sigla]),
                "ancora": [int(round(float(item))) for item in repetido],
            })
            print(
                f"{nome} {sigla} 2024 {observado[sigla].iloc[-1]:.0f}  "
                f"TFT 2034 {tft[sigla].iloc[-1]:.0f}  LSTM 2034 {lstm[sigla].iloc[-1]:.0f}",
                flush=True,
            )
        quebras[nome] = estados
    payload = {
        "anos": [int(ano.year) for ano in observado.index],
        "horizonte": [int(ano.year) for ano in tft.index],
        "quebras": quebras,
    }
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Página: {SAIDA} ({SAIDA.stat().st_size // 1024} KB)", flush=True)


def main() -> None:
    quadro = agregar()
    paineis = {}
    for nome, coluna in QUEBRAS.items():
        destino_tft = MODELOS / f"{nome}_tft.parquet"
        destino_lstm = MODELOS / f"{nome}_lstm.parquet"
        observado = contagem(quadro, coluna)
        if destino_tft.exists() and destino_lstm.exists():
            tft = pd.read_parquet(destino_tft)
            lstm = pd.read_parquet(destino_lstm)
            tft.index = pd.to_datetime(tft.index)
            lstm.index = pd.to_datetime(lstm.index)
            print(f"{nome}: reusando a previsão já treinada", flush=True)
        else:
            torch.manual_seed(SEMENTE)
            np.random.seed(SEMENTE)
            painel, futuro = estender(observado)
            print(f"{nome}: {painel.shape[1]} séries, memória de {JANELA} anos. Previsão {futuro.min():%Y} a {futuro.max():%Y}", flush=True)
            lstm = prever_lstm(painel, futuro)
            tft = prever_tft(painel, futuro)
            MODELOS.mkdir(exist_ok=True)
            tft.to_parquet(destino_tft)
            lstm.to_parquet(destino_lstm)
        paineis[nome] = (observado, tft, lstm)
    gravar(quadro, paineis)


if __name__ == "__main__":
    main()
