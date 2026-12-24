"use strict";
const $=id=>document.getElementById(id);
let token="", id=crypto.randomUUID(), recording=false, busy=false, connected=false, demo=false, ctx, stream, node, chunks=[], length=0, timer, audioURL;
const statuses=(state,hint)=>{$("state").textContent=state;$("status").textContent=hint||"";};
function controls(){
 $("mic").disabled=!connected||demo||busy;$("question").disabled=!connected||busy||recording;
 $("send").disabled=!connected||busy||recording;$("reset").disabled=!connected||busy||recording;
 $("language").disabled=busy||recording;$("connect").disabled=busy||recording;
}
async function call(path, options={}){
 const headers=new Headers(options.headers||{});headers.set("Authorization","Bearer "+token);
 const r=await fetch(path,{...options,headers,cache:"no-store"});
 const result=await r.json();if(!r.ok)throw new Error(typeof result.detail==="string"?result.detail:"Request failed");return result;
}
$("connect").onclick=async()=>{
 token=$("token").value.trim();if(!token)return;
 connected=false;controls();statuses("Checking connection");
 try{
  const h=await call("/api/health");demo=h.mode==="demo";connected=true;$("badge").textContent=demo?"Demo · no speech":h.ready?"Engine ready":"Models not ready"; $("token").value="";
  statuses(demo?"Text demo":h.ready?"Ready to listen":"Connect models first",demo?"Try typing a question.":h.ready?"":"Check the setup guide; text may still be available.");
 }catch(e){token="";$("badge").textContent="Not connected";statuses("Not connected",e.message);}
 controls();
};
function bubble(role,text){
 const empty=$("messages").querySelector(".empty");if(empty)empty.remove();
 const div=document.createElement("div");div.className="bubble "+role;div.textContent=text;$("messages").append(div);$("messages").scrollTop=$("messages").scrollHeight;
}
function render(r){
 bubble("user",r.transcript);bubble("assistant",r.reply);
 $("time").textContent=(r.timings.total_ms||0)+" ms total";
 if(audioURL)URL.revokeObjectURL(audioURL);$("audio").hidden=true;
 if(r.audio_b64){
  let raw=atob(r.audio_b64), bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
  audioURL=URL.createObjectURL(new Blob([bytes],{type:"audio/wav"}));$("audio").src=audioURL;$("audio").hidden=false;
  $("audio").play().catch(()=>{});
 }
 statuses(demo?"Text demo":"Ready for next turn",r.audio_error||"");
}
$("form").onsubmit=async(e)=>{
 e.preventDefault();const text=$("question").value.trim();if(!text||busy||recording||!connected)return;
 busy=true;controls();statuses("Thinking…");try{render(await call("/api/text",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({session_id:id,language:$("language").value,text,speak:!demo})}));$("question").value="";}
 catch(e){statuses("Turn failed",e.message);}finally{busy=false;controls();}
};
$("reset").onclick=async()=>{
 try{await call("/api/reset",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({session_id:id})});id=crypto.randomUUID();$("messages").replaceChildren();$("time").textContent="";$("audio").pause();$("audio").hidden=true;statuses("New session");}catch(e){statuses("Reset failed",e.message);}
};
function wav(parts,count,rate){
 const b=new ArrayBuffer(44+count*2),v=new DataView(b);const put=(p,s)=>{for(let i=0;i<s.length;i++)v.setUint8(p+i,s.charCodeAt(i));};
 put(0,"RIFF");v.setUint32(4,36+count*2,true);put(8,"WAVE");put(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,rate,true);v.setUint32(28,rate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);put(36,"data");v.setUint32(40,count*2,true);
 let i=44;for(const a of parts)for(const k of a){v.setInt16(i,Math.round(Math.max(-1,Math.min(1,k))*32767),true);i+=2;}
 return new Blob([b],{type:"audio/wav"});
}
async function start(){
 if(!navigator.mediaDevices?.getUserMedia){statuses("Microphone unavailable","Use https:// or localhost.");return;}
 busy=true;controls();
 try{
  $("audio").pause();stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}});
  ctx=new AudioContext({sampleRate:16000});await ctx.resume();const src=ctx.createMediaStreamSource(stream);
  node=ctx.createScriptProcessor(4096,1,1);chunks=[];length=0;
  node.onaudioprocess=e=>{if(!recording)return;const a=new Float32Array(e.inputBuffer.getChannelData(0));if(length+a.length<=ctx.sampleRate*29){chunks.push(a);length+=a.length;}};
  src.connect(node);node.connect(ctx.destination);recording=true;busy=false;controls();$("mic").setAttribute("aria-pressed","true");$("mictext").textContent="Stop & send";statuses("Listening…","Speak naturally. Maximum 28 seconds.");timer=setTimeout(stop,28000);
 }catch(e){stream?.getTracks().forEach(t=>t.stop());if(ctx)await ctx.close().catch(()=>{});statuses("Microphone error",e.message);busy=false;controls();}
}
async function stop(){
 if(!recording)return;recording=false;busy=true;controls();clearTimeout(timer);node.disconnect();stream.getTracks().forEach(t=>t.stop());const rate=ctx.sampleRate;await ctx.close();$("mic").setAttribute("aria-pressed","false");$("mictext").textContent="Start speaking";
 statuses("Processing speech…");
 try{
  if(length<rate*.1)throw new Error("Please speak a little longer.");
  const data=new FormData();data.append("audio",wav(chunks,length,rate),"speech.wav");data.append("session_id",id);data.append("language",$("language").value);
  render(await call("/api/voice",{method:"POST",body:data}));
 }catch(e){statuses("Voice turn failed",e.message);}finally{chunks=[];length=0;busy=false;controls();}
}
$("mic").onclick=()=>recording?stop():start();
if("serviceWorker" in navigator)navigator.serviceWorker.register("/static/sw.js").catch(()=>{});
