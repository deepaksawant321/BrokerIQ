const $=id=>document.getElementById(id);
async function api(path,opt={}){
  const o={credentials:"same-origin",headers:{"Content-Type":"application/json","X-CP-Request":"1"},...opt};
  if(o.body&&typeof o.body!=="string")o.body=JSON.stringify(o.body);
  const r=await fetch(path,o);let d=null;try{d=await r.json()}catch(e){}
  if(!r.ok){const e=new Error(typeof d?.detail==="string"?d.detail:"Request failed ("+r.status+")");e.status=r.status;throw e}
  return d}
function el(tag,props={},...kids){const e=document.createElement(tag);Object.assign(e,props);kids.forEach(k=>e.append(k));return e}
function say(id,text,err){const d=$(id);d.replaceChildren(el("div",{className:"msg"+(err?" err":""),textContent:text}))}
function pill(text,cls){return el("span",{className:"pill "+cls,textContent:text})}
function status(h){
  if(!h.reachable)return pill("not running","mut");
  return h.identity_ok?pill("running · identity OK","ok"):pill("IDENTITY MISMATCH","bad")}
async function load(){
  try{
    const list=await api("/cp/instances");const tb=$("rows");tb.replaceChildren();$("empty").classList.toggle("hidden",list.length>0);
    for(const i of list){
      const act=el("div",{className:"actions"});
      const bV=el("button",{textContent:"Verify"}),bU=el("button",{textContent:"Upgrade"}),bD=el("button",{textContent:"Decommission",className:"danger"});
      bV.onclick=async()=>{bV.disabled=true;try{const r=await api(`/cp/instances/${i.slug}/verify`,{method:"POST"});say("msg",`${i.slug}: verify ${r.ok?"OK":"FAILED - "+r.message}`,!r.ok)}catch(e){say("msg",e.message,true)}bV.disabled=false;audit()};
      bU.onclick=async()=>{if(!confirm(`Upgrade ${i.slug} to the latest schema?\n\nOnly continue if a backup of this instance's database exists.`))return;
        bU.disabled=true;try{const r=await api(`/cp/instances/${i.slug}/upgrade`,{method:"POST",body:{confirm_backup:true}});say("msg",`${i.slug}: upgrade ${r.ok?"OK":"FAILED - "+r.message}`,!r.ok)}catch(e){say("msg",e.message,true)}bU.disabled=false;audit()};
      bD.onclick=async()=>{const t=prompt(`Decommission ${i.slug}? It is moved aside, not deleted. Type the slug to confirm:`);if(t===null)return;
        try{const r=await api(`/cp/instances/${i.slug}/decommission`,{method:"POST",body:{confirm_slug:t}});say("msg",r.note+" ("+r.archived_to+")");load()}catch(e){say("msg",e.message,true)}audit()};
      act.append(bV,bU,bD);
      tb.append(el("tr",{},el("td",{},el("b",{textContent:i.name}),el("div",{className:"mut",textContent:i.instance_id})),el("td",{textContent:i.environment}),
        el("td",{textContent:i.database}),el("td",{textContent:`api ${i.api_port} · ui ${i.ui_port}`}),el("td",{},status(i.health)),el("td",{},act)))}
  }catch(e){if(e.status===401)showLogin();else say("msg",e.message,true)}}
async function audit(){try{const a=await api("/cp/audit?limit=30");const tb=$("aud");tb.replaceChildren();
  for(const r of a)tb.append(el("tr",{},...[r.ts.replace("T"," ").replace("+00:00",""),r.actor,r.action,r.instance||"",r.result].map(t=>el("td",{textContent:t}))))}catch(e){}}
function showLogin(){$("app").classList.add("hidden");$("login").classList.remove("hidden");$("who").textContent=""}
async function enter(user){$("login").classList.add("hidden");$("app").classList.remove("hidden");
  $("who").replaceChildren(el("span",{textContent:user+" · "}),el("a",{href:"#",textContent:"sign out",style:"color:#fff",onclick:async ev=>{ev.preventDefault();await api("/cp/logout",{method:"POST"});showLogin()}}));load();audit()}
$("go").onclick=async()=>{try{const r=await api("/cp/login",{method:"POST",body:{user:$("u").value,password:$("p").value}});$("p").value="";$("lmsg").replaceChildren();enter(r.user)}catch(e){say("lmsg",e.message,true)}};
$("p").onkeydown=e=>{if(e.key==="Enter")$("go").click()};
$("refresh").onclick=load;
$("prov").onclick=async()=>{$("prov").disabled=true;say("pmsg","Provisioning - this takes a few seconds...");
  try{const body={slug:$("n_slug").value.trim(),name:$("n_name").value.trim(),admin_email:$("n_email").value.trim(),environment:$("n_env").value};
    if($("n_db").value.trim())body.database_url=$("n_db").value.trim();
    const r=await api("/cp/instances",{method:"POST",body});$("n_db").value="";
    say("pmsg",`Created ${r.slug}. First admin: ${r.first_admin_email} / ${r.first_admin_password}  - ${r.note}`);load()}catch(e){say("pmsg",e.message,true)}
  $("prov").disabled=false;audit()};
api("/cp/me").then(r=>enter(r.user)).catch(()=>showLogin());
