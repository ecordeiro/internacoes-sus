const estadoEl = document.querySelector("#estado");
const grupoEl = document.querySelector("#grupo");
const caixaGrupo = document.querySelector("#caixa-grupo");
const rotuloGrupo = document.querySelector("#rotulo-grupo");
const vistaEl = document.querySelector("#vista");
const caixaVista = document.querySelector("#caixa-vista");
const inicioEl = document.querySelector("#inicio");
const cenarioEl = document.querySelector("#cenario");
const cenarioValor = document.querySelector("#cenario-valor");
const caixaCenario = document.querySelector("#caixa-cenario");
const abas = document.querySelector("#abas");
const svg = document.querySelector("#grafico");
const titulo = document.querySelector("#titulo-grafico");
const legenda = document.querySelector("#legenda");
const resumo = document.querySelector("#resumo");
const corpo = document.querySelector("#tabela tbody");
const analiseTexto = document.querySelector("#analise-texto");
const caixaMeses = document.querySelector("#caixa-meses");
const numero = new Intl.NumberFormat("pt-BR");

const TEXTO = {
  total: "Todas as internações do estado.",
  sexo: "Internações separadas em feminino e masculino.",
  carater: "Eletiva ou urgência. A internação sem caráter fica de fora.",
  diagnostico: "Os quinze CID mais frequentes em Minas Gerais, o restante e a internação sem CID.",
  obito: "Internações com motivo de saída por óbito.",
  uti: "Internações com pelo menos uma diária de UTI.",
  modalidade: "Internações pela modalidade da operadora.",
  porte: "Internações pelo porte da operadora.",
  valor: "Valor pago no evento, em reais da época, a partir de 2023.",
  ticket: "Ticket médio: valor pago dividido pelo número de internações.",
};

const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
let ans = null;
let quebraAtual = "total";

function soma(valores) {
  return valores.reduce((total, valor) => total + valor, 0);
}

function pct1(valor) {
  return `${(Math.abs(valor) * 100).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
}

function nomeMes(codigo) {
  const [ano, mes] = codigo.split("-");
  return `${MESES[Number(mes) - 1]} de ${ano}`;
}

function fator() {
  return 1 + Number(cenarioEl.value) / 100;
}

function operadora() {
  return quebraAtual === "modalidade" || quebraAtual === "porte";
}

function vistaTicket() {
  return operadora() && vistaEl.value === "ticket";
}

function dinheiro(quebra) {
  return quebra === "valor" || quebra === "ticket" || vistaTicket();
}

function aplicar(valores) {
  if (!valores) return null;
  const escala = fator();
  const casas = quebraAtual === "ticket" || vistaTicket() ? 2 : 0;
  const potencia = 10 ** casas;
  return valores.map((valor) => (valor == null ? null : Math.max(0, Math.round(valor * escala * potencia) / potencia)));
}

function formatarNumero(valor) {
  if (valor == null || Number.isNaN(valor)) return "—";
  if (quebraAtual === "ticket" || vistaTicket()) {
    return valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  if (quebraAtual === "valor") {
    const absoluto = Math.abs(valor);
    if (absoluto >= 1e9) return `${(valor / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} bi`;
    if (absoluto >= 1e6) return `${(valor / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mi`;
  }
  return numero.format(Math.round(valor));
}

function reais(valor) {
  return valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
}

function nomeEstado(sigla) {
  return ans.estados.find((item) => item.sigla === sigla).nome;
}

function grupoSelecionado() {
  const quebra = ans.quebras[quebraAtual];
  if (!quebra) return "";
  if (quebra.grupos.length === 1) return quebra.grupos[0];
  return quebra.grupos.includes(grupoEl.value) ? grupoEl.value : quebra.grupos[0];
}

function serieAtual() {
  const sigla = estadoEl.value;
  if (quebraAtual === "valor" || quebraAtual === "ticket") {
    const bloco = ans.valor.series[sigla];
    const rotulo = quebraAtual === "valor" ? "valor pago" : "ticket médio";
    const tft = bloco[`${quebraAtual}_tft`] || null;
    return {
      meses: ans.valor.meses,
      horizonte: tft ? ans.horizonte : [],
      nome: `${nomeEstado(sigla)}, ${rotulo}`,
      valores: {
        observado: bloco[quebraAtual],
        tft,
        lstm: bloco[`${quebraAtual}_lstm`] || null,
        ano_anterior: bloco[`${quebraAtual}_ano_anterior`] || null,
        sarima: bloco[`${quebraAtual}_sarima`] || null,
        prophet: bloco[`${quebraAtual}_prophet`] || null,
        erro: bloco[`${quebraAtual}_erro`] || null,
        rmse: bloco[`${quebraAtual}_rmse`] || null,
        melhor: bloco[`${quebraAtual}_melhor`] || null,
      },
    };
  }
  if (quebraAtual === "total") {
    return {
      meses: ans.meses,
      horizonte: ans.horizonte,
      nome: nomeEstado(sigla),
      valores: ans.estados.find((item) => item.sigla === sigla),
    };
  }
  const grupo = grupoSelecionado();
  const serie = ans.quebras[quebraAtual].series[sigla][grupo];
  if (vistaTicket()) {
    const inicio = ans.meses.indexOf(ans.valor.meses[0]);
    const observado = ans.valor.meses.map((_, i) => {
      const quantidade = serie.observado[inicio + i];
      return quantidade ? serie.valor[i] / quantidade : null;
    });
    const razao = (contagem, pago) => contagem.map((quantidade, i) => (quantidade ? pago[i] / quantidade : null));
    return {
      meses: ans.valor.meses,
      horizonte: ans.horizonte,
      nome: `${nomeEstado(sigla)}, ${grupo}, ticket médio`,
      valores: {
        observado,
        tft: razao(serie.tft, serie.valor_tft),
        lstm: razao(serie.lstm, serie.valor_lstm),
        ano_anterior: observado.slice(-12),
        sarima: serie.ticket_sarima || null,
        prophet: serie.ticket_prophet || null,
        erro: serie.ticket_erro || null,
        rmse: serie.ticket_rmse || null,
        melhor: serie.ticket_melhor || null,
      },
    };
  }
  return {
    meses: ans.meses,
    horizonte: ans.horizonte,
    nome: `${nomeEstado(sigla)}, ${grupo}`,
    valores: serie,
  };
}

function atualizarGrupo() {
  const mostra = !["total", "obito", "uti", "valor", "ticket"].includes(quebraAtual);
  caixaGrupo.hidden = !mostra;
  caixaVista.hidden = !operadora();
  rotuloGrupo.textContent = quebraAtual === "porte" ? "Porte" : quebraAtual === "modalidade" ? "Modalidade" : "Grupo";
  if (!mostra) return;
  const grupos = ans.quebras[quebraAtual].grupos;
  const atual = grupoEl.value;
  grupoEl.innerHTML = grupos.map((grupo) => `<option>${grupo}</option>`).join("");
  grupoEl.value = grupos.includes(atual) ? atual : grupos[0];
}

function desenhar() {
  if (!ans) return;
  atualizarGrupo();
  const atual = serieAtual();
  const valores = atual.valores;
  const corte = inicioEl.value;
  const primeiro = atual.meses.findIndex((mes) => mes >= corte);
  const meses = atual.meses.slice(primeiro).concat(atual.horizonte);
  const observado = valores.observado.slice(primeiro);
  const previsto = Boolean(valores.tft);
  const tft = aplicar(valores.tft);
  const lstm = aplicar(valores.lstm);
  const anterior = valores.ano_anterior;
  const sarima = valores.sarima ? aplicar(valores.sarima) : null;
  const prophet = valores.prophet ? aplicar(valores.prophet) : null;
  const largura = 1000;
  const altura = 480;
  const margem = { topo: 16, direita: 16, baixo: 52, esquerda: dinheiro(quebraAtual) ? 96 : 72 };
  const internoL = largura - margem.esquerda - margem.direita;
  const internoA = altura - margem.topo - margem.baixo;
  const pontos = observado.concat(tft || [], lstm || [], anterior || [], sarima || [], prophet || []).filter((valor) => valor != null && !Number.isNaN(valor));
  const minimo = Math.min(...pontos);
  const maximo = Math.max(...pontos);
  const folga = (maximo - minimo) * 0.08 || 1;
  const y0 = minimo - folga;
  const y1 = maximo + folga;
  const xDe = (indice) => margem.esquerda + (indice + 0.5) * (internoL / meses.length);
  const yDe = (valor) => margem.topo + (1 - (valor - y0) / (y1 - y0)) * internoA;
  const inicioPrevisao = observado.length;
  let grade = "";
  for (let i = 0; i <= 4; i += 1) {
    const valor = y0 + ((y1 - y0) * i) / 4;
    const y = yDe(valor);
    grade += `<line x1="${margem.esquerda}" x2="${largura - margem.direita}" y1="${y}" y2="${y}" stroke="#efe8dc"></line>`;
    grade += `<text x="${margem.esquerda - 8}" y="${y + 4}" text-anchor="end" fill="#57534e" font-size="12">${formatarNumero(valor)}</text>`;
  }
  const porAno = meses.length > 36;
  let datas = "";
  meses.forEach((mes, i) => {
    const [ano, numeroMes] = mes.split("-");
    const rotulo = porAno ? (numeroMes === "01" ? ano : "") : `${numeroMes}/${ano.slice(2)}`;
    if (!rotulo) return;
    if (!porAno && meses.length > 18 && i % 2 !== 0) return;
    datas += `<text x="${xDe(i).toFixed(1)}" y="${margem.topo + internoA + 18}" text-anchor="middle" fill="#57534e" font-size="12">${rotulo}</text>`;
  });
  const linha = (serie, deslocamento, cor, extra) => {
    let d = "";
    let mover = true;
    serie.forEach((valor, i) => {
      if (valor == null || Number.isNaN(valor)) {
        mover = true;
        return;
      }
      d += `${mover ? "M" : "L"} ${xDe(i + deslocamento).toFixed(1)} ${yDe(valor).toFixed(1)} `;
      mover = false;
    });
    return `<path d="${d}" fill="none" stroke="${cor}" ${extra}></path>`;
  };
  let faixa = "";
  let previsoes = "";
  if (previsto) {
    const x = xDe(inicioPrevisao) - internoL / meses.length / 2;
    faixa = `<path d="M ${x} ${margem.topo} H ${largura - margem.direita} V ${margem.topo + internoA} H ${x} Z" fill="#f8efe3"></path>`;
    faixa += `<line x1="${x}" x2="${x}" y1="${margem.topo}" y2="${margem.topo + internoA}" stroke="#d6d3d1"></line>`;
    const traco = (nome, extra) => {
      const forte = !valores.melhor || valores.melhor === nome;
      const peso = forte ? 'stroke-width="2.6"' : 'stroke-width="1.6" stroke-opacity="0.28"';
      return `${peso} ${extra}`;
    };
    previsoes = [
      ["ano_anterior", anterior, "#6b7280", 'stroke-dasharray="5 4"'],
      ["prophet", prophet, "#8a5a44", ""],
      ["sarima", sarima, "#5b3a8c", ""],
      ["lstm", lstm, "#3f6b24", ""],
      ["tft", tft, "#c45911", ""],
    ].filter((item) => item[1]).sort((a, b) => Number(a[0] === valores.melhor) - Number(b[0] === valores.melhor)).map(([nome, serie, cor, extra]) => linha(serie, inicioPrevisao, cor, traco(nome, extra))).join("");
  }
  svg.setAttribute("viewBox", `0 0 ${largura} ${altura}`);
  svg.innerHTML = `<rect width="${largura}" height="${altura}" fill="#fffcf7"></rect>${grade}${faixa}${linha(observado, 0, "#1f4e79", 'stroke-width="2.4"')}${previsoes}${datas}`;

  const escala = fator();
  const sinal = escala === 1 ? "0%" : `${escala > 1 ? "+" : ""}${Math.round((escala - 1) * 100)}%`;
  cenarioValor.textContent = sinal;
  const simulacao = previsto && escala !== 1 ? `, com simulação de ${sinal}` : "";
  const janela = `De ${nomeMes(meses[0])} a ${nomeMes(meses[meses.length - 1])}.`;
  const antesDaSerie = atual.meses[0] > corte
    ? ` O pedido era ${nomeMes(corte)}, mas esta série só começa em ${nomeMes(atual.meses[0])}.`
    : "";
  titulo.textContent = previsto
    ? `${atual.nome}. ${janela} O azul vai até dezembro de 2025 e a faixa à direita é a previsão de 2026${simulacao}.`
    : `${atual.nome}. ${janela}${antesDaSerie}`;
  resumo.textContent = `${TEXTO[quebraAtual]} ${previsto ? "Previsão de janeiro a dezembro de 2026." : "Sem previsão: o histórico de valor pago tem três anos."}`;
  const itens = [["", "observado", ""]];
  if (previsto) {
    itens.push(
      ["tft", escala === 1 ? "TFT" : `TFT ${sinal}`, "tft"],
      ["lstm", escala === 1 ? "LSTM" : `LSTM ${sinal}`, "lstm"],
      ["anterior", "mesmo mês de 2025", "ano_anterior"],
    );
    if (sarima) itens.push(["sarima", "SARIMA", "sarima"], ["prophet", "Prophet", "prophet"]);
  }
  legenda.innerHTML = itens.map(([classe, texto, nome]) => {
    const apagada = valores.melhor && nome && valores.melhor !== nome ? "apagada" : "";
    return `<span class="${apagada}"><i class="amostra ${classe}"></i>${texto}</span>`;
  }).join("");
  caixaCenario.hidden = !previsto;
  caixaMeses.hidden = !previsto;
  if (previsto) {
    const extras = sarima ? "<th>SARIMA</th><th>Prophet</th>" : "";
    document.querySelector("#tabela thead tr").innerHTML = `<th>Mês</th><th>Mesmo mês de 2025</th><th>TFT</th><th>LSTM</th>${extras}`;
    corpo.innerHTML = atual.horizonte.map((mes, i) => `
      <tr>
        <td>${nomeMes(mes)}</td>
        <td>${formatarNumero(anterior[i])}</td>
        <td>${formatarNumero(tft[i])}</td>
        <td>${formatarNumero(lstm[i])}</td>
        ${sarima ? `<td>${formatarNumero(sarima[i])}</td><td>${formatarNumero(prophet[i])}</td>` : ""}
      </tr>
    `).join("");
  }
  escreverAnalise();
}

function periodos(meses, valores, modoTicket) {
  const quantidade = ans.estados.find((item) => item.sigla === estadoEl.value).observado;
  const periodosAno = [];
  for (let indice = 0; indice + 11 < meses.length; indice += 12) {
    const ano = meses[indice].slice(0, 4);
    if (modoTicket) {
      const inicio = ans.meses.indexOf(meses[indice]);
      const internacoes = soma(quantidade.slice(inicio, inicio + 12));
      const pago = soma(ans.valor.series[estadoEl.value].valor.slice(indice, indice + 12));
      periodosAno.push({ rotulo: ano, total: internacoes ? pago / internacoes : 0 });
    } else {
      periodosAno.push({ rotulo: ano, total: soma(valores.slice(indice, indice + 12)) });
    }
  }
  return periodosAno;
}

function celula(texto) {
  const item = document.createElement("td");
  item.textContent = texto;
  return item;
}

function paragrafo(rotulo, texto) {
  const item = document.createElement("p");
  item.innerHTML = rotulo ? `<strong>${rotulo}.</strong> ${texto}` : texto;
  return item;
}

function fraseMovimento(delta, base) {
  if (Math.abs(delta) < Math.abs(base) * 0.01) {
    return `fica praticamente no mesmo patamar, com diferença de ${numero.format(Math.round(Math.abs(delta)))}`;
  }
  const sentido = delta > 0 ? "sobe" : "cai";
  return `${sentido} ${numero.format(Math.round(Math.abs(delta)))} (${delta > 0 ? "+" : "−"}${pct1(base ? delta / base : 0)})`;
}

function escreverTabela(linhas, previsto) {
  const corpoAnual = document.querySelector("#tabela-anual tbody");
  document.querySelector("#tabela-anual thead tr").innerHTML = "<th>Ano</th><th>Internações</th><th>Contra o anterior</th><th>Contra a média</th>";
  const tituloColuna = document.querySelector("#tabela-anual thead th:nth-child(2)");
  corpoAnual.replaceChildren();
  tituloColuna.textContent = quebraAtual === "valor" ? "Valor pago" : quebraAtual === "ticket" ? "Ticket médio" : "Internações";
  const formatar = quebraAtual === "ticket"
    ? (valor) => valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : quebraAtual === "valor" ? reais : (valor) => numero.format(Math.round(valor));
  const media = linhas.reduce((total, linha) => total + linha.total, 0) / linhas.length;
  let anterior = null;
  linhas.forEach((linha) => {
    const tr = document.createElement("tr");
    if (linha.previsto) tr.className = "previsto";
    const contraAnterior = anterior === null ? "—" : `${linha.total >= anterior ? "+" : "−"}${pct1((linha.total - anterior) / anterior)}`;
    const contraMedia = `${linha.total >= media ? "+" : "−"}${pct1((linha.total - media) / media)}`;
    tr.append(celula(linha.rotulo), celula(formatar(linha.total)), celula(contraAnterior), celula(contraMedia));
    corpoAnual.appendChild(tr);
    if (!linha.previsto) anterior = linha.total;
  });
  return { media, ultimo: linhas.filter((linha) => !linha.previsto).at(-1).total };
}

function moverGrupo(quebra, grupo) {
  const serie = ans.quebras[quebra].series[estadoEl.value][grupo];
  const antes = soma(serie.ano_anterior);
  const depois = soma(serie.tft);
  return { grupo, antes, depois, delta: depois - antes };
}

function textoPorque(deltaTotal) {
  const sentido = Math.sign(deltaTotal);
  if (sentido === 0) return "O total previsto quase não muda.";
  const sexo = ans.quebras.sexo.grupos.map((grupo) => moverGrupo("sexo", grupo));
  const juntos = sexo.every((item) => Math.sign(item.delta) === sentido);
  const candidatos = [];
  if (!juntos) candidatos.push(...sexo);
  candidatos.push(...ans.quebras.carater.grupos.map((grupo) => moverGrupo("carater", grupo)));
  const diagnosticos = ans.quebras.diagnostico.grupos
    .filter((grupo) => grupo !== "Demais diagnósticos" && grupo !== "Sem diagnóstico")
    .map((grupo) => moverGrupo("diagnostico", grupo));
  candidatos.push(...diagnosticos);
  const noSentido = candidatos
    .filter((item) => Math.sign(item.delta) === sentido && (item.antes >= 100 || Math.abs(item.delta) >= 100))
    .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
    .slice(0, 3);
  const sem = moverGrupo("diagnostico", "Sem diagnóstico");
  const demais = moverGrupo("diagnostico", "Demais diagnósticos");
  const frases = noSentido.map((item) => `${item.grupo} ${item.delta > 0 ? "sobe" : "cai"} ${numero.format(Math.round(Math.abs(item.delta)))}`);
  let texto = "Cada série foi prevista à parte. ";
  texto += frases.length ? `O maior deslocamento no mesmo sentido é ${frases.join(", ")}.` : "Nenhum grupo nomeado acompanha esse movimento de forma clara.";
  texto += ` Sem diagnóstico ${sem.delta >= 0 ? "sobe" : "cai"} ${numero.format(Math.round(Math.abs(sem.delta)))}.`;
  texto += ` Demais diagnósticos ${demais.delta >= 0 ? "sobem" : "caem"} ${numero.format(Math.round(Math.abs(demais.delta)))}.`;
  if (juntos) texto += " Feminino e masculino se movem juntos, então o sexo não explica o total.";
  return texto;
}

function textoAcao(delta, ultimo, periodosAno) {
  const obstetricos = ["O800 parto normal", "O820 cesárea eletiva", "O829 cesárea", "O82 cesárea"];
  const parto = obstetricos.map((grupo) => moverGrupo("diagnostico", grupo));
  const baseParto = parto.reduce((total, item) => total + item.antes, 0);
  const deltaParto = parto.reduce((total, item) => total + item.delta, 0);
  const eletiva = moverGrupo("carater", "Eletiva");
  const acoes = [];
  const acima = periodosAno.slice(-3).every((item, indice, lista) => indice === 0 || item > lista[indice - 1]);
  if (delta > ultimo * 0.02) acoes.push("Preparar escala acima do último ano. A previsão não é um teto.");
  else if (delta < -ultimo * 0.02) acoes.push("Não abrir capacidade permanente. O nível previsto fica abaixo do último ano.");
  else acoes.push("Manter a escala do último ano. A previsão não pede outra expansão.");
  if (Math.abs(eletiva.delta) >= eletiva.antes * 0.02) acoes.push("Rever a fila eletiva. Esse grupo se move mais do que o ruído da própria série.");
  if (baseParto >= 100 && Math.abs(deltaParto) >= baseParto * 0.02) acoes.push("Rever leitos de obstetrícia. O movimento aparece nos partos nomeados.");
  if (acima && delta <= ultimo * 0.02) acoes.push("A alta recente não se repete no mesmo tamanho. O ponto de partida continua sendo o último ano.");
  return acoes.slice(0, 3);
}

function escreverSerieCurta(sigla, serie, nomeSerie) {
  const linhas = periodos(ans.meses, serie.observado, false);
  const nomesModelo = { tft: "o TFT", lstm: "o LSTM", sarima: "o SARIMA", prophet: "o Prophet", ano_anterior: "o mesmo mês do ano anterior" };
  const caminho = serie.melhor && serie[serie.melhor] ? serie[serie.melhor] : serie.tft;
  const nomeModelo = nomesModelo[serie.melhor] || "o TFT";
  const previsto = soma(caminho);
  const { media, ultimo } = escreverTabela(linhas, true);
  const delta = previsto - ultimo;
  const tr = document.createElement("tr");
  tr.className = "previsto";
  tr.append(
    celula("2026, previsão"),
    celula(numero.format(Math.round(previsto))),
    celula(`${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}`),
    celula(`${previsto >= media ? "+" : "−"}${pct1(media ? (previsto - media) / media : 0)}`),
  );
  document.querySelector("#tabela-anual tbody").appendChild(tr);
  const contraMedia = previsto >= media
    ? `${pct1((previsto - media) / media)} acima da média`
    : `${pct1((media - previsto) / media)} abaixo da média`;
  analiseTexto.append(
    paragrafo("", `${nomeEstado(sigla)}, ${nomeSerie}. Cada linha é um ano, de janeiro a dezembro. A média de ${numero.format(Math.round(media))} usa só os anos já observados.`),
    paragrafo("Previsão", `Em 2026, ${nomeModelo} soma ${numero.format(Math.round(previsto))}. Em relação a 2025, ${fraseMovimento(delta, ultimo)}. Esse nível fica ${contraMedia} dos anos desde 2015.`),
    paragrafo("", "Esta leitura é só desta série. Ela não explica o total de internações."),
  );
  if (fator() !== 1) analiseTexto.append(paragrafo("", "A simulação fica de fora desta leitura e da tabela."));
}

function escreverDinheiro(sigla) {
  const bloco = ans.valor.series[sigla];
  const quantidade = ans.estados.find((item) => item.sigla === sigla);
  const ticket = quebraAtual === "ticket";
  const linhas = periodos(ans.valor.meses, bloco.valor, ticket);
  const { media, ultimo } = escreverTabela(linhas, false);
  const formatar = ticket
    ? (valor) => valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : reais;
  const intro = `${nomeEstado(sigla)}. ${TEXTO[quebraAtual]} ${ticket ? "No gráfico, cada mês é o valor pago dividido pelas internações daquele mês. Na tabela, o ticket do ano usa a soma dos doze meses." : "Os números estão em reais da época, sem correção pela inflação."} A média de ${formatar(media)} usa 2023, 2024 e 2025.`;
  if (!bloco.valor_tft) {
    analiseTexto.append(
      paragrafo("", intro),
      paragrafo("Histórico", `Em 2025 o total foi ${formatar(ultimo)}, ${ultimo >= media ? `${pct1((ultimo - media) / media)} acima` : `${pct1((media - ultimo) / media)} abaixo`} da média desses três anos.`),
    );
    return;
  }
  const nomesModelo = { tft: "o TFT", lstm: "o LSTM", sarima: "o SARIMA", prophet: "o Prophet", ano_anterior: "o mesmo mês do ano anterior" };
  const chave = quebraAtual;
  const caminho = bloco[`${chave}_melhor`] && bloco[`${chave}_${bloco[`${chave}_melhor`]}`]
    ? bloco[`${chave}_${bloco[`${chave}_melhor`]}`]
    : bloco[`${chave}_tft`];
  const nomeModelo = nomesModelo[bloco[`${chave}_melhor`]] || "o TFT";
  const n0 = soma(quantidade.observado.slice(-12));
  const n1 = soma(quantidade.tft);
  const v0 = soma(bloco.valor.slice(-12));
  const v1 = soma(bloco.valor_tft);
  const previsto = ticket ? soma(caminho) / caminho.length : soma(caminho);
  const delta = previsto - ultimo;
  const tr = document.createElement("tr");
  tr.className = "previsto";
  tr.append(
    celula("2026, previsão"),
    celula(formatar(previsto)),
    celula(`${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}`),
    celula(`${previsto >= media ? "+" : "−"}${pct1(media ? (previsto - media) / media : 0)}`),
  );
  document.querySelector("#tabela-anual tbody").appendChild(tr);
  const contraMedia = previsto >= media
    ? `${pct1((previsto - media) / media)} acima da média`
    : `${pct1((media - previsto) / media)} abaixo da média`;
  analiseTexto.append(
    paragrafo("", intro),
    paragrafo("Previsão", `${ticket ? `Em 2026, ${nomeModelo} deixa o ticket médio dos doze meses em ${formatar(previsto)}` : `Em 2026, ${nomeModelo} soma ${formatar(previsto)}`}. Em relação a 2025, ${delta >= 0 ? "sobe" : "cai"} ${formatar(Math.abs(delta))} (${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}). Esse nível fica ${contraMedia} de 2023 a 2025. A rede usa 12 meses de memória, porque o valor pago só existe desde 2023.`),
  );
  if (!ticket) {
    const t0 = n0 ? v0 / n0 : 0;
    const t1 = n1 ? v1 / n1 : 0;
    const efeitoVolume = (n1 - n0) * t0;
    const efeitoTicket = n0 * (t1 - t0);
    const parte = (valor) => valor < 0 ? `reduz ${reais(Math.abs(valor))}` : `responde por ${reais(valor)}`;
    analiseTexto.append(paragrafo(
      "Quantidade e ticket",
      `${bloco.valor_melhor && bloco.valor_melhor !== "tft" ? "Isto é a composição do TFT, não da linha forte. " : ""}A variação do valor pago é ${reais(v1 - v0)}. A quantidade de internações ${parte(efeitoVolume)} e o ticket médio ${parte(efeitoTicket)}. O ticket passa de ${t0.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 })} para ${t1.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 })}.`,
    ));
  }
  if (fator() !== 1) analiseTexto.append(paragrafo("", "A simulação fica de fora desta leitura e da tabela."));
}

function avaliacaoDaAba() {
  const atual = serieAtual();
  if (quebraAtual === "total") {
    return { serie: atual.valores, avaliacao: ans.avaliacao, unidade: "internações por mês", ordem: ans.avaliacao.ordem };
  }
  if (quebraAtual === "valor" || quebraAtual === "ticket") {
    const bloco = ans.valor.avaliacao && ans.valor.avaliacao[quebraAtual];
    return bloco ? { serie: atual.valores, avaliacao: bloco, unidade: bloco.unidade, ordem: bloco.ordem } : null;
  }
  const quebra = ans.quebras[quebraAtual];
  const avaliacao = vistaTicket() ? quebra.avaliacao_ticket : quebra.avaliacao;
  if (!avaliacao) return null;
  const ordem = avaliacao.ordens ? avaliacao.ordens[grupoSelecionado()] : avaliacao.ordem;
  return { serie: atual.valores, avaliacao, unidade: avaliacao.unidade, ordem };
}

function escreverErroSerie() {
  const atual = avaliacaoDaAba();
  if (!atual || !atual.serie.erro || !atual.serie.melhor) return;
  const rotulos = { tft: "o TFT", lstm: "o LSTM", sarima: "o SARIMA", prophet: "o Prophet", ano_anterior: "o ano anterior" };
  const comRaiz = (nome, valor) => {
    const raiz = atual.serie.rmse && atual.serie.rmse[nome] != null ? ` (RMSE ${numero.format(atual.serie.rmse[nome])})` : "";
    return `${rotulos[nome]} ${numero.format(valor)}${raiz}`;
  };
  const outros = Object.entries(atual.serie.erro)
    .filter(([nome]) => nome !== atual.serie.melhor)
    .map(([nome, valor]) => comRaiz(nome, valor))
    .join(", ");
  const fora = ["tft", "lstm"].filter((nome) => atual.serie[nome] && atual.serie.erro[nome] == null);
  const nomesFora = fora.map((nome) => rotulos[nome]).join(" e ");
  const aviso = vistaTicket() && fora.length
    ? " O LSTM e o TFT desenhados são a previsão da quantidade dividida pela do valor. O valor tem três anos, curtos para um teste do TFT, então a conta fica entre o ano anterior, o SARIMA e o Prophet."
    : fora.length
      ? ` ${nomesFora.charAt(0).toUpperCase()}${nomesFora.slice(1)} ${fora.length > 1 ? "ficam" : "fica"} de fora da conta: com três anos de histórico, a memória usa a série inteira e não sobra um ano de teste.`
      : "";
  analiseTexto.appendChild(paragrafo(
    "Menor erro",
    `De ${atual.avaliacao.de} a ${atual.avaliacao.ate}, previstos sem esses meses no treino, ${rotulos[atual.serie.melhor]} errou em média ${comRaiz(atual.serie.melhor, atual.serie.erro[atual.serie.melhor]).replace(rotulos[atual.serie.melhor] + " ", "")} ${atual.unidade}. Os outros: ${outros}. A linha forte do gráfico é a de menor erro médio. ${atual.ordem}, escolhido na soma nacional desta série.${aviso}`,
  ));
}

function escreverAnalise() {
  analiseTexto.replaceChildren();
  const sigla = estadoEl.value;
  escreverErroSerie();
  const estado = ans.estados.find((item) => item.sigla === sigla);
  const dinheiroSemPrevisao = (quebraAtual === "valor" || quebraAtual === "ticket") && !ans.valor.series[sigla].valor_tft;
  document.querySelector("#analise h2").textContent = dinheiroSemPrevisao ? "Total do ano" : "Total do ano e a previsão";
  if (quebraAtual === "valor" || quebraAtual === "ticket") {
    escreverDinheiro(sigla);
    return;
  }
  if (quebraAtual === "obito" || quebraAtual === "uti") {
    escreverSerieCurta(sigla, ans.quebras[quebraAtual].series[sigla][grupoSelecionado()], grupoSelecionado());
    return;
  }
  if (operadora()) {
    escreverOperadora(sigla);
    return;
  }
  const linhas = periodos(ans.meses, estado.observado, false);
  const nomesModelo = { tft: "o TFT", lstm: "o LSTM", sarima: "o SARIMA", prophet: "o Prophet", ano_anterior: "o mesmo mês de 2024" };
  const vencedor = quebraAtual === "total" && estado.melhor && estado[estado.melhor] ? estado[estado.melhor] : null;
  const previsto = soma(vencedor || estado.tft);
  const { media, ultimo } = escreverTabela(linhas, true);
  const delta = previsto - ultimo;
  const tr = document.createElement("tr");
  tr.className = "previsto";
  tr.append(
    celula("2026, previsão"),
    celula(numero.format(Math.round(previsto))),
    celula(`${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}`),
    celula(`${previsto >= media ? "+" : "−"}${pct1(media ? (previsto - media) / media : 0)}`),
  );
  document.querySelector("#tabela-anual tbody").appendChild(tr);
  const contraMedia = previsto >= media
    ? `${pct1((previsto - media) / media)} acima da média`
    : `${pct1((media - previsto) / media)} abaixo da média`;
  const tres = linhas.slice(-3).map((item) => item.rotulo).join(", ");
  const direcao = linhas.slice(-3).every((item, i, lista) => i === 0 || item.total >= lista[i - 1].total)
    ? "em alta"
    : linhas.slice(-3).every((item, i, lista) => i === 0 || item.total <= lista[i - 1].total)
      ? "em queda"
      : "oscilando";
  analiseTexto.append(
    paragrafo("", `${nomeEstado(sigla)}. Cada linha é um ano, de janeiro a dezembro. A média de ${numero.format(Math.round(media))} usa só os anos já observados.`),
    paragrafo("Previsão", `Em 2026, ${nomesModelo[vencedor ? estado.melhor : "tft"]} soma ${numero.format(Math.round(previsto))} internações. Em relação a 2025, ${fraseMovimento(delta, ultimo)}. Esse nível fica ${contraMedia} dos anos desde 2015. Os anos ${tres} vieram ${direcao}.`),
    paragrafo("Peso aparente", vencedor && estado.melhor !== "tft" ? `Isto é a composição do TFT, não da linha forte. ${textoPorque(soma(estado.tft) - ultimo)}` : textoPorque(soma(estado.tft) - ultimo)),
  );
  const lista = document.createElement("ul");
  const acoes = textoAcao(delta, ultimo, linhas.slice(-3).map((item) => item.total));
  (vencedor && estado.melhor !== "tft" ? acoes.slice(0, 1) : acoes).forEach((acao) => {
    const item = document.createElement("li");
    item.textContent = acao;
    lista.appendChild(item);
  });
  const tituloAcao = document.createElement("h3");
  tituloAcao.textContent = "O que dá para preparar";
  analiseTexto.append(tituloAcao, lista, paragrafo("", "As ações são hipóteses de organização do serviço. A série não demonstra a causa clínica."));
  if (fator() !== 1) analiseTexto.append(paragrafo("", "A simulação fica de fora desta leitura e da tabela."));
}

abas.addEventListener("click", (evento) => {
  const botao = evento.target.closest("button");
  if (!botao) return;
  quebraAtual = botao.dataset.quebra;
  abas.querySelectorAll("button").forEach((item) => item.classList.toggle("ativa", item === botao));
  desenhar();
});
function ticketDoAnoMes(serie) {
  const inicio = ans.meses.indexOf(ans.valor.meses[0]);
  return ans.valor.meses.map((_, indice) => {
    const quantidade = serie.observado[inicio + indice];
    return quantidade ? serie.valor[indice] / quantidade : 0;
  }).slice(-12);
}

function ticketDoAno(serie, ano) {
  const corte = ans.meses.indexOf(ans.valor.meses[0]);
  let pago = 0;
  let quantidade = 0;
  ans.meses.forEach((mes, indice) => {
    if (!mes.startsWith(String(ano)) || indice < corte) return;
    pago += serie.valor[indice - corte];
    quantidade += serie.observado[indice];
  });
  return quantidade ? pago / quantidade : null;
}

function escreverOperadora(sigla) {
  const grupo = grupoSelecionado();
  const serie = ans.quebras[quebraAtual].series[sigla][grupo];
  const linhas = periodos(ans.meses, serie.observado, false);
  const visto = vistaTicket();
  const corpoAnual = document.querySelector("#tabela-anual tbody");
  document.querySelector("#tabela-anual thead tr").innerHTML = "<th>Ano</th><th>Internações</th><th>Ticket médio</th><th>Contra o anterior</th><th>Contra a média</th>";
  corpoAnual.replaceChildren();
  const base = visto
    ? linhas.map((linha) => ticketDoAno(serie, linha.rotulo)).filter((item) => item != null)
    : linhas.map((linha) => linha.total);
  const media = base.reduce((total, valor) => total + valor, 0) / base.length;
  let anterior = null;
  linhas.forEach((linha) => {
    const ticket = ticketDoAno(serie, linha.rotulo);
    const atual = visto ? ticket : linha.total;
    const contraAnterior = anterior == null || atual == null ? "—" : `${atual >= anterior ? "+" : "−"}${pct1((atual - anterior) / anterior)}`;
    const contraMedia = atual == null ? "—" : `${atual >= media ? "+" : "−"}${pct1((atual - media) / media)}`;
    const tr = document.createElement("tr");
    tr.append(celula(linha.rotulo), celula(numero.format(Math.round(linha.total))), celula(ticket == null ? "—" : reaisCentavos(ticket)), celula(contraAnterior), celula(contraMedia));
    corpoAnual.appendChild(tr);
    if (atual != null) anterior = atual;
  });
  const nomesModelo = { tft: "o TFT", lstm: "o LSTM", sarima: "o SARIMA", prophet: "o Prophet", ano_anterior: "o mesmo mês do ano anterior" };
  const contagem = serie.melhor && serie[serie.melhor] ? serie[serie.melhor] : serie.tft;
  const nomeContagem = nomesModelo[serie.melhor] || "o TFT";
  const ticketSerie = serie.ticket_melhor === "ano_anterior"
    ? ticketDoAnoMes(serie)
    : (serie[`ticket_${serie.ticket_melhor}`] || null);
  const nomeTicket = nomesModelo[serie.ticket_melhor] || "o ano anterior";
  const quantidadePrevista = soma(contagem);
  const ticketPrevisto = visto && ticketSerie
    ? soma(ticketSerie) / ticketSerie.length
    : (soma(serie.tft) ? soma(serie.valor_tft) / soma(serie.tft) : null);
  const ultimo = visto ? ticketDoAno(serie, linhas.at(-1).rotulo) : linhas.at(-1).total;
  const previsto = visto ? ticketPrevisto : quantidadePrevista;
  const delta = previsto - ultimo;
  const tr = document.createElement("tr");
  tr.className = "previsto";
  tr.append(
    celula("2026, previsão"),
    celula(numero.format(Math.round(quantidadePrevista))),
    celula(ticketPrevisto == null ? "—" : reaisCentavos(ticketPrevisto)),
    celula(`${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}`),
    celula(`${previsto >= media ? "+" : "−"}${pct1(media ? (previsto - media) / media : 0)}`),
  );
  corpoAnual.appendChild(tr);
  const explicacao = quebraAtual === "porte"
    ? "O porte é o da operadora no cadastro da ANS."
    : "Cooperativa médica, medicina de grupo, seguradora e autogestão ficam nomeadas. Demais reúne o restante.";
  const medida = visto ? "o ticket" : "a quantidade";
  const distancia = visto ? reaisCentavos(Math.abs(delta)) : numero.format(Math.round(Math.abs(delta)));
  const contraMedia = previsto >= media
    ? `${pct1((previsto - media) / media)} acima da média`
    : `${pct1((media - previsto) / media)} abaixo da média`;
  analiseTexto.append(
    paragrafo("", `${nomeEstado(sigla)}, ${grupo}. ${explicacao} O ticket é o valor pago dividido pelas internações, em reais da época, e só existe a partir de 2023.`),
    paragrafo("Previsão", `${visto
      ? `Em 2026, ${nomeTicket} deixa o ticket médio dos doze meses em ${reaisCentavos(ticketPrevisto)}`
      : `Em 2026, ${nomeContagem} soma ${numero.format(Math.round(quantidadePrevista))} internações`}. Em relação a 2025, ${medida} ${delta >= 0 ? "sobe" : "cai"} ${distancia} (${delta >= 0 ? "+" : "−"}${pct1(ultimo ? delta / ultimo : 0)}). Esse nível fica ${contraMedia}.`),
  );
  if (fator() !== 1) analiseTexto.append(paragrafo("", "A simulação fica de fora desta leitura e da tabela."));
}

function reaisCentavos(valor) {
  return valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

estadoEl.addEventListener("change", desenhar);
grupoEl.addEventListener("change", desenhar);
vistaEl.addEventListener("change", desenhar);
inicioEl.addEventListener("change", desenhar);
cenarioEl.addEventListener("input", desenhar);

fetch("dados/ans.json?v=14")
  .then((resposta) => {
    if (!resposta.ok) throw new Error("tabela ausente");
    return resposta.json();
  })
  .then((dados) => {
    ans = dados;
    const ordenados = [...dados.estados].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    estadoEl.innerHTML = ordenados.map((uf) => `<option value="${uf.sigla}">${uf.nome}</option>`).join("");
    estadoEl.value = "MG";
    desenhar();
  })
  .catch(() => {
    resumo.textContent = "Não foi possível ler a série da ANS.";
  });
