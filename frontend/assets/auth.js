(function(){"use strict";
var IDRT;
document.addEventListener("DOMContentLoaded",function(){
  IDRT=window.IDRT;
  var login=document.getElementById("login-form");
  var reg=document.getElementById("register-form");
  var forgot=document.getElementById("forgot-form");
  var msg=document.getElementById("msg");

  if(login)login.addEventListener("submit",function(e){
    e.preventDefault();
    var email=document.getElementById("email").value.trim();
    var password=document.getElementById("password").value;
    var mfa=(document.getElementById("mfa").value||"").trim();
    if(!email||!password){IDRT.showMsg(msg,"Email and password are required.",false);return;}
    var btn=document.getElementById("submit");btn.disabled=true;if(msg)msg.hidden=true;
    var body={email:email,password:password};if(mfa)body.mfa_code=mfa;
    IDRT.api("/api/v1/auth/login",{method:"POST",body:body}).then(function(data){
      try{localStorage.setItem("idrt.access_token",data.access_token);localStorage.setItem("idrt.refresh_token",data.refresh_token||"");}catch(err){}
      window.location.href="/app";
    }).catch(function(err){
      IDRT.showMsg(msg,(err&&err.message)||"Sign in failed. Check your details.",false);btn.disabled=false;
    });
  });

  if(reg)reg.addEventListener("submit",function(e){
    e.preventDefault();
    var email=document.getElementById("email").value.trim();
    var username=document.getElementById("username").value.trim();
    var address=document.getElementById("address").value.trim();
    var password=document.getElementById("password").value;
    var addressErr=document.getElementById("address-err");
    var okAddr=!address||(/^0x[0-9a-fA-F]{40}$/.test(address));
    if(addressErr)addressErr.hidden=okAddr;
    if(!email){IDRT.showMsg(msg,"Email is required.",false);return;}
    if(!okAddr){IDRT.showMsg(msg,"Invalid Ethereum address.",false);return;}
    if(password.length<12){IDRT.showMsg(msg,"Password must be at least 12 characters.",false);return;}
    var btn=document.getElementById("submit");btn.disabled=true;if(msg)msg.hidden=true;
    var body={email:email,password:password};if(username)body.username=username;if(address)body.address=address;
    IDRT.api("/api/v1/auth/register",{method:"POST",body:body}).then(function(){
      IDRT.showMsg(msg,"Account created. Signing you in…",true);
      return IDRT.api("/api/v1/auth/login",{method:"POST",body:{email:email,password:password}});
    }).then(function(data){
      try{localStorage.setItem("idrt.access_token",data.access_token);localStorage.setItem("idrt.refresh_token",data.refresh_token||"");}catch(err){}
      window.location.href="/app";
    }).catch(function(err){IDRT.showMsg(msg,(err&&err.message)||"Could not create account.",false);btn.disabled=false;});
  });

  if(forgot)forgot.addEventListener("submit",function(e){
    e.preventDefault();var email=document.getElementById("email").value.trim();
    var btn=document.getElementById("submit");btn.disabled=true;
    IDRT.api("/api/v1/auth/forgot-password",{method:"POST",body:{email:email}})
      .then(function(){IDRT.showMsg(msg,"If the account exists, recovery instructions will be sent.",true);})
      .catch(function(){IDRT.showMsg(msg,"If the account exists, recovery instructions will be sent.",true);})
      .finally(function(){btn.disabled=false;});
  });
});
})();
