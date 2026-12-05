const estadoEl = document.querySelector("#estado");
const inicioEl = document.querySelector("#inicio");
const cenarioEl = document.querySelector("#cenario");
const cenarioValor = document.querySelector("#cenario-valor");
const abas = document.querySelector("#abas");
const svg = document.querySelector("#grafico");
const titulo = document.querySelector("#titulo-grafico");
const legenda = document.querySelector("#legenda");
const resumo = document.querySelector("#resumo");
const leitura = document.querySelector("#leitura");
const corpo = document.querySelector("#tabela-anual tbody");

const TEXTO = {
  total: "Nascidos vivos com menos de 2.500 g.",
  pre_termo: "Nascidos vivos prematuros com baixo peso.",
  a_termo: "Nascidos vivos a termo com baixo peso.",
  pos_termo: "Nascidos vivos pós-termo com baixo peso.",
};

let dados = null;
let quebraAtual = "total";

function inteiro(valor) {
  return Math.round(valor).toLocaleString("pt-BR");
}

function delta(valor) {
  const sinal = valor > 0 ? "+" : "";
  return `${sinal}${Math.round(valor).toLocaleString("pt-BR")}`;
}

function media(valores) {
  return valores.reduce((soma, item) => soma + item, 0) / valores.length;
}

function fator() {
  return 1 + Number(cenarioEl.value) / 100;
}

function estadoAtual() {
  const lista = dados.quebras[quebraAtual];
  return lista.find((item) => item.sigla === estadoEl.value);
}

function aplicar(valores) {
  const escala = fator();
  return valores.map((valor) => Math.max(0, valor * escala));
}

function desenhar() {
  if (!dados) return;
  const estado = estadoAtual();
  const escala = fator();
  const corte = Number(inicioEl.value);
  const primeiro = dados.anos.findIndex((ano) => ano >= corte);
  const anos = dados.anos.slice(primeiro).concat(dados.horizonte);
  const observado = estado.observado.slice(primeiro);
  const tft = aplicar(estado.tft);
  const lstm = aplicar(estado.lstm);
  const ancora = estado.ancora;
  const largura = 1000;
  const altura = 480;
  const margem = { topo: 16, direita: 16, baixo: 36, esquerda: 72 };
  const internoL = largura - margem.esquerda - margem.direita;
  const internoA = altura - margem.topo - margem.baixo;
  const todos = observado.concat(tft, lstm, ancora);
  const minimo = Math.min(...todos);
  const maximo = Math.max(...todos);
  const folga = (maximo - minimo) * 0.08 || 1;
  const y0 = Math.max(0, minimo - folga);
  const y1 = maximo + folga;
  const xDe = (indice) => margem.esquerda + (indice + 0.5) * (internoL / anos.length);
  const yDe = (valor) => margem.topo + (1 - (valor - y0) / (y1 - y0)) * internoA;
  const inicioPrevisao = observado.length;
  const faixa = `M ${xDe(inicioPrevisao) - internoL / anos.length / 2} ${margem.topo} H ${largura - margem.direita} V ${margem.topo + internoA} H ${xDe(inicioPrevisao) - internoL / anos.length / 2} Z`;
  const linha = (valores, deslocamento, cor, extra) => {
    const d = valores.map((valor, i) => `${i === 0 ? "M" : "L"} ${xDe(i + deslocamento).toFixed(1)} ${yDe(valor).toFixed(1)}`).join(" ");
    return `<path d="${d}" fill="none" stroke="${cor}" stroke-width="2.2" ${extra}></path>`;
  };
  let grade = "";
  for (let i = 0; i <= 4; i += 1) {
    const valor = y0 + ((y1 - y0) * i) / 4;
    const y = yDe(valor);
    grade += `<line x1="${margem.esquerda}" x2="${largura - margem.direita}" y1="${y}" y2="${y}" stroke="#efe8dc"></line>`;
    grade += `<text x="${margem.esquerda - 8}" y="${y + 4}" text-anchor="end" fill="#57534e" font-size="12">${inteiro(valor)}</text>`;
  }
  const passo = anos.length > 24 ? 5 : anos.length > 16 ? 2 : 1;
  let datas = "";
  anos.forEach((ano, i) => {
    if (i % passo !== 0 && i !== anos.length - 1) return;
    datas += `<text x="${xDe(i).toFixed(1)}" y="${margem.topo + internoA + 18}" text-anchor="middle" fill="#57534e" font-size="12">${ano}</text>`;
  });
  svg.setAttribute("viewBox", `0 0 ${largura} ${altura}`);
  svg.innerHTML = `<rect width="${largura}" height="${altura}" fill="#fffcf7"></rect>${grade}<path d="${faixa}" fill="#f8efe3"></path>${linha(observado, 0, "#1f4e79", "")}${linha(ancora, inicioPrevisao, "#6b7280", 'stroke-dasharray="5 4"')}${linha(tft, inicioPrevisao, "#c45911", "")}${linha(lstm, inicioPrevisao, "#3f6b24", "")}${datas}`;
  const sinal = escala === 1 ? "0%" : `${escala > 1 ? "+" : ""}${Math.round((escala - 1) * 100)}%`;
  cenarioValor.textContent = sinal;
  titulo.textContent = `${estado.nome}. De ${anos[0]} a ${anos[anos.length - 1]}. O azul vai até 2024 e a faixa à direita é a previsão de 2025 a 2034, com simulação de ${sinal}.`;
  resumo.textContent = `${TEXTO[quebraAtual]} Previsão de 2025 a 2034.`;
  legenda.innerHTML = [
    ["", "observado"],
    ["tft", escala === 1 ? "TFT" : `TFT ${sinal}`],
    ["lstm", escala === 1 ? "LSTM" : `LSTM ${sinal}`],
    ["anterior", "último ano, repetido"],
  ].map(([classe, texto]) => `<span><i class="amostra ${classe}"></i>${texto}</span>`).join("");
  escreverTabela(estado);
}

function escreverTabela(estado) {
  const observado = estado.observado;
  const base = media(observado);
  const ultimo = observado[observado.length - 1];
  const corte = Number(inicioEl.value);
  corpo.replaceChildren();
  dados.anos.forEach((ano, i) => {
    if (ano < corte) return;
    const valor = observado[i];
    const anterior = i === 0 ? null : observado[i - 1];
    const tr = document.createElement("tr");
    [String(ano), inteiro(valor), anterior === null ? "—" : delta(valor - anterior), delta(valor - base)].forEach((texto) => {
      const td = document.createElement("td");
      td.textContent = texto;
      tr.appendChild(td);
    });
    corpo.appendChild(tr);
  });
  dados.horizonte.forEach((ano, i) => {
    const valor = estado.tft[i];
    const anterior = i === 0 ? ultimo : estado.tft[i - 1];
    const tr = document.createElement("tr");
    tr.className = "previsto";
    [String(ano), inteiro(valor), delta(valor - anterior), delta(valor - base)].forEach((texto) => {
      const td = document.createElement("td");
      td.textContent = texto;
      tr.appendChild(td);
    });
    corpo.appendChild(tr);
  });
  const fimTft = estado.tft[estado.tft.length - 1];
  const fimLstm = estado.lstm[estado.lstm.length - 1];
  const mediaTft = media(estado.tft);
  leitura.textContent = `${estado.nome}. Em 2024, ${inteiro(ultimo)} nascidos vivos com baixo peso. A média de 2000 a 2024 é ${inteiro(base)}. Na previsão, o TFT termina 2034 em ${inteiro(fimTft)} (${delta(fimTft - ultimo)} contra 2024) e a média de 2025 a 2034 fica em ${inteiro(mediaTft)}. O LSTM termina 2034 em ${inteiro(fimLstm)}. As linhas em destaque são o TFT.`;
}

fetch("dados/baixo_peso.json")
  .then((resposta) => {
    if (!resposta.ok) throw new Error("tabela ausente");
    return resposta.json();
  })
  .then((lido) => {
    dados = lido;
    const lista = lido.quebras.total;
    estadoEl.innerHTML = lista.map((item) => `<option value="${item.sigla}">${item.nome}</option>`).join("");
    estadoEl.value = "BR";
    desenhar();
  })
  .catch(() => {
    resumo.textContent = "Não foi possível ler a série de baixo peso.";
  });

abas.addEventListener("click", (evento) => {
  const botao = evento.target.closest("button");
  if (!botao) return;
  quebraAtual = botao.dataset.quebra;
  abas.querySelectorAll("button").forEach((item) => item.classList.toggle("ativa", item === botao));
  desenhar();
});

estadoEl.addEventListener("change", desenhar);
inicioEl.addEventListener("change", desenhar);
cenarioEl.addEventListener("input", desenhar);
