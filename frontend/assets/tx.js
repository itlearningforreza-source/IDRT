(function(){"use strict";
document.addEventListener("DOMContentLoaded",function(){
  var IDRT=window.IDRT;var t=null;try{t=localStorage.getItem("idrt.access_token");}catch(e){}
  if(!t){window.location.href="/app/login";return;}
  var rows=document.getElementById("rows");var msgEl=document.getElementById("status-msg");
  IDRT.api("/api/v1/ledger/journal-entries",{timeout:8000}).then(function(data){
    data=Array.isArray(data)?data:[];
    if(!data.length){rows.innerHTML='<tr><td colspan="5" class="muted">No transactions yet.</td></tr>';return;}
    rows.innerHTML=data.map(function(r){
      var status=r.status||"—";
      var cls=status==="POSTED"?"badge-ok":(status==="REVERSED"?"badge-warn":"badge");
      return "<tr><td class='mono'>"+IDRT.escapeHtml(String(r.entry_number!=null?r.entry_number:""))+"</td>"+
        "<td>"+IDRT.escapeHtml(r.reference_type||"—")+"</td>"+
        "<td>"+IDRT.escapeHtml(r.description||"")+"</td>"+
        "<td><span class='badge "+cls+"'>"+IDRT.escapeHtml(status)+"</span></td>"+
        "<td class='mono'>"+IDRT.escapeHtml(r.entry_date||"")+"</td></tr>";
    }).join("");
  }).catch(function(err){
    if(err&&err.status===401){try{localStorage.removeItem("idrt.access_token");}catch(e){}window.location.href="/app/login";return;}
    rows.innerHTML='<tr><td colspan="5" class="muted">Could not load transactions.</td></tr>';
    if(msgEl){msgEl.className="form-msg err";msgEl.textContent=(err&&err.message)||"Error";msgEl.hidden=false;}
  });
});
})();
