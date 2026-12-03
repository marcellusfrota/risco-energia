// Luzômetro: uma informação por tela, em sequência rolável (spec de 2026-12-02).
// Sem dependências; tudo o que vem dos dados entra por textContent, nunca por innerHTML.
'use strict';

const DADOS = JSON.parse(document.getElementById('dados').textContent);
const FICHA = DADOS.ficha;
const PERFIL = DADOS.perfil_meses;
const PREV = DADOS.previsao;
const NS = 'http://www.w3.org/2000/svg';
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
const MESES_LONGOS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
  'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
const ICONES_CAUSAS = ['natureza', 'chave', 'carro', 'outras']; // ordem de DADOS.nomes_causas
const CEARA = 'ce';
const ORDEM = ['horas', 'posicao', 'semana', 'mes', 'meses', 'causas', 'circuitos', 'sobre'];
const NOMES_TELAS = {
  horas: 'Horas', posicao: 'Posição', semana: 'Semana', mes: 'Mês',
  meses: 'Meses', causas: 'Causas', circuitos: 'Circuitos', sobre: 'Sobre',
};
const TITULO_PAGINA = 'Luzômetro · a energia da sua cidade, mês a mês';
const CENTRALIZADAS = new Set(['horas', 'posicao', 'semana', 'mes']); // D-027

const vista = document.getElementById('vista');
const barra = document.getElementById('barra');
const barraLocal = document.getElementById('barra-local');
const progresso = document.getElementById('progresso');
const preenchimentoProgresso = document.getElementById('progresso-preenchimento');
const anuncio = document.getElementById('anuncio');
const dica = document.getElementById('dica');
const movimentoReduzido = matchMedia('(prefers-reduced-motion: reduce)');

const normalizar = (t) => t.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase().trim();
const porCodigo = new Map(DADOS.municipios.map((m) => [m.codigo, m]));
const porNome = new Map(DADOS.municipios.map((m) => [normalizar(m.nome), m]));
const ordemTexto = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' });
const ESTADO = { ...DADOS.estado, nome: 'Ceará', codigo: CEARA };

// ---------- Formatação ----------

const num = (x, casas = 1) => (x == null ? '—'
  : x.toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas }));
const inteiro = (x) => (x == null ? '—' : Math.round(x).toLocaleString('pt-BR'));
const pct = (x) => (x == null ? '—' : `${Math.round(x * 100).toLocaleString('pt-BR')}%`);
const maiuscula = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const plural = (n, um, varios) => (n === 1 ? um : varios);

// ---------- Construção de elementos ----------

function el(tag, attrs = {}, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  for (const f of filhos) if (f != null) e.append(f);
  return e;
}

function s(tag, attrs = {}) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, String(v));
  return e;
}

function texto(x, y, conteudo, attrs = {}) {
  const t = s('text', { x, y, ...attrs });
  t.textContent = conteudo;
  return t;
}

function icone(nome, classe = 'icone') {
  const svg = s('svg', { class: classe, 'aria-hidden': 'true', focusable: 'false' });
  svg.append(s('use', { href: `#i-${nome}` }));
  return svg;
}

// ---------- Dica flutuante (complementa; os valores também estão em texto ou tabela) ----------

function mostrarDica(valor, rotulo, x, y) {
  dica.replaceChildren(el('strong', { text: valor }), el('span', { text: rotulo }));
  dica.hidden = false;
  const { width, height } = dica.getBoundingClientRect();
  const esquerda = Math.min(Math.max(x + 12, 8), innerWidth - width - 8);
  const topo = y - height - 12 < 8 ? y + 16 : y - height - 12;
  dica.style.left = `${esquerda}px`;
  dica.style.top = `${topo}px`;
}
const esconderDica = () => { dica.hidden = true; };

function ligarDica(alvo, valor, rotulo) {
  alvo.addEventListener('pointermove', (e) => mostrarDica(valor, rotulo, e.clientX, e.clientY));
  alvo.addEventListener('pointerleave', esconderDica);
  alvo.addEventListener('focus', () => {
    const r = alvo.getBoundingClientRect();
    mostrarDica(valor, rotulo, r.left + r.width / 2, r.top);
  });
  alvo.addEventListener('blur', esconderDica);
}

// ---------- Tabela ordenável (botões nos cabeçalhos, aria-sort, mover as linhas) ----------

let tabelas = 0;
function tabelaOrdenavel({ legenda, colunas, linhas, ordemInicial }) {
  const id = `tabela-${++tabelas}`;
  const tabela = el('table', { id });
  tabela.append(el('caption', { id: `${id}-legenda`, text: legenda }));
  const cab = el('tr');
  for (const c of colunas) {
    const botao = el('button', { type: 'button', commandfor: id, command: '--ordenar', 'aria-description': 'Ordenável' },
      document.createTextNode(c.rotulo));
    const seta = s('svg', { class: 'icone-ordem', viewBox: '0 0 12 12', 'aria-hidden': 'true' });
    seta.append(s('path', { d: 'M6 2 L10 8 H2 Z', fill: 'currentColor' }));
    botao.append(seta);
    cab.append(el('th', { scope: 'col', class: c.tipo === 'numero' ? 'num' : null, 'data-tipo': c.tipo }, botao));
  }
  const corpo = el('tbody');
  for (const linha of linhas) {
    const tr = el('tr', { class: linha.oculto ? 'oculto' : null });
    colunas.forEach((c, i) => {
      const bruto = linha.valores[i];
      const conteudo = c.formatar ? c.formatar(bruto, linha) : bruto;
      const attrs = { class: c.tipo === 'numero' ? 'num' : null, 'data-valor': bruto ?? '' };
      tr.append(i === 0 ? el('th', { scope: 'row', ...attrs }, conteudo) : el('td', attrs, conteudo));
    });
    corpo.append(tr);
  }
  tabela.append(el('thead', {}, cab), corpo);

  const ordenar = (botao, direcaoForcada) => {
    const th = botao.closest('th');
    const direcao = direcaoForcada ?? (th.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending');
    for (const h of cab.cells) h.removeAttribute('aria-sort');
    th.setAttribute('aria-sort', direcao);
    const i = th.cellIndex;
    const numero = th.dataset.tipo === 'numero';
    const fator = direcao === 'ascending' ? 1 : -1;
    const valor = (tr) => tr.cells[i].dataset.valor;
    const ordenadas = [...corpo.rows].sort((a, b) => {
      const va = valor(a); const vb = valor(b);
      if (va === '' || vb === '') return (va === '') - (vb === ''); // vazios sempre no fim
      return fator * (numero ? Number(va) - Number(vb) : ordemTexto.compare(va, vb));
    });
    for (const tr of ordenadas) (corpo.moveBefore ? corpo.moveBefore(tr, null) : corpo.append(tr));
    if (!direcaoForcada) {
      anuncio.textContent = `Ordenado por ${botao.textContent.trim()}, ` +
        `${direcao === 'ascending' ? 'crescente' : 'decrescente'}, ${ordenadas.length} linhas`;
    }
  };
  tabela.addEventListener('command', (e) => { if (e.command === '--ordenar') ordenar(e.source); });
  if (!('commandForElement' in HTMLButtonElement.prototype)) {
    for (const b of cab.querySelectorAll('button')) b.addEventListener('click', () => ordenar(b));
  }
  if (ordemInicial) ordenar(cab.cells[ordemInicial.coluna].querySelector('button'), ordemInicial.direcao);

  return el('div', { class: 'tabela-envoltorio', role: 'region', tabindex: 0, 'aria-labelledby': `${id}-legenda` }, tabela);
}

// ---------- Gráficos ----------

function reguaCidades(selecionado) {
  // Largura do desenho perto da largura real, para o texto não encolher no celular.
  const L = Math.round(Math.min(640, Math.max(300, innerWidth - 48)));
  const A = 150; const m = 10; const base = 112;
  const valores = DADOS.municipios.filter((x) => x.horas != null);
  const horas = valores.map((x) => x.horas);
  const max = Math.ceil(Math.max(...horas) / 10) * 10;
  const passo = max > 60 ? 20 : 10;
  const px = (v) => m + (v / max) * (L - 2 * m);
  const svg = s('svg', { viewBox: `0 0 ${L} ${A}`, class: 'regua', role: 'img' });
  svg.append(s('line', { class: 'eixo', x1: m, x2: L - m, y1: base, y2: base }));
  for (let v = 0; v <= max; v += passo) {
    svg.append(s('line', { class: 'eixo', x1: px(v), x2: px(v), y1: base, y2: base + 5 }));
    svg.append(texto(px(v), base + 26, `${v} h`, { 'text-anchor': 'middle', class: 'escala' }));
  }
  const tracos = new Map();
  for (const x of valores) {
    if (selecionado && x.codigo === selecionado.codigo) continue;
    const t = s('line', { class: 'traco', x1: px(x.horas), x2: px(x.horas), y1: 52, y2: base });
    tracos.set(x.codigo, t);
    svg.append(t);
  }
  if (selecionado && selecionado.horas != null) {
    const xs = px(selecionado.horas);
    svg.append(s('line', { class: 'destaque', x1: xs, x2: xs, y1: 30, y2: base }));
    const ancora = xs < 110 ? 'start' : xs > L - 110 ? 'end' : 'middle';
    svg.append(texto(xs, 18, `${selecionado.nome}: ${num(selecionado.horas)} h`,
      { 'text-anchor': ancora, class: 'rotulo-destaque' }));
  }
  const n = valores.length;
  const faixa = `de ${num(Math.min(...horas))} a ${num(Math.max(...horas))} horas por consumidor`;
  svg.setAttribute('aria-label', selecionado
    ? `${selecionado.nome}: ${num(selecionado.horas)} horas por consumidor. As ${n} cidades vão ${faixa}.`
    : `Horas sem energia nas ${n} cidades do Ceará, ${faixa}.`);

  // Ponteiro: acha a cidade mais próxima (os traços são finos demais para mirar).
  let ativo = null;
  svg.addEventListener('pointermove', (e) => {
    const r = svg.getBoundingClientRect();
    const v = ((e.clientX - r.left) / r.width * L - m) / (L - 2 * m) * max;
    let melhor = valores[0];
    for (const x of valores) if (Math.abs(x.horas - v) < Math.abs(melhor.horas - v)) melhor = x;
    if (ativo) ativo.classList.remove('ativo');
    ativo = tracos.get(melhor.codigo) ?? null;
    if (ativo) ativo.classList.add('ativo');
    svg.dataset.codigo = melhor.codigo;
    mostrarDica(`${num(melhor.horas)} h`, melhor.nome, e.clientX, e.clientY);
  });
  svg.addEventListener('pointerleave', () => {
    if (ativo) ativo.classList.remove('ativo');
    esconderDica();
  });
  svg.addEventListener('click', () => {
    if (svg.dataset.codigo) location.hash = `m=${svg.dataset.codigo}`;
  });
  return el('figure', { class: 'grafico' }, svg,
    el('figcaption', { text: 'Cada traço é uma cidade. Passe o dedo ou o ponteiro para ver o nome; toque para abrir a cidade.' }));
}

function colunasMeses(fracoes, titulo) {
  const L = 360; const A = 206; const esq = 38; const dir = 6; const topo = 22; const base = 170;
  const max = Math.max(...fracoes, 0.01);
  const passo = max > 0.25 ? 0.1 : 0.05;
  const teto = Math.ceil(max / passo) * passo;
  const y = (v) => base - (v / teto) * (base - topo);
  const banda = (L - esq - dir) / 12;
  const largura = Math.min(22, banda * 0.66);
  const svg = s('svg', { viewBox: `0 0 ${L} ${A}`, class: 'colunas', role: 'group', 'aria-label': titulo });
  for (let v = 0; v <= teto + 1e-9; v += passo) {
    svg.append(s('line', { class: v === 0 ? 'eixo' : 'grade', x1: esq, x2: L - dir, y1: y(v), y2: y(v) }));
    svg.append(texto(esq - 6, y(v) + 4, pct(v), { 'text-anchor': 'end', class: 'escala' }));
  }
  const iMax = fracoes.indexOf(Math.max(...fracoes));
  fracoes.forEach((f, i) => {
    const cx = esq + banda * i + banda / 2;
    const h = base - y(f);
    const r = Math.min(4, h);
    const x0 = cx - largura / 2;
    const g = s('g', { tabindex: 0, role: 'img', 'aria-label': `${MESES_LONGOS[i]}: ${pct(f)} das horas` });
    g.append(s('rect', { class: 'alvo', x: esq + banda * i, y: topo, width: banda, height: base - topo }));
    if (h > 0) {
      g.append(s('path', {
        class: i === iMax ? 'barra pico' : 'barra',
        d: `M${x0},${base} V${base - h + r} Q${x0},${base - h} ${x0 + r},${base - h} ` +
           `H${x0 + largura - r} Q${x0 + largura},${base - h} ${x0 + largura},${base - h + r} V${base} Z`,
      }));
    }
    svg.append(g);
    svg.append(texto(cx, base + 22, MESES[i], { 'text-anchor': 'middle', class: 'escala' }));
    if (i === iMax) {
      svg.append(texto(cx, y(f) - 8, pct(f), { 'text-anchor': 'middle', class: 'rotulo-destaque' }));
    }
    ligarDica(g, pct(f), `das horas sem energia em ${MESES_LONGOS[i]}`);
  });
  const tabela = el('table', {},
    el('thead', {}, el('tr', {}, el('th', { scope: 'col', text: 'Mês' }),
      el('th', { scope: 'col', class: 'num', text: 'Parte das horas' }))),
    el('tbody', {}, ...fracoes.map((f, i) => el('tr', {},
      el('th', { scope: 'row', text: maiuscula(MESES_LONGOS[i]) }), el('td', { class: 'num', text: pct(f) })))));
  return el('figure', { class: 'grafico' }, svg,
    el('details', { class: 'tabela-grafico' }, el('summary', { text: 'Ver como tabela' }), tabela));
}

function barraChance(valor, valorEstado) {
  const preenchimento = el('span', { class: 'chance-preenchimento' });
  preenchimento.style.inlineSize = `${(valor ?? 0) * 100}%`;
  const trilha = el('div', { class: 'chance-trilha', 'aria-hidden': 'true' }, preenchimento);
  if (valorEstado != null) {
    const marca = el('span', { class: 'chance-marca' });
    marca.style.insetInlineStart = `${valorEstado * 100}%`;
    trilha.append(marca);
  }
  return trilha;
}

function listaCausas(fracoes) {
  const itens = DADOS.textos_causas
    .map((t, i) => ({ ...t, fracao: fracoes[i], icone: ICONES_CAUSAS[i], outras: i === ICONES_CAUSAS.length - 1 }))
    .sort((a, b) => a.outras - b.outras || b.fracao - a.fracao);
  return el('ul', { class: 'causas' }, ...itens.map((c) => {
    const preenchimento = el('span', { class: 'causa-preenchimento' });
    preenchimento.style.inlineSize = `${Math.max(0, Math.min(1, c.fracao)) * 100}%`;
    return el('li', { class: 'causa' },
      icone(c.icone, 'icone causa-icone'),
      el('span', { class: 'causa-nome', text: c.nome }),
      el('span', { class: 'causa-valor', text: pct(c.fracao) }),
      el('span', { class: 'causa-exemplos', text: `${maiuscula(c.exemplos)}.` }),
      el('span', { class: 'causa-trilha', 'aria-hidden': 'true' }, preenchimento));
  }));
}

// ---------- Telas ----------

const forte = (t) => el('strong', { text: t });
const paragrafo = (...partes) => el('p', { class: 'texto' }, ...partes);
const nota = (t) => el('p', { class: 'nota', text: t });
const titulo = (id, t) => el('h2', { id, class: 'titulo', tabindex: -1, text: t });

function numero(valor, unidade) {
  return el('p', { class: 'numero' }, document.createTextNode(valor),
    unidade ? el('span', { class: 'unidade', text: unidade }) : null);
}

function tela(id, rotulo, nomeIcone, conteudo, visual) {
  const idTitulo = `titulo-${id}`;
  const classes = `tela tela-${id}${CENTRALIZADAS.has(id) ? ' tela-centralizada' : ''}`;
  const secao = el('section', { class: classes, id: `tela-${id}`, 'aria-labelledby': idTitulo, 'data-tela': id });
  const parteTexto = el('div', { class: 'tela-texto' },
    el('p', { class: 'rotulo' }, icone(nomeIcone), el('span', { text: rotulo })),
    ...conteudo(idTitulo));
  secao.append(el('div', { class: visual ? 'tela-conteudo com-visual' : 'tela-conteudo' },
    parteTexto, visual ? el('div', { class: 'tela-visual' }, visual) : null));
  return secao;
}

function telaHoras(alvo, ehEstado) {
  const mediana = DADOS.estado.horas_mediana_municipios;
  let explicacao;
  if (ehEstado) {
    explicacao = paragrafo('sem energia. Metade das cidades ficou abaixo de ', forte(`${num(mediana)} horas`), ', e metade acima.');
  } else {
    const dif = alvo.horas - mediana;
    explicacao = Math.abs(dif) < 0.5
      ? paragrafo('sem energia, ', forte('praticamente igual'), ` à cidade típica do Ceará (${num(mediana)} h).`)
      : paragrafo('sem energia. São ', forte(`${num(Math.abs(dif))} horas a ${dif > 0 ? 'mais' : 'menos'}`),
        ` que a cidade típica do Ceará (${num(mediana)} h).`);
  }
  return tela('horas', 'Horas sem energia', 'raio', (id) => [
    titulo(id, ehEstado ? 'Em 12 meses, cada consumidor do Ceará ficou em média' : 'Em 12 meses, cada consumidor ficou em média'),
    numero(num(alvo.horas), 'h'),
    explicacao,
    el('p', { class: 'chip' }, 'Em média, ', forte(num(alvo.interrupcoes, 1)), ' interrupções por consumidor no período.'),
    nota(`De ${FICHA.rotulo}.`),
  ]);
}

function telaPosicao(alvo, ehEstado) {
  const valores = DADOS.municipios.filter((x) => x.horas != null);
  const n = valores.length;
  if (ehEstado) {
    const horas = valores.map((x) => x.horas);
    const lista = (rotulo, cidades) => el('div', { class: 'lista-cidades' }, el('h3', { text: rotulo }),
      el('ol', {}, ...cidades.map((c) => el('li', {},
        el('a', { href: `#m=${c.codigo}`, text: c.nome }), el('span', { class: 'horas-cidade', text: `${num(c.horas)} h` })))));
    return tela('posicao', 'As cidades do Ceará', 'pino', (id) => [
      titulo(id, `De ${num(Math.min(...horas))} a ${num(Math.max(...horas))} horas`),
      paragrafo(`É quanto cada consumidor ficou sem energia, em média, nas ${n} cidades com dados: ` +
        'a diferença entre elas é grande. Toque numa cidade para ver a história dela.'),
      el('div', { class: 'listas-cidades' },
        lista('Menos horas', DADOS.estado.menos_horas), lista('Mais horas', DADOS.estado.mais_horas)),
      nota(`De ${FICHA.rotulo}.`),
    ], reguaCidades(null));
  }
  const pos = alvo.posicao;
  const [k, lado] = pos <= n / 2 ? [pos, 'mais'] : [n - pos + 1, 'menos'];
  return tela('posicao', 'Posição no Ceará', 'pino', (id) => [
    titulo(id, `${alvo.nome} é a ${k}ª cidade com ${lado} horas sem energia`),
    numero(`${k}ª`, ` de ${n}`),
    paragrafo(`Entre as ${n} cidades do Ceará com dados. A régua mostra onde ${alvo.nome} fica.`),
    nota(`De ${FICHA.rotulo}.`),
  ], reguaCidades(alvo));
}

function telaChance(tipo, alvo, ehEstado) {
  const semana = tipo === 'semana';
  const mesAtual = PREV.mes_inicio === PREV.hoje;
  const valor = semana ? alvo.chance_semana : alvo.chance_mes;
  const valorEstado = ehEstado ? null : (semana ? DADOS.estado.chance_semana : DADOS.estado.chance_mes);
  const rotulo = semana ? 'Próxima semana' : (mesAtual ? 'Este mês' : 'Próximo mês');
  const frase = semana
    ? `Na próxima semana, de ${PREV.semana_rotulo}`
    : `${mesAtual ? 'Neste mês' : 'No próximo mês'}, ${PREV.mes_rotulo}`;
  const media = ehEstado
    ? 'Média dos circuitos do Ceará, ponderada pelos consumidores.'
    : `Média dos circuitos de ${alvo.nome}, ponderada pelos consumidores.`;
  return tela(tipo, rotulo, semana ? 'semana' : 'mes', (id) => [
    titulo(id, frase),
    numero(pct(valor)),
    paragrafo('de chance de pelo menos uma interrupção que atinja ', forte('100 ou mais consumidores'), ' do mesmo circuito.'),
    barraChance(valor, valorEstado),
    valorEstado != null
      ? el('p', { class: 'comparacao' }, el('span', { class: 'legenda-marca', 'aria-hidden': 'true' }), 'No Ceará: ', forte(pct(valorEstado)))
      : null,
    nota(`${media} Estimativa de ${PREV.hoje_rotulo}.`),
  ]);
}

function telaMeses(alvo, ehEstado) {
  const pico = alvo.mes_pico;
  if (!pico) {
    return tela('meses', 'Em que meses', 'barras', (id) => [
      titulo(id, 'Ainda não há registros suficientes para mostrar os meses'),
    ]);
  }
  return tela('meses', 'Em que meses', 'barras', (id) => [
    titulo(id, `${maiuscula(MESES_LONGOS[pico - 1])} é o mês em que a energia mais falta${ehEstado ? ' no Ceará' : ''}`),
    paragrafo('Na quadra chuvosa, de fevereiro a maio, ficam ', forte(pct(alvo.frac_quadra_chuvosa)), ' das horas sem energia do ano.'),
    nota(`Padrão medido em ${PERFIL.anos} anos de registros.`),
  ], colunasMeses(alvo.meses, `Parte das horas sem energia em cada mês, em ${alvo.nome}`));
}

function telaCausas(alvo) {
  const i = alvo.causa_principal;
  if (i == null) {
    return tela('causas', 'Por que falta', 'outras', (id) => [
      titulo(id, 'Ainda não há registros suficientes para mostrar as causas'),
    ]);
  }
  const t = DADOS.textos_causas[i];
  const fracao = alvo.causas[i];
  const inicio = fracao >= 0.55 ? 'A maior parte' : fracao >= 0.45 ? 'Cerca de metade' : 'A maior fatia';
  return tela('causas', 'Por que falta', ICONES_CAUSAS[i], (id) => [
    titulo(id, `${inicio} das horas sem energia veio ${t.origem}`),
    numero(pct(fracao)),
    nota('Grupos de causa que a distribuidora informa à ANEEL, pesados pelas horas sem energia de cada consumidor.'),
  ], listaCausas(alvo.causas));
}

function telaCircuitos(alvo) {
  const ocultos = alvo.lista_circuitos.filter((c) => c.oculto).length;
  const n = alvo.circuitos;
  const tabela = tabelaOrdenavel({
    legenda: `Circuitos que atendem ${alvo.nome}`,
    colunas: [
      { rotulo: 'Circuito', tipo: 'texto' },
      { rotulo: 'Consumidores', tipo: 'numero', formatar: inteiro },
      { rotulo: 'Horas por consumidor', tipo: 'numero', formatar: (v) => num(v) },
      { rotulo: 'Chance na semana', tipo: 'numero', formatar: pct },
      { rotulo: 'Chance no mês', tipo: 'numero', formatar: pct },
    ],
    linhas: alvo.lista_circuitos.map((c) => ({
      oculto: c.oculto,
      valores: c.oculto ? [c.codigo, null, null, null, null] : [c.codigo, c.uc, c.horas, c.chance_semana, c.chance_mes],
    })),
    ordemInicial: { coluna: 2, direcao: 'descending' },
  });
  return tela('circuitos', 'Circuitos', 'poste', (id) => [
    titulo(id, `${n} ${plural(n, 'circuito atende', 'circuitos atendem')} ${alvo.nome}`),
    paragrafo('Cada endereço recebe energia de um circuito da rede. Na mesma cidade, um circuito pode ter muito mais horas sem energia que outro.'),
    ocultos
      ? nota(`${ocultos} ${plural(ocultos, 'circuito tem', 'circuitos têm')} menos de ${DADOS.uc_minimo_circuito} consumidores e ` +
        `${plural(ocultos, 'aparece', 'aparecem')} sem números, para não expor dados quase individuais.`)
      : null,
  ], tabela);
}

function telaCidades() {
  const tabela = tabelaOrdenavel({
    legenda: `As ${DADOS.estado.municipios} cidades`,
    colunas: [
      { rotulo: 'Cidade', tipo: 'texto', formatar: (v, l) => l.link },
      { rotulo: 'Consumidores', tipo: 'numero', formatar: inteiro },
      { rotulo: 'Horas por consumidor', tipo: 'numero', formatar: (v) => num(v) },
      { rotulo: 'Chance na semana', tipo: 'numero', formatar: pct },
      { rotulo: 'Chance no mês', tipo: 'numero', formatar: pct },
    ],
    linhas: DADOS.municipios.map((m) => ({
      link: el('a', { href: `#m=${m.codigo}`, text: m.nome }),
      valores: [m.nome, m.uc, m.horas, m.chance_semana, m.chance_mes],
    })),
    ordemInicial: { coluna: 2, direcao: 'descending' },
  });
  return tela('circuitos', 'Todas as cidades', 'tabela', (id) => [
    titulo(id, `As ${DADOS.estado.municipios} cidades do Ceará`),
    paragrafo('Toque no nome para ver a história da cidade. Os cabeçalhos ordenam a tabela.'),
  ], tabela);
}

function telaSobre() {
  const teste = PREV.teste_final;
  const chance = teste
    ? 'Um modelo estatístico aprende com o histórico de cada circuito desde 2018, a época do ano e as características da rede. ' +
      `Ele foi testado em ${teste.rotulo}, meses que não tinha visto: previu em média ${pct(teste.semana.prevista)} para a semana, ` +
      `e aconteceu em ${pct(teste.semana.observada)} das semanas; previu ${pct(teste.mes.prevista)} para o mês, ` +
      `e aconteceu em ${pct(teste.mes.observada)} dos meses.`
    : 'Um modelo estatístico aprende com o histórico de cada circuito, a época do ano e as características da rede. ' +
      `Ele foi ajustado com resultados até ${PREV.ajuste_ate_rotulo} e ainda não passou pelo teste final.`;
  const perguntas = [
    ['Isso é oficial?', 'Não. São estimativas de um projeto independente de pesquisa, feitas com dados públicos, sem relação com a distribuidora nem com a ANEEL. Se a luz faltou agora, use os canais de atendimento da distribuidora.'],
    ['De onde vêm os números?', `Das interrupções que a distribuidora informa à ANEEL, publicadas como dados abertos, e da base geográfica da rede elétrica (BDGD). Os nomes das cidades vêm do IBGE. A ANEEL publica com cerca de dois meses de atraso: os dados vão até ${PREV.dados_ate_rotulo}.`],
    ['As horas são o DEC oficial?', 'Não. A conta é parecida com o DEC da ANEEL, mas não aplica os critérios oficiais, como expurgos e duração mínima. Por isso os valores são diferentes dos oficiais.'],
    ['O que é uma interrupção relevante?', 'Um dia em que interrupções não programadas atingiram 100 ou mais consumidores do mesmo circuito.'],
    ['Como a chance é calculada?', chance],
    ['Por que cidades com mais consumidores têm chance maior?', 'Porque é mais fácil uma interrupção atingir 100 consumidores num circuito grande. Para comparar, prefira cidades de tamanho parecido.'],
    ['O que é um circuito?', 'Um trecho da rede de média tensão que sai de uma subestação. Cada endereço é atendido por um circuito, e uma cidade costuma ter vários. O município de cada circuito é o mais frequente nos registros recentes.'],
    ['Qual é o período?', `Horas, interrupções, posição e causas: de ${FICHA.rotulo}. Meses do ano: média de ${PERFIL.rotulo}, só anos completos. Chances: estimadas em ${PREV.hoje_rotulo}.`],
  ];
  return tela('sobre', 'Sobre estes números', 'sobre', (id) => [
    titulo(id, 'Perguntas e respostas'),
    el('div', { class: 'perguntas' }, ...perguntas.map(([p, r]) =>
      el('div', { class: 'pergunta' }, el('h3', { text: p }), el('p', { text: r })))),
    el('p', { class: 'fontes' }, 'Fontes: ANEEL, ', el('cite', { text: 'Interrupções de Energia Elétrica nas Redes de Distribuição' }),
      ' (licença ODbL); ANEEL, ', el('cite', { text: 'Base de Dados Geográfica da Distribuidora' }),
      ` (BDGD de 31/12/2025); IBGE, nomes dos municípios. Gerado em ${DADOS.gerado_em_rotulo}. Protótipo de pesquisa.`),
  ]);
}

function montarSequencia(alvo, ehEstado) {
  return [
    telaHoras(alvo, ehEstado),
    telaPosicao(alvo, ehEstado),
    telaChance('semana', alvo, ehEstado),
    telaChance('mes', alvo, ehEstado),
    telaMeses(alvo, ehEstado),
    telaCausas(alvo),
    ehEstado ? telaCidades() : telaCircuitos(alvo),
    telaSobre(),
  ];
}

// ---------- Tela inicial ----------

function telaInicio(mensagemErro) {
  const est = DADOS.estado;
  const campo = el('input', {
    id: 'campo-cidade', name: 'cidade', type: 'search', list: 'lista-cidades', autocomplete: 'off',
    enterkeyhint: 'go', spellcheck: 'false', placeholder: 'Digite o nome da cidade',
    'aria-describedby': 'busca-ajuda busca-erro',
  });
  const erro = el('p', { id: 'busca-erro', class: 'erro', hidden: true });
  const lista = el('datalist', { id: 'lista-cidades' },
    ...[...DADOS.municipios].sort((a, b) => ordemTexto.compare(a.nome, b.nome)).map((m) => el('option', { value: m.nome })));
  const mostrarErro = (t) => {
    erro.textContent = t;
    erro.hidden = false;
    campo.setAttribute('aria-invalid', 'true');
  };
  const form = el('form', { class: 'busca', role: 'search', action: '#' },
    el('label', { for: 'campo-cidade', text: 'Sua cidade no Ceará' }),
    el('div', { class: 'busca-linha' }, icone('buscar', 'icone busca-icone'), campo, el('button', { type: 'submit', text: 'Ver' })),
    el('p', { id: 'busca-ajuda', class: 'ajuda', text: 'Digite o nome e escolha na lista.' }),
    erro, lista);
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const m = porNome.get(normalizar(campo.value));
    if (!m) {
      mostrarErro(campo.value.trim() ? 'Não achamos essa cidade. Escolha um nome da lista.' : 'Digite o nome de uma cidade.');
      campo.focus();
      return;
    }
    location.hash = `m=${m.codigo}`;
  });
  if (mensagemErro) mostrarErro(mensagemErro);

  const cartao = (nomeIcone, valor, unidade, rotulo) => el('li', { class: 'cartao' },
    icone(nomeIcone),
    el('p', { class: 'cartao-numero' }, document.createTextNode(valor), unidade ? el('span', { class: 'unidade', text: unidade }) : null),
    el('p', { class: 'cartao-rotulo', text: rotulo }));

  const secao = el('section', { class: 'tela tela-inicio', id: 'tela-inicio', 'aria-labelledby': 'titulo-inicio' });
  secao.append(el('div', { class: 'inicio-conteudo' },
    el('p', { class: 'marca-grande' },
      el('span', { class: 'marca-nome', text: 'Luzômetro' }),
      el('span', { class: 'marca-linha', text: 'a energia da sua cidade, mês a mês' })),
    el('h1', { id: 'titulo-inicio', class: 'titulo-inicio', tabindex: -1, text: 'Como é a energia na sua cidade?' }),
    el('p', { class: 'cobertura' }, 'Por enquanto, o Luzômetro cobre ', forte('só as cidades do Ceará'),
      '. A ideia é incluir outros estados no futuro.'),
    form,
    el('h2', { class: 'resumo-titulo', text: 'No Ceará' }),
    el('ul', { class: 'cartoes' },
      cartao('raio', num(est.horas), 'h', 'sem energia por consumidor em 12 meses'),
      cartao('semana', pct(est.chance_semana), null, 'de chance de interrupção relevante na próxima semana'),
      cartao('mes', pct(est.chance_mes), null, `de chance em ${PREV.mes_rotulo}`)),
    el('a', { class: 'botao-secundario', href: `#m=${CEARA}` }, 'Ver histórico do Ceará', el('span', { 'aria-hidden': 'true', text: '→' })),
    el('aside', { class: 'aviso', 'aria-label': 'Sobre estes números' }, el('p', {},
      forte('Estimativas, não comunicação oficial.'),
      ' Projeto independente de pesquisa com dados públicos da ANEEL, sem relação com a distribuidora nem com a ANEEL. Se a luz faltou agora, use os canais da distribuidora.'))));
  return secao;
}

// ---------- Navegação ----------

let atual = null; // { codigo, tela }
let observador = null;

function lerRota() {
  const p = new URLSearchParams(location.hash.slice(1));
  return { codigo: p.get('m'), tela: p.get('tela'), busca: p.has('busca') };
}

const endereco = (codigo, telaId) => `#m=${codigo}${telaId ? `&tela=${telaId}` : ''}`;

function desligarObservador() {
  if (observador) observador.disconnect();
  observador = null;
}

function marcarAtual(telaId) {
  if (!atual || atual.tela === telaId) return;
  atual.tela = telaId;
  for (const a of progresso.querySelectorAll('a[data-tela]')) {
    if (a.dataset.tela === telaId) a.setAttribute('aria-current', 'step');
    else a.removeAttribute('aria-current');
  }
  preenchimentoProgresso.style.inlineSize = `${((ORDEM.indexOf(telaId) + 1) / ORDEM.length) * 100}%`;
  history.replaceState(null, '', endereco(atual.codigo, telaId));
}

function ligarObservador() {
  desligarObservador();
  // A tela "atual" é a que cruza a faixa do meio da janela.
  observador = new IntersectionObserver((entradas) => {
    for (const e of entradas) if (e.isIntersecting) marcarAtual(e.target.dataset.tela);
  }, { rootMargin: '-45% 0px -50% 0px' });
  for (const secao of vista.querySelectorAll('section[data-tela]')) observador.observe(secao);
}

function montarProgresso(alvo, ehEstado) {
  const nomes = { ...NOMES_TELAS, ...(ehEstado ? { posicao: 'Cidades', circuitos: 'Tabela' } : {}) };
  progresso.replaceChildren(el('ol', {}, ...ORDEM.map((id) => el('li', {},
    el('a', { href: endereco(alvo.codigo, id), 'data-tela': id },
      el('span', { class: 'progresso-nome', text: nomes[id] }),
      el('span', { class: 'progresso-ponto', 'aria-hidden': 'true' }))))));
  progresso.setAttribute('aria-label', `Telas de ${alvo.nome}`);
  progresso.hidden = false;
}

function irPara(telaId, { suave = true, foco = true } = {}) {
  const secao = document.getElementById(`tela-${telaId}`);
  if (!secao) return;
  secao.scrollIntoView({ behavior: suave && !movimentoReduzido.matches ? 'smooth' : 'auto', block: 'start' });
  if (foco) secao.querySelector('.titulo').focus({ preventScroll: true });
}

function mostrarInicio({ focarBusca = false, erro = null, moverFoco = false } = {}) {
  desligarObservador();
  atual = null;
  barra.hidden = true;
  progresso.hidden = true;
  vista.replaceChildren(telaInicio(erro));
  document.title = TITULO_PAGINA;
  scrollTo(0, 0);
  if (focarBusca || erro) document.getElementById('campo-cidade').focus();
  else if (moverFoco) document.getElementById('titulo-inicio').focus();
}

function mostrarSequencia(alvo, ehEstado, telaId, moverFoco) {
  vista.replaceChildren(...montarSequencia(alvo, ehEstado));
  barraLocal.textContent = alvo.nome;
  barra.hidden = false;
  document.title = `${alvo.nome} · Luzômetro`;
  montarProgresso(alvo, ehEstado);
  atual = { codigo: alvo.codigo, tela: null };
  marcarAtual(telaId ?? ORDEM[0]);
  ligarObservador();
  if (telaId) irPara(telaId, { suave: false, foco: moverFoco });
  else {
    scrollTo(0, 0);
    if (moverFoco) document.getElementById(`titulo-${ORDEM[0]}`).focus({ preventScroll: true });
  }
  anuncio.textContent = `${alvo.nome}: ${ORDEM.length} telas. Role para avançar.`;
}

function rota(moverFoco) {
  esconderDica();
  const { codigo, tela: telaId, busca } = lerRota();
  if (!codigo) {
    mostrarInicio({ focarBusca: busca, moverFoco });
    return;
  }
  const ehEstado = codigo === CEARA;
  const alvo = ehEstado ? ESTADO : porCodigo.get(codigo);
  if (!alvo) {
    mostrarInicio({ erro: 'Não achamos essa cidade nesta base. Escolha um nome da lista.' });
    return;
  }
  const destino = ORDEM.includes(telaId) ? telaId : null;
  if (atual && atual.codigo === codigo) {
    if (destino) irPara(destino);
    return;
  }
  mostrarSequencia(alvo, ehEstado, destino, moverFoco);
}

progresso.addEventListener('click', (e) => {
  const a = e.target.closest('a[data-tela]');
  if (!a || !atual) return;
  e.preventDefault();
  irPara(a.dataset.tela);
});

addEventListener('hashchange', () => rota(true));
rota(false);
