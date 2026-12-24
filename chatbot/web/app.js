"use strict";
const $ = id => document.getElementById(id);
let token = "", session = "", busy = false, epoch = 0;
const messages = $("messages");
async function api(path, body) {
  const expected = epoch;
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {Authorization: "Bearer " + token, ...(body === undefined ? {} : {"Content-Type":"application/json"})},
    ...(body === undefined ? {} : {body:JSON.stringify(body)}),
    cache:"no-store", credentials:"omit"
  });
  if(expected!==epoch) throw new Error("Session disconnected.");
  const result = await response.json();
  if(!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Request failed.");
  return result;
}
function add(content, kind="assistant"){
  const node = document.createElement("article");
  node.className=kind;
  node.textContent=content;
  messages.append(node);
  messages.scrollTop=messages.scrollHeight;
  return node;
}
function setBusy(value){
  busy=value;
  $("send").disabled=value;
  document.querySelectorAll("nav button,.actions button").forEach(button=>button.disabled=value);
  $("status").textContent=value?"Working…":session?"Connected":"Offline";
}
function clearProposals(){
  document.querySelectorAll(".actions").forEach(group=>group.remove());
}
function show(result){
  const node=add(result.message,result.kind==="error"?"error":"assistant");
  if(result.data!==undefined){
    // Render remote data only as text, never as DOM HTML or executable markup.
    const pre=document.createElement("pre");pre.textContent=JSON.stringify(result.data,null,2);node.append(pre);
  }
  if(result.proposal){
    const p=result.proposal;
    const pre=document.createElement("pre");pre.textContent=JSON.stringify({tool:p.tool,arguments:p.arguments},null,2);node.append(pre);
    const actions=document.createElement("div");actions.className="actions";
    for(const decision of ["confirm","cancel"]){
      const b=document.createElement("button");b.textContent=decision==="confirm"?"Confirm":"Cancel";
      if(decision==="cancel") b.className="secondary";
      b.onclick=async()=>{
        if(busy||!session)return;
        clearProposals();setBusy(true);
        try {show(await api("/api/confirm",{session_id:session,proposal_id:p.id,decision}));}
        catch(e){if(session)add(e.message,"error");}
        finally{setBusy(false);}
      };
      actions.append(b);
    }
    node.append(actions);
  }
  if(result.latency_ms!==undefined){
    const meta=document.createElement("span");meta.className="meta";meta.textContent=(result.path?result.path+" · ":"")+result.latency_ms+" ms (server time)";node.append(meta);
  }
  messages.scrollTop=messages.scrollHeight;
}
async function send(text){
  if(!text.trim()||busy||!session)return;
  clearProposals();add(text,"user");$("message").value="";setBusy(true);
  try{show(await api("/api/chat",{session_id:session,message:text}));}
  catch(e){if(session)add(e.message,"error");}
  finally{setBusy(false);if(session)$("message").focus();}
}
$("login-form").addEventListener("submit",async event=>{
  event.preventDefault();if(busy)return;
  token=$("secret").value;$("secret").value="";$("login-error").textContent="";setBusy(true);
  try{
    const result=await api("/api/session",{});
    session=result.session_id;$("model").textContent=result.model+" · MCP";
    $("login").hidden=true;$("chat").hidden=false;$("message").focus();
  } catch(e){token="";$("login-error").textContent=e.message;}
  finally{setBusy(false);}
});
$("disconnect").onclick=()=>{
  epoch++;token="";session="";clearProposals();messages.replaceChildren();
  $("chat").hidden=true;$("login").hidden=false;setBusy(false);$("secret").focus();
};
$("composer").addEventListener("submit",e=>{e.preventDefault();send($("message").value)});
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>send(b.dataset.command));
