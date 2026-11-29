(function(){"use strict";
var IDRT,msg;
function show(text,ok){msg=document.getElementById("status-msg");msg.className="form-msg "+(ok?"ok":"err");msg.textContent=text;msg.hidden=false;}
document.addEventListener("DOMContentLoaded",function(){
  IDRT=window.IDRT;var t=null;try{t=localStorage.getItem("idrt.access_token");}catch(e){}
  if(!t){window.location.href="/app/login";return;}

  // change password
  document.getElementById("pw-form").addEventListener("submit",function(e){
    e.preventDefault();var cur=document.getElementById("cur").value;var nw=document.getElementById("new").value;
    if(nw.length<12){show("New password must be at least 12 characters.",false);return;}
    IDRT.api("/api/v1/auth/change-password",{method:"POST",body:{current_password:cur,new_password:nw}})
      .then(function(){show("Password updated. Other sessions signed out.",true);document.getElementById("pw-form").reset();})
      .catch(function(err){show((err&&err.message)||"Could not update password.",false);});
  });

  // MFA
  document.getElementById("mfa-setup").addEventListener("click",function(){
    IDRT.api("/api/v1/auth/mfa/setup",{method:"POST"}).then(function(d){
      document.getElementById("mfa-secret").textContent=d.secret;
      document.getElementById("mfa-box").hidden=false;
    }).catch(function(err){show((err&&err.message)||"MFA setup failed.",false);});
  });
  document.getElementById("mfa-enable").addEventListener("click",function(){
    var code=document.getElementById("mfa-code").value.trim();
    IDRT.api("/api/v1/auth/mfa/enable",{method:"POST",body:{code:code}})
      .then(function(){show("MFA enabled.",true);document.getElementById("mfa-box").hidden=true;})
      .catch(function(err){show((err&&err.message)||"Invalid code.",false);});
  });

  // logout all
  document.getElementById("logout-all").addEventListener("click",function(){
    IDRT.api("/api/v1/auth/logout-all",{method:"POST"}).catch(function(){}).finally(function(){
      try{localStorage.removeItem("idrt.access_token");localStorage.removeItem("idrt.refresh_token");}catch(e){}
      window.location.href="/app/login";
    });
  });

  // API keys
  function loadKeys(){
    IDRT.api("/api/v1/auth/api-keys").then(function(keys){
      keys=keys||[];var kb=document.getElementById("keys");
      if(!keys.length){kb.innerHTML='<tr><td colspan="3" class="muted">No API keys.</td></tr>';return;}
      kb.innerHTML=keys.map(function(k){
        return "<tr><td>"+IDRT.escapeHtml(k.name)+"</td><td>"+(k.is_active?"Yes":"No")+"</td>"+
          "<td><button class='btn btn-danger' data-revoke='"+IDRT.escapeHtml(k.id)+"'>Revoke</button></td></tr>";
      }).join("");
      Array.prototype.forEach.call(kb.querySelectorAll("[data-revoke]"),function(b){
        b.addEventListener("click",function(){IDRT.api("/api/v1/auth/api-keys/"+b.getAttribute("data-revoke"),{method:"DELETE"}).then(loadKeys).catch(function(){});});
      });
    }).catch(function(){document.getElementById("keys").innerHTML='<tr><td colspan="3" class="muted">Could not load keys.</td></tr>';});
  }
  document.getElementById("key-create").addEventListener("click",function(){
    IDRT.api("/api/v1/auth/api-keys",{method:"POST",body:{name:"Web-created key",scopes:["read"]}}).then(function(d){
      document.getElementById("key-value").textContent=d.api_key;document.getElementById("key-box").hidden=false;loadKeys();
    }).catch(function(err){show((err&&err.message)||"Could not create key.",false);});
  });
  loadKeys();
});
})();
