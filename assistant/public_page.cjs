/* Read rendered public lists only. No account profile, credential import or intercepted responses. */
"use strict";
const fs = require("node:fs");
const BV = /^BV[0-9a-zA-Z]{10}$/;
const media = /\.(mp4|m4s|mp3|flv|webm|m3u8|aac|ts)(?:\?|$)/i;
const hosts = {
  bili:["bilibili.com","hdslb.com","biliimg.com","bilivideo.com"],
  dy:["douyin.com","douyinstatic.com","douyincdn.com","byteimg.com","bytedance.com","bytedance.net","bytednsdoc.com","bytedanceapi.com","bytedstatic.com","bytetos.com","snssdk.com","iesdouyin.com","amemv.com","douyinvod.com","volccdn.com"]
};
function target(opts) {
  if(opts.op==="sample" && opts.site==="bili" && BV.test(opts.id))return "https://www.bilibili.com/video/"+opts.id+"/";
  if(opts.op==="feed" && /^[1-9]\d{1,18}$/.test(opts.fid) && /^[1-9]\d{0,18}$/.test(opts.owner))
    return "https://www.bilibili.com/list/ml"+opts.fid;
  if(opts.op==="search" && typeof opts.q==="string" && opts.q.trim() && opts.q.length<=180 && !/^[.]+$/.test(opts.q)) {
    const q=encodeURIComponent(opts.q);
    if(opts.site==="bili")return "https://search.bilibili.com/all?keyword="+q;
    if(opts.site==="dy")return "https://www.douyin.com/search/"+q+"?type=video";
  }
  throw Error("input");
}

function browserInstall() {
  const {chromium}=require(process.env.PLAYWRIGHT_CORE || "playwright-core");
  const executablePath=process.env.BROWSER_PATH || undefined;
  if(executablePath && !fs.existsSync(executablePath))throw Error("runtime");
  return {chromium,executablePath};
}

async function folder(page,opts) {
  const table=page.locator(".action-list-container");
  const list=table.locator(".action-list");
  const item=list.locator(".action-list-item-wrap");
  await item.first().waitFor({state:"visible",timeout:9500}).catch(()=>{});
  if(!await item.count()) return {error:"unavailable"};
  const readHeader=()=>table.evaluate(el=>{
    const a=el.querySelector('.list-display-name a[href], a[href*="space.bilibili.com/"]');
    return {count:el.querySelector(".list-count")?.innerText || "", name:el.querySelector(".list-title")?.innerText||"",
      owner:a?.hostname==="space.bilibili.com" ? a.pathname.split("/")[1] : "", path:location.pathname};
  });
  const isTarget=h=>h.owner===opts.owner && h.path==="/list/ml"+opts.fid;
  const counter=/^\s*1\s*\/\s*([1-9]\d*)\s*$/;
  const header=await readHeader();
  if(!isTarget(header))return {error:"identity"};
  const count=counter.exec(header.count);
  if(!count || +count[1]>2000) return {error:"range"};
  const total=+count[1], seen=new Map();
  let rendered=0, endSeen=false, skipped=0;
  const deadline=Date.now()+98000;
  for(let pass=0;pass<105 && Date.now()<deadline;pass++) {
    const batch=await item.evaluateAll(nodes=>nodes.map(n=>({
      id:n.dataset.key||"", title:(n.querySelector(".title")?.innerText || n.querySelector(".title")?.title || n.querySelector("[title]")?.title || n.innerText.split("\n").find(s=>s.trim() && !/^(?:[0-9]+:)+[0-9]+$/.test(s.trim())) || "").slice(0,220)
    })));
    for(const row of batch) if(BV.test(row.id) && row.title.trim()) seen.set(row.id,row);
    rendered=Math.max(rendered,batch.length);
    skipped=batch.filter(row=>!BV.test(row.id)||!row.title.trim()).length;
    if(seen.size>=total)break;
    // A quick check is accepted only when the old head overlaps in its original order.
    if(!opts.full && opts.anchor?.length>=3 && [...seen.keys()].join(",").includes(opts.anchor.join(",")))break;
    if(batch.length>=total || !batch.length)break;
    const last=batch.at(-1)?.id;
    await list.evaluate(el=>{el.scrollTop=el.scrollHeight;});
    try {
      await page.waitForFunction(({key,count})=> {
        const a=document.querySelectorAll(".action-list-container .action-list .action-list-item-wrap");
        return a.length>0 && (a.length!==count || (a[a.length-1].dataset.key||"")!==key);
      },{key:last,count:batch.length},{timeout:5200,polling:180});
    }catch{
      // Only a visible footer after the last inspected card can confirm the end.
      // A work title may itself contain e.g. "到底了".
      endSeen=await list.evaluate((el,{key,count})=>{
        const cards=el.querySelectorAll(".action-list-item-wrap");
        let node=cards[cards.length-1];
        if(cards.length!==count || (node.dataset.key||"")!==key)return false;
        const footer=/^(?:没有更多(?:内容)?了?|已经到底了?|到底了|已到达底部|已加载全部|全部加载完毕)[。！!~～.]*$/;
        for(;node && node!==el;node=node.parentElement) {
          for(let next=node.nextElementSibling;next;next=next.nextElementSibling) {
            if(next.getClientRects().length && footer.test((next.innerText||"").trim()))return true;
          }
        }
        return false;
      },{key:last,count:batch.length});
      break;
    }
    await page.waitForTimeout(420);
  }
  const end=await readHeader();
  if(!isTarget(end))return {error:"identity"};
  if(counter.exec(end.count)?.[1]!==count[1] || seen.size>total || !seen.size) return {error:"changed"};
  return {rows:[...seen.values()],total,title:header.name.slice(0,100),owner:header.owner,fid:opts.fid,rendered,skipped,endSeen};
}

function renderedSearch(site) {
  const results=new Map();
  for(const a of document.querySelectorAll("a[href]")) {
    if(!a.getClientRects().length)continue;
    const u=new URL(a.href);
    if(u.protocol!=="https:")continue;
    let id,kind="video";
    if(site==="bili" && u.hostname==="www.bilibili.com") {
      id=/^\/video\/(BV[A-Za-z0-9]{10})\/?$/.exec(u.pathname)?.[1];
    } else if(site==="dy" && u.hostname==="www.douyin.com") {
      const match=/^\/(video|note)\/([0-9]{16,20})\/?$/.exec(u.pathname);
      if(match){id=match[2];kind=match[1];}
      else if(u.pathname.startsWith("/search/") && /^\d{16,20}$/.test(u.searchParams.get("modal_id")||""))
        id=u.searchParams.get("modal_id");
    }
    if(!id)continue;
    const card=a.closest(".bili-video-card,.video-list-item,[data-e2e='search-result-video'],[data-e2e='search-result-card'],li")||a;
    const h=card.querySelector("h3[title],.bili-video-card__info--tit,h3,[data-e2e='search-card-video-caption']");
    const title=(h?.innerText || h?.title || a.title || a.innerText || "").trim().slice(0,220);
    const author=(card.querySelector(".bili-video-card__info--author,.bili-video-card__info--owner,[data-e2e='search-card-user-unique-id']")?.innerText||"").slice(0,60);
    if(title && (!results.has(id)||h)) results.set(id,{id,title,author,kind});
    if(results.size>=36)break;
  }
  return [...results.values()];
}
async function search(page,opts) {
  await page.waitForFunction(()=>/验证码|安全验证|安全校验/.test(document.title) || document.querySelector('a[href*="/video/"],a[href*="/note/"],a[href*="modal_id="]') ||
    /安全验证|安全校验|请先登录|登录后查看更多|验证码登录|请求过于频繁/.test(document.body.innerText),null,{timeout:9500}).catch(()=>{});
  if(/验证码|安全验证|安全校验/.test(await page.title())) return {error:"verify"};
  const u=new URL(page.url());
  if(opts.site==="bili" ? u.hostname!=="search.bilibili.com" || u.searchParams.get("keyword")!==opts.q :
    u.hostname!=="www.douyin.com" || decodeURIComponent(u.pathname)!=="/search/"+opts.q) return {error:"unavailable"};
  const rows=await page.evaluate(renderedSearch,opts.site);
  return rows.length?{rows}:{error:"unavailable"};
}
async function run(opts) {
  const url=target(opts);
  let browser;
  try{
    const {chromium,executablePath}=browserInstall();
    browser=await chromium.launch({executablePath,headless:true,timeout:10000,args:["--disable-background-networking","--disable-sync","--no-first-run","--mute-audio"]});
    const page=await browser.newPage({locale:"zh-CN",viewport:{width:1440,height:950},acceptDownloads:false,serviceWorkers:"block"});
    page.setDefaultTimeout(6000);
    const roots=hosts[opts.site];
    await page.route("**/*",route=>{
      const req=route.request(),u=new URL(req.url());
      if(u.protocol!=="https:" || u.port || !roots.some(h=>u.hostname===h||u.hostname.endsWith("."+h)) ||
        ["image","font"].includes(req.resourceType()) ||
        (opts.op!=="sample" && (req.resourceType()==="media" || media.test(u.href))) ||
        (req.isNavigationRequest() && u.host!==new URL(url).host)) return route.abort();
      return route.continue();
    });
    const response=await page.goto(url,{waitUntil:opts.op==="sample"?"commit":"domcontentloaded",timeout:14500});
    if(!response?.ok())return {error:"unavailable"};
    if(opts.op==="sample")return await require("./sample_public.cjs").sample(page,opts.id);
    return await (opts.op==="feed"?folder(page,opts):search(page,opts));
  }catch{return {error:browser?"network":"runtime"};}
  finally{if(browser)await browser.close();}
}
if(require.main===module) {
  (async()=>{
    const opts=JSON.parse(fs.readFileSync(0,"utf8").replace(/^\uFEFF/,""));
    const result=await run(opts);
    process.stdout.write(JSON.stringify(result));
  })().catch(()=>{process.stdout.write(JSON.stringify({error:"input"}));process.exitCode=1;});
}
module.exports={target,folder,renderedSearch,browserInstall};
