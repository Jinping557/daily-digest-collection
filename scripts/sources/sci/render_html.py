# -*- coding: utf-8 -*-
"""将 digest.json 渲染为单文件交互式 HTML 速览页（无外部依赖，可离线打开）。"""
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))

TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f6f7f9; --panel:#ffffff; --ink:#15181c; --ink2:#3d434b; --muted:#77808c;
  --line:#e4e7ec; --line2:#eef0f3;
  --hi:#b42318; --hi-bg:#fee4e2;
  --mid:#b54708; --mid-bg:#fef0c7;
  --lo:#475467; --lo-bg:#f2f4f7;
  --accent:#1d4ed8; --accent-bg:#eef3ff;
  --mark:#fff1a8;
  --radius:14px;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:var(--bg); color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  font-size:15px; line-height:1.6; -webkit-font-smoothing:antialiased;
}
a{color:inherit;text-decoration:none}
.wrap{max-width:1080px;margin:0 auto;padding:0 20px}

/* ---------- header ---------- */
header.top{
  position:sticky;top:0;z-index:30;
  background:rgba(246,247,249,.92); backdrop-filter:saturate(180%) blur(10px);
  border-bottom:1px solid var(--line);
}
.top .wrap{display:flex;align-items:center;gap:16px;padding-top:14px;padding-bottom:14px}
.brand h1{font-size:19px;margin:0;letter-spacing:-.2px;font-weight:700}
.brand .sub{font-size:12.5px;color:var(--muted);margin-top:2px}
.brand .sub b{color:var(--ink2);font-weight:600}
.spacer{flex:1}
.searchbox{position:relative;width:300px;max-width:38vw}
.searchbox input{
  width:100%;padding:9px 12px 9px 34px;border:1px solid var(--line);border-radius:10px;
  background:var(--panel);font-size:14px;color:var(--ink);outline:none;transition:.15s;
  font-family:inherit;
}
.searchbox input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-bg)}
.searchbox svg{position:absolute;left:11px;top:50%;transform:translateY(-50%);opacity:.45}
.btn{
  padding:9px 14px;border:1px solid var(--line);border-radius:10px;background:var(--panel);
  font-size:13.5px;color:var(--ink2);cursor:pointer;white-space:nowrap;transition:.15s;
  font-family:inherit;
}
.btn:hover{border-color:#cfd5dd;background:#fafbfc}
.btn.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
.btn.primary:hover{background:#000}

/* ---------- toolbar ---------- */
.toolbar{padding-top:16px;padding-bottom:6px}
.row{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:9px;align-items:center}
.row.controls{gap:14px;margin-top:2px;margin-bottom:4px;font-size:13px;color:var(--muted)}
.row.controls label{display:flex;align-items:center;gap:6px}
select{
  padding:6px 8px;border:1px solid var(--line);border-radius:8px;background:var(--panel);
  font-size:13px;color:var(--ink2);outline:none;font-family:inherit;cursor:pointer;
}
select:focus{border-color:var(--accent)}
.chip{
  padding:5px 11px;border:1px solid var(--line);border-radius:999px;background:var(--panel);
  font-size:13px;color:var(--ink2);cursor:pointer;transition:.13s;user-select:none;
}
.chip:hover{border-color:#cfd5dd}
.chip.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.chip .n{opacity:.55;margin-left:4px;font-size:11.5px}
.chip.on .n{opacity:.7}
.count{margin-left:auto;font-size:12.5px;color:var(--muted)}
.tagchip{border-radius:8px;font-size:12.5px;padding:4px 9px}
.zchip{border-radius:8px;font-size:12.5px;padding:4px 9px;font-weight:600}
.zchip.on{color:#fff}
.zchip.z1.on{background:#b91c1c;border-color:#b91c1c;color:#fff}
.zchip.z2.on{background:#c2410c;border-color:#c2410c;color:#fff}
.zchip.z3.on{background:#1d4ed8;border-color:#1d4ed8;color:#fff}
.zchip.z4.on{background:#475569;border-color:#475569;color:#fff}
.jsel{max-width:340px;padding:6px 10px;font-size:13px}
.rowlabel{font-size:12px;color:var(--muted);margin-right:4px;white-space:nowrap;align-self:center}

/* ---------- sections ---------- */
main{padding-bottom:60px}
section{margin-top:26px}
.sec-head{display:flex;align-items:baseline;gap:10px;margin-bottom:12px}
.sec-head h2{font-size:15.5px;margin:0;font-weight:700;letter-spacing:-.1px}
.sec-head .hint{font-size:12.5px;color:var(--muted)}

/* ---------- cards ---------- */
.cards{display:flex;flex-direction:column;gap:10px}
.card{
  display:flex;gap:14px;background:var(--panel);border:1px solid var(--line);
  border-radius:var(--radius);padding:15px 17px;transition:.15s;
}
.card:hover{border-color:#d3d9e2;box-shadow:0 2px 10px rgba(16,24,40,.05)}
.score{
  flex:0 0 auto;width:44px;height:44px;border-radius:11px;display:flex;
  align-items:center;justify-content:center;font-weight:700;font-size:15px;
  letter-spacing:-.5px;font-variant-numeric:tabular-nums;
}
.s-hi{background:var(--hi-bg);color:var(--hi)}
.s-mid{background:var(--mid-bg);color:var(--mid)}
.s-lo{background:var(--lo-bg);color:var(--lo)}
.body{flex:1;min-width:0}
.t{font-size:15.5px;font-weight:650;line-height:1.45;letter-spacing:-.1px}
.t:hover{color:var(--accent)}
.meta{
  display:flex;flex-wrap:wrap;gap:7px;align-items:center;
  margin-top:5px;font-size:12.2px;color:var(--muted);
}
.meta .jn{color:var(--ink2);font-weight:600}
.meta .dot{opacity:.35}
.tg{background:var(--accent-bg);color:#1e40af;border-radius:6px;padding:1.5px 6px;font-size:11.5px}
.zn{border-radius:6px;padding:1.5px 6px;font-size:11.5px;font-weight:700;letter-spacing:.2px;
  cursor:pointer;white-space:nowrap;border:1px solid transparent;user-select:none;
  -webkit-tap-highlight-color:transparent;-webkit-touch-callout:none}
.zn:active{filter:brightness(.94)}
.zn.z1{background:#fee2e2;color:#b91c1c;border-color:#fecaca}
.zn.z2{background:#ffedd5;color:#c2410c;border-color:#fed7aa}
.zn.z3{background:#dbeafe;color:#1d4ed8;border-color:#bfdbfe}
.zn.z4{background:#f1f5f9;color:#475569;border-color:#e2e8f0}
/* 分区说明气泡：点击徽标弹出，手机与桌面通用 */
.ztip{
  position:fixed;z-index:9999;max-width:78vw;
  background:#1e293b;color:#f8fafc;border-radius:9px;
  padding:7px 10px;font-size:12.2px;line-height:1.5;font-weight:500;
  box-shadow:0 8px 24px rgba(15,23,42,.28);pointer-events:none;
  animation:ztipIn .12s ease-out;
}
.ztip::after{
  content:'';position:absolute;left:var(--arrow,50%);width:8px;height:8px;
  background:#1e293b;transform:translateX(-50%) rotate(45deg);
  bottom:-4px;
}
.ztip.below::after{bottom:auto;top:-4px}
@keyframes ztipIn{from{opacity:0;transform:translateY(3px)}to{opacity:1;transform:none}}
.hit{
  background:var(--mark);color:#6b4d00;border-radius:6px;
  padding:1.5px 6px;font-size:11.5px;font-weight:600;
}
.authors-wrap{display:flex;align-items:baseline;gap:6px;margin-top:5px}
.authors{flex:1;min-width:0}
.a-line{display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden;
  font-size:12.3px;color:var(--muted);line-height:1.62}
.authors.open .a-line{display:block;overflow:visible;-webkit-line-clamp:unset}
.a-toggle{flex:0 0 auto;border:none;background:none;padding:0;font-size:12.2px;
  color:var(--accent);cursor:pointer;font-family:inherit;white-space:nowrap}
.a-toggle:hover{text-decoration:underline}
.title-zh{margin-top:3px;font-size:13px;color:var(--muted);line-height:1.55}
.one{margin:7px 0 0;color:var(--ink2);font-size:14px;line-height:1.62}
details.more{margin-top:7px}
details.more>summary{
  cursor:pointer;font-size:12.5px;color:var(--muted);list-style:none;
  display:inline-flex;align-items:center;gap:4px;user-select:none;
}
details.more>summary::-webkit-details-marker{display:none}
details.more>summary::before{content:"▸";font-size:10px;transition:.15s}
details.more[open]>summary::before{transform:rotate(90deg)}
details.more>summary:hover{color:var(--ink2)}
.kv{margin:9px 0 0;padding:11px 13px;background:#fafbfc;border:1px solid var(--line2);border-radius:10px}
.kv dl{margin:0;display:grid;grid-template-columns:52px 1fr;gap:5px 10px;font-size:13.2px}
.kv dt{color:var(--muted);font-size:12.5px;padding-top:1px}
.kv dd{margin:0;color:var(--ink2)}
.kv .rs{color:var(--hi);font-weight:600}
.abs{margin:9px 0 0;font-size:12.8px;color:var(--muted);line-height:1.72;
  padding-top:9px;border-top:1px dashed var(--line);text-align:justify}
mark{background:var(--mark);color:inherit;border-radius:3px;padding:0 1px}
.empty{padding:50px 0;text-align:center;color:var(--muted);font-size:14px}

/* ---------- issue table ---------- */
details.issues{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:14px 17px}
details.issues summary{cursor:pointer;font-weight:600;font-size:14px;list-style:none}
details.issues summary::-webkit-details-marker{display:none}
details.issues summary::before{content:"▸ ";font-size:11px;color:var(--muted)}
details.issues[open] summary::before{content:"▾ "}
table{width:100%;border-collapse:collapse;margin-top:12px;font-size:13.2px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line2)}
th{color:var(--muted);font-weight:600;font-size:12.2px}
td.num{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink2)}
tr:last-child td{border-bottom:none}

/* ---------- modal ---------- */
.modal{position:fixed;inset:0;background:rgba(16,24,40,.42);display:flex;
  align-items:center;justify-content:center;z-index:60;padding:20px}
.modal.hidden{display:none}
.dialog{background:var(--panel);border-radius:16px;max-width:520px;width:100%;
  padding:22px 24px;box-shadow:0 20px 50px rgba(16,24,40,.2)
  ;max-height:86vh;overflow:auto}
.dialog h3{margin:0 0 4px;font-size:16px}
.dialog p.desc{margin:0 0 14px;font-size:13px;color:var(--muted);line-height:1.65}
.dialog textarea{
  width:100%;min-height:110px;padding:11px 12px;border:1px solid var(--line);
  border-radius:10px;font-family:inherit;font-size:13.5px;line-height:1.7;
  resize:vertical;outline:none;color:var(--ink);
}
.dialog textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-bg)}
.dialog .presets{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0}
.dialog .presets .chip{font-size:12.5px}
.dialog .acts{display:flex;gap:9px;justify-content:flex-end;margin-top:16px}

/* ---------- random roaming ---------- */
.random-modal{position:fixed;inset:0;background:rgba(16,24,40,.55);display:flex;
  align-items:center;justify-content:center;z-index:75;padding:24px;animation:fadein .16s ease}
.random-modal.hidden{display:none}
@keyframes fadein{from{opacity:0}to{opacity:1}}
@keyframes cardin{from{opacity:0;transform:translateY(8px) scale(.99)}to{opacity:1;transform:none}}
.rdialog{background:var(--panel);border-radius:18px;width:100%;max-width:780px;
  max-height:88vh;overflow:auto;padding:24px 28px 16px;position:relative;
  box-shadow:0 24px 60px rgba(16,24,40,.28);cursor:pointer}
.rdialog.swap #randomBody{animation:cardin .18s ease}
.rclose{position:absolute;right:12px;top:10px;width:30px;height:30px;border:none;
  background:transparent;color:var(--muted);font-size:15px;cursor:pointer;border-radius:8px}
.rclose:hover{background:var(--lo-bg);color:var(--ink)}
.rhead{display:flex;gap:14px;align-items:flex-start;padding-right:26px}
.rscore{flex:0 0 auto;min-width:56px;height:56px;border-radius:13px;display:flex;
  align-items:center;justify-content:center;font-weight:700;font-size:18px;
  font-variant-numeric:tabular-nums;letter-spacing:-.5px}
.rtitle{font-size:19px;font-weight:700;line-height:1.5;letter-spacing:-.2px;margin:0}
.rtitle:hover{color:var(--accent)}
.rmeta{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-top:8px;
  font-size:12.5px;color:var(--muted)}
.rmeta .jn{color:var(--ink2);font-weight:600}
.rone{font-size:15.5px;line-height:1.7;color:var(--ink2);margin:16px 0 0;
  padding:12px 14px;background:#fafbfc;border-left:3px solid var(--line);border-radius:0 10px 10px 0}
.rkv{margin:14px 0 0;display:grid;grid-template-columns:58px 1fr;gap:8px 12px;font-size:14px}
.rkv dt{color:var(--muted);font-size:12.8px;padding-top:2px}
.rkv dd{margin:0;color:var(--ink2);line-height:1.7}
.rkv dd.rs{color:var(--hi);font-weight:600}
.rfoot{display:flex;justify-content:space-between;align-items:center;gap:10px;
  margin-top:18px;padding-top:13px;border-top:1px solid var(--line2)}
.rhint{font-size:12px;color:var(--muted)}
.rnav{display:flex;gap:8px}
.rbtn{padding:7px 14px;border:1px solid var(--line);border-radius:9px;background:var(--panel);
  font-size:13px;color:var(--ink2);cursor:pointer;font-family:inherit;white-space:nowrap}
.rbtn:hover{border-color:#cfd5dd;background:#fafbfc}
.rbtn.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
.rbtn.primary:hover{background:#000}
.rlink{display:inline-flex;align-items:center;gap:4px;font-size:12.8px;color:var(--accent)}
footer{border-top:1px solid var(--line);margin-top:34px;padding:18px 0 40px;
  font-size:12.3px;color:var(--muted);text-align:center;line-height:1.8}

@media (max-width:720px){
  .rdialog{padding:20px 18px 12px;max-height:92vh;border-radius:16px}
  .rtitle{font-size:17px}
  .rone{font-size:14.8px;padding:10px 12px}
  .rkv{grid-template-columns:50px 1fr;font-size:13.4px}
  .rhint{display:none}
  .rfoot{justify-content:flex-end}
  .top .wrap{flex-wrap:wrap;gap:10px}
  .searchbox{width:100%;max-width:none;order:3}
  .brand .sub{font-size:12px}
  .card{padding:13px;gap:11px}
  .score{width:38px;height:38px;font-size:13.5px;border-radius:9px}
  .t{font-size:14.5px}
  .count{margin-left:0;width:100%}
  .kv dl{grid-template-columns:46px 1fr}
  /* 手机上放大分区徽标的点击热区，便于手指点中 */
  .zn{padding:3.5px 9px;font-size:12px}
  .ztip{font-size:13px;padding:8px 11px}
}
</style>
</head>
<body>

<header class="top">
  <div class="wrap">
    <div class="brand">
      <h1>__PAGETITLE__</h1>
      <div class="sub">__SUBTITLE__</div>
    </div>
    <div class="spacer"></div>
    <div class="searchbox">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
        <circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>
      </svg>
      <input id="q" type="search" placeholder="搜索标题 / 摘要 / 标签（按 / 聚焦）" autocomplete="off">
    </div>
    <button class="btn" id="btnRandom">🎲 随机漫游</button>
    <button class="btn" id="btnPref">兴趣设置</button>
  </div>
</header>

<div class="toolbar wrap">
  <div class="row" id="journalChips"></div>
  <div class="row" id="zoneChips"></div>
  <div class="row" id="tagChips"></div>
  <div class="row controls">
    <label>评分 ≥ <select id="minScore">
      <option value="0">全部</option>
      <option value="6">6.0</option>
      <option value="7">7.0</option>
      <option value="7.5">7.5</option>
      <option value="8">8.0</option>
    </select></label>
    <label>排序 <select id="sort">
      <option value="score">评分优先</option>
      <option value="match">兴趣匹配优先</option>
      <option value="journal">按期刊</option>
    </select></label>
    <label><input type="checkbox" id="onlyInterest"> 只看命中兴趣</label>
    <span class="count" id="count"></span>
  </div>
</div>

<main class="wrap">
  <section>
    <div class="sec-head">
      <h2>全部论文</h2>
      <span class="hint" id="listHint"></span>
    </div>
    <div class="cards" id="list"></div>
    <div class="empty" id="empty" style="display:none">没有符合条件的论文，试着放宽筛选条件。</div>
  </section>

  <section>
    <details class="issues">
      <summary>各刊期次汇总</summary>
      <table id="issueTable"></table>
    </details>
    <details class="issues" id="repeatBox" style="margin-top:10px;display:none">
      <summary id="repeatSummary">往期已推送（已略过）</summary>
      <table id="repeatTable"></table>
    </details>
  </section>
</main>

<footer>
  <div class="wrap">
    __SOURCE__ ｜ AI 提炼：__MODEL__ ｜ 生成时间：__GENERATED__<br>
    评分为「方法新意 + 与关注方向贴合度」的综合判断，仅供筛选参考，请以原文为准。
  </div>
</footer>

<div class="random-modal hidden" id="randomModal">
  <div class="rdialog" id="rDialog">
    <button class="rclose" id="rClose" title="关闭 (Esc)">✕</button>
    <div id="randomBody"></div>
    <div class="rfoot">
      <span class="rhint">← → 切换 · 点击卡片换一篇 · Esc 关闭</span>
      <span class="rnav">
        <button class="rbtn primary" id="rNext">🎲 换一篇</button>
      </span>
    </div>
  </div>
</div>

<div class="modal hidden" id="prefModal">
  <div class="dialog">
    <h3>兴趣关键词</h3>
    <p class="desc">每行一个，或逗号分隔。命中的论文会高亮关键词，并在「兴趣匹配优先」排序下置顶。仅保存在本机浏览器，不上传。</p>
    <textarea id="prefText" placeholder="例如：&#10;大模型&#10;智能体&#10;知识图谱&#10;文旅"></textarea>
    <div class="presets" id="presets"></div>
    <div class="acts">
      <button class="btn" id="btnClear">清空</button>
      <button class="btn primary" id="btnSave">保存</button>
    </div>
  </div>
</div>

<script>
const DATA = __DATA__;
const PAPERS = DATA.papers.map((p, i) => ({...p, _id: i}));
const LS_KEY = 'journal_digest_interests_v1';

/* ---------------- state ---------------- */
const state = {journal: 'all', zones: [], tags: [], minScore: 0, sort: 'score', q: '', onlyInterest: false};
let interests = loadInterests();

function loadInterests(){
  try{
    const raw = localStorage.getItem(LS_KEY);
    if(raw) return JSON.parse(raw);
  }catch(e){}
  return [];
}
function saveInterests(list){
  interests = list.filter(Boolean);
  try{ localStorage.setItem(LS_KEY, JSON.stringify(interests)); }catch(e){}
}

/* ---------------- helpers ---------------- */
function esc(s){
  return String(s == null ? '' : s)
    .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;');
}
function highlight(text){
  let out = esc(text);
  if(!interests.length) return out;
  const kws = interests.slice().sort((a,b)=>b.length-a.length);
  for(const kw of kws){
    if(!kw) continue;
    const safe = esc(kw).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    out = out.replace(new RegExp(safe,'gi'), m => '<mark>'+m+'</mark>');
  }
  return out;
}
function hitCount(p){
  if(!interests.length) return 0;
  const hay = (p.title+' '+(p.title_zh||'')+' '+(p.one||'')+' '+(p.abstract||'')+' '+(p.tags||[]).join(' ')).toLowerCase();
  let n = 0;
  for(const kw of interests){
    if(kw && hay.includes(kw.toLowerCase())) n++;
  }
  return n;
}
function scoreClass(s){
  if(s >= 8) return 's-hi';
  if(s >= 7) return 's-mid';
  return 's-lo';
}

/* 摘要区块：有中文译文先给中文，英文原文单独折叠 */
function absBlock(p, styleExtra){
  const st = styleExtra || '';
  let out = '';
  if(p.abstract_zh){
    out += `<details class="more"${st}><summary>摘要（中文）</summary><p class="abs">${highlight(p.abstract_zh)}</p></details>`;
  }
  if(p.abstract){
    const label = p.abstract_zh ? '原始摘要（英文）' : '原始摘要';
    out += `<details class="more"${st}><summary>${label}</summary><p class="abs">${highlight(p.abstract)}</p></details>`;
  }
  return out;
}

/* ---------------- card ---------------- */
function authorsLine(p){
  const a = (p.authors || '').trim();
  const f = (p.affiliation || '').trim();
  if(!a && !f) return '';
  let inner = '';
  if(a) inner += `<div class="a-line a-authors">${esc(a)}</div>`;
  if(f) inner += `<div class="a-line a-aff">${esc(f)}</div>`;
  return `<div class="authors-wrap"><div class="authors">${inner}</div>` +
         `<button class="a-toggle" type="button">展开</button></div>`;
}

// 仅对真的被截断的作者行显示「展开」
function setupAuthorToggles(root){
  const scope = root || document;
  scope.querySelectorAll('.authors-wrap').forEach(function(wrap){
    const box = wrap.querySelector('.authors');
    const btn = wrap.querySelector('.a-toggle');
    if(!box || !btn) return;
    if(box.classList.contains('open')) return;
    let over = false;
    box.querySelectorAll('.a-line').forEach(function(line){
      if(line.scrollHeight - line.clientHeight > 2) over = true;
    });
    btn.style.display = over ? '' : 'none';
  });
}


/* 中科院分区徽标：点击/轻触弹出说明（手机无 hover，故不用 title） */
function zoneBadge(p){
  const z = p.zone;
  if(!z) return '';
  const tips = [ (p.zone_text || (z + '区')).replace(/^(\d)/, '中科院$1') ];
  if(p.impact) tips.push('IF ' + p.impact);
  if(p.top) tips.push('TOP 期刊');
  const txt = tips.join(' · ');
  return `<span class="zn z${z}" data-ztip="${esc(txt)}" role="button" tabindex="0" ` +
         `aria-label="分区信息：${esc(txt)}">${z}区</span>`;
}

/* ---------------- 分区气泡 ---------------- */
let ztipFor = null;
function ztipEl(){
  let el = document.getElementById('ztip');
  if(!el){
    el = document.createElement('div');
    el.className = 'ztip';
    el.id = 'ztip';
    el.setAttribute('role','tooltip');
    el.hidden = true;
    document.body.appendChild(el);
  }
  return el;
}
function hideZTip(){
  const el = document.getElementById('ztip');
  if(el) el.hidden = true;
  ztipFor = null;
}
function showZTip(badge){
  const el = ztipEl();
  el.textContent = badge.dataset.ztip || '';
  el.hidden = false;
  el.classList.remove('below');

  const r = badge.getBoundingClientRect();
  const tw = el.offsetWidth, th = el.offsetHeight;
  const vw = window.innerWidth;
  const gap = 8, pad = 8;

  let left = r.left + r.width / 2 - tw / 2;
  left = Math.max(pad, Math.min(left, vw - tw - pad));

  let top = r.top - th - gap;
  if(top < pad){                       // 上方放不下就翻到下方
    top = r.bottom + gap;
    el.classList.add('below');
  }
  el.style.left = left + 'px';
  el.style.top = top + 'px';

  // 箭头对准徽标中心，同时不超出气泡圆角
  const arrow = Math.max(12, Math.min(r.left + r.width / 2 - left, tw - 12));
  el.style.setProperty('--arrow', arrow + 'px');

  ztipFor = badge;
}
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('.zn');
  if(b){ e.preventDefault(); if(ztipFor === b) hideZTip(); else showZTip(b); return; }
  hideZTip();
}, true);
document.addEventListener('keydown', e => {
  if(e.key !== 'Enter' && e.key !== ' ') return;
  const b = e.target.closest && e.target.closest('.zn');
  if(b){ e.preventDefault(); if(ztipFor === b) hideZTip(); else showZTip(b); }
  else if(e.key === 'Escape') hideZTip();
});
window.addEventListener('scroll', hideZTip, {passive:true, capture:true});
window.addEventListener('resize', hideZTip, {passive:true});

function cardHTML(p){
  const hits = p._hits || 0;
  const tags = (p.tags||[]).map(t=>`<span class="tg">${esc(t)}</span>`).join('');
  const hitBadge = hits ? `<span class="hit">★ 兴趣命中 ${hits}</span>` : '';
  const issue = p.issue ? `<span class="dot">·</span><span>${esc(p.issue)}</span>` : '';
  const hasDetail = p.problem || p.method || p.result;
  // 三行精读默认展开；原始摘要保持折叠
  const detail = hasDetail ? `
    <details class="more" open>
      <summary>三行精读</summary>
      <div class="kv"><dl>
        ${p.problem?`<dt>问题</dt><dd>${highlight(p.problem)}</dd>`:''}
        ${p.method?`<dt>方法</dt><dd>${highlight(p.method)}</dd>`:''}
        ${p.result?`<dt>结果</dt><dd class="rs">${highlight(p.result)}</dd>`:''}
        <dt>入选理由</dt><dd>${highlight(p.reason||'—')}</dd>
      </dl></div>
      ${absBlock(p)}
    </details>` : (p.abstract ? `
    ${absBlock(p)}` : '');
  return `
  <article class="card">
    <div class="score ${scoreClass(p.score||0)}">${p.score ? p.score.toFixed(1) : '—'}</div>
    <div class="body">
      <a class="t" href="${esc(p.link)}" target="_blank" rel="noopener">${highlight(p.title)}</a>
      ${p.title_zh ? `<div class="title-zh">${highlight(p.title_zh)}</div>` : ''}
      <div class="meta">
        <span class="jn">${esc(p.journal)}</span>${issue}
        <span class="dot">·</span>${zoneBadge(p)}${tags}${hitBadge}
      </div>
      ${authorsLine(p)}
      <p class="one">${highlight(p.one||'')}</p>
      ${detail}
    </div>
  </article>`;
}

/* ---------------- render ---------------- */
function currentList(){
  let arr = PAPERS.filter(p => {
    if(state.journal !== 'all' && p.journal !== state.journal) return false;
    if(state.zones.length && state.zones.indexOf(p.zone) < 0) return false;
    if(state.tags.length && !state.tags.every(t => (p.tags||[]).includes(t))) return false;
    if((p.score||0) < state.minScore) return false;
    if(state.onlyInterest && !p._hits) return false;
    if(state.q){
      const hay = (p.title+' '+(p.title_zh||'')+' '+(p.one||'')+' '+(p.abstract||'')+' '+(p.tags||[]).join(' ')).toLowerCase();
      if(!hay.includes(state.q.toLowerCase())) return false;
    }
    return true;
  });
  const jOrder = DATA.journals;
  arr.sort((a,b) => {
    if(state.sort === 'journal'){
      const d = jOrder.indexOf(a.journal) - jOrder.indexOf(b.journal);
      return d !== 0 ? d : (b.score||0)-(a.score||0);
    }
    if(state.sort === 'match'){
      return (b._hits-a._hits) || (b.score||0)-(a.score||0);
    }
    return (b.score||0)-(a.score||0) || (b._hits-a._hits);
  });
  return arr;
}

function isFiltered(){
  return state.journal !== 'all' || state.zones.length > 0 || state.tags.length > 0 ||
         state.minScore > 0 || state.q !== '' || state.onlyInterest;
}

function describeFilters(){
  const parts = [];
  if(state.journal !== 'all') parts.push(state.journal);
  if(state.zones.length){
    const z = state.zones.slice().sort();
    parts.push('中科院' + z.join('/') + '区');
  }
  if(state.tags.length) parts.push(state.tags.map(t => '#' + t).join(' + '));
  if(state.minScore > 0) parts.push('评分≥' + state.minScore.toFixed(1));
  if(state.q) parts.push('“' + state.q + '”');
  if(state.onlyInterest) parts.push('命中兴趣');
  return parts.join(' · ');
}

function render(){
  hideZTip();                // 列表重建，旧气泡的锚点已失效
  PAPERS.forEach(p => { p._hits = hitCount(p); });
  rBag = [];                 // 筛选条件变化后重建随机池

  const arr = currentList();
  document.getElementById('list').innerHTML = arr.map(p => cardHTML(p)).join('');
  const emptyEl = document.getElementById('empty');
  emptyEl.style.display = arr.length ? 'none' : 'block';
  if(!arr.length){
    emptyEl.textContent = (PAPERS.length === 0 && (DATA.repeats||[]).length)
      ? `本期无新增论文：抓取的 ${DATA.fetched_total || 0} 篇均为往期已推送，已在下方「往期已推送」中列出。`
      : '没有符合条件的论文，试着放宽筛选条件。';
  }
  document.getElementById('count').textContent = `显示 ${arr.length} / ${PAPERS.length} 篇`;

  const filtered = isFiltered();
  document.getElementById('listHint').textContent = filtered
    ? '已筛选 · ' + describeFilters()
    : (state.sort === 'journal' ? '按期刊归组' : '按' + (state.sort==='match'?'兴趣匹配':'评分') + '排序');
  setupAuthorToggles(document);
}

/* ---------------- chips ---------------- */
function buildChips(){
  const jCount = {};
  PAPERS.forEach(p => jCount[p.journal] = (jCount[p.journal]||0)+1);
  const jr = ['all'].concat(DATA.journals);
  if(DATA.journals.length > 24){
    // 期刊太多，改用下拉，避免筛选区占满整屏
    const opts = jr.map(j => {
      const n = j === 'all' ? PAPERS.length : (jCount[j]||0);
      const label = j === 'all' ? '全部期刊' : j + '（' + n + '）';
      return `<option value="${esc(j)}"${state.journal===j?' selected':''}>${esc(label)}</option>`;
    }).join('');
    document.getElementById('journalChips').innerHTML =
      `<span class="rowlabel">期刊</span><select id="journalSelect" class="jsel">${opts}</select>`;
  } else {
    document.getElementById('journalChips').innerHTML = `<span class="rowlabel">期刊</span>` + jr.map(j => {
      const n = j === 'all' ? PAPERS.length : (jCount[j]||0);
      const label = j === 'all' ? '全部期刊' : j;
      return `<span class="chip${state.journal===j?' on':''}" data-j="${esc(j)}">${esc(label)}<span class="n">${n}</span></span>`;
    }).join('');
  }

  // 分区筛选：只在确实有分区数据时出现
  const zCount = {};
  PAPERS.forEach(p => { if(p.zone) zCount[p.zone] = (zCount[p.zone]||0)+1; });
  const zs = Object.keys(zCount).map(Number).sort();
  document.getElementById('zoneChips').innerHTML = zs.length ? (
    `<span class="rowlabel">分区（可多选）</span>` +
    `<span class="chip zchip${state.zones.length===0?' on':''}" data-z="all">全部</span>` +
    zs.map(z => `<span class="chip zchip z${z}${state.zones.indexOf(z)>=0?' on':''}" data-z="${z}">${z}区<span class="n">${zCount[z]}</span></span>`).join('')
  ) : '';

  const tCount = {};
  PAPERS.forEach(p => (p.tags||[]).forEach(t => tCount[t] = (tCount[t]||0)+1));
  const tags = Object.keys(tCount).sort((a,b)=>tCount[b]-tCount[a]).slice(0,20);
  document.getElementById('tagChips').innerHTML =
    `<span class="rowlabel">主题（可多选，同时满足）</span>` +
    `<span class="chip tagchip${state.tags.length===0?' on':''}" data-t="all">全部</span>` +
    tags.map(t => `<span class="chip tagchip${state.tags.includes(t)?' on':''}" data-t="${esc(t)}">${esc(t)}<span class="n">${tCount[t]}</span></span>`).join('');
}

document.addEventListener('change', e => {
  if(e.target && e.target.id === 'journalSelect'){
    state.journal = e.target.value;
    render();
  }
});

document.addEventListener('click', e => {
  const c = e.target.closest('.chip[data-j],.chip[data-t],.chip[data-z]');
  if(!c) return;
  if(c.dataset.j !== undefined){ state.journal = c.dataset.j; }
  if(c.dataset.z !== undefined){
    const raw = c.dataset.z;
    if(raw === 'all'){ state.zones = []; }
    else {
      const z = Number(raw);
      const i = state.zones.indexOf(z);
      if(i >= 0) state.zones.splice(i,1); else state.zones.push(z);
    }
  }
  if(c.dataset.t !== undefined){
    const t = c.dataset.t;
    if(t === 'all'){ state.tags = []; }
    else {
      const i = state.tags.indexOf(t);
      if(i >= 0) state.tags.splice(i,1); else state.tags.push(t);
    }
  }
  buildChips(); render();
});

document.getElementById('q').addEventListener('input', e => { state.q = e.target.value.trim(); render(); });
document.getElementById('minScore').addEventListener('change', e => { state.minScore = parseFloat(e.target.value); render(); });
document.getElementById('sort').addEventListener('change', e => { state.sort = e.target.value; render(); });
document.getElementById('onlyInterest').addEventListener('change', e => { state.onlyInterest = e.target.checked; render(); });

/* ---------------- preferences ---------------- */
const PRESETS = ['大模型','智能体','知识图谱','文旅','多模态','隐私保护','联邦学习','边缘计算','推荐系统','安全'];
const modal = document.getElementById('prefModal');
const prefText = document.getElementById('prefText');

document.getElementById('presets').innerHTML = PRESETS.map(p=>`<span class="chip tagchip" data-p="${p}">+ ${p}</span>`).join('');
document.getElementById('presets').addEventListener('click', e => {
  const c = e.target.closest('[data-p]');
  if(!c) return;
  const cur = prefText.value.split(/[\n,，;；]/).map(s=>s.trim()).filter(Boolean);
  if(!cur.includes(c.dataset.p)) cur.push(c.dataset.p);
  prefText.value = cur.join('\n');
});
document.getElementById('btnPref').addEventListener('click', () => {
  prefText.value = interests.join('\n');
  modal.classList.remove('hidden');
  prefText.focus();
});
document.getElementById('btnClear').addEventListener('click', () => { prefText.value = ''; });
document.getElementById('btnSave').addEventListener('click', () => {
  saveInterests(prefText.value.split(/[\n,，;；]/).map(s=>s.trim()).filter(Boolean));
  modal.classList.add('hidden');
  render();
});
modal.addEventListener('click', e => { if(e.target === modal) modal.classList.add('hidden'); });
document.addEventListener('keydown', e => {
  if(e.key === 'Escape') modal.classList.add('hidden');
  const rOpen = !document.getElementById('randomModal').classList.contains('hidden');
  if(e.key === '/' && !rOpen && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA'){
    e.preventDefault();
    document.getElementById('q').focus();
  }
});

/* ---------------- 随机漫游 ---------------- */
const rModal = document.getElementById('randomModal');
const rDialog = document.getElementById('rDialog');
let rBag = [];    // 洗牌袋：一轮内不重复
let rCur = -1;    // 当前展示的论文 id

function randomPool(){
  const l = currentList();
  return (l && l.length) ? l : PAPERS;
}
function drawRandom(){
  const pool = randomPool();
  if(!pool.length) return null;
  if(!rBag.length){
    rBag = pool.map(p => p._id);
    for(let i = rBag.length - 1; i > 0; i--){
      const j = Math.floor(Math.random() * (i + 1));
      const t = rBag[i]; rBag[i] = rBag[j]; rBag[j] = t;
    }
    // 避免刚看过的那篇立刻重复
    if(rBag.length > 1 && rBag[rBag.length - 1] === rCur){
      const t = rBag[rBag.length - 1];
      rBag[rBag.length - 1] = rBag[rBag.length - 2];
      rBag[rBag.length - 2] = t;
    }
  }
  let id = rBag.pop();
  if(id === rCur && rBag.length) id = rBag.pop();
  const p = PAPERS[id];
  if(!p){ return pool[Math.floor(Math.random() * pool.length)]; }
  rCur = p._id;
  return p;
}
function randomCardHTML(p){
  const tags = (p.tags||[]).map(t => `<span class="tg">${esc(t)}</span>`).join('');
  const issue = p.issue ? `<span class="dot">·</span><span>${esc(p.issue)}</span>` : '';
  const rows = [];
  if(p.problem) rows.push(`<dt>问题</dt><dd>${highlight(p.problem)}</dd>`);
  if(p.method) rows.push(`<dt>方法</dt><dd>${highlight(p.method)}</dd>`);
  if(p.result) rows.push(`<dt>结果</dt><dd class="rs">${highlight(p.result)}</dd>`);
  rows.push(`<dt>理由</dt><dd>${highlight(p.reason || '—')}</dd>`);
  const abs = p.abstract
    ? absBlock(p, ' style="margin-top:12px"')
    : '';
  return `
    <div class="rhead">
      <div class="rscore ${scoreClass(p.score||0)}">${p.score ? p.score.toFixed(1) : '—'}</div>
      <div style="flex:1;min-width:0">
        <a class="rtitle" href="${esc(p.link)}" target="_blank" rel="noopener">${highlight(p.title)}</a>
        ${p.title_zh ? `<div class="title-zh">${highlight(p.title_zh)}</div>` : ''}
        <div class="rmeta">
          <span class="jn">${esc(p.journal)}</span>${issue}
          <span class="dot">·</span>${zoneBadge(p)}${tags}
          ${(p._hits||0) ? `<span class="hit">★ 兴趣命中 ${p._hits}</span>` : ''}
        </div>
        ${authorsLine(p)}
      </div>
    </div>
    <p class="rone">${highlight(p.one||'')}</p>
    <dl class="rkv">${rows.join('')}</dl>
    ${abs}
    <div style="margin-top:12px">
      <a class="rlink" href="${esc(p.link)}" target="_blank" rel="noopener">${esc(DATA.link_label || '在万方查看原文')} ↗</a>
    </div>`;
}
function renderRandom(p){
  document.getElementById('randomBody').innerHTML = randomCardHTML(p);
  setupAuthorToggles(document.getElementById('randomBody'));
  rDialog.classList.remove('swap');
  void rDialog.offsetWidth;      // 触发重排，让动画重新播放
  rDialog.classList.add('swap');
}
function openRandom(){
  const p = drawRandom();
  if(!p) return;
  renderRandom(p);
  rModal.classList.remove('hidden');
}
function nextRandom(){
  if(rModal.classList.contains('hidden')) return;
  const p = drawRandom();
  if(p) renderRandom(p);
}
function closeRandom(){ rModal.classList.add('hidden'); }

document.getElementById('btnRandom').addEventListener('click', openRandom);
document.getElementById('rClose').addEventListener('click', e => { e.stopPropagation(); closeRandom(); });
document.getElementById('rNext').addEventListener('click', e => { e.stopPropagation(); nextRandom(); });
rDialog.addEventListener('click', e => {
  if(e.target.closest('a,button,summary,details')) return;   // 点链接/按钮/摘要不翻页
  nextRandom();
});
rModal.addEventListener('click', e => { if(e.target === rModal) closeRandom(); });
// 作者/单位「展开·收起」
document.addEventListener('click', e => {
  const btn = e.target.closest('.a-toggle');
  if(!btn) return;
  e.preventDefault();
  e.stopPropagation();
  const wrap = btn.closest('.authors-wrap');
  if(!wrap) return;
  const box = wrap.querySelector('.authors');
  if(!box) return;
  const open = box.classList.toggle('open');
  btn.textContent = open ? '收起' : '展开';
});

document.addEventListener('keydown', e => {
  if(rModal.classList.contains('hidden')) return;
  if(e.key === 'ArrowRight' || e.key === 'ArrowLeft' || e.key === ' '){
    e.preventDefault();
    nextRandom();
  } else if(e.key === 'Escape'){
    e.preventDefault();
    closeRandom();
  }
});

/* ---------------- issue table ---------------- */
(function(){
  const rows = DATA.journals.map(j => {
    const m = DATA.journal_meta[j] || {count:0, issues:[], online:[]};
    const iss = m.issue_text || (m.failed ? '抓取失败' : '—');
    return `<tr><td>${esc(j)}</td><td class="num">${m.count}</td><td>${esc(iss)}</td></tr>`;
  }).join('');
  document.getElementById('issueTable').innerHTML =
    `<thead><tr><th>期刊</th><th style="text-align:right">篇数</th><th>期次</th></tr></thead><tbody>${rows}</tbody>`;
})();

(function(){
  const reps = (DATA.repeats || []).slice().sort(function(a,b){
    return (a.first_seen||'').localeCompare(b.first_seen||'');
  });
  if(!reps.length) return;
  document.getElementById('repeatBox').style.display = '';
  if((DATA.papers || []).length === 0){ document.getElementById('repeatBox').open = true; }
  document.getElementById('repeatSummary').textContent =
    '往期已推送、本期跳过（' + reps.length + ' 篇）';
  const rows = reps.map(function(r){
    return '<tr><td>' + esc(r.title) + '</td><td>' + esc(r.journal) +
           '</td><td class="num">' + esc(r.first_seen || '—') + '</td></tr>';
  }).join('');
  document.getElementById('repeatTable').innerHTML =
    '<thead><tr><th>标题</th><th>期刊</th><th style="text-align:right">首次推送</th></tr></thead><tbody>' +
    rows + '</tbody>';
})();

buildChips();
render();
</script>
</body>
</html>
"""


def render_html(digest, out_path):
    total = len(digest["papers"])
    n_journals = len(digest["journals"])
    scores = [p.get("score", 0) for p in digest["papers"] if p.get("score")]
    top = f"{max(scores):.1f}" if scores else "—"
    repeats = digest.get("repeat_skipped") or 0
    skip_txt = f" · 略过往期 <b>{repeats}</b> 篇" if repeats else ""
    subtitle = (f"{digest['date']} · 新增 <b>{total}</b> 篇{skip_txt} · "
                f"{n_journals} 本{digest.get('journal_unit','北大核心')} · 最高 <b>{top}</b> 分")
    html = (TEMPLATE
            .replace("__TITLE__", f"{digest.get('page_title','计算机核心期刊速览')} · {digest['date']}")
            .replace("__PAGETITLE__", digest.get("page_title", "计算机核心期刊速览"))
            .replace("__SOURCE__", digest.get("source_note", "数据来源：万方数据期刊 RSS"))
            .replace("__SUBTITLE__", subtitle)
            .replace("__MODEL__", digest.get("model", ""))
            .replace("__GENERATED__", digest.get("generated_at", ""))
            .replace("__DATA__", json.dumps(
                {k: digest.get(k) for k in
                 ("date", "journals", "journal_meta", "papers", "repeats",
                  "fetched_total", "link_label")},
                ensure_ascii=False)))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path


if __name__ == "__main__":
    date = sys.argv[1] if len(sys.argv) > 1 else ""
    if not date:
        from datetime import datetime
        date = datetime.now().strftime("%Y-%m-%d")
    path = os.path.join(BASE, "data", date, "digest.json")
    with open(path, encoding="utf-8") as f:
        digest = json.load(f)
    out = render_html(digest, os.path.join(BASE, f"期刊速览_{date}.html"))
    print("OK", out)
