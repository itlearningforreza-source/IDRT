/* Shared site chrome + helpers. No external dependencies. */
(function () {
  "use strict";

  var API_BASE = (window.API_BASE !== undefined) ? window.API_BASE : "";

  var PUBLIC_LINKS = [
    { href: "/", label: "Home" },
    { href: "/about", label: "About" },
    { href: "/docs", label: "Docs" },
    { href: "/faq", label: "FAQ" },
    { href: "/security", label: "Security" },
    { href: "/status", label: "Status" },
    { href: "/contact", label: "Contact" }
  ];

  function currentPath() { return location.pathname.replace(/\/+$/, "") || "/"; }

  function renderHeader() {
    var el = document.getElementById("site-header");
    if (!el) return;
    var path = currentPath();
    var links = PUBLIC_LINKS.map(function (l) {
      var active = (l.href === path) ? ' class="active"' : "";
      return '<a href="' + l.href + '"' + active + ">" + l.label + "</a>";
    }).join("");
    el.innerHTML =
      '<a class="skip-link" href="#main">Skip to content</a>' +
      '<div class="inner">' +
      '<a class="brand" href="/" aria-label="IDRT home">IDR<span>T</span></a>' +
      '<button class="nav-toggle" id="nav-toggle" aria-label="Toggle navigation" aria-expanded="false" aria-controls="primary-nav">Menu</button>' +
      '<nav class="primary" id="primary-nav" aria-label="Primary">' + links +
      '<a href="/app" class="btn btn-primary" style="padding:7px 16px">Open app</a>' +
      "</nav></div>";
    var toggle = document.getElementById("nav-toggle");
    var nav = document.getElementById("primary-nav");
    if (toggle && nav) {
      toggle.addEventListener("click", function () {
        var open = nav.classList.toggle("open");
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
  }

  function renderFooter() {
    var el = document.getElementById("site-footer");
    if (!el) return;
    var year = new Date().getFullYear();
    el.innerHTML =
      '<div class="container">' +
      '<div class="cols">' +
      '<div><h4>IDRT</h4><ul><li><a href="/about">About</a></li><li><a href="/docs">Documentation</a></li><li><a href="/status">System status</a></li><li><a href="/contact">Contact</a></li></ul></div>' +
      '<div><h4>Product</h4><ul><li><a href="/app">Open app</a></li><li><a href="/docs#token">Token information</a></li><li><a href="/risk-disclosure">Risk disclosure</a></li><li><a href="/faq">FAQ</a></li></ul></div>' +
      '<div><h4>Legal</h4><ul><li><a href="/terms">Terms of service</a></li><li><a href="/privacy">Privacy policy</a></li><li><a href="/risk-disclosure">Risk disclosure</a></li><li><a href="/security">Security</a></li></ul></div>' +
      '<div><h4>Resources</h4><ul><li><a href="/docs#api">Developer API</a></li><li><a href="/security#report">Report a vulnerability</a></li></ul></div>' +
      "</div>" +
      '<div class="footer-disclaimer">' +
      "<p><strong>Not financial advice. No guarantee of value.</strong> IDRT is a technology project. Token, if any, is not represented as a guaranteed rupiah-backed instrument unless reserve backing and legal status are independently verified. " +
      "No deposit, withdrawal, redemption, issuance, custody, or fiat-backed financial service is offered through this public demo.</p>" +
      "<p>© " + year + " IDRT. All rights reserved. Terms and privacy are drafts pending legal review.</p>" +
      "</div></div>";
  }

  // ---- tiny API helper with explicit timeout + safe error handling ----
  function api(path, opts) {
    opts = opts || {};
    var controller = new AbortController();
    var timeout = setTimeout(function () { controller.abort(); }, opts.timeout || 12000);
    var token = null;
    try { token = localStorage.getItem("idrt.access_token"); } catch (e) {}
    var headers = Object.assign({ "Accept": "application/json" }, opts.headers || {});
    if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    if (token && !headers["Authorization"]) headers["Authorization"] = "Bearer " + token;
    return fetch(API_BASE + path, {
      method: opts.method || "GET",
      headers: headers,
      body: opts.body ? (typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body)) : undefined,
      signal: controller.signal,
      credentials: "same-origin"
    }).then(function (res) {
      clearTimeout(timeout);
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var err = new Error((data && (data.detail || data.error)) || ("Request failed: " + res.status));
          err.status = res.status; err.data = data;
          throw err;
        }
        return data;
      });
    }).catch(function (err) {
      clearTimeout(timeout);
      if (err.name === "AbortError") { err.message = "Request timed out"; }
      throw err;
    });
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function showMsg(el, text, ok) {
    if (!el) return;
    el.className = "form-msg " + (ok ? "ok" : "err");
    el.textContent = text;
    el.hidden = false;
  }

  document.addEventListener("DOMContentLoaded", function () {
    renderHeader();
    renderFooter();
  });

  window.IDRT = { api: api, escapeHtml: escapeHtml, showMsg: showMsg, API_BASE: API_BASE };
})();
