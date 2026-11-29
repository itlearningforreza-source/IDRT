(function(){"use strict";
function set(id,val,cls){var el=document.getElementById(id);if(el){el.textContent=val;el.className="value"+(cls?" "+cls:"");}}
document.addEventListener("DOMContentLoaded",function(){
  var IDRT=window.IDRT;
  IDRT.api("/api/v1/health",{timeout:8000}).then(function(){set("stat-api","Healthy","badge-ok");}).catch(function(){set("stat-api","Unavailable","badge-err");});
  IDRT.api("/api/v1/health/ready",{timeout:8000}).then(function(d){
    var checks=(d&&d.checks)||{};
    set("stat-db", checks.database==="healthy"?"Healthy":"Unavailable", checks.database==="healthy"?"badge-ok":"badge-err");
    var chainOK=checks.blockchain==="healthy";
    set("stat-chain", chainOK?"Connected":"Not configured", chainOK?"badge-ok":"badge-warn");
    var rows=[["Overall", d&&d.status||"unknown"],["Database",checks.database||"unknown"],["Blockchain",checks.blockchain||"not configured"]];
    var tb=document.getElementById("details");
    if(tb){tb.innerHTML=rows.map(function(r){return "<tr><td>"+IDRT.escapeHtml(r[0])+"</td><td class='mono'>"+IDRT.escapeHtml(r[1])+"</td></tr>";}).join("");}
  }).catch(function(){
    set("stat-db","Unknown","badge-warn");set("stat-chain","Unknown","badge-warn");
    var tb=document.getElementById("details");if(tb)tb.innerHTML="<tr><td>Readiness</td><td class='badge-err'>Not ready</td></tr>";
  });
});
})();
