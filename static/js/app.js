"use strict";
const $ = id => document.getElementById(id);
const body = document.body, input = $("question"), panel = $("panel"), content = $("content");
const mobile = matchMedia("(max-width:930px)");
let health, chats = [], active = null, busy = false, uploading = false;
const el = (tag, text = "", cls = "") => {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns,"svg"), use = document.createElementNS(ns,"use");
  svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","/static/icons.svg#" + name);
  svg.append(use);
  return svg;
}
function button(text, symbol, fn, cls = "bare") {
  const b = el("button", text, cls);
  b.type = "button";
  if (symbol) b.prepend(icon(symbol));
  b.onclick = fn;
  return b;
}
document.querySelectorAll("[data-i]").forEach(n => n.prepend(icon(n.dataset.i)));
for (let i = 0; i < 6; i++) {
  const petal = el("i");
  petal.style.setProperty("--r", i * 30 + "deg");
  document.querySelector(".bloom").append(petal);
}
function sidebar(open) {
  body.classList.toggle("open", mobile.matches && open);
  body.classList.toggle("collapsed", !mobile.matches && !open);
}
$("show").onclick = () => sidebar(true);
$("hide").onclick = $("veil").onclick = () => sidebar(false);
mobile.onchange = () => sidebar(!mobile.matches);
function dismissNav() { if (mobile.matches) sidebar(false); }
document.addEventListener("keydown", e => { if (e.key === "Escape") dismissNav(); });
function modal(title) {
  dismissNav();
  $("heading").textContent = title;
  content.replaceChildren();
  if (!panel.open) panel.showModal();
}
$("close").onclick = () => panel.close();
panel.onclick = e => { if (e.target === panel && !uploading) panel.close(); };
panel.oncancel = e => { if (uploading) e.preventDefault(); };

const sessionNote = "Anyone can upload fictional IT documents. Gemini processes the text. Files are available in this browser for 30 minutes after your last upload or until the server restarts.";
async function api(path, options = {}) {
  let response;
  try {response = await fetch("/api/" + path, {cache:"no-store", ...options});}
  catch {throw Error("Server unavailable. Check that the local app is running.");}
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw Error(typeof data?.detail === "string" ? data.detail : "The request failed. Please try again.");
  return data;
}
async function refresh() {
  try {health = await api("health");} catch {health = null;}
  const ready = health?.status === "ok";
  $("status").classList.toggle("ready",ready);
  $("status").querySelector("span").textContent = ready ? "Connected" : health ? "Limited mode" : "Offline";
  $("notice").textContent = !health ? "Cannot reach the server." : !health.gemini_configured ?
    "Gemini key missing. You can browse documents or say hello." : "";
  $("count").textContent = "";
  const browse = health?.documents_enabled !== false;
  for (const id of ["library","upload","attach"]) $(id).hidden = !browse;
  $("scope").disabled = !browse;
  if (health && browse) {
    try { $("count").textContent = (await api("documents")).length; } catch {}
  }
}
function help() {
  modal("Help & privacy");
  content.append(el("p","Ask one complete IT question at a time. Each question is answered independently. Recent chats are kept in this tab until you reload or close it."),
    el("p","Gemini receives your questions, retrieved passages and uploaded text. Only use fictional examples. Never include passwords or verification codes."),
    el("p",health?.temporary_uploads ? sessionNote : health?.documents_enabled === false ? "Document management is disabled in this deployment." : "Uploaded documents stay in the shared local knowledge base after a chat ends."),
    el("p",health ? health.records + " indexed sections · Vendor web search " + (health.web_enabled ? "enabled" : "disabled") : "Server unavailable."));
  if (health && !health.gemini_configured) content.append(el("p","Restart the launcher and enter your Gemini API key in Terminal to enable IT answers and uploads."));
  content.append(button("Refresh status","RefreshCw",async () => {await refresh();help();},"primary"));
}
$("help").onclick = $("status").onclick = help;
function showDoc(doc, id) {
  modal("Document sections");
  content.append(button("Knowledge base","ArrowLeft",() => library()), el("h3",doc.name,"detail"));
  let selected;
  for (const section of doc.sections) {
    const details = el("details");
    details.append(el("summary",section.section.split(" > ").pop()),el("div",section.text,"detail"));
    if (section.chunk_id === id) {details.open = true; selected = details;}
    content.append(details);
  }
  selected?.scrollIntoView({block:"nearest"});
}
async function library(citation) {
  modal("Knowledge base");
  const loading = el("p","Loading documents…");
  content.append(loading);
  try {
    const docs = await api("documents");
    if (!loading.isConnected || !panel.open) return;
    const doc = docs.find(d => d.name === citation?.source);
    if (doc) return showDoc(doc, citation.chunk_id);
    loading.textContent = docs.length ? "Select a document to read its indexed sections." : "No documents yet.";
    for (const d of docs) {
      const b = button("","FileText",() => showDoc(d),"doc");
      const name = el("span",d.name);
      name.append(el("small",d.sections.length+" sections"));
      b.append(name);
      content.append(b);
    }
    content.append(button("Upload document","Upload",upload,"primary"));
  } catch (error) { loading.textContent = error.message; }
}
$("library").onclick = $("scope").onclick = () => library();
function upload() {
  modal("Upload document");
  if (!health?.uploads_enabled) {
    content.append(el("p", !health?.gemini_configured ? "Start the local server with your Gemini API key to enable uploads." : "Uploads are available only in local development."));
    return;
  }
  const temporary = health.temporary_uploads;
  const limit = temporary ? 2 : 10;
  let file;
  const picker = el("input");
  picker.type = "file"; picker.accept = ".md,.txt,.docx,.pdf"; picker.hidden = true;
  const drop = button("","FileUp",() => picker.click(),"drop");
  const label = el("span","Choose a file or drop it here");
  drop.append(label, el("small", "PDF, DOCX, TXT or MD · Up to " + limit + " MiB" + (temporary ? " · 12 chunks" : "")));
  const message = el("p","","error");
  function select(next) {
    if (!next || uploading) return;
    file = next;
    label.textContent = file.name;
    message.textContent = !/\.(pdf|docx|txt|md)$/i.test(file.name) ? "Unsupported file type." :
      !file.size ? "This file is empty." : file.size > limit * 1048576 ? "Choose a file up to " + limit + " MiB." : "";
    submit.disabled = Boolean(message.textContent);
  }
  picker.onchange = () => select(picker.files[0]);
  drop.ondragover = e => {e.preventDefault(); drop.classList.add("over");};
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => {e.preventDefault();drop.classList.remove("over");select(e.dataTransfer.files[0]);};
  const submit = button("Add to knowledge base","Plus",async () => {
    const form = new FormData();
    form.append("file", file);
    uploading = submit.disabled = drop.disabled = $("close").disabled = true;
    message.textContent = "";
    submit.textContent = "Indexing document…";
    try {
      const result = await api("ingest", {method:"POST",body:form});
      await refresh();
      modal("Document added");
      content.append(el("p",result.source + " is ready to search.","detail"),
        button("Ask a question","MessageSquare",() => {panel.close();input.focus();},"primary"));
    } catch(error) {message.textContent = error.message;}
    finally {
      uploading = submit.disabled = drop.disabled = $("close").disabled = false;
      submit.textContent = "Add to knowledge base";
    }
  },"primary");
  submit.disabled = true;
  content.append(picker,drop,el("p",temporary ? sessionNote : "Use fictional data only. Gemini processes the text and the document becomes searchable in this workspace."),message,submit);
}
$("upload").onclick = $("attach").onclick = upload;
function renderRecent() {
  $("recent").replaceChildren();
  if (!chats.length) $("recent").append(el("div","No chats yet","empty"));
  for (const chat of chats) {
    const b = button("","MessageSquare",() => switchChat(chat),"history"+(chat===active?" active":""));
    b.append(el("span",chat.title));
    $("recent").append(b);
  }
}
function switchChat(chat) {
  dismissNav();
  active = chat;
  input.value = "";
  render();
  input.focus();
}
$("fresh").onclick = () => switchChat(null);
function responseCard(item) {
  const card = el("div","","bot"), name = el("div","IT Copilot","botname");
  name.prepend(el("span","","mark"));
  card.append(name);
  const reply = item.reply;
  if (!reply) {
    item.pending = el("div",item.error || item.progress || "Connecting…",item.error?"answer error":"answer pending");
    card.append(item.pending);
    if (item.error) card.append(button("Edit question","RefreshCw",() => {input.value=item.q;resize();input.focus();}));
    return card;
  }
  card.append(el("div",reply.answer,"answer"));
  for (const c of reply.citations) {
    const web = reply.source_used === "web";
    if (web && !/^https:\/\//i.test(c.source)) continue;
    const link = web ? el("a","","source") : health?.documents_enabled === false ? el("div","","source") : button("",null,() => library(c),"source");
    if(web) {link.href=c.source; link.target="_blank";link.rel="noopener noreferrer";}
    const name = el("span",c.section);
    name.append(el("small",c.source));
    link.append(icon(web?"Globe":"FileText"),name);
    card.append(link);
  }
  const details = el("details"), list = el("ol");
  for (const event of reply.trace) list.append(el("li",event));
  details.append(el("summary","Decision trace"),list);
  const actions = el("div","","actions");
  const copy = button("Copy","Copy",async () => {
    try {await navigator.clipboard.writeText(reply.answer);copy.textContent="Copied";}
    catch {copy.textContent="Copy unavailable";}
  });
  actions.append(copy);
  card.append(details,actions);
  return card;
}
function resize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight,140)+"px";
  $("send").disabled = busy || !input.value.trim();
}
function render() {
  body.classList.toggle("talking",!!active);
  $("current").textContent = active?.title || "New chat";
  const log = $("messages");
  log.replaceChildren();
  for (const item of active?.items || []) log.append(el("div",item.q,"user"),responseCard(item));
  log.scrollTop = log.scrollHeight;
  renderRecent();resize();
}
async function streamAnswer(item) {
  const response = await fetch("/api/chat/stream", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({question:item.q})
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw Error(typeof data?.detail === "string" ? data.detail : "Unable to start the answer.");
  }
  const reader = response.body.getReader(), decoder = new TextDecoder();
  const log = $("messages");
  let buffer = "";
  try {
    while (true) {
      const {value,done} = await reader.read();
      if (done) throw Error("Answer interrupted. Please try again.");
      buffer += decoder.decode(value,{stream:true});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === "error") throw Error(event.text);
        if (event.type === "final") return event.reply;
        if (event.type !== "status" && event.type !== "preview") continue;
        item.progress = event.text;
        if (!item.pending.isConnected) continue;
        const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
        item.pending.textContent = event.text;
        item.pending.classList.toggle("preview",event.type === "preview");
        if (follow) log.scrollTop = log.scrollHeight;
      }
    }
  } finally {await reader.cancel().catch(() => {});}
}
async function send(question) {
  const q = question.trim();
  if (busy || !q || q.length > 2000) return;
  if (!active) { active={title:q.slice(0,80),items:[]};chats.unshift(active); }
  const item = {q};
  active.items.push(item);
  input.value = "";
  busy = true;
  render();
  try {item.reply = await streamAnswer(item);}
  catch(error) {item.error = error instanceof TypeError || error instanceof SyntaxError ?
    "Connection interrupted. Please try again." : error.message;}
  finally {
    busy=false;
    if (item.pending.isConnected) {
      const log = $("messages");
      const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
      item.pending.parentElement.replaceWith(responseCard(item));
      if (follow) log.scrollTop = log.scrollHeight;
    }
    delete item.pending;
    delete item.progress;
    resize();
  }
}
input.oninput = resize;
input.onkeydown = e => {
  if (e.key==="Enter" && !e.shiftKey && !e.isComposing) {e.preventDefault(); send(input.value);}
};
$("chat").onsubmit = e => {e.preventDefault();send(input.value);};
for (const [symbol,title,q] of [
  ["LockKeyhole","Reset password","How do I reset my company password?"],
  ["Wifi","Connect to VPN","How do I connect to the company VPN from home?"],
  ["ShieldCheck","Set up MFA","Which MFA methods can I use for my company account?"],
  ["Laptop","Slow laptop","My work laptop is slow. What should I check first?"]
]) {
  const b = button("",symbol,() => {input.value=q;resize();input.focus();},"topic");
  b.append(el("span",title),icon("ArrowUpRight"));
  $("suggestions").append(b);
}
render();refresh();
