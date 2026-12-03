const $=id=>document.getElementById(id);
let ME=null;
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
const can=(...roles)=>ME&&roles.includes(ME.role);

/* ---------------- sign-in steps ---------------- */
const STEPS=["s_pw","s_change","s_enrol","s_mfa","s_codes"];
const TITLES={s_pw:"Operator sign-in",s_change:"Choose a new password",s_enrol:"Set up two-step verification",s_mfa:"Two-step verification",s_codes:"Recovery codes"};
function step(id){STEPS.forEach(s=>$(s).classList.toggle("hidden",s!==id));$("lt").textContent=TITLES[id];$("lmsg").replaceChildren()}
async function next(n){
  if(n==="change_password")return step("s_change");
  if(n==="enrol"){const r=await api("/cp/auth/mfa/enrol",{method:"POST"});$("secret").value=r.secret;$("otpuri").value=r.otpauth_uri;return step("s_enrol")}
  step("s_mfa")}
async function guard(fn){try{await fn()}catch(e){say("lmsg",e.message,true)}}
$("go").onclick=()=>guard(async()=>{const r=await api("/cp/login",{method:"POST",body:{user:$("u").value.trim(),password:$("p").value}});$("p").value="";await next(r.next)});
$("p").onkeydown=e=>{if(e.key==="Enter")$("go").click()};
$("go_change").onclick=()=>guard(async()=>{if($("np").value!==$("np2").value)throw new Error("The two passwords differ");
  const r=await api("/cp/auth/password",{method:"POST",body:{new_password:$("np").value}});$("np").value=$("np2").value="";await next(r.next)});
$("go_enrol").onclick=()=>guard(async()=>{const r=await api("/cp/auth/mfa/verify",{method:"POST",body:{code:$("c_enrol").value.trim()}});$("c_enrol").value="";
  ME=r;$("codes").textContent=r.recovery_codes.join("\n");step("s_codes")});
$("go_mfa").onclick=()=>guard(async()=>{const r=await api("/cp/auth/mfa/verify",{method:"POST",body:{code:$("c_mfa").value.trim()}});$("c_mfa").value="";enter(r)});
$("c_mfa").onkeydown=e=>{if(e.key==="Enter")$("go_mfa").click()};
$("go_codes").onclick=()=>{$("codes").textContent="";enter(ME)};

const SSO_ERRORS={denied:"Sign-in was refused.",not_linked:"No operator account is linked to that identity. Ask an admin to register your SSO e-mail.",
  expired:"That sign-in attempt expired. Please try again.",failed:"Sign-in could not be completed. Please try again.",bad_token:"The identity provider's response was not accepted.",
  idp_unreachable:"The identity provider could not be reached.",idp_error:"The identity provider returned an error.",mfa_required:"Your identity provider did not report multi-factor authentication.",
  throttled:"Too many failed attempts from this address. Try again later.",misconfigured:"SSO is misconfigured; contact an admin."};
async function initSso(){
  try{const c=await api("/cp/sso/config");if(c.enabled){const b=$("ssoBox");b.classList.remove("hidden");b.style.display="block";$("ssoBtn").textContent="Sign in with "+c.name}}catch(e){}
  const q=new URLSearchParams(location.search).get("sso_error");
  if(q){history.replaceState(null,"","/");say("lmsg",SSO_ERRORS[q]||"Sign-in failed.",true)}}
function showLogin(){ME=null;$("app").classList.add("hidden");$("login").classList.remove("hidden");$("who").textContent="";step("s_pw");initSso()}
async function enter(me){
  ME=me;$("login").classList.add("hidden");$("app").classList.remove("hidden");
  $("who").replaceChildren(el("span",{textContent:`${me.user} (${me.role}) · `}),el("a",{href:"#",textContent:"sign out",style:"color:#fff",onclick:async ev=>{ev.preventDefault();await api("/cp/logout",{method:"POST"});showLogin()}}));
  $("opsCard").classList.toggle("hidden",!can("admin"));$("prov").disabled=!can("admin","operator");
  load();audit();if(can("admin"))loadOps()}

/* ---------------- instances ---------------- */
async function load(){
  try{
    const list=await api("/cp/instances");const tb=$("rows");tb.replaceChildren();$("empty").classList.toggle("hidden",list.length>0);
    for(const i of list){
      const act=el("div",{className:"actions"});
      const bV=el("button",{textContent:"Verify"}),bU=el("button",{textContent:"Upgrade"}),bD=el("button",{textContent:"Decommission",className:"danger"});
      bV.disabled=bU.disabled=!can("admin","operator");bD.disabled=!can("admin");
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
  for(const r of a)tb.append(el("tr",{},...[r.ts.replace("T"," ").replace("+00:00",""),r.actor,r.role||"",r.action,r.instance||"",r.result].map(t=>el("td",{textContent:t}))))}catch(e){}}
$("refresh").onclick=load;
$("prov").onclick=async()=>{$("prov").disabled=true;say("pmsg","Provisioning - this takes a few seconds...");
  try{const body={slug:$("n_slug").value.trim(),name:$("n_name").value.trim(),admin_email:$("n_email").value.trim(),environment:$("n_env").value};
    if($("n_db").value.trim())body.database_url=$("n_db").value.trim();
    const r=await api("/cp/instances",{method:"POST",body});$("n_db").value="";
    say("pmsg",`Created ${r.slug}. First admin: ${r.first_admin_email} / ${r.first_admin_password}  - ${r.note}`);load()}catch(e){say("pmsg",e.message,true)}
  $("prov").disabled=!can("admin","operator");audit()};

/* ---------------- operators (admin) ---------------- */
async function loadOps(){
  try{const list=await api("/cp/operators");const tb=$("ops");tb.replaceChildren();
    for(const o of list){
      const self=o.username===ME.user,act=el("div",{className:"actions"});
      const role=el("select");["admin","operator","viewer"].forEach(r=>role.append(el("option",{textContent:r,selected:r===o.role})));
      role.disabled=self;role.onchange=()=>opCall(`/cp/operators/${o.username}`,"PATCH",{role:role.value},"Role changed");
      const bA=el("button",{textContent:o.active?"Deactivate":"Reactivate",disabled:self});
      bA.onclick=()=>opCall(`/cp/operators/${o.username}`,"PATCH",{active:!o.active},o.active?"Deactivated":"Reactivated");
      const bP=el("button",{textContent:"Reset password"});
      bP.onclick=()=>{if(confirm(`Reset ${o.username}'s password? Their sessions are signed out.`))opCall(`/cp/operators/${o.username}/reset-password`,"POST",null,"Password reset",r=>` Temporary password (shown once): ${r.temporary_password}`)};
      const bM=el("button",{textContent:"Reset MFA",disabled:self});
      bM.onclick=()=>{if(confirm(`Reset ${o.username}'s authenticator? Do this only after verifying who is asking.`))opCall(`/cp/operators/${o.username}/reset-mfa`,"POST",null,"MFA reset")};
      const bS=el("button",{textContent:"SSO e-mail"});
      bS.onclick=()=>{const v=prompt(`SSO e-mail for ${o.username} (blank removes it and the link to their identity):`,o.sso_email||"");if(v===null)return;
        opCall(`/cp/operators/${o.username}`,"PATCH",{sso_email:v.trim()},v.trim()?"SSO e-mail saved (binds at their first SSO sign-in)":"SSO link removed")};
      const bO=el("button",{textContent:o.sso_only?"Allow password":"Require SSO",disabled:self||!o.sso_email});
      bO.onclick=()=>opCall(`/cp/operators/${o.username}`,"PATCH",{sso_only:!o.sso_only},o.sso_only?"Password sign-in allowed again":"Password sign-in disabled; SSO only");
      act.append(role,bA,bP,bM,bS,bO);
      tb.append(el("tr",{},el("td",{textContent:o.username+(self?" (you)":"")}),el("td",{textContent:o.role}),
        el("td",{},o.mfa_enabled?pill("on","ok"):pill("not set up","warn")),
        el("td",{},o.sso_email?el("span",{},pill(o.sso_bound?"linked":"awaiting first sign-in",o.sso_bound?"ok":"warn"),o.sso_only?pill("SSO only","mut"):"",el("div",{className:"mut",textContent:o.sso_email})):el("span",{className:"mut",textContent:"-"})),
        el("td",{},o.active?(o.locked?pill("locked","bad"):o.must_change_password?pill("must change password","warn"):pill("active","ok")):pill("deactivated","mut")),el("td",{},act)))}
  }catch(e){say("omsg",e.message,true)}}
async function opCall(path,method,body,okText,extra){try{const r=await api(path,{method,...(body?{body}:{})});say("omsg",okText+"."+(extra?extra(r):""))}catch(e){say("omsg",e.message,true)}loadOps();audit()}
$("o_add").onclick=async()=>{try{const r=await api("/cp/operators",{method:"POST",body:{username:$("o_user").value.trim(),role:$("o_role").value,...($("o_sso").value.trim()?{sso_email:$("o_sso").value.trim()}:{})}});$("o_user").value=$("o_sso").value="";
  say("omsg",`Created ${r.username} (${r.role}). `+(r.temporary_password?`Temporary password (shown once): ${r.temporary_password}`:r.note))}catch(e){say("omsg",e.message,true)}loadOps();audit()};
$("cp_go").onclick=async()=>{try{await api("/cp/me/password",{method:"POST",body:{current_password:$("cp_cur").value,new_password:$("cp_new").value}});$("cp_cur").value=$("cp_new").value="";showLogin()}catch(e){say("cmsg",e.message,true)}};

api("/cp/me").then(enter).catch(()=>showLogin());
