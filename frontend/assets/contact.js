(function(){"use strict";
document.addEventListener("DOMContentLoaded",function(){
  var form=document.getElementById("contact-form");if(!form)return;
  var msg=document.getElementById("msg");
  form.addEventListener("submit",function(e){
    e.preventDefault();
    var name=document.getElementById("name").value.trim();
    var email=document.getElementById("email").value.trim();
    var subject=document.getElementById("subject").value.trim();
    var message=document.getElementById("message").value.trim();
    var emailErr=document.getElementById("email-err");
    var okEmail=/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email);
    if(emailErr)emailErr.hidden=okEmail;
    if(!name||!okEmail||!message){window.IDRT.showMsg(msg,"Please complete the required fields.",false);return;}
    var btn=document.getElementById("submit");btn.disabled=true;
    window.IDRT.api("/api/v1/contact",{method:"POST",body:{name:name,email:email,subject:subject,message:message}})
      .then(function(){window.IDRT.showMsg(msg,"Your message has been received.",true);form.reset();})
      .catch(function(err){window.IDRT.showMsg(msg,(err&&err.message)||"Could not send. Please try again.",false);})
      .finally(function(){btn.disabled=false;});
  });
});
})();
