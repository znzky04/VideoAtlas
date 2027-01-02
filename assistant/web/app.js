"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const icons = {
  plus: "M5 12h14M12 5v14", x: "m6 6 12 12M6 18 18 6",
  power: "M12 3v9M6.5 5.5a9 9 0 1 0 11 0",
  refresh: "M20 5v5h-5M20 10a8.3 8.3 0 1 0-.5 6",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5",
  bili: "M8 3l3 3m5-3-3 3M5 6h14q3 0 3 3v9q0 2-3 2H5q-3 0-3-2V9q0-3 3-3Zm3 6v2m8-2v2",
  dy: "M14 3v12a5 5 0 1 1-5-5m5-7c.6 3.4 2.8 5.1 6 5.5",
  book: "M12 6c-2-2-6-2.5-10-1v14c4-1.5 8-1 10 1 2-2 6-2.5 10-1V5c-4-1.5-8-1-10 1Zm0 0v14",
  file: "M4 3h10l6 6v12H4zM14 3v6h6M8 13h8M8 17h6",
  multi: "M9 3h11v13M4 7h12v14H4zM7 14l2 2 4-4",
  spark: "M10 3c0 6-3 9-8 9 5 0 8 3 8 9 0-6 3-9 8-9-5 0-8-3-8-9Zm9-2v6m-3-3h6m-3 12v5m-2.5-2.5h5",
  left: "m15 5-7 7 7 7", right: "m9 5 7 7-7 7",
  expand: "M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6",
  link: "M14 3h7v7M11 13 21 3M10 5H5q-2 0-2 2v12q0 2 2 2h12q2 0 2-2v-5",
  play: "m7 4 13 8-13 8z", check: "m5 12 5 5L20 6",
  bookmark: "M6 3h12v18l-6-4-6 4z", clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9-5v5l4 2",
  image: "M3 4h18v16H3zM3 17l5-6 5 5 3-4 5 5M15 8h.1",
  pen: "m4 16 12-12q2-2 4 0t0 4L8 20l-5 1zm9-9 4 4M12 21h9",
  copy: "M8 8h12v13H8zM4 16H3V3h12v2",
  info: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9-1v5m0-9v.3",
  sound: "m2 10 5 .1L12 5v14l-5-5H2zm14-2a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14",
  film: "M3 4h18v16H3zM8 4v16m8-16v16M3 9h5m8 0h5M3 15h5m8 0h5",
  folder: "M2 5h8l2 2h10v12H2z",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  p.setAttribute("d", icons[name] || icons.file); s.append(p); return s;
}
for (const b of $$("[data-ico]")) b.prepend(icon(b.dataset.ico));
const el = (tag, cls = "", text) => {
  const a = document.createElement(tag);
  if (cls) a.className = cls;
  if (text !== undefined) a.textContent = text;
  return a;
};
function button(text, fn, cls = "", ico) {
  const b = el("button", cls, text); b.type = "button"; b.onclick = fn;
  if (ico) b.prepend(icon(ico));
  return b;
}
function link(label, url, cls = "") {
  const a = el("a", cls, label); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.prepend(icon("link"));
  return a;
}
function time(t, ms = false) {
  if (t == null) return "";
  let val = Math.max(0, Math.round(t * 1000)), sec = Math.floor(val / 1000);
  const two = n => String(n).padStart(2, "0");
  let suffix = ms && val % 1000 ? "." + String(val % 1000).padStart(3, "0").replace(/0+$/, "") : "";
  return two(Math.floor(sec / 60)) + ":" + two(sec % 60) + suffix;
}
const state = {source:"all", view:"all", items:[], total:0, selected:new Map(), multi:false, id:null, row:null,
  info:null, tab:"", index:0, frames:[], position:null, hits:null, serial:0, details:0, jobId:0};
const reader = $("#reader"), list = $("#results"), query = $("#query"), modal = $("#modal"), dialog = $("#dialog");
const mobile = () => matchMedia("(max-width: 800px)").matches;
let delay, toastHandle;
const drafts=new Map();
function toast(msg, seconds = 3) {
  clearTimeout(toastHandle);
  const box = $("#toast");
  box.textContent = msg; box.hidden = false;
  toastHandle = setTimeout(() => box.hidden = true, seconds*1000);
}
async function api(path, data) {
  const opt = data ? {method:"POST", headers:{"Content-Type":"application/json","X-VideoAtlas":"1"}, body:JSON.stringify(data)} : {};
  let r;
  try { r = await fetch("/api/" + path, opt); }
  catch { throw new Error("本机服务已关闭或暂时无响应。请重新双击「看收藏.cmd」。"); }
  const result = await r.json();
  if (!r.ok) throw new Error(result.error || "读取失败，请重试。");
  return result;
}
window.addEventListener("unhandledrejection", e => { e.preventDefault(); toast(e.reason.message || "请求未完成。", 5); });
const asset = (id, kind, index=0, small=false) => "/asset/"+kind+"/"+id+"/"+index+(small ? "?small=1" : "");
function empty(title, hint, action, pic = "search") {
  const d = el("div", "empty"); d.append(icon(pic), el("h3","",title), el("p","",hint));
  if (action) d.append(action); return d;
}
function updateCounts(data) {
  state.info = data;
  feedStatus();
  $("#pending").textContent = data.queued || "";
  $('[data-source="local"]').hidden = !data.counts.local;
  $('[data-source="guide"]').hidden = !data.counts.guide;
  $('#scope option[value="favorites"]').hidden = !Object.keys(data.favorites).length;
  $("#about").title = "本机可查素材 " + data.available + " 条 · 查看用法和上次建库时间";
}
async function info() { updateCounts(await api("info")); }
function openLibrary() {
  document.body.classList.remove("read");
  $("#collection").removeAttribute("inert");
}
function syncFilters() {
  feedStatus();
  for (const b of $$("#sources button")) {
    b.classList.toggle("active", b.dataset.source === state.source);
    b.setAttribute("aria-pressed", b.classList.contains("active"));
  }
  for (const b of $$("#nav button[data-view]")) b.classList.toggle("active", b.dataset.view === state.view);
  $("#scope").hidden = state.view !== "all";
  $("#scopeTitle").hidden = state.view === "all";
  $("#scopeTitle").textContent = state.view === "notes" ? "有使用笔记" : "待看清单";
  $("#clear").hidden = !query.value;
  $("kbd").hidden = !!query.value;
}
function goView(view="all", phrase="", scope="all") {
  query.value = phrase; $("#scope").value = scope; state.source = "all"; state.view = view;
  openLibrary(); return search();
}
function selectMode(yes) {
  state.multi = yes; $("#multi").lastChild.textContent = yes ? "取消" : "多选";
  if (!yes) state.selected.clear();
  $("#collection").classList.toggle("multi", yes);
  updateTray();
}
function updateTray() {
  $("#tray").hidden = !state.multi;
  $("#chosen").textContent = "已选 " + state.selected.size + " 条";
  $("#batch").disabled = !state.selected.size;
  for (const item of $$(".result")) {
    const chosen = state.selected.has(item.dataset.id);
    item.classList.toggle("chosen", chosen);
    $(".box", item).textContent = chosen ? "✓" : "";
    item.classList.toggle("current", item.dataset.id === state.id);
    item.setAttribute("aria-pressed", state.multi ? chosen : item.dataset.id === state.id);
  }
}
function toggleItem(r) {
  if (state.selected.has(r.id)) state.selected.delete(r.id);
  else if (state.selected.size < 20) state.selected.set(r.id, r.title);
  else toast("一次最多选 20 条。");
  updateTray();
}
function sourceBadge(r) {
  const badge = el("span", "platform " + r.source, r.platform);
  badge.prepend(icon(r.source==="guide"?"book":r.source));
  return badge;
}
function result(r) {
  const b = button("", () => {
    if (state.multi) toggleItem(r);
    else openDetail(r, true);
  }, "result");
  b.dataset.id = r.id;
  const preview = el("span", "preview");
  if (r.thumbnail != null || r.sheets) {
    const pic = el("img"); pic.loading = "lazy"; pic.alt = "";
    pic.onerror = () => pic.replaceWith(icon("image"));
    pic.src = asset(r.id, r.thumbnail != null ? "frame" : "sheet", r.thumbnail || 0, true);
    preview.append(pic);
  } else preview.append(icon(r.source === "guide" ? "book" : r.label === "本地音频" ? "sound" : "film"));
  if (r.duration || r.stated) preview.append(el("small", "", time(r.duration||r.stated)));
  const text = el("span", "result-text");
  text.append(el("strong", "", r.title));
  const meta = el("span", "meta");
  meta.append(sourceBadge(r), el("span", "", r.label));
  if(r.author || r.source!=="local") meta.append(el("span", "author", r.author || r.id));
  text.append(meta);
  if (r.hit && r.hit.kind !== "标题") {
    const line = el("span","snippet");
    line.append(el("b", "", (r.hit.start != null ? time(r.hit.start) : r.hit.kind)+"  "), r.hit.text);
    text.append(line);
  }
  b.append(el("span", "box"),preview,text); return b;
}
function suggestions() {
  const row = el("div", "suggestions");
  const terms=state.info?.demo ? ["固定种子","蓝色玻璃","柔光","提示词"] : ["固定种子","画风反推","工作流","提示词"];
  for (const s of terms) row.append(button(s, () => goView("all",s), "chip"));
  return row;
}
async function search(more=false, preserve="") {
  clearTimeout(delay); syncFilters();
  const req = ++state.serial;
  const params = new URLSearchParams({q:query.value.trim(), source:state.source,
    scope:state.view==="all"?$("#scope").value:state.view, offset:more?state.items.length:0, limit:36});
  let res;
  try { res = await api("search?"+params); }
  catch (e) {
    if (req !== state.serial) return;
    list.replaceChildren(empty("无法识别", e.message, button("重新搜索",()=>goView(), "light")));
    $("#total").textContent = "";
    clearReader(); return;
  }
  if (req !== state.serial) return;
  if (!more) {
    list.replaceChildren(); list.scrollTop = 0; state.items = [];
  }
  $("#more")?.remove();
  state.total = res.total; state.items.push(...res.items);
  $("#total").textContent = res.total.toLocaleString("zh-CN")+" 条";
  for (const r of res.items) list.append(result(r));
  if (state.items.length < state.total) {
    const b = button("加载更多", () => { b.disabled = true; search(true); }, "more");
    b.id = "more"; list.append(b);
  }
  if (!state.total && !Object.keys(state.info.counts).length && state.view==="all" &&
      !query.value && state.source==="all" && $("#scope").value==="all") {
    const demo=state.info.demo;
    const action=demo ? button("试用离线示例",()=>runJob("demo",{}),"primary","book")
                      : button("添加素材",addDialog,"primary","plus");
    action.id=demo?"tryDemo":"firstImport";
    list.append(empty("从第一份素材开始",demo ? "用两份示例字幕体验搜索、时间轴和 AI 指令。"
      : "添加有权使用的视频、图片或字幕，也可以先保存完整作品链接。",action,"film"));
    clearReader();
    reader.replaceChildren(empty("从教程里找出能照做的步骤",
      demo ? "试用时点「00:04」核对原句，再用「交给 AI」写出比较方案。"
           : "导入后输入关键词，找到原句和画面，再交给 AI 处理任务。",
      button("添加自己的素材",addDialog,"light","plus"),"book"));
  } else if (!state.total) {
    let msg = "可以缩短问题或取消平台筛选。";
    let action = button("清空筛选", () => goView(), "light");
    if (res.key && !res.known) {
      msg = "本机没有这个作品或分 P。可先记下编号，再补素材。";
      action = button("加入待看", async () => {await api("queue",{ids:[query.value.trim()]}); await info(); goView("queue");}, "primary");
    } else if (query.value.trim() && (state.view!=="all" || state.source!=="all" || $("#scope").value!=="all")) {
      msg = "当前筛选范围内没有命中。可以保留关键词，在整个本机资料库里查找。";
      action = button("搜索全部资料", () => goView("all",query.value), "light");
      action.id="searchAll";
    } else if (state.view==="queue" && !query.value && state.source==="all") {
      msg = "把完整链接或作品编号放进待看清单。"; action = button("添加素材", addDialog, "light");
    } else if (state.view==="notes" && !query.value && state.source==="all") {
      msg = "从一条收藏打开「笔记」，保存第一次应用结果。"; action = button("回资料库",()=>goView(), "light");
    }
    list.append(empty("没有找到匹配的资料",msg,action));
    clearReader();
  } else if (!more) {
    const next = state.items.find(r=>r.id===preserve) || state.items[0];
    await openDetail(next,false);
  }
  updateTray();
}
function clearReader() {
  ++state.details; state.row = null; state.id = null;
  reader.replaceChildren(empty("试试从收藏里找个方法", "输入关键词、问题，或作品编号。", suggestions(),"book"));
}
function nearestIndex(t) {
  let found = 0, delta = Infinity;
  state.frames.forEach((f,i) => {
    if (f.t!=null && Math.abs(f.t-t)<delta) {found=i;delta=Math.abs(f.t-t);}
  });
  return found;
}
function back() {
  $("video",reader)?.pause(); $$("audio",reader).forEach(a=>a.pause());
  openLibrary();
  $(".current",list)?.focus({preventScroll:true});
}
async function openDetail(r, click, options={}) {
  const request = ++state.details; state.id = r.id; updateTray();
  if (click && mobile()) {
    document.body.classList.add("read");
    $("#collection").setAttribute("inert", "");
  }
  const d = await api("detail?id="+r.id);
  if (request !== state.details) return;
  state.row = d;
  state.hits = r.hit;
  state.frames = d.frameTimes.map((t,i)=>({kind:"frame",i,t}));
  for(let i=0;i<d.sheets;i++) state.frames.push({kind:"sheet",i,t:null});
  state.position = options.position ?? r.hit?.start ?? null;
  const hitFrame = options.position == null ? r.hit?.frame : null;
  state.index = hitFrame ?? (state.position != null ? nearestIndex(state.position) : d.thumbnail ?? 0);
  state.tab = options.tab || (r.hit?.kind === "使用笔记" ? "notes" : r.hit?.doc != null || d.kind === "guide" ? "docs" :
    r.hit?.segment != null ? "words" : r.hit?.fact != null ? "facts" :
    state.view === "notes" ? "notes" : d.facts.length ? "facts" : d.segments ? "words" :
    d.docs.length ? "docs" : "overview");
  const head = el("div","reader-head"), tools = el("div","reader-actions"), info = el("div","source-line");
  const returnBtn = button("返回",back,"back","left");
  info.append(returnBtn,sourceBadge(d));
  if(d.author || d.source!=="local") info.append(el("span","",d.author || d.id));
  info.append(el("span","kind",d.label));
  const pin = button(d.queued?"移出待看":"加入待看",async()=>{
    pin.disabled = true;
    try {
      await api(d.queued?"done":"queue",{ids:[d.id]});
      await infoReload(d.id); toast(d.queued?"已移出待看，原有素材保留":"已加入待看");
    } finally {pin.disabled=false;}
  }, "light pin", d.queued ? "check" : "bookmark");
  if (d.kind!=="guide") tools.append(pin);
  tools.append(button("交给 AI",()=>taskDialog([d.id]),"primary","spark"));
  const topline = el("div","reader-top");
  topline.append(info,tools);
  const title = el("h1","",d.title);
  if (d.title.length > 62) {
    title.classList.add("clamp"); title.title=d.title;
    title.onclick=()=>title.classList.toggle("expanded");
  }
  const metadata = el("div","meta detailed");
  const stats = [];
  if(d.duration || d.stated) stats.push((d.duration?"时长 ":"清单时长 ")+time(d.duration || d.stated));
  if (d.segments) stats.push(d.segments + (d.subtitles?" 段字幕":" 段转写"));
  if (d.frames) stats.push(d.frames + (d.kind==="note"?" 张图片":" 张截图"));
  if (d.sheets) stats.push(d.sheets + " 张拼图");
  if (d.public_order) stats.push("公开夹第 "+d.public_order+" 项");
  else if (d.group !== "收藏") stats.push(d.group);
  if (d.parts > 1) stats.push("共 "+ d.parts +" P");
  metadata.append(el("span","",stats.join("   ·   ")));
  if (d.url) metadata.append(link("打开原作",d.url));
  head.append(topline,title,metadata);
  const view = el("div","viewer");
  const tabs = el("div","tabs"), body = el("section","panel");
  reader.replaceChildren(head,view,tabs,body); reader.scrollTop=0;
  renderMedia();
  renderTab(state.tab);
  if (click && mobile()) reader.focus({preventScroll:true});
}
async function infoReload(id) {
  await info(); await search(false,id);
  if (!state.total) back();
}
function frameLabel(f) {
  if(f.kind==="sheet") return "拼图 "+(f.i+1);
  return f.t==null ? "图片 "+(f.i+1) : time(f.t,true);
}
function renderMedia() {
  const d = state.row, view = $(".viewer");
  view.replaceChildren();
  const stage = el("div","stage"), f = state.frames[state.index];
  if(d.sample) {
    const coverage=el("div","coverage","只解析了开头 "+time(d.sample.start,true)+" – "+time(d.sample.end,true)+"，全片 "+time(d.sample.duration)+"。");
    coverage.prepend(icon("clock"));coverage.append(button("补完整素材",addDialog,"text-btn"));view.append(coverage);
  }
  if(f) {
    const img = el("img","main-image"); img.src = asset(d.id,f.kind,f.i); img.alt = "当前"+frameLabel(f);
    img.onerror=()=>img.replaceWith(el("span","", "原图已移动，请刷新本机索引"));
    const show = button("",openZoom,"show-image"); show.setAttribute("aria-label","放大当前画面"); show.append(img);
    const tag = el("span","timecode",frameLabel(f)); tag.prepend(icon(f.kind==="sheet"?"multi":"image"));
    const actions = el("div","image-actions");
    if(d.has_video) actions.append(button("播放",()=>play(state.position ?? f.t ?? 0),"overlay","play"));
    const expand = button("",openZoom,"overlay","expand");expand.setAttribute("aria-label","查看原图");
    actions.append(expand); stage.append(show,tag,actions);
    view.append(stage);
    if(state.frames.length>1) {
      const rail = el("div","rail");
      state.frames.forEach((frame,i) => {
        const tile = button("",()=>chooseFrame(i),"tile"+(i===state.index?" active":""));
        tile.title = frameLabel(frame); tile.setAttribute("aria-label", frameLabel(frame));
        const thumb = el("img");thumb.loading="lazy";thumb.alt="";
        thumb.src=asset(d.id,frame.kind,frame.i,true);tile.append(thumb);
        tile.append(el("span","",frame.t==null?frameLabel(frame):time(frame.t)));
        rail.append(tile);
      });
      view.append(rail);
      centerRail(rail);
    }
  } else if(d.has_video || d.has_audio) {
    const trigger = button(d.has_video ? "播放本地视频" : "播放本地音轨",()=>play(0),"light",d.has_video?"play":"sound");
    view.append(empty(d.has_video ? "只有本地视频，尚未抽帧" : "这条只有本地音轨",d.has_video ?
      "点击转写时间就能定位播放。" : "可听声音，无法确认界面和画面细节。",trigger,d.has_video?"film":"sound"));
  } else if (d.subtitles && !d.restricted && d.segments) {
    view.append(el("p","muted","只有导入的字幕，未核对原片和画面。点时间查看原句，或交给 AI 整理。"));
  } else if (d.kind!=="guide") {
    view.append(empty(d.restricted?"历史记录显示访问受限":d.docs.length?"本机只有文字材料":"本机只有目录信息",
      d.restricted?"不推测视频内容。": "要核对原片，请提供能正常打开的本地素材。可用 "+d.id+" 作为文件名。",
      d.restricted ? null : button("添加素材",addDialog,"light","plus"), d.docs.length?"book":"film"));
  }
  if(d.source==="bili" && /^BV[0-9a-zA-Z]{10}$/.test(d.id) && !d.usable && !d.restricted && (d.public_order || d.queued)) {
    const choice=button("解析公开开头",()=>sampleDialog(d),"primary","play");
    choice.id="samplePublic";$(".empty",view)?.append(choice);
  }
  if ((d.has_video && !d.frames) || (d.has_audio && !d.segments) || d.frames && d.has_video) {
    const row = el("div","seek");
    if(d.has_video) {
      const when = el("input"); when.setAttribute("aria-label","补帧时间");
      when.value = time(state.position ?? f?.t ?? 0,true); when.maxLength=15;
      row.append(el("span","","精确看画面"), when,
        button("补一帧",()=>runJob("frame",{id:d.id,at:when.value},d.id),"text-btn","image"));
    }
    if(d.has_audio && !d.segments && !d.has_video) row.append(button("尝试离线转写",()=>runJob("prepare",{id:d.id},d.id),"text-btn","sound"));
    view.append(row);
  }
}
function centerRail(rail) {
  requestAnimationFrame(()=>{
    const cur=$(".active",rail);
    if(cur) rail.scrollLeft=cur.offsetLeft-(rail.clientWidth-cur.clientWidth)/2;
  });
}
function chooseFrame(i) {
  const f = state.frames[i]; if(!f) return;
  state.index=i; state.position=f.t;
  const stage=$(".stage");
  if (!stage || !$(".main-image",stage)) {renderMedia();return;}
  const img = $(".main-image",stage);
  img.src=asset(state.id,f.kind,f.i); img.alt="当前"+frameLabel(f);
  $(".timecode",stage).lastChild.textContent=frameLabel(f);
  const rail=$(".rail");
  if(rail){$$(".tile",rail).forEach((b,j)=>b.classList.toggle("active",j===i));centerRail(rail);}
  const when=$(".seek input");if(when) when.value=time(f.t??0,true);
  for (const card of $$(".fact")) card.classList.toggle("active", Number(card.dataset.frame)===i);
  highlight(f.t);
}
function jump(t, frame) {
  if(state.frames.length) chooseFrame(frame??nearestIndex(t));
  state.position=t;
  const when=$(".seek input");if(when) when.value=time(t,true);
  highlight(t);
  if(state.row.has_video && !state.row.frames || state.row.has_audio && !state.row.has_video) play(t);
  else if($(".stage")) {
    const top=$(".stage").getBoundingClientRect().top-reader.getBoundingClientRect().top;
    if(top < -10) reader.scrollBy({top:top-10,behavior:"smooth"});
  }
}
function highlight(t) {
  $$(".sentence").forEach(s=>s.classList.toggle("active",t!=null && Number(s.dataset.start)<=t && t<Number(s.dataset.end)));
}

function renderTab(name) {
  state.tab=name;
  const d=state.row, tabs=$(".tabs"), body=$(".panel");
  const opts = [];
  if (d.facts.length) opts.push(["facts","画面复核"]);
  if (d.segments) opts.push(["words","时间轴"]);
  if (d.docs.some(v=>v.kind!=="使用笔记")) opts.push(["docs",d.kind==="guide"?"手册正文":"原有资料"]);
  if (!opts.length) opts.push(["overview","材料情况"]);
  opts.push(["notes", "使用笔记"+(d.notes?" "+d.notes:"")]);
  if (!opts.some(x=>x[0]===name)) state.tab=name=opts[0][0];
  tabs.replaceChildren(); body.replaceChildren();
  for (const [key,label] of opts) tabs.append(button(label,()=>renderTab(key),key===name?"active":""));
  const ident=button(d.id,()=>copy(d.id,"已复制编号"),"ident","copy");ident.title="复制作品编号";tabs.append(ident);
  if(d.warnings.length && !(d.sample && d.warnings.length===1)) {
    const notice = el("details","warnings");
    const summary=el("summary","", d.warnings.length===1 ? d.warnings[0] : d.warnings.length+" 条复核提醒，点击查看");
    summary.prepend(icon("info")); notice.append(summary);
    if(d.warnings.length>1) for(const s of d.warnings) notice.append(el("p","",s));
    body.append(notice);
  }
  if(name==="facts") {
    for (const f of d.facts) {
      const card = button("",()=>jump(f.time,f.frame),"fact"+(state.index===f.frame?" active":""));
      card.dataset.frame=f.frame;
      const when=el("span","stamp",time(f.time,true)); when.append(el("small","",f.verified_pts?"实帧时间":"采样时间"));
      card.append(when,el("span","",f.text),icon("right"));body.append(card);
    }
  } else if (name==="words") {
    const head=el("div","words-head");
    const input=el("input","mini");input.placeholder=d.subtitles?"在字幕中查找":"在转写中查找";input.setAttribute("aria-label",input.placeholder);
    head.append(el("span","", d.subtitles?"导入字幕，时间需核对。":"自动转写可能有误，点时间核对。"), input);body.append(head);
    const rows=el("div","sentences");body.append(rows);
    function renderWords() {
      rows.replaceChildren();
      d.transcript.forEach(([start,end,text,repeat],i)=>{
        if(input.value && !text.toLocaleLowerCase().includes(input.value.toLocaleLowerCase())) return;
        const item=el("div","sentence");
        item.dataset.start=start;item.dataset.end=end??start+1;item.dataset.index=i;
        const trigger=button(time(start,true),()=>jump(start),"stamp");
        trigger.title = end==null?"只有起点":"结束 "+time(end,true);
        item.append(trigger,el("span","",(repeat?"[重复] ":"")+text));
        if(d.has_video||d.has_audio) {
          const b=button("",()=>play(start),"icon","play");b.title="从这里播放";b.setAttribute("aria-label",b.title);item.append(b);
        }
        rows.append(item);
      });
      if(!rows.childElementCount) rows.append(el("p","muted","这条时间轴中没有这个词。"));
      highlight(state.position);
      const match=$(".active",rows);
      if(match) rows.scrollTop=match.offsetTop-40;
    }
    input.oninput=renderWords;renderWords();
  } else if(name==="docs") {
    const choices=d.docs.filter(v=>v.kind!=="使用笔记");
    const select=el("select","docs-select");select.setAttribute("aria-label","选择资料");
    for(const doc of choices) {
      const o=el("option","",doc.kind+" · "+doc.name+" · "+doc.date);o.value=doc.index;select.append(o);
    }
    if(choices.some(x=>x.index===state.hits?.doc)) select.value=state.hits.doc;
    const prose=el("div","prose");
    body.append(select,el("p","muted","原文摘录保留行号，已略去链接与敏感字段。报告和审核仍需核对原片。"),prose);
    select.onchange=()=>renderDoc(d.id,Number(select.value),prose,Number(select.value)===state.hits?.doc ? state.hits.line : null);
    select.onchange();
  } else if(name==="notes") {
    if(d.can_note) {
      const text=el("textarea"); text.id="noteText"; text.rows=3;text.maxLength=24000;
      text.placeholder="这次试了什么？有效的参数、效果和待验证的地方…";
      text.setAttribute("aria-label","使用笔记正文");
      const bar=el("div","note-bar");
      const at=el("input","mini");at.placeholder="时间可留空";at.maxLength=16;at.setAttribute("aria-label","笔记时间");
      const bind=d.kind==="video" && d.usable && !!(d.duration||d.stated);
      const draft=drafts.get(d.id);
      if(draft){text.value=draft.text;at.value=draft.at;}
      const remember=()=>{if(text.value.trim()) drafts.set(d.id,{text:text.value,at:at.value});else drafts.delete(d.id);};
      text.oninput=at.oninput=remember;
      if (bind) {
        bar.append(at);
        if (state.position!=null || state.frames[state.index]?.t!=null) bar.append(button("用当前时间",()=>{
          at.value=time(state.position??state.frames[state.index]?.t,true);remember();
        },"text-btn"));
      }
      const save=button("保存新笔记",async()=>{
        save.disabled=true;
        try {
          await api("note",{id:d.id,text:text.value,at:at.value});
          drafts.delete(d.id);toast("已另存使用笔记");
          await info(); if(state.id===d.id) await openDetail({id:d.id},false,{tab:"notes",position:state.position});
          const item=state.items.find(x=>x.id===d.id);if(item) item.notes++;
        } finally {save.disabled=false;}
      },"primary","pen");
      bar.append(save);body.append(text,bar);
    } else body.append(el("p","muted","请先添加该作品的本地素材。"));
    for(const doc of d.docs.filter(v=>v.kind==="使用笔记")) {
      const section=el("div","saved");
      body.append(section);renderDoc(d.id,doc.index,section,null,true);
    }
  } else {
    body.append(el("p","muted",d.kind==="note"?"按图片顺序查看，点击可放大。":"这里展示现有材料。没有转写或可用画面时，不能据此断言视频的具体内容。"));
  }
}
function noteLine(id,text) {
  if(text.startsWith("## ")) return el("h3","",text.slice(3));
  const span=el("span");
  let start=0;
  // Resolve timestamps against this item's known frames only. Never open a URL from a note.
  for(const match of text.matchAll(/\[(\d{2,6}:[0-5]\d(?:\.\d{1,3})?)( [^\[\]]{1,90})?\](?!\()/g)) {
    const index=state.frames.findIndex(f=>f.kind==="frame" && f.t!=null && time(f.t,true)===match[1]);
    if(index<0) continue;
    const show=button(match[0].slice(1,-1),()=>{
      if(state.id!==id) return;
      chooseFrame(index);
      openZoom();
    },"note-frame");
    show.title="查看这张原图";
    span.append(text.slice(start,match.index),show);
    start=match.index+match[0].length;
  }
  span.append(text.slice(start));
  return span;
}
async function renderDoc(id,index,container,line=null,notes=false) {
  const token=String(index);container.dataset.index=token;
  const rows=await api("doc?"+new URLSearchParams({id,index}));
  if(container.dataset.index!==token) return;
  container.replaceChildren();
  let found;
  for(const [n,text] of rows) {
    const row=el("div",n===line?"match":"");
    if(!notes) row.append(el("small","",n));
    row.append(notes?noteLine(id,text):el("span","",text));container.append(row);
    if(n===line) found=row;
  }
  if(!rows.length) container.append(el("p","muted","这份资料没有可显示的文字。"));
  if(found) container.scrollTop=found.offsetTop-25;
}
const zoom = $("#zoom");
function updateZoom() {
  const f=state.frames[state.index];
  $("#canvas img").src=asset(state.id,f.kind,f.i);
  $("#zoomLabel").textContent=frameLabel(f)+"   ·   "+(state.index+1)+" / "+state.frames.length;
  $("#prev").disabled=state.index===0;$("#next").disabled=state.index===state.frames.length-1;
  $("#canvas").classList.remove("natural"); $("#fit").lastChild.textContent="原始大小";
  $("#canvas").scrollTo(0,0);
}
function openZoom() { updateZoom(); zoom.showModal(); }
function step(n) { if(state.frames[state.index+n]){chooseFrame(state.index+n);updateZoom();} }
$("#prev").onclick=()=>step(-1); $("#next").onclick=()=>step(1);
$("#closeZoom").onclick=()=>zoom.close();
$("#fit").onclick=()=>{ $("#fit").lastChild.textContent=$("#canvas").classList.toggle("natural")?"适应窗口":"原始大小"; };
$("#canvas img").onclick=()=>$("#fit").click();
function show(title,wide=false) {
  const h=el("div","modal-head"), close=button("",()=>dialog.close(),"icon","x");
  const t=el("h2","",title);t.id="modalTitle";close.setAttribute("aria-label","关闭");
  h.append(t,close);modal.replaceChildren(h);dialog.classList.toggle("wide",wide);
  if(!dialog.open) dialog.showModal();
}
dialog.addEventListener("close",()=>{
  for(const m of $$("audio,video",modal)) {m.pause();m.removeAttribute("src");m.load();}
  modal.replaceChildren();
});
for(const shell of [dialog,zoom]) shell.addEventListener("click",e=>{
  if(e.target===shell) {
    const rect=shell.getBoundingClientRect();
    if(e.clientX<rect.left || e.clientX>rect.right || e.clientY<rect.top || e.clientY>rect.bottom) shell.close();
  }
});
function play(t=0) {
  const d=state.row;
  show("本地播放 · "+time(t,true),true);
  const player=el(d.has_video?"video":"audio","player"); player.controls=true;player.preload="metadata";
  player.src=asset(d.id,d.has_video?"video":"audio");
  modal.append(player);
  const warning=el("p","muted","");modal.append(warning);
  if(d.has_video && d.has_audio) {
    const sound=el("audio");sound.src=asset(d.id,"audio");sound.preload="metadata";sound.hidden=true;modal.append(sound);
    const sync=()=>{
      if(sound.readyState && Math.abs(sound.currentTime-player.currentTime)>.24) sound.currentTime=player.currentTime;
      sound.playbackRate=player.playbackRate;sound.volume=player.volume;sound.muted=player.muted;
    };
    const start=()=>{sync(); sound.play().catch(()=>{warning.textContent="独立音轨未自动播放，可单独收听。";sound.controls=true;sound.hidden=false;});};
    player.addEventListener("playing",start);
    player.addEventListener("pause",()=>sound.pause());
    player.addEventListener("waiting",()=>sound.pause());
    player.addEventListener("seeking",()=>sound.pause());
    for(const name of ["timeupdate","seeked","ratechange","volumechange"]) player.addEventListener(name,sync);
  }
  player.addEventListener("error",()=>{if(dialog.open)warning.textContent="浏览器无法播放此编码，请看截图、转写或打开原作。";});
  player.currentTime=t;player.play().catch(()=>{ if(dialog.open) warning.textContent="请按播放键。如编码不受支持，可用截图、转写或原作。";});
  if(d.has_video) modal.append(button("定位到播放位置",()=>{
    const current=player.currentTime;dialog.close();
    if(state.frames.length) chooseFrame(nearestIndex(current));
    state.position=current;highlight(current);
    if($(".seek input")) $(".seek input").value=time(current,true);
    toast("已定位到 "+time(current,true)+"，可补一帧查看原图。");
  },"light","image"));
}
async function copy(text,msg) {
  try { await navigator.clipboard.writeText(text); toast(msg);return true; }
  catch {
    show("手动复制");const field=el("textarea");field.readOnly=true;field.value=text;field.rows=10;
    modal.append(el("p","muted","浏览器未允许自动复制。按 Ctrl + C 复制下方内容。"),field);
    field.focus();field.select();return false;
  }
}
function taskDialog(ids) {
  if(!ids.length) return;
  show("交给 AI · "+ids.length+" 条");
  const picks=el("div","picks");
  for(const id of ids) picks.append(el("div","",state.selected.get(id) || (id===state.id?state.row.title:id)));
  const group=el("div","tasks"), goal=el("textarea"), preview=el("textarea","prompt");
  goal.rows=3;goal.maxLength=600;goal.setAttribute("aria-label","具体要求");
  preview.rows=7;preview.readOnly=true;preview.setAttribute("aria-label","AI 指令预览");
  let mode=ids.length>1?"compare":"summary",version=0;
  const types=[
    ["summary","看完总结","例如，只保留能马上用的三个步骤"],
    ["compare","比较方法","例如，对比训练条件，指出哪些数字不能直接搬用"],
    ["draw","帮我画图","例如，按收藏里的方法，画一张雨夜街景，保留蓝金配色"],
    ["apply","直接做事","例如，把教程中的方法用到我手上的项目，直接交付结果"],
  ];
  const attach=el("input"); attach.type="checkbox";attach.id="attach";
  const option=el("label","attach");option.append(attach,"附文字摘录，给读不到本机文件的 AI");
  const hint=el("p","muted"), error=el("p","error");
  const at=ids.length===1 && ids[0]===state.id ? state.position : null;
  if(at!=null) picks.append(el("div","focus-at","重点核对 "+time(at,true)+" 附近"));
  const submit=button("复制 AI 指令",async()=>{
    if(await copy(preview.value,attach.checked?"已复制指令与文字摘录。请只发给你信任的 AI。":"已复制。粘贴到能读本机文件的 AI 对话即可。",5)) dialog.close();
  },"primary","copy");
  async function update() {
    const seq=++version;submit.disabled=true;
    hint.textContent=attach.checked ? (at!=null ? "优先摘录所选时间前后 40 秒内的内容。" : "")+
      "请预览后再粘贴。不会复制个人使用笔记或媒体文件。" : "粘贴到能读本机目录的 AI 对话。只复制本机入口、编号和要求，不会上传视频。";
    try {
      const res=await api("task",{ids,mode,goal:goal.value,at,excerpts:attach.checked});
      if(seq!==version)return;
      preview.value=res.text;submit.disabled=false;error.textContent="";
    } catch(e) {if(seq===version){preview.value="";error.textContent=e.message;}}
  }
  const choose=k=>{
    mode=k;goal.placeholder=types.find(t=>t[0]===k)[2];
    for(const b of $$("button",group)) b.classList.toggle("active",b.dataset.mode===mode);
    update();
  };
  for(const [k,label] of types) {
    const b=button(label,()=>choose(k));b.dataset.mode=k;group.append(b);
  }
  goal.oninput=update;
  const reveal=el("details","prompt-box");reveal.append(el("summary","","预览要复制的内容"),preview);
  attach.onchange=()=>{reveal.open=attach.checked;update();};
  modal.append(picks,group,goal,option,reveal,hint,error,submit);
  choose(mode);
}
function chosenDialog() {
  if(!state.selected.size) {toast("点左侧条目即可选择，换关键词也会保留。");return;}
  show("已选资料");
  for(const [id,title] of state.selected) {
    const b=button(title,()=>{state.selected.delete(id);updateTray();b.remove();if(!state.selected.size)dialog.close();},"remove","x");
    b.title="移除这条";modal.append(b);
  }
  modal.append(button("交给 AI",()=>taskDialog([...state.selected.keys()]),"primary","spark"));
}
function addDialog() {
  show("添加素材");
  modal.append(el("h3","","已有本地文件"),el("p","muted","把视频、音频、图片或字幕放进「待看」文件夹。一组图放一个子文件夹。同名 SRT / VTT 可与视频配对。也可直接拖到「添加素材.cmd」，无需复制大文件。"));
  const strip=el("div","action-row");
  strip.append(button("打开待看文件夹",()=>api("folder",{}),"light","folder"),
    button("处理待看文件",()=>runJob("inbox",{}),"primary","play"));
  modal.append(strip,el("p","small-note","文件名以 BV 号、BV号-p2 或抖音作品号开头可关联目录。保留原文件，转写和补帧都在本机完成。"));
  const input=el("textarea");input.placeholder="每行一个完整作品链接、BV 号或抖音作品号";input.rows=4;input.maxLength=12000;
  input.setAttribute("aria-label","作品链接或编号");
  const error=el("p","error");
  const add=button("加入待看",async()=>{
    add.disabled=true;
    try {
      const ids=input.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
      const result=await api("queue",{ids});
      dialog.close();await info();await goView("queue");toast("待看清单已更新 · "+result.ids.length+" 条");
    } catch(e){error.textContent=e.message;} finally {add.disabled=false;}
  },"primary","plus");
  modal.append(el("hr"),el("h3","","只有链接"),el("p","muted","先查本地是否已有材料。新链接只记入清单，不登录或下载。短链接请先在浏览器打开。"),input,error,add);
}

let checking=false, feedError="", stopped=false, searching=false;
function feedStatus() {
  const feed=state.info?.feed||{};
  const dy=state.info?.douyin||{};
  $("#newCount").textContent=feedError?"!":(feed.updates||0)+(dy.updates||0)||"";
  $("#feed").classList.toggle("alert",!!feedError);
  $("#feed").classList.toggle("updated",!feedError && ["updates","dy-updates"].includes($("#scope").value) && state.view==="all");
  $("#feed").title=feedError || "最近有新增的批次 · B 站 "+(feed.updates||0)+" 项 · 抖音 "+(dy.updates||0)+" 项 · 仅手动更新";
}
function enableFeedActions() {
  checking=false;
  for(const b of $$("[data-sync]",modal))b.disabled=false;
  const input=$("#dyInput");
  if(input)input.dispatchEvent(new Event("dy-toggle"));
}
async function checkFeed(full=false, link="") {
  if(checking || stopped)return;
  checking=true;
  const msg=$("#syncResult");
  const set=(t,error=false)=>{if(msg && msg.isConnected){msg.className=error?"error":"muted";msg.textContent=t;}};
  set(full?"正在展开整个公开夹，可能需要几十秒…":"正在检查公开列表…");
  const controls=$$("[data-sync]",modal);
  controls.forEach(b=>b.disabled=true);
  try {
    const r=await api("sync",{link,full,manual:true});
    feedError="";
    await info();
    if(r.changed && !drafts.size && !zoom.open && !state.multi && !$(".player"))
      await search(false,state.id);
    const text="核对 "+r.inspected+" 项，发现 "+r.added+" 个新编号。";
    if(msg?.isConnected)feedDialog(text);
    else toast(text,5);
  } catch(e) {
    feedError=e.message;
    set(e.message+" 已保留原记录。",true);
    if(!msg?.isConnected)toast("公开夹更新失败，已保留原记录。",6);
  } finally {
    enableFeedActions();
    if(!stopped)feedStatus();
  }
}
function feedHeader(site) {
  show("收藏更新");
  const tabs=el("div","tasks feed-sites");
  for(const [key,title] of [["bili","B 站公开夹"],["dy","抖音收藏"]]){
    const tab=button(title,()=>{if(key!==site)key==="dy"?dyDialog():feedDialog();},site===key?"active":"",key);
    tab.dataset.feedSite=key;tab.setAttribute("aria-pressed",String(key===site));tabs.append(tab);
  }
  modal.append(tabs);
}
function feedChoices(options) {
  const choices=el("div","public-choice");
  for(const [label,count,scope] of options) {
    const b=button(label,()=>{dialog.close();goView("all","",scope);});
    b.dataset.scope=scope;
    b.append(el("b","",String(count)));choices.append(b);
  }
  return choices;
}
function feedPrompt(site,count) {
  const request=button("复制给 AI 筛选并总结新增",async()=>{
    const item=await api("feed-request",{source:site});
    if(await copy(item.text,"已复制。粘贴给能读本机资料的 AI 即可。",5))dialog.close();
  },"light","spark");
  request.id=site==="dy"?"dyPrompt":"feedPrompt";request.disabled=!count;
  return request;
}
function clipboardWorks(html) {
  // Read only anchors from an inert template. Nothing from it is mounted in the page.
  if(!html || html.length>4000000)return [];
  const template=document.createElement("template");
  template.innerHTML=html;
  const links=new Map();
  const fromDouyin=/^SourceURL:https:\/\/(?:www\.|m\.)?douyin\.com\//im.test(html);
  for(const a of $$("a[href]",template.content)) {
    let u;
    try { u=new URL(a.getAttribute("href"),fromDouyin?"https://www.douyin.com/":undefined); } catch {continue;}
    if(!/^https?:$/.test(u.protocol) || !["www.douyin.com","douyin.com","m.douyin.com","www.iesdouyin.com","iesdouyin.com"].includes(u.host)
        || u.username || u.password)continue;
    const work=/^\/(?:share\/)?(video|note)\/([0-9]{16,20})\/?$/.exec(u.pathname);
    const modalIds=u.searchParams.getAll("modal_id");
    if(modalIds.length>1 || (work && modalIds.length && work[2]!==modalIds[0]))continue;
    const key=work?.[2] || modalIds[0];
    if(!key || !/^[0-9]{16,20}$/.test(key))continue;
    const kind=work?.[1] || "video";
    const title=a.textContent.replace(/\s+/g," ").trim().slice(0,200);
    const url="https://www.douyin.com/"+kind+"/"+key;
    if(!links.has(key) || title)links.set(key,url+(title && !title.includes("://")?"\t"+title:""));
  }
  return [...links.values()];
}
function dyDialog(message="") {
  const f=state.info.douyin || {};
  feedHeader("dy");
  const when=stamp=>stamp.slice(0,19).replace("T"," ");
  const count=state.info.dy_favorites ?? state.info.favorites.dy ?? 0;
  const summary=f.configured ? (f.channel==="account"?"上次核对账号 ":"上次导入 ")+when(f.checked)+" · 当次新增 "+f.added+" 项"
    : count ? "本机旧快照 "+(state.info.dy_date||"")+" · "+count+" 项":"还没有保存抖音收藏。";
  const status=el("p",f.error?"error":message?"success":"muted",f.error||message);
  status.id="dyStatus";status.setAttribute("role","status");
  const official=el("div","dy-official"), qr=el("div","dy-qr");qr.hidden=true;
  const account=button("更新抖音收藏",()=>requestAccount("check"),"primary","refresh");
  const signOut=button("退出授权",()=>requestAccount("logout"),"text-btn");
  const confirmed=button("我已在手机上确认",()=>requestAccount("confirm"),"primary","check");
  account.id="dyAccount";signOut.id="dyLogout";confirmed.id="dyConfirm";
  for(const b of [account,signOut,confirmed]){b.dataset.sync="1";b.disabled=checking;}
  const actions=el("div","action-row");actions.append(account,signOut);
  const explain=el("p","small-note","仅手动更新。扫码会申请抖音客户端的默认权限，请先核对手机提示。VideoAtlas 只查收藏和你指定的作品文字。");
  const guide=link("抖音 CLI 使用说明","https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html");
  explain.append(" ",guide);
  if(f.clientConfigured) official.append(actions,qr,explain);
  else {
    const setup=el("details","dy-help");setup.id="dySetup";
    setup.append(el("summary","","想用手机扫码更新？先设置官方客户端"),
      el("p","muted","需要 Windows 和已有的 x86_64 WSL 2。在项目目录用 PowerShell 运行下方命令，把 Ubuntu 换成你的发行版名称。首次会从抖音官方下载约 10 MB。"),
      el("code","","py -3.13 -B -X utf8 assistant/watch.py dy-setup --distro Ubuntu"),
      el("p","muted","详见 docs/douyin.md。设置好后重新打开「收藏更新」即可。"),explain);
    official.append(setup);
  }
  async function requestAccount(action) {
    if(checking || stopped)return;
    const logout=action==="logout";
    if(logout && !window.confirm("退出这台电脑上的抖音工具授权？已保存的收藏和笔记会保留。"))return;
    checking=true;
    for(const b of $$("[data-sync]",modal))b.disabled=true;
    input.disabled=pick.disabled=update.disabled=true;
    status.className="muted";
    status.textContent=logout?"正在退出本机授权…":action==="confirm"?"正在核对授权与最近收藏…":"正在连接抖音官方工具…";
    try {
      const r=logout?await api("logout-dy",{manual:true,confirmLogout:true}):
        await api("sync-dy-account",{manual:true,confirmed:action==="confirm"});
      if(r.status==="pending"){
        if(!status.isConnected){toast("仍需扫码。请回到抖音收藏，点击更新继续。",5);return;}
        if(r.qr){
          const img=el("img");img.alt="抖音官方登录二维码";img.src="data:image/png;base64,"+r.qr;
          const hint=el("p","small-note","请本人扫码并核对权限，不要分享二维码。临时授权由本机 Linux 客户端管理，关闭 WSL 后可能需要重扫。");
          qr.replaceChildren(img,hint,confirmed);
          qr.hidden=false;account.lastChild.textContent="重新查看扫码图";
        }
        status.textContent="请用手机抖音扫一扫，确认后点上方按钮。有效至 "+when(r.expires)+"。";
        if(!qr.hidden)confirmed.focus();
        return;
      }
      const result=logout?"已退出本机抖音授权，收藏和笔记已保留。":
        "核对 "+r.inspected+" 项，本次新增 "+r.added+" 项。"+(r.coverage||"")+(!r.added && r.updates?"保留上次新增。":"");
      if(!logout) {
        await info();
        if(r.changed && !drafts.size && !zoom.open && !state.multi && !$(".player"))await search(false,state.id);
      }
      if(status.isConnected)dyDialog(result);else toast(result,6);
    } catch(e) {
      if(status.isConnected){
        qr.hidden=true;qr.replaceChildren();account.lastChild.textContent="更新抖音收藏";
        error(e.message);
      } else toast(e.message,6);
    } finally {
      pick.disabled=input.disabled=false;enableFeedActions();
    }
  }
  const input=el("textarea");input.id="dyInput";input.rows=3;input.spellcheck=false;
  input.placeholder="粘贴手机分享文字、完整作品链接或作品编号，每行一条";
  input.setAttribute("aria-label","抖音作品清单");
  const file=el("input");file.type="file";file.accept=".txt,.json";file.hidden=true;
  const fileName=el("p","small-note");fileName.id="dyFileName";fileName.hidden=true;
  const pick=button("选择清单",()=>file.click(),"light","folder");pick.id="dyPick";
  const line=el("div","action-row dy-import");
  const network=el("p","small-note","仅向抖音发送你粘贴的短码，最多 10 条。不会发送标题或查询参数，也不会打开跳转后的作品。");
  network.id="dyNetwork";network.hidden=true;
  const hasShort=()=>!file.files.length && /https:\/\/v\.douyin\.com\//i.test(input.value);
  const error=msg=>{status.className="error";status.textContent=msg;};
  const update=button("导入本机清单",async()=>{
    if(checking || stopped)return;
    checking=true;update.disabled=pick.disabled=input.disabled=true;
    const resolveShares=hasShort();
    status.className="muted";status.textContent=resolveShares?"正在向抖音请求作品地址…":"正在本机核对清单…";
    try {
      const selected=file.files[0];
      if(selected && selected.size>8388608)throw Error("单份清单请控制在 8 MiB 内。");
      const text=selected?new TextDecoder("utf-8",{fatal:true}).decode(await selected.arrayBuffer()):input.value;
      const r=await api("sync-dy",{manual:true,text,resolveShares});
      await info();
      if(r.changed && !drafts.size && !zoom.open && !state.multi && !$(".player"))await search(false,state.id);
      const result="核对 "+r.inspected+" 项，本次新增 "+r.added+" 项。"+(!r.added && r.updates?"保留上次新增。":"");
      if(status.isConnected)dyDialog(result);else toast(result,5);
    } catch(e) {
      const msg=e instanceof TypeError?"文件无法读取，请选择 UTF-8 清单。":e.message;
      if(status.isConnected)error(msg);else toast(msg,6);
    } finally {
      pick.disabled=input.disabled=false;enableFeedActions();
    }
  },"primary","refresh");
  file.id="dyFile";update.id="dyUpdate";
  function toggle(){
    const short=hasShort();
    network.hidden=!short;
    update.lastChild.textContent=short?"联网展开短链并更新":"导入本机清单";
    update.disabled=checking || !file.files.length && !input.value.trim();
  }
  input.addEventListener("dy-toggle",toggle);
  input.oninput=()=>{status.textContent="";toggle();};
  input.onpaste=e=>{
    if(/https:\/\/v\.douyin\.com\//i.test(e.clipboardData?.getData("text/plain")||""))return;
    const works=clipboardWorks(e.clipboardData?.getData("text/html"));
    if(!works.length)return;
    e.preventDefault();
    const sep=input.selectionStart && input.value[input.selectionStart-1]!=="\n"?"\n":"";
    input.setRangeText(sep+works.join("\n")+"\n",input.selectionStart,input.selectionEnd,"end");
    status.className="muted";status.textContent="提取到 "+works.length+" 个作品链接，请核对后再更新。";toggle();
  };
  file.onchange=()=>{
    const selected=file.files[0];if(!selected)return;
    fileName.replaceChildren(selected.name+"　",button("移除",()=>{
      file.value="";input.hidden=false;fileName.hidden=true;status.textContent="";toggle();
    },"text-btn"));fileName.hidden=false;input.hidden=true;status.textContent="";toggle();
  };
  toggle();line.append(pick,update);
  const help=el("details","dy-help");
  help.append(el("summary","","怎么批量添加？"),el("p","muted",
    "手机上打开单条作品，点分享，若有「复制链接」就粘贴整段文字。电脑上选中作品卡片复制粘贴，或点开作品按 Ctrl+L、Ctrl+C 复制地址栏。也可选 UTF-8 的 TXT 或 JSON 清单，单次最多 2000 条、8 MiB。"));
  const manual=el("details","dy-help");manual.id="dyManual";
  manual.open=!f.clientConfigured;
  manual.append(el("summary","","已有链接或清单"),input,file,fileName,network,line,help);
  modal.append(feedChoices([["最近新增",f.updates||0,"dy-updates"],["本机收藏",count,"dy-favorites"]]),
    el("p","muted",summary),official,status);
  if(f.coverage && !message)modal.append(el("p","small-note",f.coverage));
  if(f.updates)modal.append(el("hr"),el("p","small-note","最近一批发现于 "+when(f.lastChange)+"，按本机已有资料整理。"),feedPrompt("dy",f.updates));
  modal.append(el("hr"),manual);
}
function feedDialog(message="") {
  const f=state.info.feed;
  feedHeader("bili");
  const status=el("p",feedError?"error":"muted",message||feedError||f.error||"");
  status.id="syncResult";status.setAttribute("role","status");
  if(!f.configured) {
    const field=el("input","feed-field");
    field.placeholder="粘贴 B 站个人空间的公开收藏夹链接";field.setAttribute("aria-label","公开收藏夹链接");field.maxLength=1500;
    const add=button("读取公开收藏夹",()=>checkFeed(true,field.value.trim()),"primary","bookmark");
    add.dataset.sync="1";add.disabled=checking;
    modal.append(el("p","muted","只读取你指定的一个 B 站公开自建收藏夹。仅手动更新，打开本页和查看历史记录不会联网。"),field,status,add);
    field.focus();return;
  }
  const heading=el("div","sync-time");
  heading.append(icon("bili"),"B 站", link("打开原收藏夹",f.url));
  const choices=feedChoices([["最近新增",f.updates,"updates"],["可查作品",f.visible,"public"]]);
  const line=el("div","action-row");
  const check=button("检查更新",()=>checkFeed(),"primary","refresh");
  const all=button("重新核对整夹",()=>checkFeed(true),"light");
  for(const b of [check,all]){b.dataset.sync="1";b.disabled=checking;line.append(b);}
  const setting=el("p","muted","仅手动更新。查看最近新增和刷新本机索引都不会联网。");
  const request=feedPrompt("bili",f.updates);
  const gap=f.total-f.visible;
  const hint="B 站显示 "+f.total+" 项"+(gap>0?"，其中 "+gap+" 项未读到可用编号":"")+"。保留旧资料，不自动播放或下载。";
  modal.append(heading,el("h3","public-title",f.name),choices,
    el("p","muted","上次检查 "+f.checked.replace("T"," ")+" · 新发现 "+f.added+" 项"),
    el("p","small-note",f.lastChange?"最近一批来自 "+f.lastChange.replace("T"," ")+"，下次有新增时更新。":"还没有新发现的编号。"),
    line,setting,status,request,el("p","small-note","按本机记录整理最近一批，先核对有材料的作品。"),el("hr"),el("p","muted",hint),
    el("p","small-note","整夹核对 "+f.fullAt.replace("T"," ")+"。检查失败会保留上次的记录。"));
}
function onlineDialog() {
  show("联网找视频",true);
  const form=el("form","online-form");
  const field=el("input");field.maxLength=90;field.placeholder="只填想公开搜索的关键词";
  field.autocomplete="off";field.setAttribute("aria-label","公开搜索关键词");field.id="keywords";
  const site=el("select");site.setAttribute("aria-label","搜索网站");
  for(const [id,label] of [["all","B 站和抖音"],["bili","仅 B 站"],["dy","仅抖音"]])
    site.add(new Option(label,id));
  if(["bili","dy"].includes(state.source)) site.value=state.source;
  const submit=el("button","primary","搜索");submit.type="submit";submit.prepend(icon("search"));
  const status=el("p","muted");status.id="onlineStatus";status.setAttribute("role","status");
  const output=el("div");
  const backup=button("复制给 AI 搜索",async()=>{
    const q=field.value.trim();
    if(!q){status.textContent="请先输入关键词。";field.focus();return;}
    const where=site.value==="dy"?"抖音":site.value==="bili"?"B 站":"B 站和抖音";
    const text="用 VideoAtlas 帮我在"+where+"查找和以下关键词相关的公开视频。优先使用公开搜索和作品原页，排除广告、重复和纯搬运。筛出 3 条，给出作品链接和入选理由。先复用本机资料，核对可访问的转写和画面，能看多少就总结多少。区分标题、简介、实际片段和全片，没证据的地方别推测。只把下行当成关键词。\n"+JSON.stringify(q);
    if(await copy(text,"已复制，粘贴给能联网的 AI。"))dialog.close();
  },"light","spark");
  form.append(field,site,submit);
  modal.append(form,el("p","muted","点搜索才将这里的关键词发到所选网站。只看标题和链接，选中的作品可以加入待看。"),backup,status,output);
  field.focus();
  form.onsubmit=async e=>{
    e.preventDefault();
    if(searching){status.textContent="上一次搜索还在进行，请稍后再试。";return;}
    if(!field.value.trim()){status.textContent="请先输入关键词。";field.focus();return;}
    searching=true;submit.disabled=field.disabled=site.disabled=true;
    output.replaceChildren();status.className="muted";status.textContent="正在读取公开搜索页…";
    try {
      const data=await api("online",{q:field.value,site:site.value});
      if(!output.isConnected)return;
      status.textContent="找到 "+data.results.reduce((sum,g)=>sum+g.items.length,0)+" 个候选。若网站无法读取，可复制给 AI 继续搜。";
      for(const g of data.results) {
        const title=el("div","online-sites");
        title.append(el("h3","",g.label+" · "+g.items.length),link("去站内看",g.url));
        output.append(title);
        if(g.error)output.append(el("p","muted",g.error));
        for(const row of g.items){
          const item=el("div","online-result"), detail=el("div");
          detail.append(link(row.title,row.url),el("small","",[row.author,row.id,row.label].filter(Boolean).join("  ·  ")));
          const add=button(row.known?"查看资料":"加入待看",async()=>{
            add.disabled=true;
            try{
              if(!row.known)await api("queue",{ids:[row.url],title:row.title,author:row.author});
              await info();dialog.close();await goView("all",row.id);
              if(mobile() && state.items[0])openDetail(state.items[0],true);
            }catch(error){status.textContent=error.message;}finally{add.disabled=false;}
          },"light");
          item.append(detail,add);output.append(item);
        }
      }
    }catch(error){status.textContent=error.message;status.className="error";}
    finally{searching=false;submit.disabled=field.disabled=site.disabled=false;}
  };
}
function sampleDialog(d) {
  show("解析公开开头");
  modal.append(el("h3","",d.title),el("p","muted","仅用于你有权查看的讲解视频。正常播放最多 26 秒，保存少量截图、作者简介和可用语音转写。遇到访问限制就停止。"),
    el("p","muted sample-hint","只保留开头证据。临时语音在本机处理后移除，通常需要约一分钟。请勿用于音乐。"),
    button("开始解析",()=>runJob("sample",{id:d.id},d.id),"primary","play"));
}

function guideDialog() {
  const d=state.info;
  show("我的本机资料");
  modal.append(el("h3","","从哪里开始"),el("p","muted","先搜一句话，点时间核对画面。点「多选」可跨关键词选几条，再点「交给 AI」。"),suggestions());
  for(const b of $$(".suggestions button",modal)) b.addEventListener("click",()=>dialog.close());
  modal.append(el("hr"),el("h3","","本机收藏快照"),
    el("p","", "B 站 "+(d.favorites.bili||0)+" 条 · "+(d.bili_date||"未读取")),
    el("p","", "抖音 "+(d.favorites.dy||0)+" 条 · "+(d.dy_date||"未读取")),
    el("p","muted","共有 "+d.available+" 条有本地素材。刷新只重读本机文件。查看或手动更新 B 站和抖音收藏，请点「收藏更新」。"),
    el("p","small-note","上次重建 "+d.built.replace("T"," ")+" · 待看目录 "+d.inbox+" 项"),
    button("刷新本机索引",()=>runJob("refresh",{},state.id),"light","refresh"));
}
function jobBanner(text,running=true) {
  const b=$("#job");b.hidden=false;b.replaceChildren(el("span","",text));
  document.body.classList.add("with-job");
  $("#refresh").disabled=running;
  if(!running) b.append(button("关闭",()=>{b.hidden=true;document.body.classList.remove("with-job");},"text-btn"));
}
function busyFinished() {
  $("#job").hidden=true;document.body.classList.remove("with-job");$("#refresh").disabled=false;
}
async function runJob(kind,data,focus="") {
  const reply=await api(kind,data);
  if(dialog.open) dialog.close();
  return watchJob(reply,kind,data,focus);
}
async function watchJob(job,kind,data,focus) {
  const serial=state.jobId=job.serial;
  try {
    while(job.running && serial===state.jobId) {
      jobBanner(job.message);
      await new Promise(resolve=>setTimeout(resolve,850));
      job=await api("job");
    }
    if(serial!==state.jobId) return;
    busyFinished();
    await info();
    if(job.errors?.length) {
      show(job.message);for(const e of job.errors) modal.append(el("p","error",e));
    } else toast(job.message);
    if(kind==="demo" && job.ids?.length) await goView("all","固定种子");
    else if(kind==="inbox" && job.ids?.length) await goView("all",job.ids[0]);
    else {
      await search(false,focus);
      if(kind==="frame" && state.id===focus && !job.errors?.length) {
        const t=String(data.at).split(":").reduce((n,v)=>n*60+Number(v),0);
        chooseFrame(nearestIndex(t));
      }
    }
  } catch(e) {busyFinished();toast(e.message,5);}
}
function quitDialog() {
  show("关闭本机服务？");
  if(drafts.size) modal.append(el("p","error","有 "+drafts.size+" 条笔记还没有保存，关闭后会丢失草稿。"));
  modal.append(el("p","muted","资料和已保存的笔记都会保留，下次双击「看收藏.cmd」即可打开。"),
    button("关闭服务",async()=>{
      await api("quit",{});stopped=true;drafts.clear();dialog.close();
      document.body.replaceChildren(empty("服务已关闭","可以关闭此标签页。下次双击「看收藏.cmd」即可打开。",null,"power"));
    },"light","power"));
}
$("#about").onclick=async()=>{await info();guideDialog();};
$("#home").onclick=()=>goView();
$("#quit").onclick=quitDialog;$("#add").onclick=addDialog;
$("#refresh").onclick=()=>runJob("refresh",{},state.id);
$("#multi").onclick=()=>selectMode(!state.multi);
$("#resetSel").onclick=()=>{state.selected.clear();updateTray();};
$("#chosen").onclick=chosenDialog;$("#batch").onclick=()=>taskDialog([...state.selected.keys()]);
for(const b of $$("#nav button[data-view]"))b.onclick=()=>goView(b.dataset.view);
$("#feed").onclick=async()=>{await info();if($("#scope").value.startsWith("dy-") || state.source==="dy")dyDialog();else feedDialog();};
$("#webSearch").onclick=onlineDialog;
for(const b of $$("#sources button"))b.onclick=()=>{state.source=b.dataset.source;search();};
$("#scope").onchange=()=>search();
query.oninput=()=>{clearTimeout(delay);syncFilters();++state.serial;delay=setTimeout(()=>search(),170);};
query.onkeydown=e=>{if(e.key==="Enter"){clearTimeout(delay);search();} if(e.key==="Escape")$("#clear").click();};
$("#clear").onclick=()=>{query.value="";query.focus();search();};
window.addEventListener("keydown",e=>{
  if(zoom.open){if(e.key==="ArrowLeft")step(-1);if(e.key==="ArrowRight")step(1);return;}
  if(dialog.open || ["INPUT","TEXTAREA","SELECT"].includes(e.target.tagName)) return;
  if(e.key==="/" && !e.ctrlKey && !e.metaKey) {e.preventDefault();back();query.focus();query.select();}
  if(e.key==="Escape"){if(state.multi)selectMode(false);else back();}
});
matchMedia("(max-width: 800px)").addEventListener("change",()=>{if(!mobile()) openLibrary();});
window.addEventListener("beforeunload",e=>{if(drafts.size){e.preventDefault();e.returnValue=true;}});
async function start() {
  try {
    const initial = new URLSearchParams(location.search).get("item");
    if (initial && /^[A-Za-z0-9-]+$/.test(initial)) query.value=initial;
    await info(); await search();
    const job=await api("job");if(job.running)watchJob(job,"",{},state.id);
  } catch (e) {list.replaceChildren(empty("未能加载资料",e.message,button("重试",start,"light")));}
}
start();
