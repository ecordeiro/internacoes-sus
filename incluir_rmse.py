"""Acrescenta o RMSE do mesmo teste já usado no erro médio.

Não treina de novo o LSTM nem o TFT: lê a previsão guardada em
dados/erro/. O SARIMA e o Prophet são ajustados só no treino, uma vez
por série, para medir o ano que ficou de fora. A linha do gráfico e o
modelo vencedor não mudam.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from avaliar_previsao import (
    CACHE,
    PADRAO_LSTM,
    PADRAO_TFT,
    carregar_otimizacao,
    ordem_salva,
    painel_anual,
    painel_mensal,
    prever_prophet,
    prever_sarima,
    raiz_erro,
    sufixo_rede,
)
from avaliar_quebras import ajuste_da_serie, gravar_json, painel_colunas, prophet_do_grupo

PASSOS = 12


def pronto(serie: dict, prefixo: str = "") -> bool:
    erros = serie.get(f"{prefixo}erro")
    rmses = serie.get(f"{prefixo}rmse")
    return bool(erros) and isinstance(rmses, dict) and set(erros) <= set(rmses)


def ler_cache(nome: str, modelo: str, ajuste: dict | None, padrao: dict) -> pd.DataFrame | None:
    caminho = CACHE / f"{nome}_{modelo}{sufixo_rede(ajuste, padrao)}.parquet"
    if not caminho.exists():
        print(f"  sem {caminho.name}", flush=True)
        return None
    quadro = pd.read_parquet(caminho)
    quadro.index = pd.to_datetime(quadro.index)
    return quadro


def previsto_classico(calcular, reserva: np.ndarray) -> np.ndarray:
    try:
        previsto = np.asarray(calcular(), dtype=float)
        if previsto.shape != reserva.shape or not np.all(np.isfinite(previsto)):
            raise ValueError("previsão inválida")
        return np.clip(previsto, 0, None)
    except Exception as exc:
        print(f"    uso a repetição do ano anterior ({exc})", flush=True)
        return reserva


def rmse_da_serie(chaves: dict, anterior: np.ndarray, observado: np.ndarray, classico: np.ndarray, prophet: np.ndarray, lstm, tft) -> dict:
    pares = {"ano_anterior": anterior, "sarima": classico, "prophet": prophet, "lstm": lstm, "tft": tft}
    saida = {}
    for nome in chaves:
        previsto = pares.get(nome)
        if previsto is None:
            continue
        try:
            saida[nome] = raiz_erro(previsto, observado)
        except ValueError:
            saida[nome] = raiz_erro(anterior, observado)
    return saida


def preencher_painel(quadro: pd.DataFrame, grupos: dict[str, list[str]], nome: str, cache: str, passos: int, base_prophet: dict, mensal: bool, ajuste_lstm, ajuste_tft, repetir_ultimo: bool) -> dict[str, dict]:
    treino = quadro.iloc[:-passos]
    real = quadro.iloc[-passos:]
    lstm = ler_cache(cache, "lstm", ajuste_lstm, PADRAO_LSTM)
    tft = ler_cache(cache, "tft", ajuste_tft, PADRAO_TFT)
    ordens = {}
    for grupo in grupos:
        bloco = {}
        if nome.startswith("sus_") or nome.startswith("ans_"):
            from avaliar_quebras import configuracao

            bloco = ((configuracao(nome).get("grupos") or {}).get(grupo)) or {}
        salva = ordem_salva(bloco)
        ordens[grupo] = salva
    saida = {}
    for coluna in quadro.columns:
        grupo = next(nome_grupo for nome_grupo, colunas in grupos.items() if coluna in colunas)
        observado = real[coluna].to_numpy()
        if repetir_ultimo:
            anterior = np.full(passos, float(treino[coluna].iloc[-1]))
        else:
            anterior = treino[coluna].iloc[-passos:].to_numpy()
        ordem = ordens[grupo]
        if ordem:
            classico = previsto_classico(lambda coluna=coluna, ordem=ordem: prever_sarima(treino[coluna], passos, ordem[0], ordem[1]), anterior)
        else:
            classico = anterior
        prophet_ajuste = ajuste_da_serie(prophet_do_grupo(nome, grupo, base_prophet) if nome[:4] in ("sus_", "ans_") else base_prophet, treino[coluna])
        prophet = previsto_classico(lambda coluna=coluna, prophet_ajuste=prophet_ajuste: prever_prophet(treino[coluna], passos, mensal, prophet_ajuste), anterior)
        valores_lstm = lstm[coluna].iloc[:passos].to_numpy() if lstm is not None and coluna in lstm.columns else None
        valores_tft = tft[coluna].iloc[:passos].to_numpy() if tft is not None and coluna in tft.columns else None
        saida[coluna] = (anterior, observado, classico, prophet, valores_lstm, valores_tft)
    return saida


def aplicar_em(serie: dict, prefixo: str, pacote) -> bool:
    if pronto(serie, prefixo):
        return False
    erros = serie.get(f"{prefixo}erro")
    if not erros:
        return False
    anterior, observado, classico, prophet, lstm, tft = pacote
    serie[f"{prefixo}rmse"] = rmse_da_serie(erros, anterior, observado, classico, prophet, lstm, tft)
    return True


def totais(caminho: Path, nome: str, passos: int, mensal: bool, repetir_ultimo: bool) -> None:
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    estados = dados["estados"] if "estados" in dados else None
    if estados is None:
        return
    if all(pronto(estado) for estado in estados):
        print(f"{nome}: RMSE já gravado", flush=True)
        return
    salvo = carregar_otimizacao().get(nome) or {}
    if mensal:
        quadro = painel_mensal(estados, dados["meses"])
        cache = f"previsao_{nome}"
    else:
        quadro = painel_anual(estados, dados["anos"])
        cache = nome
    ordem = ordem_salva(salvo)
    prophet = salvo.get("prophet") or {}
    grupos = {"todos": list(quadro.columns)}
    # A ordem nacional entra como se fosse a do único grupo.
    from avaliar_quebras import configuracao

    configuracao_backup = configuracao
    print(f"{nome}", flush=True)
    pacotes = calcular_com_ordem(quadro, ordem, prophet, cache, passos, salvo.get("lstm"), salvo.get("tft"), mensal, repetir_ultimo)
    mudou = False
    for estado in estados:
        if estado["sigla"] not in pacotes:
            continue
        mudou = aplicar_em(estado, "", pacotes[estado["sigla"]]) or mudou
    if mudou:
        gravar_json(caminho, dados)
    del configuracao_backup


def calcular_com_ordem(quadro, ordem, prophet, cache, passos, ajuste_lstm, ajuste_tft, mensal, repetir_ultimo):
    treino = quadro.iloc[:-passos]
    real = quadro.iloc[-passos:]
    lstm = ler_cache(cache, "lstm", ajuste_lstm, PADRAO_LSTM)
    tft = ler_cache(cache, "tft", ajuste_tft, PADRAO_TFT)
    saida = {}
    for coluna in quadro.columns:
        observado = real[coluna].to_numpy()
        anterior = np.full(passos, float(treino[coluna].iloc[-1])) if repetir_ultimo else treino[coluna].iloc[-passos:].to_numpy()
        classico = previsto_classico(lambda coluna=coluna: prever_sarima(treino[coluna], passos, ordem[0], ordem[1]), anterior) if ordem else anterior
        prophet_ajuste = ajuste_da_serie(prophet, treino[coluna])
        previsto_prophet = previsto_classico(lambda coluna=coluna, prophet_ajuste=prophet_ajuste: prever_prophet(treino[coluna], passos, mensal, prophet_ajuste), anterior)
        valores_lstm = lstm[coluna].iloc[:passos].to_numpy() if lstm is not None and coluna in lstm.columns else None
        valores_tft = tft[coluna].iloc[:passos].to_numpy() if tft is not None and coluna in tft.columns else None
        saida[coluna] = (anterior, observado, classico, previsto_prophet, valores_lstm, valores_tft)
        print(f"  {coluna}", flush=True)
    return saida


def quebras_de(caminho: Path, base: str, meses_de, serie_de, prefixo: str, cache_de, passos: int, janela_curta: bool) -> None:
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    prophet = (carregar_otimizacao().get(base) or {}).get("prophet") or {}
    blocos = serie_de(dados)
    for nome_bloco, bloco in blocos:
        series = bloco["series"]
        grupos_nomes = bloco["grupos"]
        if all(pronto(serie, prefixo) for grupos in series.values() for serie in grupos.values()):
            print(f"{base} {nome_bloco}: RMSE já gravado", flush=True)
            continue
        print(f"{base} {nome_bloco}", flush=True)
        colunas = {}
        grupos = {grupo: [] for grupo in grupos_nomes}
        for uf, grupos_uf in series.items():
            for grupo in grupos_nomes:
                chave = f"{uf}|{grupo}"
                colunas[chave] = grupos_uf[grupo]["observado"] if prefixo == "" else None
                grupos[grupo].append(chave)
        if prefixo == "ticket_":
            meses = dados["valor"]["meses"]
            inicio = dados["meses"].index(meses[0])
            colunas = {}
            for uf, grupos_uf in series.items():
                for grupo in grupos_nomes:
                    serie = grupos_uf[grupo]
                    ticket = []
                    for i, pago in enumerate(serie["valor"]):
                        quantidade = serie["observado"][inicio + i]
                        ticket.append(pago / quantidade if quantidade else 0)
                    colunas[f"{uf}|{grupo}"] = ticket
            quadro = painel_colunas(colunas, meses)
            cache = f"holdout_{base}_{nome_bloco}_ticket"
        else:
            quadro = painel_colunas(colunas, meses_de(dados))
            cache = cache_de(nome_bloco)
        from avaliar_quebras import configuracao

        rede = configuracao(f"{base}_{nome_bloco}" if prefixo == "" else f"{base}_{nome_bloco}_ticket")
        pacotes = {}
        treino = quadro.iloc[:-passos]
        real = quadro.iloc[-passos:]
        lstm = ler_cache(cache, "lstm", rede.get("lstm"), PADRAO_LSTM)
        tft = ler_cache(cache, "tft", rede.get("tft"), PADRAO_TFT)
        for grupo, chaves in grupos.items():
            bloco_grupo = ((rede.get("grupos") or {}).get(grupo)) or {}
            ordem = ordem_salva(bloco_grupo)
            for chave in chaves:
                observado = real[chave].to_numpy()
                anterior = treino[chave].iloc[-passos:].to_numpy()
                classico = previsto_classico(lambda chave=chave, ordem=ordem: prever_sarima(treino[chave], passos, ordem[0], ordem[1]), anterior) if ordem else anterior
                prophet_ajuste = ajuste_da_serie(bloco_grupo.get("prophet") or prophet, treino[chave])
                previsto_prophet = previsto_classico(lambda chave=chave, prophet_ajuste=prophet_ajuste: prever_prophet(treino[chave], passos, True, prophet_ajuste), anterior)
                valores_lstm = lstm[chave].iloc[:passos].to_numpy() if lstm is not None and chave in lstm.columns else None
                valores_tft = tft[chave].iloc[:passos].to_numpy() if tft is not None and chave in tft.columns else None
                pacotes[chave] = (anterior, observado, classico, previsto_prophet, valores_lstm, valores_tft)
                print(f"  {chave}", flush=True)
        mudou = False
        for uf, grupos_uf in series.items():
            for grupo, serie in grupos_uf.items():
                chave = f"{uf}|{grupo}"
                if chave in pacotes:
                    mudou = aplicar_em(serie, prefixo, pacotes[chave]) or mudou
        if mudou:
            gravar_json(caminho, dados)


def main() -> None:
    totais(Path("docs/dados/previsao.json"), "sus", 12, True, False)
    dados_ans = json.loads(Path("docs/dados/ans.json").read_text(encoding="utf-8"))
    if not all(pronto(estado) for estado in dados_ans["estados"]):
        salvo = carregar_otimizacao().get("ans") or {}
        quadro = painel_mensal(dados_ans["estados"], dados_ans["meses"])
        print("ans total", flush=True)
        pacotes = calcular_com_ordem(quadro, ordem_salva(salvo), salvo.get("prophet") or {}, "previsao_ans", 12, salvo.get("lstm"), salvo.get("tft"), True, False)
        for estado in dados_ans["estados"]:
            aplicar_em(estado, "", pacotes[estado["sigla"]])
        gravar_json(Path("docs/dados/ans.json"), dados_ans)

    baixo = json.loads(Path("docs/dados/baixo_peso.json").read_text(encoding="utf-8"))
    otimo = carregar_otimizacao().get("baixo_peso") or {}
    mudou = False
    for quebra, estados in baixo["quebras"].items():
        if all(pronto(estado) for estado in estados):
            print(f"baixo {quebra}: RMSE já gravado", flush=True)
            continue
        print(f"baixo {quebra}", flush=True)
        salvo = otimo.get(quebra) or {}
        quadro = painel_anual(estados, baixo["anos"])
        pacotes = calcular_com_ordem(quadro, ordem_salva(salvo), salvo.get("prophet") or {}, f"baixo_{quebra}", 3, salvo.get("lstm"), salvo.get("tft"), False, True)
        for estado in estados:
            mudou = aplicar_em(estado, "", pacotes[estado["sigla"]]) or mudou
    if mudou:
        gravar_json(Path("docs/dados/baixo_peso.json"), baixo)

    def meses_sus(dados):
        return dados["meses"]

    def blocos_sus(dados):
        return list(dados["quebras"].items())

    quebras_de(Path("docs/dados/quebras.json"), "sus", meses_sus, blocos_sus, "", lambda nome: f"holdout_sus_{nome}", 12, False)

    custos = json.loads(Path("docs/dados/custos.json").read_text(encoding="utf-8"))
    prophet = (carregar_otimizacao().get("sus") or {}).get("prophet") or {}
    mudou = False
    for nome in ("valor", "ticket"):
        series = custos["series"][nome]
        if all(pronto(serie) for serie in series.values()):
            print(f"sus {nome}: RMSE já gravado", flush=True)
            continue
        print(f"sus {nome}", flush=True)
        from avaliar_quebras import configuracao

        rede = configuracao(f"sus_{nome}")
        quadro = painel_colunas({uf: serie["observado"] for uf, serie in series.items()}, custos["meses"])
        ordem = ordem_salva((rede.get("grupos") or {}).get(nome) or {})
        treino = quadro.iloc[:-PASSOS]
        real = quadro.iloc[-PASSOS:]
        lstm = ler_cache(f"holdout_sus_{nome}", "lstm", rede.get("lstm"), PADRAO_LSTM)
        tft = ler_cache(f"holdout_sus_{nome}", "tft", rede.get("tft"), PADRAO_TFT)
        for uf, serie in series.items():
            if pronto(serie):
                continue
            observado = real[uf].to_numpy()
            anterior = treino[uf].iloc[-PASSOS:].to_numpy()
            classico = previsto_classico(lambda uf=uf, ordem=ordem: prever_sarima(treino[uf], PASSOS, ordem[0], ordem[1]), anterior) if ordem else anterior
            prophet_ajuste = ajuste_da_serie(((rede.get("grupos") or {}).get(nome) or {}).get("prophet") or prophet, treino[uf])
            previsto_prophet = previsto_classico(lambda uf=uf, prophet_ajuste=prophet_ajuste: prever_prophet(treino[uf], PASSOS, True, prophet_ajuste), anterior)
            valores_lstm = lstm[uf].iloc[:PASSOS].to_numpy() if lstm is not None and uf in lstm.columns else None
            valores_tft = tft[uf].iloc[:PASSOS].to_numpy() if tft is not None and uf in tft.columns else None
            mudou = aplicar_em(serie, "", (anterior, observado, classico, previsto_prophet, valores_lstm, valores_tft)) or mudou
            print(f"  {uf}", flush=True)
        if mudou:
            gravar_json(Path("docs/dados/custos.json"), custos)
            mudou = False

    def blocos_ans(dados):
        return [(nome, bloco) for nome, bloco in dados["quebras"].items()]

    quebras_de(Path("docs/dados/ans.json"), "ans", lambda dados: dados["meses"], blocos_ans, "", lambda nome: f"holdout_ans_{nome}", 12, False)
    dados = json.loads(Path("docs/dados/ans.json").read_text(encoding="utf-8"))
    for nome, bloco in dados["quebras"].items():
        if not any("valor" in serie for grupos in bloco["series"].values() for serie in grupos.values()):
            continue
        quebras_de(
            Path("docs/dados/ans.json"),
            "ans",
            lambda dados: dados["meses"],
            lambda dados, nome=nome: [(nome, dados["quebras"][nome])],
            "ticket_",
            lambda item: f"holdout_ans_{item}_ticket",
            12,
            True,
        )

    dados = json.loads(Path("docs/dados/ans.json").read_text(encoding="utf-8"))
    valor = dados["valor"]
    prophet = (carregar_otimizacao().get("ans") or {}).get("prophet") or {}
    from avaliar_quebras import configuracao

    mudou = False
    for nome in ("valor", "ticket"):
        if all(pronto(serie, f"{nome}_") for serie in valor["series"].values()):
            print(f"ans {nome}: RMSE já gravado", flush=True)
            continue
        print(f"ans {nome}", flush=True)
        rede = configuracao(f"ans_{nome}")
        quadro = painel_colunas({uf: serie[nome] for uf, serie in valor["series"].items()}, valor["meses"])
        ordem = ordem_salva((rede.get("grupos") or {}).get(nome) or {})
        treino = quadro.iloc[:-PASSOS]
        real = quadro.iloc[-PASSOS:]
        lstm = ler_cache(f"holdout_ans_{nome}", "lstm", rede.get("lstm"), PADRAO_LSTM)
        tft = ler_cache(f"holdout_ans_{nome}", "tft", rede.get("tft"), PADRAO_TFT)
        for uf, serie in valor["series"].items():
            if pronto(serie, f"{nome}_"):
                continue
            observado = real[uf].to_numpy()
            anterior = treino[uf].iloc[-PASSOS:].to_numpy()
            classico = previsto_classico(lambda uf=uf, ordem=ordem: prever_sarima(treino[uf], PASSOS, ordem[0], ordem[1]), anterior) if ordem else anterior
            prophet_ajuste = ajuste_da_serie(((rede.get("grupos") or {}).get(nome) or {}).get("prophet") or prophet, treino[uf])
            previsto_prophet = previsto_classico(lambda uf=uf, prophet_ajuste=prophet_ajuste: prever_prophet(treino[uf], PASSOS, True, prophet_ajuste), anterior)
            valores_lstm = lstm[uf].iloc[:PASSOS].to_numpy() if lstm is not None and uf in lstm.columns else None
            valores_tft = tft[uf].iloc[:PASSOS].to_numpy() if tft is not None and uf in tft.columns else None
            mudou = aplicar_em(serie, f"{nome}_", (anterior, observado, classico, previsto_prophet, valores_lstm, valores_tft)) or mudou
            print(f"  {uf}", flush=True)
    if mudou:
        gravar_json(Path("docs/dados/ans.json"), dados)


if __name__ == "__main__":
    main()
