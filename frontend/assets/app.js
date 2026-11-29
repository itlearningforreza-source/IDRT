(function(){"use strict";
var IDRT;
function msg(text,ok){var el=document.getElementById("status-msg");if(el){el.className="form-msg "+(ok?"ok":"err");el.textContent=text;el.hidden=false;}}
function authGuard(){var t=null;try{t=localStorage.getItem("idrt.access_token");}catch(e){}if(!t){window.location.href="/app/login";return false;}return true;}

document.addEventListener("DOMContentLoaded",function(){
  IDRT=window.IDRT;
  if(!authGuard())return;
  var logout=document.getElementById("logout");
  if(logout)logout.addEventListener("click",function(){
    IDRT.api("/api/v1/auth/logout",{method:"POST"}).catch(function(){}).finally(function(){
      try{localStorage.removeItem("idrt.access_token");localStorage.removeItem("idrt.refresh_token");}catch(e){}
      window.location.href="/app/login";
    });
  });

  // who am I
  IDRT.api("/api/v1/auth/me").then(function(u){
    var name=u.username||u.email||"user";
    var statUser=document.getElementById("stat-user");if(statUser)statUser.textContent=name;
    var roles=(u.roles&&u.roles.length)?u.roles.join(", "):"member";
    var statRole=document.getElementById("stat-role");if(statRole)statRole.textContent=roles;
    var statMfa=document.getElementById("stat-mfa");if(statMfa)statMfa.textContent=u.mfa_enabled?"On":"Off";
    var acctEmail=document.getElementById("acct-email");if(acctEmail)acctEmail.value=u.email||"";
    var acctUser=document.getElementById("acct-username");if(acctUser)acctUser.value=u.username||"";
    var acctAddr=document.getElementById("acct-address");if(acctAddr)acctAddr.value=u.address||"";
    var acctRoles=document.getElementById("acct-roles");if(acctRoles)acctRoles.textContent=roles;
    var acctMfa=document.getElementById("acct-mfa");if(acctMfa)acctMfa.textContent=u.mfa_enabled?"Enabled":"Disabled";
    var acctCreated=document.getElementById("acct-created");if(acctCreated)acctCreated.textContent=u.created_at||"";
  }).catch(function(err){
    if(err&&err.status===401){try{localStorage.removeItem("idrt.access_token");}catch(e){}window.location.href="/app/login";}
    msg((err&&err.message)||"Could not load account.",false);
  });

  IDRT.api("/api/v1/health",{timeout:6000}).then(function(){var s=document.getElementById("stat-api");if(s)s.textContent="Healthy";}).catch(function(){var s=document.getElementById("stat-api");if(s)s.textContent="Unavailable";});

  // token info (graceful if no chain configured)
  var tokenCard=document.getElementById("token-card");
  if(tokenCard){
    IDRT.api("/api/v1/token/info",{timeout:8000}).then(function(t){
      tokenCard.innerHTML=
        '<div class="grid grid-2">'+
        '<div><div class="muted">Name</div><strong>'+IDRT.escapeHtml(t.name||"—")+'</strong></div>'+
        '<div><div class="muted">Symbol</div><strong>'+IDRT.escapeHtml(t.symbol||"—")+'</strong></div>'+
        '<div><div class="muted">Decimals</div><strong>'+IDRT.escapeHtml(String(t.decimals!=null?t.decimals:"—"))+'</strong></div>'+
        '<div><div class="muted">Paused</div><strong>'+(t.paused?"Yes":"No")+'</strong></div>'+
        "</div>";
    }).catch(function(){
      tokenCard.innerHTML='<p class="muted">Token information is unavailable: no blockchain RPC + deployed contract is configured for this demo. No guaranteed backing is claimed.</p>';
    });
  }

  // recent activity
  var act=document.getElementById("activity");
  if(act){
    IDRT.api("/api/v1/ledger/journal-entries?limit=5",{timeout:8000}).then(function(rows){
      rows=Array.isArray(rows)?rows:[];
      if(!rows.length){act.innerHTML='<tr><td colspan="3" class="muted">No activity yet.</td></tr>';return;}
      act.innerHTML=rows.map(function(r){
        return "<tr><td>"+IDRT.escapeHtml(r.reference_type||"—")+"</td><td>"+IDRT.escapeHtml(r.description||"")+"</td><td class='mono'>"+IDRT.escapeHtml(r.entry_date||"")+"</td></tr>";
      }).join("");
    }).catch(function(){act.innerHTML='<tr><td colspan="3" class="muted">No activity yet.</td></tr>';});
  }
});
})();
