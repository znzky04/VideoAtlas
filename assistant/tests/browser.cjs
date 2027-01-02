/* Synthetic, offline acceptance test. Screenshots stay under the ignored local directory. */
"use strict";
const assert=require("node:assert/strict");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const path=require("node:path");
const fs=require("node:fs");
const {browserInstall,folder}=require("../public_page.cjs");

const output=path.resolve(__dirname,"../_local/browser-test");
fs.mkdirSync(output,{recursive:true});
Object.assign(process.env,{TMP:output,TEMP:output,TMPDIR:output});
const windows=process.platform==="win32";
const child=spawn(process.env.VIDEOATLAS_PYTHON || (windows?"py":"python3"),
  [...(windows && !process.env.VIDEOATLAS_PYTHON?["-3.13"]:[]),"-B","-S","-X","utf8",path.join(__dirname,"serve_demo.py")],
  {windowsHide:true,stdio:["ignore","pipe","inherit"]});
const ready=new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>reject(Error("local server timeout")),15000);
  let buffer="";
  child.stdout.on("data",data=>{
    buffer+=data;
    const url=/^http:\/\/127\.0\.0\.1:\d+\r?\n/.exec(buffer);
    if(url){clearTimeout(timer);resolve(url[0].trim());}
  });
  const fail=e=>{clearTimeout(timer);reject(e);};
  child.once("error",fail);
  child.once("exit",()=>fail(Error("server stopped")));
});

async function test(){
  let base,browser;
  try {
    base=await ready;
    const {chromium,executablePath}=browserInstall();
    browser=await chromium.launch({executablePath,headless:true,args:["--disable-background-networking","--no-first-run"]});
    const ctx=await browser.newContext({locale:"zh-CN",reducedMotion:"reduce",viewport:{width:1344,height:845}});
    // Simulate a stalled list locally. A title and a hidden footer are not proof of completion.
    const fixture=await ctx.newPage();
    await fixture.route("**/*",route=>route.fulfill({contentType:"text/html; charset=utf-8",body:
      '<div class="action-list-container"><a href="https://space.bilibili.com/678">作者</a>'+
      '<span class="list-count">1/2</span><div class="action-list">'+
      '<div class="action-list-item-wrap" data-key="BV1TestFeed0"><span class="title">到底了</span></div>'+
      '<div id="footer" hidden>没有更多了</div></div></div>'}));
    await fixture.goto(base+"/list/ml12345");
    const config={owner:"678",fid:"12345",full:true};
    assert.equal((await folder(fixture,config)).endSeen,false);
    await fixture.locator("#footer").evaluate(el=>el.hidden=false);
    assert.equal((await folder(fixture,config)).endSeen,true);
    await fixture.locator(".action-list").evaluate(el=>{
      Object.defineProperty(el,"scrollTop",{set(){
        document.querySelector("a").href="https://space.bilibili.com/999";
        el.insertAdjacentHTML("beforeend",'<div class="action-list-item-wrap" data-key="BV1TestFeed1">另一条</div>');
      }});
    });
    assert.equal((await folder(fixture,config)).error,"identity");
    await fixture.close();
    const page=await ctx.newPage();
    page.setDefaultTimeout(9000);
    const errors=[],calls=[],manual=[],resolveRequests=[],accountRequests=[];
    let readyForAccount=false;
    await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{
      writeText:async text=>{window.copiedRequest=text;}
    }}));
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",msg=>{if(msg.type()==="error")errors.push(msg.text());});
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url());
      if(url.origin!==base){errors.push("unexpected network request");return route.abort();}
      if(url.pathname==="/api/info" && !readyForAccount){
        const response=await route.fetch();
        const json=await response.json();
        json.douyin.clientConfigured=false;
        return route.fulfill({response,json});
      }
      if(["/api/sync-dy-account","/api/logout-dy"].includes(url.pathname))
        accountRequests.push([url.pathname,route.request().postDataJSON()]);
      if(url.pathname==="/api/sync-dy"){
        manual.push(route.request().postDataJSON().manual);
        resolveRequests.push(route.request().postDataJSON().resolveShares);
      }
      if(["/api/sync","/api/auto","/api/online","/api/sample"].includes(url.pathname))calls.push(url.pathname);
      return route.continue();
    });
    const loc=s=>page.locator(s);
    const click=async s=>loc(s).first().click();
    const wait=async s=>loc(s).first().waitFor({state:"visible"});
    const snap=async name=>{
      await page.evaluate(()=>document.fonts.ready);
      await page.screenshot({path:path.join(output,name+".png")});
    };
    const fit=async()=>assert(await page.evaluate(()=>[document.body,...document.querySelectorAll("#reader,#collection,.top,dialog[open]")].every(
        el=>el.scrollWidth<=el.clientWidth+2)),"horizontal overflow");
    const search=async (q,title)=>{
      await loc("#query").fill(q);
      await loc("#query").press("Enter");
      await page.waitForFunction(t=>document.querySelector("h1")?.textContent.includes(t),title);
    };
    await page.clock.install();
    await page.goto(base);
    await wait("#tryDemo");await fit();await snap("empty");
    await click("#tryDemo");
    await wait(".sentence");
    assert.equal(await loc(".sentence").count(),5);
    assert.match(await loc("h1").innerText(),/比较模型/);
    await click('.sentence[data-start="4"] button');
    await wait('.sentence.active[data-start="4"]');
    await page.mouse.move(20,30);
    await page.waitForFunction(()=>document.querySelector("#toast").hidden);
    await snap("offline-demo");
    await click(".reader-actions .primary");
    await click('[data-mode="apply"]');
    await loc('[aria-label="具体要求"]').fill("给我一张只换模型的对照实验表，写清固定项和比较项。");
    await click("#attach");
    await page.waitForFunction(()=>["2608","只换模型"].every(t=>document.querySelector(".prompt")?.value.includes(t)));
    assert.match(await loc(".prompt").inputValue(),/导入字幕摘录/);
    assert(!(await loc(".prompt").inputValue()).includes(__dirname));
    await page.mouse.move(10,10);await snap("ai-handoff");
    await page.setViewportSize({width:390,height:820});
    await fit();await snap("ai-handoff-phone");
    await page.setViewportSize({width:1344,height:845});
    await click("#modal > .primary");
    await page.waitForFunction(()=>!document.querySelector("#dialog").open && window.copiedRequest?.includes("2608"));
    await search("柔光","玻璃布光");
    await wait('.sentence[data-start="4"]');
    await loc(".tabs button").filter({hasText:"使用笔记"}).click();
    await loc("#noteText").fill("记录白卡距离");
    await click(".note-bar .primary");
    await wait(".saved div");
    await click("#refresh");
    await page.waitForFunction(()=>document.querySelector("#job").hidden && !document.querySelector("#refresh").disabled);
    await search("白卡距离","玻璃布光");
    // The selected work also has a visual review. A subtitle hit must still open its own tab.
    const withReview=async route=>{
      const response=await route.fetch(), json=await response.json();
      json.facts=[{time:0,frame:0,text:"模拟复核"}];
      await route.fulfill({response,json});
    };
    await page.route("**/api/detail?*",withReview);
    await search("2608","比较模型");
    assert.equal(await loc(".tabs .active").innerText(),"时间轴");
    assert.match(await loc(".sentence.active").innerText(),/2608/);
    await page.unroute("**/api/detail?*",withReview);
    await search("白卡距离","玻璃布光");
    // Keep a selection while switching topics. Only the two subtitle excerpts go to chat.
    await click("#multi");await click(".result");
    await loc("#query").fill("固定种子");await loc("#query").press("Enter");
    await loc(".result").filter({hasText:"比较模型"}).click();
    assert.match(await loc("#chosen").innerText(),/已选 2 条/);
    await click("#batch");
    await wait('[data-mode="compare"].active');
    await click('[data-mode="draw"]');await click("#attach");
    await page.waitForFunction(()=>["2608","右边用白卡补光","提示词"].every(t=>document.querySelector(".prompt")?.value.includes(t)));
    const excerpt=await loc(".prompt").inputValue();
    assert(!excerpt.includes("记录白卡距离") && !excerpt.includes(__dirname));
    await page.keyboard.press("Escape");await click("#multi");
    await page.clock.fastForward(30*60*1000);
    await click("#feed");await wait(".feed-field");
    assert.match(await loc("#modal").innerText(),/仅手动更新/);
    assert.deepEqual(calls,[]);
    await loc(".feed-field").fill("https://space.bilibili.com/678/favlist?fid=12345");
    await click("[data-sync].primary");
    await wait('[data-scope="public"]');
    assert.equal(await loc('[data-scope="updates"] b').innerText(),"0");
    await click("[data-sync].primary");
    await page.waitForFunction(()=>document.querySelector("#syncResult")?.textContent.includes("发现 1 个新编号"));
    await click('[data-scope="updates"]');
    await page.waitForFunction(()=>document.querySelector(".ident")?.textContent==="BV1TestFeed4");
    await page.clock.fastForward(45*60*1000);
    await click("#feed");
    await wait("#feedPrompt");
    assert.deepEqual(calls,["/api/sync","/api/sync"]);
    await page.keyboard.press("Escape");
    assert.equal(await loc("#scope").inputValue(),"updates");
    await loc("#query").fill("固定种子");
    await loc("#query").press("Enter");
    await click("#searchAll");
    await page.waitForFunction(()=>document.querySelector("h1")?.textContent.includes("比较模型"));
    assert.equal(await loc("#query").inputValue(),"固定种子");
    assert.equal(await loc("#scope").inputValue(),"all");
    await click("#feed");await click('[data-feed-site="dy"]');
    await wait("#dyInput");
    assert(await loc("#dyUpdate").isDisabled());
    assert.equal(await loc("#dyAccount").count(),0);
    await click("#dySetup > summary");
    assert.match(await loc("#modal").innerText(),/dy-setup --distro/);
    await fit();await click("#dySetup > summary");
    const video="1000000000000000001",note="1000000000000000002";
    await loc("#dyInput").evaluate((input,{video,note})=>{
      const data=new DataTransfer();
      data.setData("text/html",'<a href="https://www.douyin.com/video/'+video+'?from=example">练习布光</a>'+
        '<a href="https://www.douyin.com/note/'+note+'">白卡图文</a>'+
        '<a href="https://example.invalid/video/'+note+'">忽略</a>'+
        '<img src="https://example.invalid/image.png"><script>window.pasteRan=true<\/script>');
      input.dispatchEvent(new ClipboardEvent("paste",{clipboardData:data,bubbles:true,cancelable:true}));
    },{video,note});
    assert.equal(await loc("#dyInput").inputValue(),"https://www.douyin.com/video/"+video+"\t练习布光\nhttps://www.douyin.com/note/"+note+"\t白卡图文\n");
    assert(!(await page.evaluate(()=>window.pasteRan)));
    const picked=await page.evaluate(id=>clipboardWorks('SourceURL:https://www.douyin.com/user/demo\n<a href="/video/'+id+'">标题</a>'),video);
    assert.deepEqual(picked,["https://www.douyin.com/video/"+video+"\t标题"]);
    await page.clock.fastForward(15*60*1000);
    assert.deepEqual(manual,[]);
    await click("#dyUpdate");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 2 项"));
    assert.equal(await loc('[data-scope="dy-updates"] b').innerText(),"2");
    await snap("douyin");
    await click("#dyPrompt");
    await page.waitForFunction(()=>window.copiedRequest?.includes("updates --source dy --batch "));
    assert.match(await page.evaluate(()=>window.copiedRequest),/不更新收藏夹/);
    await click("#feed");await click('[data-feed-site="dy"]');
    await loc("#dyFile").setInputFiles({name:"本机清单.json",mimeType:"application/json",
      buffer:Buffer.from('{"items":[{"id":'+video+',"desc":"练习布光"}]}')});
    await wait("#dyFileName");
    await page.clock.fastForward(30*60*1000);
    assert.deepEqual(manual,[true]);
    await click("#dyUpdate");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 0 项"));
    assert.equal(await loc('[data-scope="dy-updates"] b').innerText(),"2");
    assert.equal(await loc('[data-scope="dy-favorites"] b').innerText(),"2");
    await click('[data-scope="dy-updates"]');
    await page.waitForFunction(id=>document.querySelector(".ident")?.textContent===id,video);
    assert.equal(await loc(".result").count(),2);
    await loc(".result").filter({hasText:"白卡图文"}).click();
    await page.waitForFunction(id=>document.querySelector(".ident")?.textContent===id,note);
    assert((await loc("#reader a").evaluateAll(list=>list.map(a=>a.href))).some(u=>u.endsWith("/note/"+note)));
    await click("#feed");await wait("#dyInput");
    await loc("#dyInput").fill("复制打开抖音，看看【示例的作品】夜景布光 https://v.douyin.com/ExampleCode/");
    await wait("#dyNetwork");
    assert.match(await loc("#dyUpdate").innerText(),/联网展开短链并更新/);
    await page.clock.fastForward(20*60*1000);
    assert.deepEqual(resolveRequests,[false,false]);
    await click("#dyUpdate");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 1 项"));
    assert.equal(await loc('[data-scope="dy-favorites"] b').innerText(),"3");
    assert.equal(await loc('[data-scope="dy-updates"] b').innerText(),"1");
    assert.deepEqual(accountRequests,[]);
    await page.keyboard.press("Escape");
    readyForAccount=true;
    await click("#feed");await wait("#dyAccount");
    assert(!(await loc("#dyInput").isVisible()));
    assert.match(await loc("#modal").innerText(),/默认权限/);
    await page.clock.fastForward(60*60*1000);
    assert.deepEqual(accountRequests,[]);
    await click("#dyAccount");await wait("#dyConfirm");
    await loc(".dy-qr img").evaluate(img=>img.decode());
    assert.equal(await loc(".dy-qr img").evaluate(img=>img.naturalWidth),1);
    await page.clock.fastForward(60*60*1000);
    assert.equal(accountRequests.length,1);
    for(const width of [320,390,768,1344]){
      await page.setViewportSize({width,height:845});await fit();
    }
    await click("#dyConfirm");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 1 项"),null,{timeout:20000});
    assert.equal(await loc(".dy-qr img").count(),0);
    assert.equal(await loc('[data-scope="dy-favorites"] b').innerText(),"4");
    await page.waitForFunction(()=>document.querySelector("#toast").hidden);
    await page.mouse.move(10,10);await snap("collections");
    await click("#dyAccount");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 0 项"));
    await page.clock.fastForward(60*60*1000);
    assert.equal(await loc('[data-scope="dy-updates"] b').innerText(),"1");
    page.once("dialog",d=>d.dismiss());await click("#dyLogout");
    assert.equal(accountRequests.length,3);
    page.once("dialog",d=>d.accept());await click("#dyLogout");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("已退出本机"));
    assert.equal(await loc('[data-scope="dy-favorites"] b').innerText(),"4");
    await click('[data-scope="dy-updates"]');
    const accountId="1000000000000000004";
    await page.waitForFunction(key=>document.querySelector(".ident")?.textContent===key,accountId);
    await loc(".tabs button").filter({hasText:"使用笔记"}).click();
    const target="../../_local/prepared/"+accountId+"/at_4000000.jpg";
    await loc("#noteText").fill("## 示例复核\n[00:04 画面]("+target+") · [00:09 缺帧] · [00:05 错配]("+target+") <b>纯文字</b>");
    await click(".note-bar .primary");await wait(".saved .note-frame");
    assert.equal(await loc(".saved .note-frame").count(),1);
    assert.equal(await loc(".saved a,.saved b").count(),0);
    assert(!(await loc(".saved").innerText()).includes("_local"));
    await click(".saved .note-frame");await wait("#zoom img");
    await loc("#zoom img").evaluate(img=>img.decode());
    assert.equal(await loc("#zoom img").evaluate(img=>img.naturalWidth),320);
    assert.equal(await loc("#zoom img").getAttribute("src"),"/asset/frame/"+accountId+"/0");
    await page.keyboard.press("Escape");
    await click("#feed");await wait("#dyAccount");
    await click('[data-feed-site="bili"]');
    assert.equal(await loc('[data-scope="updates"] b').innerText(),"1");
    await page.keyboard.press("Escape");
    await click("#home");await page.waitForFunction(()=>document.querySelector("#scope").value==="all");
    await page.clock.fastForward(30*60*1000);
    assert.deepEqual(manual,[true,true,true]);
    assert.deepEqual(resolveRequests,[false,false,true]);
    for(const width of [1920,1366,981,820,801,800,768,390,360,320]){
      await page.setViewportSize({width,height:820});
      await fit();
      if(width<=800){await click(".result");await fit();if(width===390)await snap("phone");await click(".back");}
      await click("#feed");await wait("#feedPrompt");await fit();
      await click('[data-feed-site="dy"]');await wait("#dyPrompt");await fit();
      if(width===390)await snap("douyin-phone");
      await click("#dyManual > summary");
      await loc("#dyInput").fill("https://v.douyin.com/ExampleCode/");
      await wait("#dyNetwork");await fit();
      if(width===320)await snap("douyin-short");
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(calls,["/api/sync","/api/sync"]);
    // Searching is explicit and transient. Queue just the selected result, never a whole page.
    await page.setViewportSize({width:1344,height:845});
    await click("#webSearch");await loc("#keywords").fill("玻璃杯布光");
    await page.clock.fastForward(10*60*1000);
    assert.equal(calls.length,2);
    await click(".online-form button");await wait(".online-result");
    assert.equal(await loc(".online-result").count(),2);
    assert.equal(await loc(".online-result button").filter({hasText:"加入待看"}).count(),2);
    const side=loc(".online-result").filter({hasText:"侧光"});
    assert.match(await side.locator("a").getAttribute("href"),/douyin\.com\/video\/1000000000000000005$/);
    await side.locator("button").click();
    await page.waitForFunction(()=>document.querySelector(".ident")?.textContent==="1000000000000000005");
    await click('[data-view="queue"]');
    await loc(".result").filter({hasText:"玻璃杯布光 · 侧光"}).waitFor();
    assert.equal(await loc(".result").count(),1);
    assert.deepEqual(calls,["/api/sync","/api/sync","/api/online"]);
    assert.deepEqual(manual,[true,true,true]);
    assert.deepEqual(resolveRequests,[false,false,true]);
    assert.deepEqual(accountRequests,[
      ["/api/sync-dy-account",{manual:true,confirmed:false}],
      ["/api/sync-dy-account",{manual:true,confirmed:true}],
      ["/api/sync-dy-account",{manual:true,confirmed:false}],
      ["/api/logout-dy",{manual:true,confirmLogout:true}]
    ]);
    // Import the queued link into favorites, then remove only its queue membership.
    await click("#feed");await click('[data-feed-site="dy"]');
    await click("#dyManual > summary");
    await loc("#dyInput").fill("1000000000000000005");
    await click("#dyUpdate");
    await page.waitForFunction(()=>document.querySelector("#dyStatus")?.textContent.includes("本次新增 1 项"));
    await click('[data-scope="dy-updates"]');
    await wait(".result");
    await loc(".pin").filter({hasText:"移出待看"}).click();
    await loc(".pin").filter({hasText:"加入待看"}).waitFor();
    assert.equal(await loc(".ident").innerText(),"1000000000000000005");
    await loc(".tabs button").filter({hasText:"使用笔记"}).click();
    await wait("#noteText");
    assert.deepEqual(manual,[true,true,true,true]);
    assert.deepEqual(resolveRequests,[false,false,true,false]);
    assert.deepEqual(errors,[]);
    console.log("Offline demo, focused AI handoff, transcript tabs, frame note, folder identity and footer, simulated updates, card/JSON, QR, logout, queue-to-favorite retention, idle checks and 10 widths passed.");
  } finally {
    if(browser)await browser.close();
    if(base && child.exitCode==null){
      await fetch(base+"/api/quit",{method:"POST",headers:{Origin:base,"Content-Type":"application/json","X-VideoAtlas":"1"},body:"{}",signal:AbortSignal.timeout(4000)}).catch(()=>{});
      if(child.exitCode==null){
        const timer=setTimeout(()=>child.kill(),4000);
        await once(child,"exit");
        clearTimeout(timer);
      }
    }else if(child.exitCode==null)child.kill();
  }
}
test().catch(e=>{console.error(e);process.exitCode=1;});
