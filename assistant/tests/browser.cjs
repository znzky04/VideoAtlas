/* Synthetic, offline acceptance test. Screenshots stay under the ignored local directory. */
"use strict";
const assert=require("node:assert/strict");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const path=require("node:path");
const fs=require("node:fs");
const {browserInstall}=require("../public_page.cjs");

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
    const page=await ctx.newPage();
    page.setDefaultTimeout(9000);
    const errors=[],calls=[],manual=[],resolveRequests=[];
    await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{
      writeText:async text=>{window.copiedRequest=text;}
    }}));
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",msg=>{if(msg.type()==="error")errors.push(msg.text());});
    await page.route("**/*",route=>{
      const url=new URL(route.request().url());
      if(url.origin!==base){errors.push("unexpected network request");return route.abort();}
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
    await click("#attach");
    await page.waitForFunction(()=>document.querySelector(".prompt")?.value.includes("2608"));
    assert.match(await loc(".prompt").inputValue(),/导入字幕摘录/);
    assert(!(await loc(".prompt").inputValue()).includes(__dirname));
    await page.keyboard.press("Escape");
    await search("柔光","玻璃布光");
    await wait('.sentence[data-start="4"]');
    await loc(".tabs button").filter({hasText:"使用笔记"}).click();
    await loc("#noteText").fill("记录白卡距离");
    await click(".note-bar .primary");
    await wait(".saved div");
    await click("#refresh");
    await page.waitForFunction(()=>document.querySelector("#job").hidden && !document.querySelector("#refresh").disabled);
    await search("白卡距离","玻璃布光");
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
    assert.match(await loc("#modal").innerText(),/仅手动导入/);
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
      await loc("#dyInput").fill("https://v.douyin.com/ExampleCode/");
      await wait("#dyNetwork");await fit();
      if(width===320)await snap("douyin-short");
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(calls,["/api/sync","/api/sync"]);
    assert.deepEqual(manual,[true,true,true]);
    assert.deepEqual(resolveRequests,[false,false,true]);
    assert.deepEqual(errors,[]);
    console.log("Offline demo, timed cue, AI excerpt, note, refresh, simulated Bilibili sync, Douyin card paste, JSON, dedup, separate histories, manual AI handoff, idle and 10 widths passed.");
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
