/* Read only the beginning of a selected, normally playable public tutorial.
   No seeking, browser profile, account access, media URLs or video download. */
"use strict";
async function sample(page, id) {
  const where=()=>new URL(page.url()).pathname.replace(/\/$/,"")==="/video/"+id;
  const video=page.locator("video").first();
  await video.waitFor({state:"visible",timeout:10500});
  await page.waitForFunction(()=>document.querySelector("video")?.currentTime>.35,null,{timeout:12800});
  if(!where())return {error:"identity"};
  const meta=await page.evaluate(()=>{
    const v=document.querySelector("video"), h=document.querySelector("h1");
    return {title:h?.innerText?.slice(0,220), duration:v?.duration, start:v?.currentTime,
      text:(document.querySelector("#v_desc .desc-info-text")||document.querySelector("#v_desc"))?.innerText?.slice(0,1000)||"",
      owner:document.querySelector(".up-name")?.innerText?.slice(0,55)||""};
  });
  if(!meta.title || !Number.isFinite(meta.duration) || meta.duration<4 || meta.start>3)return {error:"unavailable"};
  const state=await video.evaluateHandle(v=>{
    const check=()=>{
      const area=document.querySelector(".bpx-player-container") || v.parentElement;
      const text=area.innerText||"";
      if(v.mediaKeys || /试看结束|试看已结束|付费观看|需要购买|请登录后观看|版权受限|安全验证|视频加载失败|专享视频/.test(text))
        throw Error("restricted");
      const limit=text.match(/试看\s*(\d+)\s*秒/);
      return Math.min(26, v.duration-.35, limit ? Number(limit[1])-.5 : 26);
    };
    const stopAt=check(), first=v.currentTime, source=v.currentSrc;
    if(!Number.isFinite(stopAt)||first>=stopAt-2)throw Error("short");
    let recorder, track, chunks=[], failure=false, bytes=0;
    try {
      track=v.captureStream().getAudioTracks()[0];
      if(track && !track.muted && MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
        recorder=new MediaRecorder(new MediaStream([track]),{mimeType:"audio/webm;codecs=opus",audioBitsPerSecond:48000});
        recorder.ondataavailable=e=>{
          bytes+=e.data.size;
          if(bytes<=450000 && !failure)chunks.push(e.data);
          else failure=true;
        };
        recorder.start(500);
      }
    }catch{failure=true;}
    const started=performance.now();
    let end,wall;
    const finish=()=>{
      if(end!=null)return;
      end=v.currentTime;wall=(performance.now()-started)/1000;
      if(recorder?.state==="recording")recorder.stop();
      v.pause();
      clearInterval(poll);
    };
    const poll=setInterval(()=>{
      try {
        const permitted=check();
        if(v.currentSrc!==source || v.currentTime<first-.1 || v.playbackRate!==1)throw Error("changed");
        if(v.currentTime>=Math.min(stopAt,permitted)-.15 || v.ended || performance.now()-started>33000)finish();
      } catch{failure=true;finish();}
    },60);
    return {first,stopAt,
      status:()=>({time:v.currentTime,end,active:!failure && v.currentSrc===source && v.duration>0,ready:v.readyState>=2}),
      finish:async()=>{
        finish();
        await new Promise(r=>setTimeout(r,180));
        if(track)track.stop();
        const out={start:first,end,wall};
        if(!failure && chunks.length && Math.abs(wall-(end-first))<.65) {
          const data=new Uint8Array(await new Blob(chunks).arrayBuffer());
          let encoded="";
          for(let i=0;i<data.length;i+=16000)encoded+=String.fromCharCode(...data.slice(i,i+16000));
          out.speech=btoa(encoded);
        }
        return out;
      }
    };
  });
  const stopAt=await state.evaluate(s=>s.stopAt);
  const shots=[];
  const marks=[.18,.53,.87].map(k=>stopAt*k);
  const until=Date.now()+35000;
  while(Date.now()<until) {
    const s=await state.evaluate(s=>s.status());
    if(!where() || !s.active)return {error:"unavailable"};
    if(s.end!=null)break;
    if(marks.length && s.ready && s.time>=marks[0]) {
      marks.shift();
      // Only capture an unobscured player, never login popups, account panels or other tabs.
      const unobscured=await video.evaluate(v=>{
        const b=v.getBoundingClientRect();
        const p=v.closest(".bpx-player-container");
        const top=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        return b.width>180 && b.height>100 && b.width<1700 && b.height<1000 && p && p.contains(top) &&
          ![...document.querySelectorAll('iframe,[class*="login-panel"],[class*="login-dialog"],[class*="login-window"]')].some(x=>{
            const r=x.getBoundingClientRect();
            return r.width>80 && r.height>80 && r.right>b.x && r.x<b.right && r.y<b.bottom && r.bottom>b.y;
          });
      });
      if(unobscured) {
        const bytes=await video.screenshot({type:"jpeg",quality:86,timeout:2500}).catch(()=>null);
        const after=await state.evaluate(s=>s.status());
        if(bytes && bytes.length<=800000 && after.active && Math.abs(after.time-s.time)<.6)
          shots.push({time:+((s.time+after.time)/2).toFixed(3),data:bytes.toString("base64")});
      }
    }
    await page.waitForTimeout(145);
  }
  const result=await state.evaluate(s=>s.finish());
  if(!where() || !Number.isFinite(result.end) || result.end>26.2 || result.end>meta.duration || result.end-result.start<2)
    return {error:"unavailable"};
  return {...meta,...result,id,shots};
}
module.exports={sample};
