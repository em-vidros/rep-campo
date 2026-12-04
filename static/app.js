/* REP Campo - PWA offline-first. Versao 1.0.0 */
'use strict';
const VERSAO = '1.0.0';

/* ---------------------------------------------------------------- IndexedDB */
const BD_NOME = 'rep-campo', BD_VER = 1;
let bd = null;

function abrirBD() {
  return new Promise((ok, falha) => {
    const req = indexedDB.open(BD_NOME, BD_VER);
    req.onupgradeneeded = ev => {
      const d = ev.target.result;
      if (!d.objectStoreNames.contains('fila')) d.createObjectStore('fila', { keyPath: 'uuid' });
      if (!d.objectStoreNames.contains('cache')) d.createObjectStore('cache', { keyPath: 'chave' });
      if (!d.objectStoreNames.contains('enviadas')) d.createObjectStore('enviadas', { keyPath: 'uuid' });
    };
    req.onsuccess = () => { bd = req.result; ok(bd); };
    req.onerror = () => falha(req.error);
  });
}
function tx(store, modo, fn) {
  return new Promise((ok, falha) => {
    const t = bd.transaction(store, modo), s = t.objectStore(store), r = fn(s);
    t.oncomplete = () => ok(r && r.result !== undefined ? r.result : r);
    t.onerror = () => falha(t.error);
  });
}
const filaPor    = ()   => tx('fila', 'readonly', s => s.getAll());
const filaSalvar = f    => tx('fila', 'readwrite', s => s.put(f));
const filaTirar  = id   => tx('fila', 'readwrite', s => s.delete(id));
const cacheLer   = c    => tx('cache', 'readonly', s => s.get(c));
const cacheGravar= (c,v)=> tx('cache', 'readwrite', s => s.put({ chave: c, valor: v }));
const enviadasPor= ()   => tx('enviadas', 'readonly', s => s.getAll());
const enviadaSalvar = f => tx('enviadas', 'readwrite', s => s.put(f));

/* ------------------------------------------------------------------ estado */
// Tres fichas por envio. Cada ficha carrega a foto principal mais ate tres
// evidencias em base64, e a Vercel recusa requisicao acima de 4,5 MB.
const LOTE_SYNC = 3;
let CFG = { clientes: [], municipios: [], relato_min: 200 };
let tipoAtual = null, fotoDataUrl = null, geo = { lat: null, lon: null, precisao: null };

// navigator.onLine mente na abertura pelo icone sem sinal: o navegador serve a
// pagina do proprio cache e ainda assim diz "online". Quem manda e o que a
// ultima chamada de verdade mostrou. O service worker marca com X-Rep-Cache o
// que saiu do cache em vez de sair do servidor.
let redeCaiu = false;
const semRede = () => !navigator.onLine || redeCaiu;

/* ------------------------------------------------------------------- utils */
const $ = id => document.getElementById(id);
function uuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
    const r = Math.random() * 16 | 0;
    return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
  });
}
function aviso(msg, erro) {
  const el = $('aviso');
  el.textContent = msg;
  el.className = 'aviso' + (erro ? ' erro' : '');
  setTimeout(() => el.classList.add('oculto'), 3600);
}
const esc = t => String(t == null ? '' : t).replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Mesma regra do servidor (rep_campo/dominio/visitas.py). Fica repetida aqui de
// proposito: sem ela o Resumo nao teria como se montar com o aparelho offline.
const passoOpcional = tipo => (CFG.tipos_passo_opcional || []).includes(tipo);

/* Canal da interacao. Video chamada conta como presencial - ve o cliente, ve a
   loja. Telefone pede menos preenchimento: cobrar dele a ficha cheia so faria o
   representante deixar de registrar o contato, e a interacao sumiria da conta. */
let canalAtual = 'presencial';
const canalRemoto = c => (CFG.canais_remotos || []).includes(c);

function desenharCanais() {
  const alvo = $('grade-canais');
  if (!alvo) return;
  alvo.innerHTML = (CFG.canais_visita || []).map(c => `
    <button type="button" class="canal ${c.id === canalAtual ? 'ativo' : ''}" data-canal="${esc(c.id)}">
      <b>${esc(c.rot)}</b><small>${esc(c.dica)}</small>
    </button>`).join('');
  alvo.querySelectorAll('[data-canal]').forEach(b => b.onclick = () => {
    canalAtual = b.dataset.canal;
    desenharCanais();
    ajustarPorCanal();
  });
}

/* Os lugares fisicos. Ligacao e videoconferencia ficam FORA da lista: quando o
   canal e remoto o servidor deriva o lugar do proprio canal, e oferecer as duas
   coisas deixaria o representante marcar "almoco" numa ficha de telefone. */
function desenharLocais() {
  const sel = $('f-local');
  if (!sel) return;
  const fisicos = (CFG.locais_interacao || []).filter(x => x.grupo !== 'remoto');
  sel.innerHTML = '<option value="">escolha onde a interacao aconteceu</option>' +
    fisicos.map(x => `<option value="${esc(x.id)}">${esc(x.rot)}</option>`).join('');
}

/* O que muda de exigencia conforme o canal. */
function ajustarPorCanal() {
  const remoto = canalRemoto(canalAtual);
  const caixaGeo = $('box-geo');
  if (caixaGeo) caixaGeo.classList.toggle('oculto', remoto);
  const foto = $('bloco-foto') || ($('f-foto') && $('f-foto').closest('label'));
  if (foto) foto.classList.toggle('oculto', canalAtual === 'telefone');
  const cont = $('contador-relato');
  if (cont) cont.dataset.min = relatoMinimo();
  // em ligacao e video o lugar E o canal: perguntar de novo seria repetir
  const local = $('bloco-local');
  if (local) local.classList.toggle('oculto', remoto);
}

const relatoMinimo = () => {
  // na ficha de cadastro o que vale esta nos campos, nao no relato
  if (tipoAtual === 'cadastro') return (CFG.relato_min_cadastro || 15);
  if (canalAtual === 'telefone') return (CFG.relato_min_telefone || 20);
  return (CFG.relato_obrigatorio_min || 40);
};

/* O bloco do proximo passo muda de cara conforme o tipo da visita. */
function ajustarBlocoPasso(tipo) {
  const opcional = passoOpcional(tipo);
  $('selo-passo').textContent = opcional ? 'quando houver' : 'obrigatorio';
  $('selo-passo').classList.toggle('brando', opcional);
  $('dica-passo').textContent = opcional
    ? 'Se ficou algo combinado, escreva. Se foi so relacionamento, marque abaixo.'
    : 'Sem proximo passo a visita nao conta como realizada.';
  $('linha-sem-pendencia').classList.toggle('oculto', !opcional);
  $('f-passo').required = !opcional;
  if (!opcional) $('f-sem-pendencia').checked = false;
}

/* Marcar "sem pendencia" apaga o que estiver escrito: as duas coisas juntas
   seriam contraditorias no relatorio. */
$('f-sem-pendencia').addEventListener('change', ev => {
  const bloco = $('f-passo').closest('fieldset') || $('f-passo').parentNode;
  bloco.classList.toggle('apagado', ev.target.checked);
  if (ev.target.checked) {
    $('f-passo').value = ''; $('f-passo-resp').value = ''; $('f-passo-data').value = '';
  }
});

function nivelEvidencia(temFoto, temGeo, temPasso) {
  if (temFoto && temGeo) return 'forte';
  if (temGeo && temPasso) return 'media';
  return 'leve';
}

/* -------------------------------------------------------------- campos/tipo */
const CAMPOS = {
  comercial: [
    { id: 'oportunidade', rot: 'Houve oportunidade?', tipo: 'select', ops: ['sim', 'nao'] },
    { id: 'produto', rot: 'Produto / linha', tipo: 'text' },
    { id: 'valor_estimado', rot: 'Valor estimado (R$)', tipo: 'number' },
    { id: 'prazo', rot: 'Prazo esperado', tipo: 'text', ph: 'ex: proximos 15 dias' },
  ],
  cordialidade: [
    { id: 'termometro', rot: 'Termometro do relacionamento', tipo: 'select', ops: ['1 - frio', '2', '3 - neutro', '4', '5 - quente'] },
    { id: 'assunto', rot: 'Assunto tratado', tipo: 'text' },
    { id: 'risco', rot: 'Percebi risco de perder o cliente?', tipo: 'select', ops: ['nao', 'sim'] },
    { id: 'risco_qual', rot: 'Qual risco', tipo: 'text' },
  ],
  tecnica: [
    { id: 'pedido_nf', rot: 'Numero do pedido ou NF', tipo: 'text' },
    { id: 'problema_tipo', rot: 'Tipo de ocorrencia *', tipo: 'problemas' },
    { id: 'problema_outros', rot: 'Qual? (se marcou Outros)', tipo: 'text' },
    { id: 'resolvido_local', rot: 'Resolvido no local?', tipo: 'select', ops: ['nao', 'sim'] },
    { id: 'prazo_prometido', rot: 'Prazo prometido ao cliente', tipo: 'date' },
    { id: 'responsavel_interno', rot: 'Quem foi acionado internamente', tipo: 'text' },
  ],
  prospeccao: [
    { id: 'razao_social', rot: 'Razao social', tipo: 'text' },
    { id: 'cnpj', rot: 'CNPJ', tipo: 'text', ph: 'so numeros' },
    { id: 'porte', rot: 'Porte', tipo: 'select', ops: ['pequeno', 'medio', 'grande'] },
    { id: 'compra_de_quem', rot: 'Compra hoje de quem', tipo: 'text' },
    { id: 'potencial_mes', rot: 'Potencial estimado por mes (R$)', tipo: 'number' },
    { id: 'interesse', rot: 'Interesse', tipo: 'select', ops: ['1 - nenhum', '2', '3', '4', '5 - alto'] },
  ],
  preco: [
    { id: 'concorrente', rot: 'Concorrente pesquisado', tipo: 'concorrentes' },
    { id: 'concorrente_outro', rot: 'Qual concorrente?', tipo: 'text',
      ph: 'preencha so se marcou "Outro"' },
    { id: 'itens', rot: 'Itens e precos', tipo: 'itens' },
    { id: 'condicao_pagamento', rot: 'Condicao de pagamento praticada', tipo: 'text' },
    { id: 'prazo_entrega', rot: 'Prazo de entrega praticado', tipo: 'text' },
  ],
  voz: [
    { id: 'nota', rot: 'De 0 a 10, o quanto recomendaria a EM Vidros?', tipo: 'select',
      ops: ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10'] },
    { id: 'motivo', rot: 'Motivo da nota (palavras do cliente)', tipo: 'textarea' },
    { id: 'tema', rot: 'Tema principal', tipo: 'select',
      ops: ['preco', 'prazo', 'qualidade', 'atendimento', 'mix de produtos', 'outro'] },
    { id: 'autoriza_contato', rot: 'Autoriza contato da gerencia?', tipo: 'select', ops: ['sim', 'nao'] },
  ],
  evento: [
    { id: 'nome_evento', rot: 'Nome do evento', tipo: 'text' },
    { id: 'local', rot: 'Local', tipo: 'text' },
    { id: 'contatos_gerados', rot: 'Quantos contatos gerados', tipo: 'number' },
    { id: 'principais_contatos', rot: '3 principais contatos', tipo: 'textarea' },
    { id: 'leitura', rot: 'Leitura do evento', tipo: 'textarea' },
  ],
  cadastro: [
    { id: 'mudancas', rot: 'O que mudou * (marque tudo que se aplica)', tipo: 'mudancas_multi' },
    { id: 'desfecho', rot: 'E agora? *', tipo: 'select', ops: [] },
    { id: 'endereco_novo', rot: 'Endereco novo', tipo: 'textarea',
      ph: 'completo: rua, numero, bairro, cidade' },
    { id: 'cidade_nova', rot: 'Cidade nova', tipo: 'text',
      ph: 'muda a rota e a tabela de preco' },
    { id: 'telefone_novo', rot: 'Telefone novo', tipo: 'text', ph: '(98) 90000-0000' },
    { id: 'contato_novo', rot: 'Contato novo (nome e cargo)', tipo: 'text' },
    { id: 'razao_nova', rot: 'Razao social ou CNPJ novo', tipo: 'text' },
    { id: 'referencia_nova', rot: 'Ponto de referencia', tipo: 'text' },
    { id: 'outro_novo', rot: 'O que mudou (descreva)', tipo: 'text' },
    { id: 'quem_informou', rot: 'Quem informou (nome e cargo)', tipo: 'text' },
  ],
};
const FOTO_OBRIGATORIA = ['tecnica', 'prospeccao', 'preco', 'evento'];

/* ------------------------------------------- ficha de atualizacao de cadastro
   Mostrar os nove campos de uma vez seria um formulario que ninguem preenche
   em pe na calcada. Aparece so o campo do que o representante marcou. */
function marcadasCadastro() {
  return [...document.querySelectorAll('[data-mudanca]')]
    .filter(c => c.checked).map(c => c.dataset.mudanca);
}

function ajustarCadastro() {
  const marcadas = marcadasCadastro();
  const sumiu = marcadas.includes(CFG.mudanca_sumiu);
  const mapa = CFG.campo_por_mudanca || {};
  const desfecho = (($('x-desfecho') || {}).value || '');
  // quando o cliente sumiu, o endereco novo so faz sentido se ele ja achou
  const achou = desfecho === 'Encontrei o endereco novo';

  Object.keys(mapa).forEach(item => {
    const wrap = $('wrap-x-' + mapa[item]);
    if (wrap) wrap.classList.toggle('oculto', !marcadas.includes(item));
  });
  const wrapDesf = $('wrap-x-desfecho');
  if (wrapDesf) wrapDesf.classList.toggle('oculto', !sumiu);
  if (sumiu) {
    const wrapEnd = $('wrap-x-endereco_novo');
    if (wrapEnd) wrapEnd.classList.toggle('oculto', !achou);
  }
}

function prepararCadastro() {
  const sel = $('x-desfecho');
  if (sel) {
    sel.innerHTML = '<option value=""></option>' +
      (CFG.desfechos_sumiu || []).map(d => `<option value="${esc(d)}">${esc(d)}</option>`).join('');
    sel.onchange = ajustarCadastro;
  }
  document.querySelectorAll('[data-mudanca]').forEach(c => {
    c.onchange = ajustarCadastro;
  });
  ajustarCadastro();
}

/* O representante ve, toda vez que abre, que o dia dele e reportado - e ve o
   MESMO numero que foi reportado. Supervisao que ele nao consegue conferir
   vira desconfianca. De proposito nao e notificacao: aviso as 19h chega
   quando ele ja nao pode fazer nada. */
function desenharSupervisao() {
  const faixa = $('faixa-supervisao');
  const s = CFG.supervisao;
  if (!faixa || !s) return;
  const zero = !s.fichas;
  const alvo = s.meta ? ` · meta ${s.meta}` : ' · dia sem meta';
  faixa.innerHTML = `
    <div class="fs-topo">Resumo diario para a gestao</div>
    <div>Todo dia as ${esc(s.hora_envio)} os gestores comerciais recebem um
         resumo do que voce registrou no app.</div>
    <div class="fs-num${zero ? ' fs-zero' : ''}">
      Em ${esc(s.dia)} eles receberam: <b>${s.fichas} ficha${s.fichas === 1 ? '' : 's'}</b>${alvo}${
        s.clientes ? ` · ${s.clientes} cliente${s.clientes === 1 ? '' : 's'}` : ''}
    </div>`;
  faixa.classList.remove('oculto');
}

function montarCampos(tipo) {
  const box = $('campos-tipo');
  box.innerHTML = '';
  (CAMPOS[tipo] || []).forEach(c => {
    const wrap = document.createElement('label');
    wrap.textContent = c.rot;
    let el;
    if (c.tipo === 'select') {
      el = document.createElement('select');
      el.innerHTML = '<option value=""></option>' +
        c.ops.map(o => `<option value="${esc(o)}">${esc(o)}</option>`).join('');
    } else if (c.tipo === 'textarea') {
      el = document.createElement('textarea'); el.rows = 3;
    } else if (c.tipo === 'concorrentes') {
      // lista fechada: nome digitado a mao vira "Globo", "globo" e "Vidros
      // Globo", e ai nada se compara ao longo do tempo
      el = document.createElement('select');
      el.innerHTML = '<option value=""></option>' +
        (CFG.concorrentes || []).map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('');
    } else if (c.tipo === 'mudancas_multi') {
      // caixinhas, nao lista: numa visita so o cliente pode ter mudado de
      // endereco E de telefone, e obrigar a abrir duas fichas seria burrice
      el = document.createElement('div');
      el.className = 'grupo-caixas';
      el.innerHTML = (CFG.mudancas_cadastro || []).map((m, i) => `
        <label class="caixa-item${m === CFG.mudanca_sumiu ? ' caixa-alerta' : ''}">
          <input type="checkbox" data-mudanca="${esc(m)}" id="mud-${i}">
          <span>${esc(m)}</span>
        </label>`).join('');
    } else if (c.tipo === 'problemas') {
      el = document.createElement('select');
      el.innerHTML = '<option value=""></option>' +
        (CFG.problemas || []).map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('');
    } else if (c.tipo === 'itens') {
      el = document.createElement('div');
      el.className = 'itens-preco';
      // cesta fixa: os mesmos itens todo mes, senao nao da para comparar
      let grupoAtual = '';
      const linhas = (CFG.cesta_preco || []).map(x => {
        const cab = x.grupo !== grupoAtual
          ? `<div class="grupo-cesta">${esc(x.grupo)}</div>` : '';
        grupoAtual = x.grupo;
        return cab + `<div class="linha-item">
          <span class="nome-item">${esc(x.item)}</span>
          <input placeholder="R$/m2" inputmode="decimal" data-i-preco
                 data-i-nome-fixo="${esc(x.item)}">
        </div>`;
      }).join('');
      el.innerHTML = linhas +
        '<div class="grupo-cesta">Outros itens</div>' +
        '<div class="dupla"><input placeholder="item" data-i-nome><input placeholder="R$/m2" inputmode="decimal" data-i-preco></div>'.repeat(2) +
        '<button type="button" class="mini" id="btn-mais-item">+ item</button>';
    } else {
      el = document.createElement('input');
      el.type = c.tipo;
      if (c.ph) el.placeholder = c.ph;
      if (c.tipo === 'number') el.inputMode = 'decimal';
    }
    el.id = 'x-' + c.id;
    wrap.id = 'wrap-x-' + c.id;
    wrap.appendChild(el);
    box.appendChild(wrap);
  });
  if (tipo === 'cadastro') prepararCadastro();
  const btn = $('btn-mais-item');
  if (btn) btn.onclick = () => {
    const d = document.createElement('div');
    d.className = 'dupla';
    d.innerHTML = '<input placeholder="item" data-i-nome><input placeholder="R$/m2" inputmode="decimal" data-i-preco>';
    btn.parentNode.insertBefore(d, btn);
  };
  const obrig = FOTO_OBRIGATORIA.includes(tipo);
  const dicaFoto = 'A foto é a prova de que a visita aconteceu e do que foi visto. '
    + 'Em reclamação, fotografe o defeito; em pesquisa de preço, o orçamento ou a tabela.';
  $('rotulo-foto').innerHTML = (obrig
    ? 'Foto <b class="obrig">obrigatoria neste tipo</b>'
    : 'Foto <span class="dica">(opcional)</span>')
    + ' <span class="dica-ajuda" data-dica="' + dicaFoto + '">?</span>';
  $('wrap-encaminhado').classList.toggle('oculto', !['comercial', 'prospeccao', 'tecnica', 'cadastro'].includes(tipo));
}

/* Pesquisa de experiencia - vai em TODA visita, com pergunta pertinente ao tipo.
   Um toque obrigatorio (a nota); o resto e opcional, para nao passar de 2 min. */
function montarExperiencia(tipo) {
  const box = $('bloco-experiencia');
  if (tipo === 'voz') return montarPesquisaCompleta(box);
  const par = (CFG.pergunta_experiencia || {})[tipo] ||
    ['Relacionamento geral', 'Como esta sendo a experiencia com a gente?'];
  const [etapaPadrao, pergunta] = par;
  const prospect = tipo === 'prospeccao';

  box.innerHTML = `
    <fieldset class="bloco-exp">
      <legend>Experiencia do cliente <b class="obrig">${prospect ? 'opcional' : 'nota obrigatoria'}</b>
        <span class="dica-ajuda" data-dica="Uma nota, um toque. A régua é sempre 0 a 10, mas o que ela mede muda conforme a etapa: recomendação da marca, satisfação com um processo, ou o esforço que o cliente teve para resolver um problema.">?</span></legend>
      <small class="dica" id="txt-pergunta">${esc(pergunta)}</small>
      <div class="notas" id="notas-exp">
        ${Array.from({ length: 11 }, (_, n) =>
          `<button type="button" class="nota" data-nota="${n}">${n}</button>`).join('')}
      </div>
      <div class="reguas"><span id="regua-min"></span><span id="regua-max"></span></div>
      <div id="aviso-nps" class="aviso-curto oculto"></div>
      <label>O que ele avaliou
        <span class="dica-ajuda" data-dica="A etapa da jornada de compra a que a nota se refere. Muda o significado da régua: em Relacionamento geral é recomendação da marca; em Pós-venda é o esforço que o cliente teve para resolver.">?</span>
        <select id="f-exp-etapa">
          ${(CFG.etapas_jornada || []).map(e =>
            `<option value="${esc(e)}"${e === etapaPadrao ? ' selected' : ''}>${esc(e)}</option>`).join('')}
        </select>
        <small class="dica" id="txt-metrica"></small>
      </label>
      <label>Nas palavras dele (opcional)
        <textarea id="f-exp-comentario" rows="2" placeholder="o que ele falou, do jeito que falou"></textarea>
      </label>
    </fieldset>`;

  box.querySelectorAll('.nota').forEach(b => b.onclick = () => {
    box.querySelectorAll('.nota').forEach(x => x.classList.remove('escolhida'));
    b.classList.add('escolhida');
    box.dataset.nota = b.dataset.nota;
  });
  delete box.dataset.nota;

  $('f-exp-etapa').onchange = ajustarMetrica;
  ajustarMetrica();
}

/* Voz do Cliente E a pesquisa: avalia os processos da empresa, nao so uma
   etapa. NPS obrigatorio; cada processo e opcional (pode nao se aplicar). */
function montarPesquisaCompleta(box) {
  const linhas = (CFG.processos_csat || []).map((p, i) => {
    const proc = typeof p === 'string' ? { item: p } : p;
    const unidades = proc.unidades
      ? `<label class="rotulo-unidade">De qual unidade?
           <select class="unidade-proc" data-unidade="${esc(proc.item)}">
             <option value="">selecione a expedição</option>
             ${proc.unidades.map(u => `<option value="${esc(u)}">${esc(u)}</option>`).join('')}
           </select></label>` : '';
    return `<div class="proc">
      <div class="proc-nome">${esc(proc.item)}
        ${proc.condicional ? `<small class="dica">${esc(proc.condicional)}</small>` : ''}</div>
      <div class="proc-notas" data-proc="${esc(proc.item)}">
        ${Array.from({ length: 11 }, (_, n) =>
          `<button type="button" class="nota-min" data-n="${n}">${n}</button>`).join('')}
        <button type="button" class="nota-min pular" data-n="">n/a</button>
      </div>
      ${unidades}
    </div>`;
  }).join('');

  box.innerHTML = `
    <fieldset class="bloco-exp">
      <legend>Pesquisa de satisfação <b class="obrig">NPS obrigatório</b>
        <span class="dica-ajuda" data-dica="A pesquisa completa: primeiro a nota de recomendação da marca, depois a satisfação com cada processo da empresa. Toque em n/a no que não se aplica àquele cliente.">?</span></legend>

      <small class="dica"><b>De 0 a 10, o quanto recomendaria a EM Vidros?</b></small>
      <div class="notas" id="notas-exp">
        ${Array.from({ length: 11 }, (_, n) =>
          `<button type="button" class="nota" data-nota="${n}">${n}</button>`).join('')}
      </div>
      <div class="reguas"><span>0 = não recomendaria</span><span>10 = com certeza</span></div>
      <div id="aviso-nps" class="aviso-curto oculto"></div>
      <label>Motivo da nota (palavras do cliente)
        <textarea id="f-exp-comentario" rows="2" placeholder="o que ele falou, do jeito que falou"></textarea>
      </label>

      <div class="titulo-proc">Satisfação com cada processo
        <span class="dica-ajuda" data-dica="Cada linha é um processo da empresa. O cliente dá a nota que sentir; o que não se aplica a ele, toque em n/a. É o que mostra onde a empresa está boa e onde dói.">?</span>
        <small class="dica">0 = muito insatisfeito · 10 = muito satisfeito · toque em
          <b>n/a</b> no que não se aplica</small></div>
      ${linhas}

      <label>Observação geral da pesquisa (opcional)
        <textarea id="f-obs-pesquisa" rows="2" placeholder="algo que ele falou e não cabe nas notas"></textarea>
      </label>
      <input type="hidden" id="f-exp-etapa" value="Relacionamento geral">
    </fieldset>`;

  box.querySelectorAll('#notas-exp .nota').forEach(b => b.onclick = () => {
    box.querySelectorAll('#notas-exp .nota').forEach(x => x.classList.remove('escolhida'));
    b.classList.add('escolhida');
    box.dataset.nota = b.dataset.nota;
    avisarFadigaNps();
  });
  box.querySelectorAll('.proc-notas').forEach(linha =>
    linha.querySelectorAll('.nota-min').forEach(b => b.onclick = () => {
      linha.querySelectorAll('.nota-min').forEach(x => x.classList.remove('escolhida'));
      b.classList.add('escolhida');
      linha.dataset.nota = b.dataset.n;
      // marcou n/a: a unidade nao se aplica mais
      const sel = linha.parentNode.querySelector('.unidade-proc');
      if (sel && !b.dataset.n) sel.value = '';
    }));
  delete box.dataset.nota;
}

/* Junta as respostas: nas visitas comuns e uma; na Voz do Cliente sao varias. */
function lerExperiencia() {
  const box = $('bloco-experiencia');
  const geral = box.dataset.nota;
  const comentario = ($('f-exp-comentario') || {}).value || null;
  const respostas = [];
  if (geral !== undefined && geral !== '') {
    respostas.push({
      etapa: ($('f-exp-etapa') || {}).value || 'Relacionamento geral',
      nota: Number(geral), comentario,
    });
  }
  box.querySelectorAll('.proc-notas').forEach(linha => {
    if (!linha.dataset.nota) return;              // n/a ou nao respondido
    const sel = linha.parentNode.querySelector('.unidade-proc');
    respostas.push({
      etapa: linha.dataset.proc, nota: Number(linha.dataset.nota),
      unidade: sel ? (sel.value || null) : null,
    });
  });
  const obs = ($('f-obs-pesquisa') || {}).value;
  if (obs && respostas.length) respostas[0].comentario =
    [respostas[0].comentario, obs].filter(Boolean).join(' | ');
  return respostas;
}

/* A regua e sempre 0-10, mas o que ela significa muda com a etapa. */
const TEXTO_METRICA = {
  nps:  { nome: 'NPS', min: '0 = nao recomendaria', max: '10 = recomendaria com certeza',
          dica: 'NPS - mede lealdade a marca. Nao repita no mesmo cliente toda visita.' },
  csat: { nome: 'CSAT', min: '0 = muito insatisfeito', max: '10 = muito satisfeito',
          dica: 'CSAT - satisfacao com esta etapa especifica.' },
  ces:  { nome: 'CES', min: '0 = muito dificil', max: '10 = muito facil',
          dica: 'CES - esforco do cliente. Em pos-venda prevê recompra melhor que "recomendaria".' },
};

function ajustarMetrica() {
  const etapa = ($('f-exp-etapa') || {}).value;
  const metrica = (CFG.metrica_por_etapa || {})[etapa] || 'csat';
  const t = TEXTO_METRICA[metrica];
  $('regua-min').textContent = t.min;
  $('regua-max').textContent = t.max;
  $('txt-metrica').textContent = t.dica;

  // NPS cansa: avisa se este cliente ja respondeu ha pouco tempo
  avisarFadigaNps(metrica);
}

function avisarFadigaNps(metrica) {
  const alerta = $('aviso-nps');
  if (!alerta) return;
  alerta.classList.add('oculto');
  if (metrica === undefined) metrica = 'nps';
  if (metrica !== 'nps') return;
  const c = CFG.clientes.find(x => x.nome === ($('f-cliente').value || '').trim());
  const quando = c && (CFG.ultimo_nps || {})[c.codigo];
  if (!quando) return;
  const dias = Math.floor((Date.now() - new Date(quando)) / 86400000);
  const minimo = CFG.dias_minimos_nps || 90;
  if (dias < minimo) {
    alerta.textContent = `Este cliente já respondeu "recomendaria" há ${dias} dia(s). ` +
      `O ideal é esperar ${minimo}. Considere avaliar outra etapa da jornada.`;
    alerta.classList.remove('oculto');
  }
}

/* Evidencias extras: proposta, print de conversa, foto do material do
   concorrente. Varias por ficha, cada uma com o que e. */
let anexos = [];

function montarEvidencias(tipo) {
  const box = $('bloco-evidencias');
  const foco = tipo === 'preco'
    ? 'Proposta do concorrente, conversa do cliente com ele, foto do material'
    : 'Fotos e documentos que comprovem o que foi tratado';
  box.innerHTML = `
    <fieldset class="bloco-evid">
      <legend>Evidências <b class="obrig">opcional</b>
        <span class="dica-ajuda" data-dica="Fotos e documentos que comprovam o que foi tratado: proposta do concorrente, print de conversa, foto da peça com defeito ou do material. Marque o que é cada uma.">?</span></legend>
      <small class="dica">${esc(foco)}. Até ${CFG.max_anexos || 3}.</small>
      <input type="file" id="f-anexo" accept="image/*" multiple>
      <div id="lista-anexos" class="lista-anexos"></div>
    </fieldset>`;
  anexos = [];
  $('f-anexo').addEventListener('change', ev => {
    [...ev.target.files].forEach(arq => comprimir(arq, dataUrl => {
      if (anexos.length >= (CFG.max_anexos || 3)) return;
      anexos.push({ foto: dataUrl, tipo: (CFG.tipos_evidencia || [])[0], descricao: '' });
      desenharAnexos();
    }));
    ev.target.value = '';
  });
}

function desenharAnexos() {
  const lista = $('lista-anexos');
  lista.innerHTML = anexos.map((a, i) => `
    <div class="anexo">
      <img src="${a.foto}" alt="evidência ${i + 1}">
      <div class="anexo-campos">
        <select data-tipo="${i}">
          ${(CFG.tipos_evidencia || []).map(t =>
            `<option value="${esc(t)}"${t === a.tipo ? ' selected' : ''}>${esc(t)}</option>`).join('')}
        </select>
        <input placeholder="observação (opcional)" data-desc="${i}" value="${esc(a.descricao)}">
      </div>
      <button type="button" class="mini" data-remover="${i}">remover</button>
    </div>`).join('');
  lista.querySelectorAll('[data-tipo]').forEach(el =>
    el.onchange = () => { anexos[el.dataset.tipo].tipo = el.value; });
  lista.querySelectorAll('[data-desc]').forEach(el =>
    el.oninput = () => { anexos[el.dataset.desc].descricao = el.value; });
  lista.querySelectorAll('[data-remover]').forEach(b =>
    b.onclick = () => { anexos.splice(Number(b.dataset.remover), 1); desenharAnexos(); });
}

/* compressao no aparelho - o servidor nao processa imagem */
function comprimir(arq, pronto) {
  const leitor = new FileReader();
  leitor.onload = e => {
    const img = new Image();
    img.onload = () => {
      const max = 1280;
      let { width: w, height: h } = img;
      if (w > max || h > max) { const r = Math.min(max / w, max / h); w = Math.round(w * r); h = Math.round(h * r); }
      const cv = document.createElement('canvas');
      cv.width = w; cv.height = h;
      cv.getContext('2d').drawImage(img, 0, 0, w, h);
      pronto(cv.toDataURL('image/jpeg', 0.7));
    };
    img.src = e.target.result;
  };
  leitor.readAsDataURL(arq);
}

function lerCampos(tipo) {
  const extra = {};
  (CAMPOS[tipo] || []).forEach(c => {
    const el = $('x-' + c.id);
    if (!el) return;
    if (c.tipo === 'itens') {
      const fixos = [...el.querySelectorAll('[data-i-nome-fixo]')].map(i => ({
        item: i.dataset.iNomeFixo, preco: i.value.trim(), cesta: true,
      })).filter(x => x.preco);
      const livres = [...el.querySelectorAll('.dupla')].map(d => ({
        item: d.querySelector('[data-i-nome]').value.trim(),
        preco: d.querySelector('[data-i-preco]').value.trim(),
      })).filter(x => x.item && x.preco);
      const linhas = fixos.concat(livres);
      if (linhas.length) extra[c.id] = linhas;
    } else if (c.tipo === 'mudancas_multi') {
      const marcadas = marcadasCadastro();
      if (marcadas.length) extra[c.id] = marcadas;
    } else if (el.value && el.value.trim() && !el.closest('.oculto')) {
      extra[c.id] = el.value.trim();
    }
  });
  if (tipo === 'cadastro' && clienteEscolhido) {
    // o que o sistema tem hoje viaja junto: quem corrige precisa comparar
    const partes = [];
    if (clienteEscolhido.endereco) partes.push(clienteEscolhido.endereco);
    if (clienteEscolhido.telefone) partes.push('tel ' + clienteEscolhido.telefone);
    if (partes.length) extra.cadastro_atual = partes.join(' | ');
  }
  return extra;
}

/* ------------------------------------------------------------------ geoloc */
function pegarGeo() {
  const box = $('box-geo'), txt = $('txt-geo');
  if (!navigator.geolocation) {
    box.className = 'geo falhou'; txt.textContent = 'localizacao: nao suportada';
    return;
  }
  txt.textContent = 'localizacao: buscando...';
  box.className = 'geo';
  navigator.geolocation.getCurrentPosition(
    p => {
      geo = { lat: p.coords.latitude, lon: p.coords.longitude, precisao: p.coords.accuracy };
      box.className = 'geo ok';
      txt.textContent = 'localizacao capturada (~' + Math.round(p.coords.accuracy) + ' m)';
    },
    err => {
      geo = { lat: null, lon: null, precisao: null };
      box.className = 'geo falhou';
      // Permissao negada o navegador guarda: nao pergunta de novo, e o check-in
      // some de TODAS as fichas sem ninguem notar. Aqui ele precisa saber como
      // desfazer, senao o indicador de evidencia fica no piso para sempre.
      txt.innerHTML = err.code === 1
        ? '<b>Localização bloqueada neste aparelho.</b> A ficha salva assim mesmo, '
          + 'mas sem comprovar onde você esteve.<br><small>Para liberar: toque no '
          + 'cadeado ao lado do endereço (ou Ajustes do celular &rarr; o app) e '
          + 'permita a localização. Depois toque em "tentar de novo".</small>'
        : 'sem localizacao (sinal fraco) - da pra salvar assim mesmo';
    },
    { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 }
  );
}

/* -------------------------------------------------------------------- foto */
$('f-foto').addEventListener('change', ev => {
  const arq = ev.target.files && ev.target.files[0];
  if (!arq) return;
  comprimir(arq, dataUrl => {
    fotoDataUrl = dataUrl;
    $('img-previa').src = dataUrl;
    $('previa-foto').classList.remove('oculto');
  });
});

/* ------------------------------------------------------------------- salvar */
$('form-ficha').addEventListener('submit', async ev => {
  ev.preventDefault();
  const erros = [];
  const cliente = $('f-cliente').value.trim();
  const municipio = $('f-municipio').value.trim();
  const objetivo = $('f-objetivo').value.trim();
  const relato = $('f-relato').value.trim();
  const passo = $('f-passo').value.trim();

  if (!cliente) erros.push('Informe o cliente.');
  if (!municipio) erros.push('Informe o municipio.');
  if (!objetivo) erros.push('Informe o objetivo da visita.');

  // O relato e o conteudo da visita - e o que voce le depois. Antes ele podia
  // vir vazio enquanto o proximo passo travava a ficha: o acessorio barrava e o
  // essencial passava.
  if (relato.length < relatoMinimo())
    erros.push('Conte o que aconteceu (pelo menos ' + relatoMinimo() + ' caracteres).');

  // Em visita de relacionamento nem sempre fica pendencia. Ele escreve o passo
  // real OU declara que nao ficou nada - as duas respostas sao legitimas, e
  // ficam registradas de forma diferente.
  const semPendencia = $('f-sem-pendencia').checked && passoOpcional(tipoAtual);
  if (!passo && !semPendencia) {
    erros.push(passoOpcional(tipoAtual)
      ? 'Escreva o proximo passo, ou marque "sem pendencia".'
      : 'O proximo passo e obrigatorio - sem ele a visita nao conta.');
  }
  // obrigatorio so no presencial: opcional viraria 60% em branco em tres
  // semanas, e indicador pela metade nao mede nada
  // ...mas so cobra se a lista de lugares chegou. Com a copia velha do bootstrap
  // guardada no aparelho o select vem vazio, e exigir escolha ali trancaria o
  // representante fora do app inteiro: nenhuma ficha salvaria. Melhor ficha sem
  // o lugar do que visita nao registrada.
  const temLocais = ($('f-local') || { options: [] }).options.length > 1;
  if (temLocais && !canalRemoto(canalAtual) && !($('f-local') || {}).value)
    erros.push('Diga onde foi a interacao.');
  // por telefone nao ha o que fotografar: exigir foto so impediria o registro
  if (FOTO_OBRIGATORIA.includes(tipoAtual) && !fotoDataUrl && canalAtual !== 'telefone')
    erros.push('Este tipo de visita exige foto.');
  if (tipoAtual === 'tecnica') {
    const tp = (document.getElementById('x-problema_tipo') || {}).value;
    const outro = (document.getElementById('x-problema_outros') || {}).value || '';
    if (!tp) erros.push('Escolha o tipo de ocorrência.');
    if (tp === 'Outros' && !outro.trim())
      erros.push('Descreva a ocorrência no campo "Qual?".');
  }
  if (tipoAtual === 'cadastro') {
    const marcadas = marcadasCadastro();
    const sumiu = marcadas.includes(CFG.mudanca_sumiu);
    const desfecho = (($('x-desfecho') || {}).value || '').trim();
    const mapa = CFG.campo_por_mudanca || {};
    if (!marcadas.length) erros.push('Marque o que mudou no cadastro.');
    if (sumiu && !desfecho)
      erros.push('Diga o que vai acontecer agora: você vai procurar, achou, ou não localizou.');
    // sem o dado novo a ocorrência não serve para ninguém corrigir nada
    marcadas.forEach(item => {
      const campo = mapa[item];
      if (!campo) return;
      if (sumiu && campo === 'endereco_novo' && desfecho !== 'Encontrei o endereco novo') return;
      const el = $('x-' + campo);
      if (el && !(el.value || '').trim())
        erros.push('Preencha o novo valor de "' + item + '".');
    });
  }

  const caixa = $('erros-form');
  if (erros.length) {
    caixa.innerHTML = erros.map(e => '- ' + esc(e)).join('<br>');
    caixa.classList.remove('oculto');
    caixa.scrollIntoView({ behavior: 'smooth', block: 'center' });
    return;
  }
  caixa.classList.add('oculto');

  const boxExp = $('bloco-experiencia');
  const notaExp = boxExp.dataset.nota;
  if (tipoAtual !== 'prospeccao' && notaExp === undefined)
    erros.push('Dê a nota da experiência do cliente (0 a 10).');

  boxExp.querySelectorAll('.unidade-proc').forEach(sel => {
    const linha = sel.parentNode.querySelector('.proc-notas');
    if (linha && linha.dataset.nota && !sel.value)
      erros.push('Informe de qual expedição é a nota (Imperatriz, Santa Inês ou Ananindeua).');
  });

  // o codigo vem de quem ele TOCOU na lista; texto igual nao basta
  const achado = clienteEscolhido && clienteEscolhido.nome === cliente
    ? clienteEscolhido
    : CFG.clientes.find(c => c.nome === cliente);
  const ficha = {
    uuid: uuid(), tipo: tipoAtual, canal: canalAtual,
    local_interacao: ($('f-local') || {}).value || null,
    cliente_codigo: achado ? achado.codigo : null,
    cliente_nome: cliente,
    prospect: $('f-prospect').checked || !achado ? 1 : 0,
    municipio, objetivo, relato,
    proximo_passo: passo,
    sem_pendencia: semPendencia ? 1 : 0,
    prox_responsavel: $('f-passo-resp').value.trim(),
    prox_data: $('f-passo-data').value,
    encaminhado_para: $('f-encaminhado').value.trim(),
    lat: geo.lat, lon: geo.lon, precisao: geo.precisao,
    criado_em_disp: new Date().toISOString(),
    foto: fotoDataUrl, extra: lerCampos(tipoAtual),
    problema_tipo: (document.getElementById('x-problema_tipo') || {}).value || null,
    experiencia: lerExperiencia(),
    anexos: anexos,
    app_versao: VERSAO,
    _nivel: nivelEvidencia(!!fotoDataUrl, geo.lat !== null && geo.lon !== null,
                           !!(passo || '').trim()),
  };

  await filaSalvar(ficha);
  localStorage.removeItem('rascunho');
  const codSalvo = ficha.cliente_codigo;
  const uuidSalvo = ficha.uuid;
  limparForm();
  aviso('Ficha salva no celular.');
  if (codSalvo) await perguntarMissoes(codSalvo);
  atualizarStatus();
  sincronizar();
});

function limparForm() {
  $('form-ficha').reset();
  clienteEscolhido = null;
  canalAtual = 'presencial';
  if ($('f-local')) $('f-local').value = '';
  $('f-sem-pendencia').checked = false;
  const blocoPasso = $('f-passo').closest('fieldset') || $('f-passo').parentNode;
  blocoPasso.classList.remove('apagado');
  $('achados-cliente').classList.add('oculto');
  fotoDataUrl = null;
  anexos = [];
  $('previa-foto').classList.add('oculto');
  $('campos-tipo').innerHTML = '';
  $('form-ficha').classList.add('oculto');
  $('passo-tipo').classList.remove('oculto');
  $('aviso-rascunho').classList.add('oculto');
  tipoAtual = null;
}

/* ------------------------------------------------------------------- rascunho */
function salvarRascunho() {
  if (!tipoAtual) return;
  localStorage.setItem('rascunho', JSON.stringify({
    tipo: tipoAtual,
    cliente: $('f-cliente').value, municipio: $('f-municipio').value,
    objetivo: $('f-objetivo').value, relato: $('f-relato').value,
    passo: $('f-passo').value, extra: lerCampos(tipoAtual),
  }));
}
document.addEventListener('input', ev => {
  if (ev.target.closest('#form-ficha')) salvarRascunho();
});

/* ----------------------------------------------------------------- sync */
let sincronizando = false;
async function sincronizar() {
  // Nao usa semRede() aqui de proposito: se a rede voltou sem o navegador
  // avisar, a tentativa e o que descobre. Ela falha rapido e sem custo.
  if (sincronizando || !navigator.onLine) return;
  const fila = await filaPor();
  if (!fila.length) { atualizarStatus(); return; }
  sincronizando = true;
  try {
    const resp = await fetch('/api/fichas', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fichas: fila.slice(0, LOTE_SYNC) }),
    });
    redeCaiu = false;
    if (resp.status === 401) { aviso('Sessao expirou. Entre de novo.', true); return; }
    if (!resp.ok) throw new Error('http ' + resp.status);
    const dados = await resp.json();
    for (const id of dados.aceitas || []) {
      const f = fila.find(x => x.uuid === id);
      if (f) { delete f.foto; f.enviado_em = new Date().toISOString(); await enviadaSalvar(f); }
      await filaTirar(id);
    }
    if ((dados.ocorrencias || []).length) {
      const nums = dados.ocorrencias.map(o => o.numero).join(', ');
      aviso('Ocorrencia aberta: ' + nums);
    } else if ((dados.aceitas || []).length) {
      aviso(dados.aceitas.length + ' ficha(s) enviada(s).');
    }
    let recusadas = 0, adiadas = 0;
    for (const r of dados.rejeitadas || []) {
      // "tente_de_novo" e problema de rede ou de banco, nao da ficha: ela fica
      // na fila e sobe na proxima. Descartar aqui faria o representante perder
      // o que escreveu em campo por causa de uma falha que ja teria passado.
      if (r.motivo === 'tente_de_novo') { adiadas++; continue; }
      // Recusa de verdade nunca vai entrar. Sem tirar da fila, ela fica na
      // frente para sempre e segura tudo que vier depois.
      const f = fila.find(x => x.uuid === r.uuid);
      await filaTirar(r.uuid);
      if (f) { delete f.foto; delete f.anexos; f.recusada = r.motivo || 'recusada'; await enviadaSalvar(f); }
      recusadas++;
    }
    if (recusadas)
      aviso(recusadas + ' ficha(s) recusada(s). Veja em "Minhas fichas".', true);
    else if (adiadas)
      aviso(adiadas + ' ficha(s) esperando - o servidor nao respondeu agora. '
        + 'Continuam guardadas e sobem sozinhas.', true);
  } catch (e) {
    // Offline nao e erro: a fila continua guardada e tenta de novo. Erro do
    // servidor tem que aparecer, senao o numero da fila fica parado sem
    // explicacao nenhuma na tela.
    if (e instanceof TypeError) redeCaiu = true;      // nao saiu do aparelho
    if (!semRede()) aviso('Nao consegui enviar agora. Tento de novo em 1 minuto.', true);
  } finally {
    sincronizando = false;
    atualizarStatus();
    if (telaAtiva() === 'fichas') renderFichas();
  }
}

async function atualizarStatus() {
  const fila = await filaPor();
  const pc = $('pt-conexao'), pf = $('pt-fila'), bs = $('btn-sync');
  if (semRede()) { pc.textContent = 'sem internet'; pc.className = 'pastilha offline'; }
  else { pc.textContent = 'online'; pc.className = 'pastilha online'; }
  if (fila.length) {
    pf.textContent = fila.length + ' na fila';
    pf.className = 'pastilha fila';
    pf.classList.remove('oculto');
    bs.classList.toggle('oculto', semRede());
  } else { pf.classList.add('oculto'); bs.classList.add('oculto'); }
}
// Quando a pagina abre pelo cache, o navegador ja se acha online e nunca dispara
// o evento 'online'. Sem esta sonda a pastilha ficaria em "sem internet" para
// sempre depois que o sinal voltasse.
async function sondarRede() {
  try {
    await fetch('/ping', { cache: 'no-store' });
    redeCaiu = false;
  } catch (e) { redeCaiu = true; }
  await atualizarStatus();
}
window.addEventListener('online', () => { redeCaiu = false; atualizarStatus(); sincronizar(); });
window.addEventListener('offline', () => { redeCaiu = true; atualizarStatus(); });
$('btn-sync').onclick = sincronizar;

/* ---------------------------------------------------------------- telas */
const telaAtiva = () => document.querySelector('.aba.ativa').dataset.tela;
document.querySelectorAll('.aba').forEach(b => b.onclick = () => {
  document.querySelectorAll('.aba').forEach(x => x.classList.remove('ativa'));
  document.querySelectorAll('.tela').forEach(x => x.classList.remove('ativa'));
  b.classList.add('ativa');
  $('tela-' + b.dataset.tela).classList.add('ativa');
  if (b.dataset.tela === 'fichas') renderFichas();
  if (b.dataset.tela === 'resumo') renderResumo();
});
document.querySelectorAll('.cartao-tipo').forEach(b => b.onclick = () => {
  tipoAtual = b.dataset.tipo;
  $('rotulo-tipo').textContent = b.querySelector('b').textContent;
  montarCampos(tipoAtual);
  ajustarBlocoPasso(tipoAtual);
  desenharCanais();
  desenharLocais();
  ajustarPorCanal();
  montarExperiencia(tipoAtual);
  montarEvidencias(tipoAtual);
  $('passo-tipo').classList.add('oculto');
  $('form-ficha').classList.remove('oculto');
  pegarGeo();
  window.scrollTo(0, 0);
});
$('btn-voltar').onclick = () => { limparForm(); localStorage.removeItem('rascunho'); };
$('btn-geo').onclick = pegarGeo;

$('f-relato').addEventListener('input', ev => {
  const n = ev.target.value.trim().length, el = $('contador-relato');
  el.textContent = n + ' de ' + CFG.relato_min + ' caracteres recomendados';
  el.className = 'dica ' + (n >= CFG.relato_min ? 'bom' : (n > 0 ? 'ruim' : ''));
});
/* Busca de cliente feita na mao.

   O <datalist> do navegador nao dava conta: 1457 opcoes num celular, filtro por
   prefixo em alguns navegadores (e 11% dos nomes comecam com o CNPJ, entao
   digitar o nome da loja nao achava nada) e casamento por igualdade exata do
   texto - se ele digitasse e nao tocasse na sugestao, a ficha ia sem codigo.
   Agora ele digita, ve os achados e TOCA em um; o codigo fica guardado aqui. */
let clienteEscolhido = null;

const semAcento = t => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

function buscarClientes(termo) {
  const t = semAcento(termo);
  if (t.length < 2) return [];
  const achados = [];
  for (const c of CFG.clientes || []) {
    if (semAcento(c.nome).includes(t) || semAcento(c.cidade).includes(t)
        || String(c.codigo).includes(t)) {
      achados.push(c);
      if (achados.length >= 20) break;
    }
  }
  return achados;
}

function mostrarAchados(lista) {
  const cx = $('achados-cliente');
  if (!lista.length) return cx.classList.add('oculto');
  cx.innerHTML = lista.map((c, i) => `
    <button type="button" class="achado" data-i="${i}">
      <b>${esc(c.nome)}</b>
      <small>${esc(c.cidade || 'sem cidade')} · cod ${esc(c.codigo)}${c.curva ? ' · curva ' + esc(c.curva) : ''}</small>
    </button>`).join('');
  cx.classList.remove('oculto');
  cx.querySelectorAll('.achado').forEach(b => b.onclick = () => {
    escolherCliente(lista[Number(b.dataset.i)]);
  });
}

function escolherCliente(c) {
  clienteEscolhido = c;
  $('f-cliente').value = c.nome;
  $('achados-cliente').classList.add('oculto');
  desenharCliente(c);
}

$('f-cliente').addEventListener('input', ev => {
  const termo = ev.target.value.trim();
  // digitou de novo: a escolha anterior nao vale mais
  if (clienteEscolhido && clienteEscolhido.nome !== termo) clienteEscolhido = null;
  mostrarAchados(buscarClientes(termo));
  if (!clienteEscolhido) desenharCliente(null);
});

function desenharCliente(c) {
  const cartao = $('cartao-cliente');
  if (c) {
    $('dica-cliente').textContent = '';
    const brl = v => (v || 0).toLocaleString('pt-BR',
      { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
    cartao.innerHTML = `
      <div class="cc-linha"><span>Codigo</span><b>${esc(c.codigo)}</b></div>
      <div class="cc-linha"><span>Cidade</span><b>${esc(c.cidade || '-')}</b></div>
      <div class="cc-linha"><span>Rota</span><b>${esc(c.rota || '-')}</b></div>
      <div class="cc-linha"><span>Vendedor</span><b>${esc(c.vendedor || '-')}</b></div>
      <div class="cc-linha"><span>Curva</span><b>${c.curva ? 'classe ' + esc(c.curva) : 'sem classificacao'}</b></div>
      <div class="cc-linha"><span>Comprou 12m</span><b>${brl(c.vol_12m)}</b></div>
      <div class="cc-linha"><span>Endereco</span><b>${esc(c.endereco || 'sem endereco cadastrado')}</b></div>
      <div class="cc-linha"><span>Telefone</span><b>${esc(c.telefone || 'sem telefone cadastrado')}</b></div>`
      + blocoMissoes(c.codigo);
    cartao.classList.remove('oculto');
    if (c.cidade && !$('f-municipio').value) $('f-municipio').value = c.cidade;
    if (c.vendedor && !$('f-encaminhado').value) {
      const primeiro = c.vendedor.trim().split(/\s+/)[0].toLowerCase();
      const dl = $('lista-responsaveis');
      const casa = dl && [...dl.options].find(o =>
        o.value.toLowerCase().startsWith(primeiro));
      // sugere quem cuida do cliente na carteira; o REP pode trocar digitando
      $('f-encaminhado').value = casa ? casa.value : c.vendedor.split(/\s+/)[0];
    }
    if (typeof ajustarMetrica === 'function' && $('f-exp-etapa')) ajustarMetrica();
  } else {
    cartao.classList.add('oculto');
    $('dica-cliente').textContent = $('f-cliente').value.trim()
      ? 'toque no cliente na lista acima; se nao aparecer, sera registrado como cliente novo'
      : '';
  }
}

// tocar fora fecha a lista de achados
document.addEventListener('click', ev => {
  if (!ev.target.closest('#achados-cliente') && ev.target.id !== 'f-cliente') {
    $('achados-cliente').classList.add('oculto');
  }
});

/* ------------------------------------------------------------- renderizacao */
let FICHAS_VISTA = [];

async function renderFichas() {
  const box = $('lista-fichas');
  const fila = await filaPor(), enviadas = await enviadasPor();

  /* O historico mora no SERVIDOR, nao no aparelho.

     Antes esta lista saia so do IndexedDB do celular. Quando o navegador limpou
     os dados do site, o Sipiao abriu "Minhas fichas" e viu "Nenhuma ficha
     ainda" - com as 29 fichas dele intactas no servidor o tempo todo. O mesmo
     aconteceria ao trocar de aparelho.

     A fila continua vindo do aparelho, porque ela so existe la. */
  let doServidor = [];
  try {
    const r = await fetch('/api/fichas?limite=200');
    if (r.ok) doServidor = (await r.json()).fichas || [];
  } catch (e) { /* sem rede: segue com o que o aparelho tem */ }

  const vistos = new Set();
  const todas = [];
  for (const f of fila) { todas.push({ ...f, _pendente: true }); vistos.add(f.uuid); }
  for (const f of doServidor) {
    if (vistos.has(f.uuid)) continue;
    vistos.add(f.uuid);
    todas.push(f);
  }
  for (const f of enviadas) {
    if (vistos.has(f.uuid)) continue;
    vistos.add(f.uuid);
    todas.push(f);
  }
  todas.sort((a, b) => String(quandoDaFicha(b)).localeCompare(String(quandoDaFicha(a))));
  FICHAS_VISTA = todas;
  pintarFichas();
}

const quandoDaFicha = f => f.recebido_em || f.enviado_em || f.criado_em_disp || '';

const campoBuscaFichas = document.getElementById('busca-fichas');
if (campoBuscaFichas) campoBuscaFichas.addEventListener('input', pintarFichas);

function pintarFichas() {
  const box = $('lista-fichas');
  const termo = semAcento(($('busca-fichas') || {}).value || '').trim();
  const lista = !termo ? FICHAS_VISTA : FICHAS_VISTA.filter(f =>
    semAcento(f.cliente_nome).includes(termo) || semAcento(f.municipio).includes(termo));

  const contador = $('conta-fichas');
  if (contador) contador.textContent = FICHAS_VISTA.length
    ? `${lista.length} de ${FICHAS_VISTA.length} ficha(s) · toque para abrir`
    : '';

  if (!lista.length) {
    box.innerHTML = FICHAS_VISTA.length
      ? '<div class="vazio">Nenhuma ficha com esse nome.</div>'
      : (semRede()
        ? '<div class="vazio">Sem internet e sem cópia no aparelho. Abra uma vez '
          + 'com sinal para ver o seu histórico.</div>'
        : '<div class="vazio">Nenhuma ficha ainda.</div>');
    return;
  }
  box.innerHTML = lista.slice(0, 120).map((f, i) => {
    const selo = f.recusada ? `<span class="selo fraco">recusada: ${esc(f.recusada)}</span>`
      : f._pendente ? '<span class="selo pendente">na fila</span>'
      : '<span class="selo forte">enviada</span>';
    const d = new Date(quandoDaFicha(f) || Date.now());
    const data = isNaN(d) ? '' : `${d.toLocaleDateString('pt-BR')} `
      + d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
    const canal = f.canal && f.canal !== 'presencial' ? ` · ${esc(f.canal)}` : '';
    return `<div class="item ficha-minha" data-abrir-ficha="${i}">
      <div class="item-topo"><b>${esc(f.cliente_nome)}</b>${selo}</div>
      <div class="meta">${esc(f.tipo)}${canal} - ${esc(f.municipio || '')} - ${data}</div>
      <div class="meta">proximo passo: ${esc(f.proximo_passo || '-')}</div>
      <div class="corpo-ficha oculto"></div>
    </div>`;
  }).join('');

  box.querySelectorAll('[data-abrir-ficha]').forEach(el => el.onclick = () => {
    const f = lista[Number(el.dataset.abrirFicha)];
    const corpo = el.querySelector('.corpo-ficha');
    const abrindo = corpo.classList.contains('oculto');
    if (abrindo && !corpo.innerHTML) corpo.innerHTML = detalheDaFicha(f);
    corpo.classList.toggle('oculto', !abrindo);
    el.classList.toggle('aberta', abrindo);
  });
}

/* Ele pediu para reler o que escreveu antes de voltar no cliente. A lista
   mostrava so o cabecalho; o relato, que e o conteudo da visita, ficava
   inalcancavel depois de salvo. */
function detalheDaFicha(f) {
  const bloco = (rot, val) => val
    ? `<div class="bloco-ficha"><h4>${esc(rot)}</h4><p>${esc(val)}</p></div>` : '';
  let extra = '';
  try {
    const e = typeof f.extra_json === 'string' ? JSON.parse(f.extra_json) : (f.extra || {});
    extra = Object.entries(e || {})
      .filter(([k, v]) => v && typeof v !== 'object')
      .map(([k, v]) => `<div class="cc-linha"><span>${esc(k.replace(/_/g, ' '))}</span><b>${esc(v)}</b></div>`)
      .join('');
  } catch (err) { /* ficha antiga sem extra: segue sem o bloco */ }

  return bloco('Objetivo', f.objetivo)
    + bloco('O que aconteceu', f.relato)
    + (f.proximo_passo
        ? `<div class="bloco-ficha"><h4>Próximo passo</h4><p>${esc(f.proximo_passo)}
             ${f.prox_responsavel ? `<br><small>quem: ${esc(f.prox_responsavel)}</small>` : ''}
             ${f.prox_data ? `<br><small>quando: ${esc(dataBr(f.prox_data))}</small>` : ''}
             ${f.encaminhado_para ? `<br><small>encaminhado: ${esc(f.encaminhado_para)}</small>` : ''}</p></div>`
        : f.sem_pendencia
          ? '<div class="bloco-ficha"><h4>Próximo passo</h4><p>sem pendência</p></div>' : '')
    + (f.exp_nota != null
        ? `<div class="bloco-ficha"><h4>Pesquisa</h4><p>nota ${esc(f.exp_nota)}
             ${f.exp_etapa ? '· ' + esc(f.exp_etapa) : ''}
             ${f.exp_comentario ? `<br><small>"${esc(f.exp_comentario)}"</small>` : ''}</p></div>` : '')
    + (f.ocorrencia_num
        ? `<div class="bloco-ficha"><h4>Ocorrência</h4><p>${esc(f.ocorrencia_num)}
             ${f.ocorrencia_status ? '· ' + esc(f.ocorrencia_status) : ''}</p></div>` : '')
    + (extra ? `<div class="bloco-ficha"><h4>Detalhes</h4>${extra}</div>` : '')
    + (f.foto_arquivo
        ? `<div class="bloco-ficha"><h4>Foto</h4><img class="ficha-foto" src="/foto/${esc(f.foto_arquivo)}" alt="foto da visita"></div>` : '')
    + (f.lat ? `<div class="bloco-ficha"><h4>Local</h4><p><a target="_blank" rel="noopener"
         href="https://maps.google.com/?q=${f.lat},${f.lon}">ver no mapa</a></p></div>` : '');
}

async function renderResumo() {
  const box = $('cartoes-resumo'), det = $('detalhe-resumo');
  try {
    const r = await fetch('/api/resumo');
    if (!r.ok) throw new Error();
    desenharResumo(await r.json(), '');
  } catch (e) {
    // Sem rede o resumo nao some: ele e refeito com o que esta gravado no
    // aparelho. Conta a fila junto, que o servidor ainda nem viu.
    desenharResumo(await resumoLocal(),
      'Contas feitas no próprio aparelho, sem rede. Entram as suas fichas deste '
      + 'celular, inclusive as que ainda estão na fila.');
  }

  function desenharResumo(d, nota) {
    // A meta vem primeiro, mas NUNCA sozinha: logo abaixo ficam qualidade e
    // clientes distintos. O jeito mais facil de bater numero e escrever pouco e
    // repetir cliente - com os tres na mesma tela isso nao se esconde.
    const m = d.meta;
    $('faixa-meta').innerHTML = !m ? '' : `
      <div class="meta-barra ${m.em_dia ? 'ok' : 'atras'}">
        <div class="meta-topo">
          <span class="meta-dia">${m.dia_de_planejamento
            ? 'Sábado — dia de organizar e planejar a semana'
            : `Hoje <b>${m.hoje}</b> de ${m.meta_dia}`}</span>
          <span class="meta-sem"><b>${m.semana}</b> de ${m.meta_semana} na semana</span>
        </div>
        <div class="meta-trilho"><div class="meta-cheio" style="width:${Math.min(m.pct_semana, 100)}%"></div></div>
        <div class="meta-nota">${
          m.pode_compensar
            ? `Faltam <b>${m.falta_semana}</b> para fechar a semana — dá para recuperar hoje.`
          : m.dia_de_planejamento ? 'Semana fechada. Bom momento para montar o roteiro da próxima.'
          : m.em_dia ? `Em dia. ${m.clientes_semana} cliente(s) diferentes nesta semana.`
          : `Esperado até aqui: ${m.esperado_ate_hoje}. Faltam <b>${m.falta_semana}</b> para fechar a semana.`
        }</div>
      </div>`;
    box.innerHTML = `
      <div class="cartao"><div class="num">${d.total}</div><div class="rot">fichas no mes</div></div>
      <div class="cartao"><div class="num">${d.qualidade}%</div><div class="rot">com proximo passo</div></div>
      <div class="cartao"><div class="num">${d.clientes}</div><div class="rot">clientes tocados</div></div>
      <div class="cartao"><div class="num">${d.municipios}</div><div class="rot">municipios</div></div>`;
    const linhas = Object.entries(d.por_tipo || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v}</td></tr>`).join('');
    const niveis = Object.entries(d.por_nivel || {}).map(([k, v]) => `<tr><td>evidencia ${esc(k)}</td><td>${v}</td></tr>`).join('');
    det.innerHTML = (linhas || niveis ? `<table>${linhas}${niveis}</table>` : '')
      + (nota ? `<p class="explica">${esc(nota)}</p>` : '');
  }
}

async function resumoLocal() {
  const mes = new Date().toISOString().slice(0, 7);
  const fila = await filaPor(), enviadas = await enviadasPor();
  const todas = [...fila, ...enviadas].filter(f =>
    !f.recusada && String(f.criado_em_disp || '').slice(0, 7) === mes);

  const conta = (chave, vazio) => todas.reduce((acc, f) => {
    const k = (f[chave] || '').toString().trim() || vazio;
    if (k) acc[k] = (acc[k] || 0) + 1;
    return acc;
  }, {});
  const distintos = chave =>
    new Set(todas.map(f => (f[chave] || '').toString().trim()).filter(Boolean)).size;

  const comPasso = todas.filter(f => (f.proximo_passo || '').trim()).length;
  return {
    mes, total: todas.length, validas: comPasso,
    qualidade: todas.length ? Math.round(1000.0 * comPasso / todas.length) / 10 : 0.0,
    por_tipo: conta('tipo'), por_nivel: conta('_nivel', 'leve'),
    municipios: distintos('municipio'), clientes: distintos('cliente_nome'),
  };
}

/* ------------------------------------------------------------------ recados

O recado do gestor vem dentro do /api/bootstrap, que o service worker guarda.
Assim ele continua visivel na estrada sem sinal - que e justamente quando o
representante precisa lembrar do que combinou antes de sair.
*/
const recadosDoCliente = cod =>
  ((CFG.recados || {}).por_cliente || {})[cod] || [];

function blocoMissoes(cod) {
  const lista = recadosDoCliente(cod);
  if (!lista.length) return '';
  return `<div class="missoes">`
    + lista.map(r => caixaRecado(r, 'missao')).join('') + `</div>`;
}

const dataBr = iso => {
  if (!iso) return '';
  const d = String(iso).slice(0, 10).split('-');
  return d.length === 3 ? `${d[2]}/${d[1]}/${d[0]}` : iso;
};

/* Responder e o jeito de marcar como lido.

   Antes havia so um botao "ok, li" e nenhum lugar para escrever - o Sipiao
   perguntou onde responder, e a resposta honesta era "em lugar nenhum". Agora
   o recado so sai da tela com uma resposta escrita: e o retorno que o gestor
   precisa, e evita o "li" automatico que nao diz nada.
*/
const RESPOSTA_MIN = 5;

function caixaRecado(r, classe) {
  const quem = esc((r.criado_por_nome || '').split(' ')[0]);
  return `<div class="${classe}" data-recado="${r.id}">
    <b>${quem}:</b> ${esc(r.texto)}
    ${r.prazo ? `<span class="prazo">até ${esc(dataBr(r.prazo))}</span>` : ''}
    <div class="responder">
      <textarea rows="2" data-resp="${r.id}"
        placeholder="responda aqui — o que você fez, ou o que descobriu"></textarea>
      <button type="button" class="mini" data-enviar="${r.id}">Responder e marcar como lido</button>
    </div>
  </div>`;
}

/* Um handler so para os dois lugares onde o recado aparece: a faixa do topo e
   o cartao do cliente. */
async function responderRecado(id, caixa) {
  const campo = caixa.querySelector(`[data-resp="${id}"]`);
  const texto = (campo.value || '').trim();
  if (texto.length < RESPOSTA_MIN) {
    campo.focus();
    return aviso('Escreva uma resposta antes de marcar como lido.', true);
  }
  if (semRede()) {
    return aviso('Sem sinal para responder agora. Tente quando voltar a rede.', true);
  }
  try {
    const r = await fetch(`/api/meus-recados/${id}/concluir`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resposta: texto }),
    });
    if (!r.ok) return aviso('Nao consegui enviar a resposta agora.', true);
  } catch (e) {
    return aviso('Sem sinal para responder agora. Tente quando voltar a rede.', true);
  }
  tirarRecadoDoCache(id);
  const bloco = caixa.querySelector(`[data-recado="${id}"]`);
  if (bloco) bloco.remove();
  const faixa = $('faixa-recados');
  if (faixa && !faixa.querySelector('[data-recado]')) faixa.classList.add('oculto');
  aviso('Respondido. O Ricardo ja ve aqui.');
}

function tirarRecadoDoCache(id) {
  const rec = CFG.recados || {};
  rec.gerais = (rec.gerais || []).filter(x => x.id !== id);
  const por = rec.por_cliente || {};
  for (const cod of Object.keys(por)) {
    por[cod] = por[cod].filter(x => x.id !== id);
    if (!por[cod].length) delete por[cod];
  }
  cacheGravar('cfg', CFG);
}

function pintarRecadosGerais() {
  const faixa = $('faixa-recados');
  if (!faixa) return;
  const gerais = ((CFG.recados || {}).gerais || []);
  if (!gerais.length) return faixa.classList.add('oculto');
  faixa.innerHTML = gerais.map(r => caixaRecado(r, 'recado-geral')).join('');
  faixa.classList.remove('oculto');
}

// vale para a faixa do topo e para o cartao do cliente
document.addEventListener('click', ev => {
  const b = ev.target.closest('[data-enviar]');
  if (!b) return;
  responderRecado(Number(b.dataset.enviar), b.closest('[data-recado]').parentNode);
});

/* Depois de salvar a ficha, lembra da missao daquele cliente. A resposta nao
   cabe aqui (o formulario ja se fechou): o recado continua no cartao do
   cliente, com a caixa de resposta, ate ele responder. */
async function perguntarMissoes(cod) {
  const lista = recadosDoCliente(cod);
  if (!lista.length) return;
  aviso('Voce tem ' + lista.length + ' recado(s) deste cliente esperando resposta. '
    + 'Escolha o cliente de novo para responder.', true);
}

/* -------------------------------------------------------------- inicializacao */
async function carregarCfg() {
  try {
    const r = await fetch('/api/bootstrap');
    // Esta e a primeira chamada de rede da abertura, entao e ela que diz se ha
    // rede de verdade. Cabecalho posto pelo service worker quando serve o cache.
    redeCaiu = r.headers.get('X-Rep-Cache') === '1';
    if (r.ok) {
      CFG = await r.json();
      await cacheGravar('cfg', CFG);
    } else throw new Error();
  } catch (e) {
    if (e instanceof TypeError) redeCaiu = true;
    const c = await cacheLer('cfg');
    if (c && c.valor) CFG = c.valor;
  }
  pintarRecadosGerais();
  desenharSupervisao();
  $('lista-municipios').innerHTML = (CFG.municipios || [])
    .map(m => `<option value="${esc(m)}">`).join('');

  // quem executa o proximo passo: sugere pessoas e areas reais, mas aceita
  // nome digitado - sempre vai faltar alguem na lista (terceiro, motorista...)
  const grupos = CFG.responsaveis || {};
  const nomes = Object.entries(grupos).flatMap(([grupo, lista]) =>
    lista.map(n => ({ nome: n, grupo })));
  const dl = $('lista-responsaveis');
  if (dl) dl.innerHTML = nomes
    .map(x => `<option value="${esc(x.nome)}">${esc(x.grupo)}</option>`).join('');
}

function recuperarRascunho() {
  const cru = localStorage.getItem('rascunho');
  if (!cru) return;
  try {
    const r = JSON.parse(cru);
    if (!r.tipo) return;
    const botao = document.querySelector(`.cartao-tipo[data-tipo="${r.tipo}"]`);
    if (!botao) return;
    botao.click();
    $('f-cliente').value = r.cliente || '';
    clienteEscolhido = (CFG.clientes || []).find(c => c.nome === r.cliente) || null;
    if (clienteEscolhido) desenharCliente(clienteEscolhido);
    $('f-municipio').value = r.municipio || '';
    $('f-objetivo').value = r.objetivo || '';
    $('f-relato').value = r.relato || '';
    $('f-passo').value = r.passo || '';
    $('aviso-rascunho').classList.remove('oculto');
  } catch (e) { /* rascunho corrompido - ignora */ }
}

(async function iniciar() {
  await abrirBD();
  await carregarCfg();
  await atualizarStatus();
  recuperarRascunho();
  sincronizar();
  setInterval(async () => {
    if (semRede()) await sondarRede();
    sincronizar();
  }, 60000);
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }
})();
