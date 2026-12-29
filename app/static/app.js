// Versão desta página. Se for diferente da do servidor, o servidor
// precisa ser reiniciado para pegar o código novo.
const VERSAO_PAGINA = "0.9.2";

// ---------- utilidades ----------
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const numDe = (rotulo) => (rotulo.match(/cliente (\d+)/) || [, "?"])[1];

function aviso(texto, erro = false) {
  const el = $("#aviso");
  el.textContent = texto;
  el.className = "aviso" + (erro ? " erro" : "");
  el.hidden = false;
  clearTimeout(aviso.t);
  if (!erro) aviso.t = setTimeout(() => (el.hidden = true), 8000);
}

// tempo até a limpeza automática apagar a ligação
function faltam(expira) {
  const min = Math.round((expira * 1000 - Date.now()) / 60000);
  if (min <= 0) return "na próxima limpeza";
  return min >= 60 ? `${Math.floor(min / 60)}h${String(min % 60).padStart(2, "0")}` : `${min} min`;
}

function tituloDe(r) {
  if (r.titulo) return r.titulo;
  const base = (r.resumo || "").replace(/\s+/g, " ").trim();
  if (base.length <= 60) return base || "(sem título)";
  const corte = base.slice(0, 60);
  return corte.slice(0, corte.lastIndexOf(" ") > 30 ? corte.lastIndexOf(" ") : 60) + "…";
}

// ---------- servidor (selo do topo + diagnóstico) ----------
async function verificarServidor() {
  const pill = $("#servidor");
  try {
    const s = await (await fetch("/api/status")).json();
    if (s.versao !== VERSAO_PAGINA) {
      pill.textContent = `servidor desatualizado (v${s.versao}): feche a janela preta e abra o INICIAR.bat`;
      pill.className = "pill pill-err";
    } else {
      pill.textContent = `v${s.versao}`;
      pill.className = "pill pill-ok";
    }
    $("#diag").innerHTML = `
      <dt>Versão</dt><dd>${esc(s.versao)}</dd>
      <dt>Python</dt><dd>${esc(s.python)}</dd>
      <dt>Sistema</dt><dd>${esc(s.sistema)}</dd>
      <dt>Pasta de dados</dt><dd>${esc(s.pasta_dados)}</dd>
      <dt>Limpeza</dt><dd>${s.retencao_horas ? `ligações feitas são apagadas ${s.retencao_horas} h depois de marcadas` : "desligada"}</dd>`;
    const av = $("#aviso-retencao");
    av.hidden = !s.retencao_horas;
    av.textContent = `Ligações marcadas como feitas são apagadas (áudio, transcrição e resumo) ${s.retencao_horas} h depois. As não marcadas ficam.`;
  } catch {
    pill.textContent = "servidor fora do ar";
    pill.className = "pill pill-err";
  }
}

// ---------- estado geral ----------
let dados = null;           // última resposta de /api/ligacoes
let filtro = "abertas";
try { filtro = localStorage.getItem("filtro") || "abertas"; } catch { /* sem armazenamento */ }
let ultimoHtml = "";
let novos = new Set();      // destacados por alguns segundos depois do envio
let timer = null;

async function atualizar() {
  clearTimeout(timer);
  try {
    dados = await (await fetch("/api/ligacoes")).json();
  } catch {
    $("#servidor").textContent = "servidor fora do ar";
    $("#servidor").className = "pill pill-err";
    timer = setTimeout(atualizar, 5000);
    return;
  }
  desenharAndamento();
  desenharLista();
  desenharConfig();
  // enquanto há trabalho, atualiza rápido; parado, bem devagar
  const ativo = dados.ocupado || dados.itens.some((i) => ["na fila", "transcrevendo", "resumindo"].includes(i.etapa));
  if (!document.hidden) timer = setTimeout(atualizar, ativo && !dados.pausado ? 1500 : 15000);
}

// aba escondida não consulta o servidor; ao voltar, atualiza na hora
document.addEventListener("visibilitychange", () => { if (!document.hidden) atualizar(); });

// ---------- faixa de andamento ----------
function desenharAndamento() {
  const it = dados.itens;
  const total = it.length;
  const conta = (f) => it.filter(f).length;
  const prontos = conta((i) => i.etapa === "pronto");
  const erros = conta((i) => i.etapa === "erro");
  const esperandoIA = conta((i) => i.etapa === "aguardando IA");
  const naFila = conta((i) => i.etapa === "na fila" || i.etapa === "pausado");
  const tr = it.find((i) => i.etapa === "transcrevendo");
  const rs = it.find((i) => i.etapa === "resumindo");

  let icone = "ok", titulo, sub = [];
  if (!total) {
    icone = "neutro"; titulo = "Nenhuma ligação ainda";
    sub.push("Arraste os áudios acima para começar.");
  } else if (dados.pausado) {
    icone = "pausa"; titulo = "Pausado";
    sub.push(`${naFila} esperando`, `${prontos} de ${total} prontas`);
  } else if (tr || rs || naFila) {
    icone = "rodando";
    const partes = [];
    if (tr) partes.push(`Transcrevendo ${tr.rotulo} · ${tr.progresso || 0}%`);
    if (rs) partes.push(`resumindo ${rs.rotulo}`);
    titulo = partes.join(" · ") || (dados.aviso ? "IA indisponível, aguardando" : "Preparando…");
    if (!tr && !rs && dados.aviso) icone = "alerta";
    titulo = titulo[0].toUpperCase() + titulo.slice(1);
    sub.push(`${prontos} de ${total} prontas`);
    if (naFila) sub.push(`${naFila} na fila`);
  } else if (esperandoIA) {
    icone = "alerta"; titulo = "Resumo esperando a IA";
    sub.push(`${esperandoIA} transcrita(s) aguardando. Configure a chave no arquivo .env e elas são resumidas sozinhas.`);
  } else {
    icone = erros ? "alerta" : "ok";
    titulo = erros ? `Tudo processado, ${erros} com erro` : "Tudo pronto";
    sub.push(`${prontos} de ${total} resumidas`);
  }
  if (dados.aviso) sub.push(dados.aviso);
  if (erros && icone !== "alerta") sub.push(`${erros} com erro`);

  $("#and-icone").className = "ponto ponto-" + icone;
  $("#and-titulo").textContent = titulo;
  $("#and-sub").textContent = sub.join(" · ");

  const bt = $("#btn-pausa");
  bt.hidden = !(dados.pausado || tr || rs || naFila);
  bt.textContent = dados.pausado ? "Retomar" : "Pausar";
  bt.className = dados.pausado ? "" : "secundario";

  // anel geral: transcrever vale 80%, resumir 20%
  const peso = (i) => i.etapa === "pronto" || i.etapa === "erro" ? 1
    : i.fase === "resumo" ? 0.8 : i.etapa === "transcrevendo" ? 0.8 * (i.progresso || 0) / 100 : 0;
  const pct = total ? (100 * it.reduce((t, i) => t + peso(i), 0)) / total : 0;
  const volta = 2 * Math.PI * 18;
  const arco = $("#anel-arco");
  arco.style.strokeDasharray = volta;
  arco.style.strokeDashoffset = volta * (1 - pct / 100);
  $("#anel-pct").textContent = total ? Math.floor(pct) + "%" : "—";
  $("#anel").className = "anel anel-" + icone;
}

$("#btn-pausa").addEventListener("click", async (ev) => {
  ev.target.disabled = true;
  await fetch(dados.pausado ? "/api/pipeline/retomar" : "/api/pipeline/pausar", { method: "POST" });
  ev.target.disabled = false;
  atualizar();
});

// ---------- lista de ligações ----------
const ROTULO_ETAPA = {
  "na fila": "Na fila", transcrevendo: "Transcrevendo", resumindo: "Resumindo",
  pausado: "Pausado", "aguardando IA": "Aguardando IA", erro: "Erro",
};

function linha(i) {
  const pronto = i.etapa === "pronto";
  const meta = [];
  if (i.ticket) meta.push(`<span class="ticket">#${esc(i.ticket)}</span>`);
  if (i.data) meta.push(`<span>${esc(i.data)}</span>`);
  if (pronto && i.status) meta.push(`<span class="st st-${esc(i.status)}">${esc(i.status)}</span>`);
  if (i.feito) meta.push(`<span class="selo-feito">✓ Registrado em ${esc(i.feito)}</span>`);
  if (i.feito && i.expira_em) meta.push(`<span>apaga em ${faltam(i.expira_em)}</span>`);

  let principal, acoes = "";
  if (pronto) {
    principal = `<div class="titulo">${esc(tituloDe(i))}</div>`;
    acoes = i.feito
      ? `<button class="leve" data-acao="abrir">Abrir</button>
         <button class="leve" data-acao="desfazer" title="Volta para A registrar">Desmarcar</button>`
      : `<button class="leve" data-acao="cp-titulo" title="Copiar título">Título</button>
         <button class="leve" data-acao="cp-escopo" title="Copiar escopo formatado">Escopo</button>
         <button class="leve" data-acao="abrir">Abrir</button>
         <button class="ok" data-acao="feito" title="Já registrei no ticket">✓ Feito</button>`;
  } else {
    const txt = i.etapa === "transcrevendo" ? `Transcrevendo… ${i.progresso || 0}%`
      : i.etapa === "resumindo" ? "Resumindo com IA…"
      : i.etapa === "na fila" ? (i.fase === "resumo" ? "Transcrito, na fila do resumo" : "Na fila")
      : i.etapa === "erro" ? esc(i.erro || "Erro") + (i.tentar_em
          ? ` <span class="volta">· tenta de novo sozinha às ${new Date(i.tentar_em * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}</span>` : "")
      : ROTULO_ETAPA[i.etapa] || i.etapa;
    principal = `<div class="titulo espera">${i.etapa === "erro" ? txt : esc(txt)}</div>`;
    if (i.etapa === "transcrevendo")
      principal += `<div class="mini"><div style="width:${i.progresso || 0}%"></div></div>`;
    if (i.etapa === "erro") acoes = `<button class="leve" data-acao="tentar">Tentar de novo</button>`;
    if (i.fase === "resumo" && i.etapa !== "resumindo")
      acoes += `<a class="leve link" href="/api/transcricao/${encodeURIComponent(i.nome)}" target="_blank">Transcrição</a>`;
  }
  return `<li class="item e-${i.etapa.replace(/ /g, "-")}${i.feito ? " feito" : ""}${novos.has(i.nome) ? " novo" : ""}" data-nome="${esc(i.nome)}">
    <div class="num" title="${esc(i.rotulo)} · ${esc(i.original || "")}">${i.feito ? "✓" : esc(numDe(i.rotulo))}</div>
    <div class="info">${principal}<div class="meta">${meta.join("")}</div></div>
    <div class="acoes">${acoes}</div>
  </li>`;
}

function desenharLista() {
  const it = dados.itens;
  const feitas = it.filter((i) => i.feito);
  const abertas = it.filter((i) => !i.feito);
  $("#n-abertas").textContent = abertas.length || "";
  $("#n-feitas").textContent = feitas.length || "";
  $("#n-todas").textContent = it.length || "";
  const visiveis = filtro === "feitas" ? feitas : filtro === "abertas" ? abertas : it;

  const html = visiveis.map(linha).join("");
  if (html !== ultimoHtml) {            // só mexe na tela quando algo mudou
    $("#lista").innerHTML = html;
    ultimoHtml = html;
  }
  const vazio = $("#vazio");
  vazio.hidden = visiveis.length > 0;
  vazio.textContent = !it.length ? "As ligações aparecem aqui assim que você enviar os áudios."
    : filtro === "abertas" ? "Tudo registrado por aqui ✓" : "Nada por aqui.";
}

document.querySelectorAll(".filtro").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".filtro").forEach((x) => x.classList.toggle("ativo", x === b));
  filtro = b.dataset.filtro;
  try { localStorage.setItem("filtro", filtro); } catch { /* sem armazenamento */ }
  ultimoHtml = "";
  desenharLista();
}));

$("#lista").addEventListener("click", async (ev) => {
  const bt = ev.target.closest("[data-acao]");
  if (!bt) return;
  const nome = bt.closest("[data-nome]").dataset.nome;
  const acao = bt.dataset.acao;
  if (acao === "abrir") return abrirResumo(nome);
  if (acao === "feito") return marcarFeito(nome, true);
  if (acao === "desfazer") return marcarFeito(nome, false);
  if (acao === "tentar") {
    bt.disabled = true;
    await fetch(`/api/ligacoes/${encodeURIComponent(nome)}/tentar`, { method: "POST" });
    return atualizar();
  }
  if (acao === "cp-titulo" || acao === "cp-escopo") {
    const r = await buscarResumo(nome);
    if (!r) return;
    if (acao === "cp-titulo") return copiar(tituloDe(r), null, bt);
    const e = montarEscopo(r);
    return copiar(e.texto, e.html, bt);
  }
});

// ---------- envio dos áudios ----------
function recebidos(r) {
  let txt = r.novos.length
    ? `${r.novos.length} áudio(s) recebido(s) e já na fila`
    : "Nenhum áudio novo";
  if (r.repetidos.length) txt += ` · ${r.repetidos.length} repetido(s) ignorado(s)`;
  aviso(txt);
  novos = new Set(r.novos.map((n) => n.novo));
  setTimeout(() => { novos = new Set(); ultimoHtml = ""; dados && desenharLista(); }, 6000);
  if (filtro === "feitas") document.querySelector('[data-filtro="abertas"]').click();
  atualizar();
}

// Usa XMLHttpRequest porque o fetch não informa o progresso do envio.
function enviar(arquivos) {
  if (!arquivos.length) return;
  const form = new FormData();
  for (const f of arquivos) form.append("arquivos", f);
  const barra = $("#progresso");
  barra.hidden = false;
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/upload");
  xhr.upload.onprogress = (e) => {
    const pct = Math.round((e.loaded / e.total) * 100);
    barra.querySelector("div").style.width = pct + "%";
    barra.querySelector("span").textContent =
      pct < 100 ? `Enviando ${arquivos.length} arquivo(s) · ${pct}%` : "Renomeando…";
  };
  xhr.onload = () => {
    barra.hidden = true;
    let r = {};
    try { r = JSON.parse(xhr.responseText || "{}"); } catch { /* resposta vazia */ }
    xhr.status === 200 ? recebidos(r) : aviso(r.detail || "Erro no envio.", true);
  };
  xhr.onerror = () => { barra.hidden = true; aviso("Falha de conexão com o servidor.", true); };
  xhr.send(form);
}

const drop = $("#drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("sobre"); });
drop.addEventListener("dragleave", () => drop.classList.remove("sobre"));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("sobre");
  enviar([...e.dataTransfer.files]);
});
$("#arquivos").addEventListener("change", (e) => { enviar([...e.target.files]); e.target.value = ""; });

$("#form-pasta").addEventListener("submit", async (e) => {
  e.preventDefault();
  const caminho = $("#caminho").value.trim();
  if (!caminho) return;
  const botao = e.target.querySelector("button");
  botao.disabled = true;
  botao.textContent = "Importando…";
  try {
    const resp = await fetch("/api/importar-pasta", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ caminho }),
    });
    const r = await resp.json();
    resp.ok ? recebidos(r) : aviso(r.detail || "Erro ao importar.", true);
  } catch {
    aviso("Falha de conexão com o servidor.", true);
  } finally {
    botao.disabled = false;
    botao.textContent = "Importar";
  }
});

// ---------- configurações ----------
let modelosCarregados = false;
function desenharConfig() {
  if (!modelosCarregados) {
    $("#modelo").innerHTML = Object.entries(dados.modelos)
      .map(([id, desc]) => `<option value="${id}">${id} — ${esc(desc)}</option>`).join("");
    modelosCarregados = true;
  }
  if (document.activeElement !== $("#modelo")) $("#modelo").value = dados.modelo;
  const c = dados.ia;
  $("#cfg-ia").innerHTML = c.configurado
    ? `<span class="cfg-ok">configurada</span> · ${esc(c.modelo)} via ${esc(c.servidor)}` +
      (c.reserva ? ` · reserva: ${esc(c.reserva)}` : "")
    : `<span class="cfg-erro">não configurada</span>: copie <code>.env.example</code> para <code>.env</code> e preencha a chave.`;
  const semTitulo = dados.itens.filter((i) => i.etapa === "pronto" && !i.titulo).length;
  $("#op-titulos").hidden = !semTitulo || !c.configurado;
  $("#btn-titulos").textContent = `Gerar títulos (${semTitulo})`;
}

$("#modelo").addEventListener("change", async (e) => {
  await fetch("/api/pipeline/modelo", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ modelo: e.target.value }),
  });
  atualizar();
});

$("#btn-titulos").addEventListener("click", async (ev) => {
  const bt = ev.target;
  bt.disabled = true;
  $("#msg-titulos").textContent = "Gerando… (pode levar alguns minutos)";
  let texto;
  try {
    const resp = await fetch("/api/resumo/titulos", { method: "POST" });
    const r = await resp.json();
    texto = !resp.ok ? (r.detail || "Erro ao gerar títulos.")
      : `${r.gerados} gerado(s)` + (r.faltando ? `, ${r.faltando} faltando (clique de novo)` : "") +
        (r.erros.length ? `. Erro: ${r.erros[0]}` : "");
  } catch {
    texto = "Falha de conexão com o servidor.";
  }
  bt.disabled = false;
  $("#msg-titulos").textContent = texto;
  atualizar();
});

// ---------- resumo: copiar, abrir, feito ----------
async function buscarResumo(nome) {
  const resp = await fetch(`/api/resumo/${encodeURIComponent(nome)}`).catch(() => null);
  return resp && resp.ok ? resp.json() : null;
}

const lista = (v) => (v == null || v === "") ? "—" : Array.isArray(v) ? (v.length ? v.join(", ") : "—") : v;

// monta o "escopo" do ticket em texto puro e em HTML (para editores com formatação)
function montarEscopo(r) {
  const secoes = [
    ["Problema relatado", r.problema],
    ["O que foi feito", r.o_que_foi_feito && String(r.o_que_foi_feito).split(/;\s*/).filter(Boolean)],
    ["Solução", r.solucao],
    ["Pendências", r.pendencias || "Nenhuma"],
    ["Módulo", r.modulo],
  ].filter(([, v]) => v && (!Array.isArray(v) || v.length));
  if (r.contato || r.empresa)
    secoes.unshift(["Contato", [r.contato, r.empresa].filter(Boolean).join(" — ")]);
  const texto = secoes.map(([t, v]) =>
    Array.isArray(v) ? `${t}:\n${v.map((x) => "- " + x).join("\n")}` : `${t}:\n${v}`
  ).join("\n\n");
  const html = secoes.map(([t, v]) =>
    Array.isArray(v)
      ? `<p><strong>${esc(t)}:</strong></p><ul>${v.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`
      : `<p><strong>${esc(t)}:</strong><br>${esc(v)}</p>`
  ).join("");
  return { texto, html };
}

// copia texto (e HTML, se o navegador permitir) para a área de transferência
async function copiar(texto, html, botao) {
  try {
    if (html && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/plain": new Blob([texto], { type: "text/plain" }),
        "text/html": new Blob([html], { type: "text/html" }),
      })]);
    } else {
      await navigator.clipboard.writeText(texto);
    }
  } catch {
    const t = document.createElement("textarea");   // plano C: método antigo
    t.value = texto; document.body.appendChild(t); t.select();
    document.execCommand("copy"); t.remove();
  }
  const original = botao.textContent;
  botao.textContent = "Copiado ✓";
  botao.classList.add("copiado");
  setTimeout(() => { botao.textContent = original; botao.classList.remove("copiado"); }, 1500);
}

function toast(html, acao) {
  const el = $("#toast");
  el.innerHTML = html;
  el.hidden = false;
  el.classList.remove("sai"); void el.offsetWidth; el.classList.add("entra");
  const bt = el.querySelector("button");
  if (bt && acao) bt.onclick = () => { esconder(); acao(); };
  clearTimeout(toast.t);
  toast.t = setTimeout(esconder, 6000);
  function esconder() { el.classList.add("sai"); setTimeout(() => (el.hidden = true), 250); }
}

async function marcarFeito(nome, feito) {
  const resp = await fetch(`/api/resumo/${encodeURIComponent(nome)}/feito`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ feito }),
  }).catch(() => null);
  if (!resp || !resp.ok) {
    aviso("Não consegui marcar como feito" + (resp && resp.status === 405
      ? ": o servidor está desatualizado. Feche a janela preta e abra o INICIAR.bat de novo." : "."), true);
    return;
  }
  const item = (dados?.itens || []).find((i) => i.nome === nome);
  const rot = esc(item ? `${numDe(item.rotulo)}${item.ticket ? " · #" + item.ticket : ""}` : nome);
  if (feito) toast(`<span class="ok-ico">✓</span> Ligação ${rot} marcada como feita <button class="leve">Desfazer</button>`,
                   () => marcarFeito(nome, false));
  else toast(`Ligação ${rot} voltou para <b>A registrar</b>`);
  await atualizar();
}

async function abrirResumo(nome) {
  const r = await buscarResumo(nome);
  if (!r) return aviso("Resumo não encontrado.", true);
  const item = dados.itens.find((i) => i.nome === nome) || {};
  const titulo = tituloDe(r);
  const escopo = montarEscopo(r);
  $("#janela-corpo").innerHTML = `
    <div class="resumo">
      <div class="meta">${esc(item.rotulo || nome)}${item.data ? " · " + esc(item.data) : ""}
        ${r.status ? `<span class="st st-${esc(r.status)}">${esc(r.status)}</span>` : ""}</div>
      <audio controls preload="none" src="/api/audio/${encodeURIComponent(nome)}"></audio>

      ${item.ticket ? `<label class="rotulo">Ticket</label>
      <div class="copiavel"><div class="titulo-ticket">${esc(item.ticket)}</div>
        <button type="button" id="cp-ticket" class="secundario">Copiar nº</button></div>` : ""}

      <label class="rotulo">Título</label>
      <div class="copiavel"><div class="titulo-ticket">${esc(titulo)}</div>
        <button type="button" id="cp-titulo">Copiar título</button></div>
      ${r.titulo ? "" : `<p class="dica">Título provisório (resumo antigo). Use <b>Refazer resumo</b> ou <b>Gerar títulos</b> nas configurações.</p>`}

      <label class="rotulo">Escopo</label>
      <div class="copiavel coluna"><div class="escopo">${escopo.html}</div>
        <button type="button" id="cp-escopo">Copiar escopo</button></div>

      <div class="rodape">
        <div class="links">
          <a href="/api/transcricao/${encodeURIComponent(nome)}" target="_blank">ver transcrição</a>
          ${r.termos_duvidosos && r.termos_duvidosos.length ? `<span>Conferir: ${esc(lista(r.termos_duvidosos))}</span>` : ""}
        </div>
        <span class="acoes">
          <button type="button" id="refazer" class="secundario">Refazer resumo</button>
          ${r._feito
            ? `<button type="button" id="feito" class="secundario" title="Marcado em ${esc(r._feito)}">Desmarcar feito</button>`
            : `<button type="button" id="feito" class="ok">✓ Marcar como feito</button>`}
        </span>
      </div>
    </div>`;
  $("#cp-titulo").onclick = (e) => copiar(titulo, null, e.target);
  if ($("#cp-ticket")) $("#cp-ticket").onclick = (e) => copiar(item.ticket, null, e.target);
  $("#cp-escopo").onclick = (e) => copiar(escopo.texto, escopo.html, e.target);
  $("#feito").onclick = async () => { $("#janela").close(); await marcarFeito(nome, !r._feito); };
  $("#refazer").onclick = async (e) => {
    e.target.disabled = true;
    e.target.textContent = "Refazendo…";
    const del = await fetch(`/api/resumo/${encodeURIComponent(nome)}`, { method: "DELETE" });
    if (!del.ok) { e.target.textContent = (await del.json()).detail || "Erro"; return; }
    $("#janela").close();
    atualizar();
  };
  $("#janela").showModal();
}
// fechar a janela para o áudio
$("#janela").addEventListener("close", () => $("#janela audio")?.pause());

// ---------- começo ----------
document.querySelectorAll(".filtro").forEach((x) => x.classList.toggle("ativo", x.dataset.filtro === filtro));
verificarServidor();
atualizar();
setInterval(verificarServidor, 60 * 1000);
