"""SARIMA, Prophet e o erro fora da amostra em cada série das abas.

O total do SUS, o total da ANS e o baixo peso já foram avaliados.
Aqui entram sexo, caráter, diagnóstico, óbito, UTI, valor, ticket e,
na ANS, modalidade e porte. A ordem clássica sai da soma nacional do
grupo, só no treino. O Prophet usa o ajuste já escolhido para o SUS ou
para a ANS. O LSTM e o TFT são treinados de novo sem o último ano, no
mesmo desenho da linha publicada. O valor da ANS só tem três anos: o
LSTM ainda tem um teste, o TFT não, porque a defasagem de doze meses
come o que sobraria de memória.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from avaliar_previsao import (
    CACHE,
    escolher_ordem,
    erro_medio,
    melhor_de,
    nome_ordem,
    prever_prophet,
    prever_sarima,
)

PASSOS = 12
ORDEM_RESERVA = ((1, 0, 0), (0, 1, 0, 12))


def ajuste_prophet(nome: str) -> dict:
    caminho = Path("dados/otimizacao.json")
    if not caminho.exists():
        return {}
    return json.loads(caminho.read_text(encoding="utf-8")).get(nome, {}).get("prophet") or {}


def numeros(valores, casas: int) -> list:
    if casas == 0:
        return [int(round(float(item))) for item in valores]
    return [round(float(item), casas) for item in valores]


def seguro(calcular, reserva: np.ndarray) -> np.ndarray:
    try:
        previsto = np.asarray(calcular(), dtype=float)
        if previsto.shape != reserva.shape or not np.all(np.isfinite(previsto)):
            raise ValueError("previsão inválida")
        return np.clip(previsto, 0, None)
    except Exception as exc:
        print(f"    uso a repetição do ano anterior ({exc})", flush=True)
        return reserva


def ordem_do_grupo(treino: pd.DataFrame) -> tuple:
    soma = treino.sum(axis=1)
    if float(soma.sum()) <= 0 or int(soma.nunique()) < 3:
        return ORDEM_RESERVA
    try:
        return escolher_ordem(soma, sazonal=True)
    except Exception as exc:
        print(f"  ordem reserva ({exc})", flush=True)
        return ORDEM_RESERVA


def ajuste_da_serie(base: dict, serie: pd.Series) -> dict:
    ajuste = dict(base)
    if ajuste.get("seasonality_mode") == "multiplicative" and float(np.nanmin(serie.to_numpy())) <= 0:
        ajuste["seasonality_mode"] = "additive"
    return ajuste


def painel_colunas(colunas: dict[str, list], meses: list[str]) -> pd.DataFrame:
    indice = pd.to_datetime([f"{mes}-01" for mes in meses])
    quadro = pd.DataFrame(colunas, index=indice, dtype=float)
    return quadro.sort_index().fillna(0)


def ler_holdout(destino: Path) -> pd.DataFrame:
    quadro = pd.read_parquet(destino)
    quadro.index = pd.to_datetime(quadro.index)
    return quadro


def holdout_redes(treino: pd.DataFrame, nome: str, janela: int) -> tuple[pd.DataFrame | None, pd.DataFrame | None] | None:
    from modelos_serie import estender, prever_lstm, prever_tft

    destino_lstm = CACHE / f"holdout_{nome}_lstm.parquet"
    destino_tft = CACHE / f"holdout_{nome}_tft.parquet"
    if destino_lstm.exists() and destino_tft.exists():
        print(f"{nome}: reusando o teste neural", flush=True)
        return ler_holdout(destino_tft), ler_holdout(destino_lstm)
    if len(treino) < janela + PASSOS:
        print(f"{nome}: histórico curto para a rede de memória {janela}", flush=True)
        return None
    corte = treino.index[-1].strftime("%Y-%m-%d")
    inicio = (treino.index[-1] + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%d")
    painel, futuro = estender(treino, inicio)
    CACHE.mkdir(exist_ok=True)
    lstm = tft = None
    try:
        if destino_lstm.exists():
            lstm = ler_holdout(destino_lstm)
        else:
            print(f"{nome}: treinando LSTM, {treino.shape[1]} séries", flush=True)
            lstm = prever_lstm(painel, futuro, corte, janela)
            lstm.to_parquet(destino_lstm)
    except Exception as exc:
        print(f"{nome}: LSTM não entrou no erro ({exc})", flush=True)
    try:
        if destino_tft.exists():
            tft = ler_holdout(destino_tft)
        else:
            print(f"{nome}: treinando TFT, {treino.shape[1]} séries", flush=True)
            tft = prever_tft(painel, futuro, corte, janela)
            tft.to_parquet(destino_tft)
    except Exception as exc:
        print(f"{nome}: TFT não entrou no erro ({exc})", flush=True)
    if lstm is None and tft is None:
        return None
    return tft, lstm


def avaliar_quadro(quadro: pd.DataFrame, grupos: dict[str, list[str]], base_prophet: dict, nome: str, casas: int, janela: int) -> dict:
    treino = quadro.iloc[:-PASSOS]
    real = quadro.iloc[-PASSOS:]
    ordens = {}
    for grupo, colunas in grupos.items():
        ordens[grupo] = ordem_do_grupo(treino[colunas])
        print(f"  {grupo}: {nome_ordem(*ordens[grupo], True)}", flush=True)
    redes = holdout_redes(treino, nome, janela)
    resultado = {}
    for coluna in quadro.columns:
        grupo = next(nome_grupo for nome_grupo, colunas in grupos.items() if coluna in colunas)
        ordem, sazonal = ordens[grupo]
        observado = real[coluna].to_numpy()
        anterior = treino[coluna].iloc[-PASSOS:].to_numpy()
        prophet_ajuste = ajuste_da_serie(base_prophet, treino[coluna])
        classico = seguro(lambda: prever_sarima(treino[coluna], PASSOS, ordem, sazonal), anterior)
        prophet = seguro(lambda: prever_prophet(treino[coluna], PASSOS, True, prophet_ajuste), anterior)
        futuro_classico = seguro(lambda: prever_sarima(quadro[coluna], PASSOS, ordem, sazonal), quadro[coluna].iloc[-PASSOS:].to_numpy())
        futuro_prophet = seguro(lambda: prever_prophet(quadro[coluna], PASSOS, True, prophet_ajuste), quadro[coluna].iloc[-PASSOS:].to_numpy())
        erros = {
            "ano_anterior": erro_medio(anterior, observado),
            "sarima": erro_medio(classico, observado),
            "prophet": erro_medio(prophet, observado),
        }
        if redes is not None:
            tft, lstm = redes
            if tft is not None and coluna in tft.columns:
                erros["tft"] = erro_medio(tft[coluna].iloc[:PASSOS], observado)
            if lstm is not None and coluna in lstm.columns:
                erros["lstm"] = erro_medio(lstm[coluna].iloc[:PASSOS], observado)
        resultado[coluna] = {
            "sarima": numeros(futuro_classico, casas),
            "prophet": numeros(futuro_prophet, casas),
            "erro": erros,
            "melhor": melhor_de(erros),
        }
        print(f"  {coluna} melhor {resultado[coluna]['melhor']} erro {erros[resultado[coluna]['melhor']]}", flush=True)
    return {"previsoes": resultado, "ordens": {grupo: nome_ordem(*ordem, True) for grupo, ordem in ordens.items()}}


def gravar_json(caminho: Path, dados: dict) -> None:
    caminho.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"gravei {caminho}", flush=True)


def serie_pronta(serie: dict, prefixo: str = "") -> bool:
    return f"{prefixo}sarima" in serie and f"{prefixo}erro" in serie


def avaliar_sus() -> None:
    caminho = Path("docs/dados/quebras.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    prophet = ajuste_prophet("sus")
    for quebra, bloco in dados["quebras"].items():
        if all(serie_pronta(serie) for grupos in bloco["series"].values() for serie in grupos.values()):
            print(f"sus {quebra}: já avaliado", flush=True)
            continue
        print(f"sus {quebra}", flush=True)
        colunas = {}
        grupos = {grupo: [] for grupo in bloco["grupos"]}
        for uf, grupos_uf in bloco["series"].items():
            for grupo in bloco["grupos"]:
                nome = f"{uf}|{grupo}"
                colunas[nome] = grupos_uf[grupo]["observado"]
                grupos[grupo].append(nome)
        saida = avaliar_quadro(painel_colunas(colunas, dados["meses"]), grupos, prophet, f"sus_{quebra}", 0, 24)
        for nome, previsao in saida["previsoes"].items():
            uf, grupo = nome.split("|", 1)
            bloco["series"][uf][grupo].update(previsao)
        bloco["avaliacao"] = {
            "de": dados["meses"][-PASSOS],
            "ate": dados["meses"][-1],
            "unidade": "internações por mês",
            "ordens": saida["ordens"],
        }
        gravar_json(caminho, dados)

    custos_caminho = Path("docs/dados/custos.json")
    custos = json.loads(custos_caminho.read_text(encoding="utf-8"))
    custos["avaliacao"] = custos.get("avaliacao") or {}
    for nome, unidade, casas in (("valor", "reais por mês", 0), ("ticket", "reais por internação", 2)):
        if all(serie_pronta(serie) for serie in custos["series"][nome].values()):
            print(f"sus {nome}: já avaliado", flush=True)
            continue
        print(f"sus {nome}", flush=True)
        colunas = {uf: serie["observado"] for uf, serie in custos["series"][nome].items()}
        saida = avaliar_quadro(painel_colunas(colunas, custos["meses"]), {nome: list(colunas)}, prophet, f"sus_{nome}", casas, 24)
        for uf, previsao in saida["previsoes"].items():
            custos["series"][nome][uf].update(previsao)
        custos["avaliacao"][nome] = {
            "de": custos["meses"][-PASSOS],
            "ate": custos["meses"][-1],
            "unidade": unidade,
            "ordem": saida["ordens"][nome],
        }
        gravar_json(custos_caminho, custos)


def avaliar_ans() -> None:
    caminho = Path("docs/dados/ans.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    prophet = ajuste_prophet("ans")
    for quebra, bloco in dados["quebras"].items():
        pronta = all(serie_pronta(serie) for grupos in bloco["series"].values() for serie in grupos.values())
        if pronta:
            print(f"ans {quebra}: já avaliado", flush=True)
        else:
            print(f"ans {quebra}", flush=True)
            colunas = {}
            grupos = {grupo: [] for grupo in bloco["grupos"]}
            for uf, grupos_uf in bloco["series"].items():
                for grupo in bloco["grupos"]:
                    nome = f"{uf}|{grupo}"
                    colunas[nome] = grupos_uf[grupo]["observado"]
                    grupos[grupo].append(nome)
            saida = avaliar_quadro(painel_colunas(colunas, dados["meses"]), grupos, prophet, f"ans_{quebra}", 0, 24)
            for nome, previsao in saida["previsoes"].items():
                uf, grupo = nome.split("|", 1)
                bloco["series"][uf][grupo].update(previsao)
            bloco["avaliacao"] = {
                "de": dados["meses"][-PASSOS],
                "ate": dados["meses"][-1],
                "unidade": "internações por mês",
                "ordens": saida["ordens"],
            }
        if any("valor" in serie for grupos in bloco["series"].values() for serie in grupos.values()):
            avaliar_ticket_operadora(bloco, dados, prophet, quebra)
        gravar_json(caminho, dados)

    valor = dados["valor"]
    valor["avaliacao"] = valor.get("avaliacao") or {}
    for nome, unidade, casas, janela in (
        ("valor", "reais por mês", 0, 12),
        ("ticket", "reais por internação", 2, 12),
    ):
        if all(serie_pronta(serie, f"{nome}_") for serie in valor["series"].values()):
            print(f"ans {nome}: já avaliado", flush=True)
            continue
        print(f"ans {nome}", flush=True)
        colunas = {uf: serie[nome] for uf, serie in valor["series"].items()}
        saida = avaliar_quadro(painel_colunas(colunas, valor["meses"]), {nome: list(colunas)}, prophet, f"ans_{nome}", casas, janela)
        for uf, previsao in saida["previsoes"].items():
            serie = valor["series"][uf]
            serie[f"{nome}_sarima"] = previsao["sarima"]
            serie[f"{nome}_prophet"] = previsao["prophet"]
            serie[f"{nome}_erro"] = previsao["erro"]
            serie[f"{nome}_melhor"] = previsao["melhor"]
        valor["avaliacao"][nome] = {
            "de": valor["meses"][-PASSOS],
            "ate": valor["meses"][-1],
            "unidade": unidade,
            "ordem": saida["ordens"][nome],
        }
        gravar_json(caminho, dados)


def avaliar_ticket_operadora(bloco: dict, dados: dict, prophet: dict, quebra: str) -> None:
    if all(serie_pronta(serie, "ticket_") for grupos in bloco["series"].values() for serie in grupos.values()):
        print(f"ans {quebra} ticket: já avaliado", flush=True)
        return
    print(f"ans {quebra} ticket", flush=True)
    meses = dados["valor"]["meses"]
    inicio = dados["meses"].index(meses[0])
    colunas = {}
    grupos = {grupo: [] for grupo in bloco["grupos"]}
    for uf, grupos_uf in bloco["series"].items():
        for grupo in bloco["grupos"]:
            serie = grupos_uf[grupo]
            ticket = []
            for i, pago in enumerate(serie["valor"]):
                quantidade = serie["observado"][inicio + i]
                ticket.append(pago / quantidade if quantidade else 0)
            nome = f"{uf}|{grupo}"
            colunas[nome] = ticket
            grupos[grupo].append(nome)
    saida = avaliar_quadro(painel_colunas(colunas, meses), grupos, prophet, f"ans_{quebra}_ticket", 2, 12)
    for nome, previsao in saida["previsoes"].items():
        uf, grupo = nome.split("|", 1)
        serie = bloco["series"][uf][grupo]
        serie["ticket_sarima"] = previsao["sarima"]
        serie["ticket_prophet"] = previsao["prophet"]
        serie["ticket_erro"] = previsao["erro"]
        serie["ticket_melhor"] = previsao["melhor"]
    bloco["avaliacao_ticket"] = {
        "de": meses[-PASSOS],
        "ate": meses[-1],
        "unidade": "reais por internação",
        "ordens": saida["ordens"],
    }


def completar_lstm_curto() -> None:
    """O valor e o ticket da ANS têm três anos. O teste do LSTM cabe; o do TFT, não."""
    caminho = Path("docs/dados/ans.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    valor = dados["valor"]
    mudou = False
    for nome in ("valor", "ticket"):
        destino = CACHE / f"holdout_ans_{nome}_lstm.parquet"
        if not destino.exists():
            print(f"ans {nome}: sem teste LSTM para completar", flush=True)
            continue
        previsto = ler_holdout(destino)
        for uf, serie in valor["series"].items():
            erros = serie.get(f"{nome}_erro")
            if not erros or "lstm" in erros or uf not in previsto.columns:
                continue
            real = np.asarray(serie[nome][-PASSOS:], dtype=float)
            erros["lstm"] = erro_medio(previsto[uf].iloc[:PASSOS], real)
            serie[f"{nome}_melhor"] = melhor_de(erros)
            mudou = True
            print(f"  {uf} {nome} melhor {serie[f'{nome}_melhor']} erro {erros[serie[f'{nome}_melhor']]}", flush=True)
    if mudou:
        gravar_json(caminho, dados)


def main() -> None:
    avaliar_sus()
    avaliar_ans()
    completar_lstm_curto()


if __name__ == "__main__":
    main()
