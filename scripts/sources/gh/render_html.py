# -*- coding: utf-8 -*-
"""把 digest.json 渲染为单文件交互式 HTML 速览页（零外部请求，可离线打开）。"""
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
  --gh:#1a7f37; --gh-bg:#e7f6ec;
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

header.top{
  position:sticky;top:0;z-index:30;
  background:rgba(246,247,249,.92); backdrop-filter:saturate(180%) blur(10px);
  border-bottom:1px solid var(--line);
}
.top .wrap{display:flex;align-items:center;gap:16px;padding-top:14px;padding-bottom:14px}
.brand h1{font-size:19px;margin:0;letter-spacing:-.2px;font-weight:700}
.brand h1 .ghico{color:var(--gh)}
.brand .sub{font-size:12.5px;color:var(--muted);margin-top:2px}
.brand .sub b{color:var(--ink2);font-weight:600}
.spacer{flex:1}
.searchbox{position:relative;width:300px;max-width:38vw}
.searchbox input{
  width:100%;padding:9px 12px 9px 34px;border:1px solid var(--line);border-radius:10px;
  background:var(--panel);font-size:14px;color:var(--ink);outline:none;transition:.15s;font-family:inherit;
}
.searchbox input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-bg)}
.searchbox svg{position:absolute;left:11px;top:50%;transform:translateY(-50%);opacity:.45}
.btn{
  padding:9px 14px;border:1px solid var(--line);border-radius:10px;background:var(--panel);
  font-size:13.5px;color:var(--ink2);cursor:pointer;white-space:nowrap;transition:.15s;font-family:inherit;
}
.btn:hover{border-color:#cfd5dd;background:#fafbfc}
.btn.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
.btn.primary:hover{background:#000}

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
.chip.board.on{background:var(--gh);border-color:var(--gh)}
.count{margin-left:auto;font-size:12.5px;color:var(--muted)}
.tagchip{border-radius:8px;font-size:12.5px;padding:4px 9px}
.langchip{display:inline-flex;align-items:center;gap:6px}
.rowlabel{font-size:12px;color:var(--muted);margin-right:4px;white-space:nowrap;align-self:center}

main{padding-bottom:60px}
section{margin-top:26px}
.sec-head{display:flex;align-items:baseline;gap:10px;margin-bottom:12px}
.sec-head h2{font-size:15.5px;margin:0;font-weight:700;letter-spacing:-.1px}
.sec-head .hint{font-size:12.5px;color:var(--muted)}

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
.t .owner{color:var(--muted);font-weight:500}
.t .repo{color:var(--ink)}
.t:hover .repo{color:var(--accent);text-decoration:underline}

.meta{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-top:5px;font-size:12.2px;color:var(--muted)}
.meta .dot{opacity:.35}
.langdot{width:9px;height:9px;border-radius:50%;display:inline-block;vertical-align:-1px;margin-right:4px}
.star{display:inline-flex;align-items:center;gap:3px;color:var(--ink2);font-variant-numeric:tabular-nums;font-weight:600}
.up{color:var(--hi);font-weight:600;font-variant-numeric:tabular-nums}
.lic{background:var(--lo-bg);color:var(--lo);border-radius:5px;padding:1px 6px;font-size:11.5px}
.fresh{background:var(--gh-bg);color:var(--gh);border-radius:5px;padding:1px 6px;font-size:11.5px;font-weight:600}
.tg{background:var(--accent-bg);color:#1e40af;border-radius:6px;padding:1.5px 6px;font-size:11.5px}
.hit{background:var(--mark);color:#6b4d00;border-radius:6px;padding:1.5px 6px;font-size:11.5px;font-weight:600}
.flag{background:#fdecea;color:#a8201a;border:1px solid #f2c2bd;border-radius:6px;padding:1px 6px;font-size:11.5px;font-weight:600}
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
.kv .rs{color:var(--gh);font-weight:600}
.kv .warn{color:var(--mid)}
.abs{margin:9px 0 0;font-size:12.8px;color:var(--muted);line-height:1.72;
  padding-top:9px;border-top:1px dashed var(--line);text-align:justify}
mark{background:var(--mark);color:inherit;border-radius:3px;padding:0 1px}
.empty{padding:50px 0;text-align:center;color:var(--muted);font-size:14px}

details.issues{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:14px 17px}
details.issues summary{cursor:pointer;font-weight:600;font-size:14px;list-style:none}
details.issues summary::-webkit-details-marker{display:none}
details.issues summary::before{content:"▸ ";font-size:11px;color:var(--muted)}
details.issues[open] summary::before{content:"▾ "}
table{width:100%;border-collapse:collapse;margin-top:12px;font-size:13.2px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line2)}
th{color:var(--muted);font-weight:600;font-size:12.2px}
td.num{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink2)}
td.q{color:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.8px}
tr:last-child td{border-bottom:none}

.langbars{display:flex;flex-direction:column;gap:8px;margin-top:14px}
.lb{display:grid;grid-template-columns:110px 1fr 40px;gap:10px;align-items:center;font-size:12.8px}
.lb .bar{height:8px;border-radius:5px;background:var(--line2);overflow:hidden}
.lb .fill{height:100%;border-radius:5px}
.lb .num{text-align:right;color:var(--muted);font-variant-numeric:tabular-nums}

.modal{position:fixed;inset:0;background:rgba(16,24,40,.42);display:flex;align-items:center;justify-content:center;z-index:60;padding:20px}
.modal.hidden{display:none}
.dialog{background:var(--panel);border-radius:16px;max-width:520px;width:100%;padding:22px 24px;
  box-shadow:0 20px 50px rgba(16,24,40,.2);max-height:86vh;overflow:auto}
.dialog h3{margin:0 0 4px;font-size:16px}
.dialog p.desc{margin:0 0 14px;font-size:13px;color:var(--muted);line-height:1.65}
.dialog textarea{width:100%;min-height:110px;padding:11px 12px;border:1px solid var(--line);
  border-radius:10px;font-family:inherit;font-size:13.5px;line-height:1.7;resize:vertical;outline:none;color:var(--ink)}
.dialog textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-bg)}
.dialog .presets{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0}
.dialog .acts{display:flex;gap:9px;justify-content:flex-end;margin-top:16px}

.random-modal{position:fixed;inset:0;background:rgba(16,24,40,.55);display:flex;align-items:center;
  justify-content:center;z-index:75;padding:24px;animation:fadein .16s ease}
.random-modal.hidden{display:none}
@keyframes fadein{from{opacity:0}to{opacity:1}}
@keyframes cardin{from{opacity:0;transform:translateY(8px) scale(.99)}to{opacity:1;transform:none}}
.rdialog{background:var(--panel);border-radius:18px;width:100%;max-width:780px;max-height:88vh;overflow:auto;
  padding:24px 28px 16px;position:relative;box-shadow:0 24px 60px rgba(16,24,40,.28);cursor:pointer}
.rdialog.swap #randomBody{animation:cardin .18s ease}
.rclose{position:absolute;right:12px;top:10px;width:30px;height:30px;border:none;background:transparent;
  color:var(--muted);font-size:15px;cursor:pointer;border-radius:8px}
.rclose:hover{background:var(--lo-bg);color:var(--ink)}
.rhead{display:flex;gap:14px;align-items:flex-start;padding-right:26px}
.rscore{flex:0 0 auto;min-width:56px;height:56px;border-radius:13px;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:18px;font-variant-numeric:tabular-nums;letter-spacing:-.5px}
.rtitle{font-size:19px;font-weight:700;line-height:1.5;letter-spacing:-.2px;margin:0}
.rtitle .owner{color:var(--muted);font-weight:500}
.rmeta{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-top:8px;font-size:12.5px;color:var(--muted)}
.rone{font-size:15.5px;line-height:1.7;color:var(--ink2);margin:16px 0 0;padding:12px 14px;
  background:#fafbfc;border-left:3px solid var(--gh);border-radius:0 10px 10px 0}
.rkv{margin:14px 0 0;display:grid;grid-template-columns:58px 1fr;gap:8px 12px;font-size:14px}
.rkv dt{color:var(--muted);font-size:12.8px;padding-top:2px}
.rkv dd{margin:0;color:var(--ink2);line-height:1.7}
.rkv dd.rs{color:var(--gh);font-weight:600}
.rkv dd.warn{color:var(--mid)}
.rfoot{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:18px;
  padding-top:13px;border-top:1px solid var(--line2)}
.rhint{font-size:12px;color:var(--muted)}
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
  .card{padding:13px;gap:11px}
  .score{width:38px;height:38px;font-size:13.5px;border-radius:9px}
  .t{font-size:14.5px}
  .count{margin-left:0;width:100%}
  .kv dl{grid-template-columns:46px 1fr}
  .lb{grid-template-columns:80px 1fr 34px}
}

/* 外链提示条 */
.tip{position:fixed;left:50%;bottom:26px;transform:translate(-50%,14px);z-index:200;
  max-width:min(560px,calc(100vw - 32px));background:#15181c;color:#fff;
  font-size:13px;line-height:1.55;padding:10px 15px;border-radius:10px;
  box-shadow:0 8px 26px rgba(16,24,40,.22);opacity:0;pointer-events:none;
  transition:opacity .18s ease,transform .18s ease}
.tip.on{opacity:1;transform:translate(-50%,0)}
.tip b{color:#ffd66b;font-weight:600}
</style>
</head>
<body>

<div id="tip" class="tip" role="status" aria-live="polite"></div>

<header class="top">
  <div class="wrap">
    <div class="brand">
      <h1><span class="ghico">◉</span> __PAGETITLE__</h1>
      <div class="sub">__SUBTITLE__</div>
    </div>
    <div class="spacer"></div>
    <div class="searchbox">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
        <circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>
      </svg>
      <input id="q" type="search" placeholder="搜索仓库 / 一句话 / 标签（按 / 聚焦）" autocomplete="off">
    </div>
    <button class="btn" id="btnRandom">🎲 随机漫游</button>
    <button class="btn" id="btnPref">兴趣设置</button>
  </div>
</header>

<div class="toolbar wrap">
  <div class="row" id="boardChips"></div>
  <div class="row" id="langChips"></div>
  <div class="row" id="tagChips"></div>
  <div class="row controls">
    <label>星数 ≥ <select id="minStar">
      <option value="0">全部</option>
      <option value="1000">1k</option>
      <option value="5000">5k</option>
      <option value="20000">20k</option>
      <option value="50000">50k</option>
    </select></label>
    <label>排序 <select id="sort">
      <option value="score">关注度优先</option>
      <option value="growth">星数增长优先</option>
      <option value="stars">总星数优先</option>
      <option value="match">兴趣匹配优先</option>
      <option value="fresh">最新创建优先</option>
    </select></label>
    <label><input type="checkbox" id="onlyInterest"> 只看命中兴趣</label>
    <span class="count" id="count"></span>
  </div>
</div>

<main class="wrap">
  <section>
    <div class="sec-head">
      <h2>本期入库</h2>
      <span class="hint" id="listHint"></span>
    </div>
    <div class="cards" id="list"></div>
    <div class="empty" id="empty" style="display:none">没有符合条件的仓库，试着放宽筛选条件。</div>
  </section>

  <section>
    <details class="issues" open>
      <summary>语言分布（本期入库）</summary>
      <div class="langbars" id="langBars"></div>
    </details>
    <details class="issues" style="margin-top:10px">
      <summary>榜单口径与抓取情况</summary>
      <table id="boardTable"></table>
    </details>
    <details class="issues" id="repeatBox" style="margin-top:10px;display:none">
      <summary id="repeatSummary"></summary>
      <table id="repeatTable"></table>
    </details>
  </section>
</main>

<footer>
  <div class="wrap">
    __SOURCE__ ｜ 精读：__MODEL__ ｜ 生成时间：__GENERATED__<br>
    关注度为「方法新意 + 实用性 + 与关注方向贴合度」的综合判断，仅供筛选参考，请以仓库原文为准。
  </div>
</footer>

<div class="random-modal hidden" id="randomModal">
  <div class="rdialog" id="rDialog">
    <button class="rclose" id="rClose" title="关闭 (Esc)">✕</button>
    <div id="randomBody"></div>
    <div class="rfoot">
      <span class="rhint">← → 切换 · 点击卡片换一个 · Esc 关闭</span>
      <span><button class="rbtn primary" id="rNext">🎲 换一个</button></span>
    </div>
  </div>
</div>

<div class="modal hidden" id="prefModal">
  <div class="dialog">
    <h3>兴趣关键词</h3>
    <p class="desc">每行一个，或逗号分隔。命中的仓库会高亮关键词，并在「兴趣匹配优先」排序下置顶。仅保存在本机浏览器，不上传。</p>
    <textarea id="prefText" placeholder="例如：&#10;AI Agent&#10;RAG&#10;Rust&#10;推理加速"></textarea>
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
const LS_KEY = 'gh_digest_interests_v1';

const LANG_COLOR = {
  "Rust":"#dea584","TypeScript":"#3178c6","Python":"#3572A5","C++":"#f34b7d",
  "JavaScript":"#f1e05a","Go":"#00ADD8","Java":"#b07219","C":"#555555",
  "C#":"#178600","Swift":"#F05138","Kotlin":"#A97BFF","Ruby":"#701516",
  "PHP":"#4F5D95","Zig":"#ec915c","Shell":"#89e051","HTML":"#e34c26",
  "Vue":"#41b883","Dart":"#00B4AB","Lua":"#000080","Scala":"#c22d40","—":"#98a2b3"
};

const state = {board:'all', lang:'all', tags:[], minStar:0, sort:'score', q:'', onlyInterest:false};
let interests = loadInterests();

function loadInterests(){try{const r=localStorage.getItem(LS_KEY);if(r)return JSON.parse(r);}catch(e){}return [];}
function saveInterests(l){interests=l.filter(Boolean);try{localStorage.setItem(LS_KEY,JSON.stringify(interests));}catch(e){}}
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function highlight(t){
  let o=esc(t);
  if(!interests.length)return o;
  const kw=interests.slice().sort((a,b)=>b.length-a.length);
  for(const k of kw){ if(!k) continue;
    const s=esc(k).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    o=o.replace(new RegExp(s,'gi'),m=>'<mark>'+m+'</mark>');
  }
  return o;
}
function haystack(p){
  return (p.full_name+' '+(p.one||'')+' '+(p.problem||'')+' '+(p.how||'')+' '+(p.use||'')+' '+(p.watch||'')+' '+(p.desc||'')+' '+(p.tags||[]).join(' ')).toLowerCase();
}
function hitCount(p){
  if(!interests.length)return 0;
  const hay=haystack(p);
  let n=0;
  for(const k of interests){ if(k && hay.includes(k.toLowerCase())) n++; }
  return n;
}
function scoreClass(s){return s>=8?'s-hi':(s>=7?'s-mid':'s-lo');}
function fmt(n){return n>=1000?(n/1000).toFixed(1).replace('.0','')+'k':String(n);}
function langDot(l){return `<span class="langdot" style="background:${LANG_COLOR[l]||'#98a2b3'}"></span>`;}
function growthBadge(p){ return (p.growth && p.growth>0) ? `<span class="up">+${fmt(p.growth)} ⭐</span>` : ''; }
function freshBadge(p){
  if(p.returning) return '<span class="fresh">星数再涨 · 回归</span>';
  if(p.fresh_days!==undefined && p.fresh_days<=7) return `<span class="fresh">${p.fresh_days<=1?'1 天':p.fresh_days+' 天'}新仓</span>`;
  return '';
}

function cardHTML(p){
  const tags=(p.tags||[]).map(t=>`<span class="tg">${esc(t)}</span>`).join('');
  const [owner,repo]=(p.full_name||'').split('/');
  const hit=(p._hits||0)?`<span class="hit">★ 兴趣命中 ${p._hits}</span>`:'';
  const FLAG={nsfw:'谨慎 · 受限内容',spam:'谨慎 · 营销引流'};
  const flag=p.flag?`<span class="flag" title="${esc(p.flag_word||'')}">${FLAG[p.flag]||'谨慎'}</span>`:'';
  const lic=(p.lic&&p.lic!=='—')?`<span class="lic">${esc(p.lic)}</span>`:'';
  const pushed=p.pushed_rel?`<span class="dot">·</span><span>更新于 ${esc(p.pushed_rel)}</span>`:'';
  return `
  <article class="card">
    <div class="score ${scoreClass(p.score||0)}">${p.score?p.score.toFixed(1):'—'}</div>
    <div class="body">
      <a class="t" href="${esc(p.url)}" target="_blank" rel="noopener">
        <span class="owner">${esc(owner)}/</span><span class="repo">${highlight(repo||'')}</span>
      </a>
      <div class="meta">
        <span class="star">★ ${(p.stars||0).toLocaleString()}</span>${growthBadge(p)}
        <span class="dot">·</span><span>🍴 ${fmt(p.forks||0)}</span>
        <span class="dot">·</span><span>${langDot(p.lang)}${esc(p.lang)}</span>
        ${lic}${freshBadge(p)}${pushed}
        <span class="dot">·</span>${tags}${hit}${flag}
      </div>
      <p class="one">${highlight(p.one||'')}</p>
      <details class="more" open>
        <summary>精读</summary>
        <div class="kv"><dl>
          ${p.problem?`<dt>问题</dt><dd>${highlight(p.problem)}</dd>`:''}
          ${p.how?`<dt>做法</dt><dd>${highlight(p.how)}</dd>`:''}
          ${p.use?`<dt>上手</dt><dd class="rs">${highlight(p.use)}</dd>`:''}
          ${p.watch?`<dt>坑</dt><dd class="warn">${highlight(p.watch)}</dd>`:''}
          <dt>理由</dt><dd>${highlight(p.reason||'—')}</dd>
        </dl></div>
        ${p.desc?`<p class="abs">官方简介：${highlight(p.desc)}</p>`:''}
      </details>
    </div>
  </article>`;
}

function currentList(){
  let arr=PAPERS.filter(p=>{
    if(state.board!=='all'&&!(p.board||[]).includes(state.board))return false;
    if(state.lang!=='all'&&p.lang!==state.lang)return false;
    if(state.tags.length&&!state.tags.every(t=>(p.tags||[]).includes(t)))return false;
    if((p.stars||0)<state.minStar)return false;
    if(state.onlyInterest&&!p._hits)return false;
    if(state.q&&!haystack(p).includes(state.q.toLowerCase()))return false;
    return true;
  });
  arr.sort((a,b)=>{
    if(state.sort==='growth')return (b.growth||0)-(a.growth||0);
    if(state.sort==='stars')return (b.stars||0)-(a.stars||0);
    if(state.sort==='fresh')return (a.fresh_days||999)-(b.fresh_days||999);
    if(state.sort==='match')return (b._hits-a._hits)||(b.score||0)-(a.score||0);
    return (b.score||0)-(a.score||0)||(b.growth||0)-(a.growth||0);
  });
  return arr;
}
function isFiltered(){return state.board!=='all'||state.lang!=='all'||state.tags.length>0||state.minStar>0||state.q!==''||state.onlyInterest;}
function describeFilters(){
  const p=[];
  if(state.board!=='all'){const b=DATA.boards.find(x=>x.id===state.board);p.push(b?b.name:state.board);}
  if(state.lang!=='all')p.push(state.lang);
  if(state.tags.length)p.push(state.tags.map(t=>'#'+t).join(' + '));
  if(state.minStar>0)p.push('星数≥'+fmt(state.minStar));
  if(state.q)p.push('“'+state.q+'”');
  if(state.onlyInterest)p.push('命中兴趣');
  return p.join(' · ');
}

let rBag=[], rCur=-1;
function render(){
  PAPERS.forEach(p=>{p._hits=hitCount(p);});
  rBag=[];
  const arr=currentList();
  document.getElementById('list').innerHTML=arr.map(cardHTML).join('');
  const emptyEl=document.getElementById('empty');
  emptyEl.style.display=arr.length?'none':'block';
  if(!arr.length){
    emptyEl.textContent=(PAPERS.length===0&&(DATA.repeats||[]).length)
      ? `本期无新增仓库：抓取的 ${DATA.fetched_total||0} 个均为往期已推送，见下方「往期已推送」。`
      : '没有符合条件的仓库，试着放宽筛选条件。';
  }
  document.getElementById('count').textContent=`显示 ${arr.length} / ${PAPERS.length} 个`;
  let hint='按关注度排序';
  if(isFiltered()) hint='已筛选 · '+describeFilters();
  else{ const b=DATA.boards.find(x=>x.id===state.board)||DATA.boards[0]; if(b) hint=b.desc; }
  document.getElementById('listHint').textContent=hint;
}

function buildChips(){
  const bc={};
  PAPERS.forEach(p=>(p.board||[]).forEach(b=>bc[b]=(bc[b]||0)+1));
  document.getElementById('boardChips').innerHTML=
    `<span class="rowlabel">榜单</span>`+
    `<span class="chip board${state.board==='all'?' on':''}" data-b="all">全部<span class="n">${PAPERS.length}</span></span>`+
    DATA.boards.map(b=>`<span class="chip board${state.board===b.id?' on':''}" data-b="${b.id}">${b.name}<span class="n">${bc[b.id]||0}</span></span>`).join('');

  const lc={};
  PAPERS.forEach(p=>lc[p.lang]=(lc[p.lang]||0)+1);
  const langs=Object.keys(lc).sort((a,b)=>lc[b]-lc[a]);
  document.getElementById('langChips').innerHTML=
    `<span class="rowlabel">语言</span>`+
    `<span class="chip${state.lang==='all'?' on':''}" data-l="all">全部</span>`+
    langs.map(l=>`<span class="chip langchip${state.lang===l?' on':''}" data-l="${esc(l)}">${l==='—'?'':langDot(l)}${esc(l)}<span class="n">${lc[l]}</span></span>`).join('');

  const tc={};
  PAPERS.forEach(p=>(p.tags||[]).forEach(t=>tc[t]=(tc[t]||0)+1));
  const tags=Object.keys(tc).sort((a,b)=>tc[b]-tc[a]).slice(0,20);
  document.getElementById('tagChips').innerHTML=
    `<span class="rowlabel">标签（可多选，同时满足）</span>`+
    `<span class="chip tagchip${state.tags.length===0?' on':''}" data-t="all">全部</span>`+
    tags.map(t=>`<span class="chip tagchip${state.tags.includes(t)?' on':''}" data-t="${esc(t)}">${esc(t)}<span class="n">${tc[t]}</span></span>`).join('');
}

document.addEventListener('click',e=>{
  const c=e.target.closest('.chip[data-b],.chip[data-l],.chip[data-t]');
  if(!c)return;
  if(c.dataset.b!==undefined)state.board=c.dataset.b;
  if(c.dataset.l!==undefined)state.lang=c.dataset.l;
  if(c.dataset.t!==undefined){
    const t=c.dataset.t;
    if(t==='all')state.tags=[];
    else{const i=state.tags.indexOf(t);i>=0?state.tags.splice(i,1):state.tags.push(t);}
  }
  buildChips();render();
});
document.getElementById('q').addEventListener('input',e=>{state.q=e.target.value.trim();render();});
document.getElementById('minStar').addEventListener('change',e=>{state.minStar=parseInt(e.target.value,10);render();});
document.getElementById('sort').addEventListener('change',e=>{state.sort=e.target.value;render();});
document.getElementById('onlyInterest').addEventListener('change',e=>{state.onlyInterest=e.target.checked;render();});

/* 兴趣设置 */
const PRESETS=(DATA.interests&&DATA.interests.length)?DATA.interests
  :['AI Agent','LLM','RAG','推理加速','Rust','Python','多模态','CLI 工具','3D 图形','数据库'];
const modal=document.getElementById('prefModal'), prefText=document.getElementById('prefText');
document.getElementById('presets').innerHTML=PRESETS.map(p=>`<span class="chip tagchip" data-p="${esc(p)}">+ ${esc(p)}</span>`).join('');
document.getElementById('presets').addEventListener('click',e=>{
  const c=e.target.closest('[data-p]');if(!c)return;
  const cur=prefText.value.split(/[\n,，;；]/).map(s=>s.trim()).filter(Boolean);
  if(!cur.includes(c.dataset.p))cur.push(c.dataset.p);
  prefText.value=cur.join('\n');
});
document.getElementById('btnPref').addEventListener('click',()=>{
  prefText.value=interests.join('\n');modal.classList.remove('hidden');prefText.focus();
});
document.getElementById('btnClear').addEventListener('click',()=>{prefText.value='';});
document.getElementById('btnSave').addEventListener('click',()=>{
  saveInterests(prefText.value.split(/[\n,，;；]/).map(s=>s.trim()).filter(Boolean));
  modal.classList.add('hidden');render();
});
modal.addEventListener('click',e=>{if(e.target===modal)modal.classList.add('hidden');});

/* 随机漫游 */
const rModal=document.getElementById('randomModal'), rDialog=document.getElementById('rDialog');
function randomPool(){const l=currentList();return (l&&l.length)?l:PAPERS;}
function drawRandom(){
  const pool=randomPool();if(!pool.length)return null;
  if(!rBag.length){
    rBag=pool.map(p=>p._id);
    for(let i=rBag.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[rBag[i],rBag[j]]=[rBag[j],rBag[i]];}
    if(rBag.length>1&&rBag[rBag.length-1]===rCur){const t=rBag[rBag.length-1];rBag[rBag.length-1]=rBag[rBag.length-2];rBag[rBag.length-2]=t;}
  }
  let id=rBag.pop();
  if(id===rCur&&rBag.length)id=rBag.pop();
  const p=PAPERS[id]||pool[Math.floor(Math.random()*pool.length)];
  rCur=p._id;return p;
}
function randomCardHTML(p){
  const tags=(p.tags||[]).map(t=>`<span class="tg">${esc(t)}</span>`).join('');
  const [owner,repo]=(p.full_name||'').split('/');
  const rows=[];
  if(p.problem)rows.push(`<dt>问题</dt><dd>${highlight(p.problem)}</dd>`);
  if(p.how)rows.push(`<dt>做法</dt><dd>${highlight(p.how)}</dd>`);
  if(p.use)rows.push(`<dt>上手</dt><dd class="rs">${highlight(p.use)}</dd>`);
  if(p.watch)rows.push(`<dt>坑</dt><dd class="warn">${highlight(p.watch)}</dd>`);
  rows.push(`<dt>理由</dt><dd>${highlight(p.reason||'—')}</dd>`);
  const lic=(p.lic&&p.lic!=='—')?`<span class="lic">${esc(p.lic)}</span>`:'';
  return `
  <div class="rhead">
    <div class="rscore ${scoreClass(p.score||0)}">${p.score?p.score.toFixed(1):'—'}</div>
    <div style="flex:1;min-width:0">
      <a class="rtitle" href="${esc(p.url)}" target="_blank" rel="noopener"><span class="owner">${esc(owner)}/</span>${highlight(repo||'')}</a>
      <div class="rmeta">
        <span class="star">★ ${(p.stars||0).toLocaleString()}</span>${growthBadge(p)}
        <span class="dot">·</span><span>${langDot(p.lang)}${esc(p.lang)}</span>
        ${lic}${freshBadge(p)}
        <span class="dot">·</span>${tags}
      </div>
    </div>
  </div>
  <p class="rone">${highlight(p.one||'')}</p>
  <dl class="rkv">${rows.join('')}</dl>
  ${p.desc?`<p class="abs">官方简介：${highlight(p.desc)}</p>`:''}
  <div style="margin-top:12px"><a class="rlink" href="${esc(p.url)}" target="_blank" rel="noopener">在 GitHub 打开 ↗</a></div>`;
}
function renderRandom(p){
  document.getElementById('randomBody').innerHTML=randomCardHTML(p);
  rDialog.classList.remove('swap');void rDialog.offsetWidth;rDialog.classList.add('swap');
}
function openRandom(){const p=drawRandom();if(!p)return;renderRandom(p);rModal.classList.remove('hidden');}
function nextRandom(){if(rModal.classList.contains('hidden'))return;const p=drawRandom();if(p)renderRandom(p);}
function closeRandom(){rModal.classList.add('hidden');}
document.getElementById('btnRandom').addEventListener('click',openRandom);
document.getElementById('rClose').addEventListener('click',e=>{e.stopPropagation();closeRandom();});
document.getElementById('rNext').addEventListener('click',e=>{e.stopPropagation();nextRandom();});
rDialog.addEventListener('click',e=>{if(e.target.closest('a,button,summary,details'))return;nextRandom();});
rModal.addEventListener('click',e=>{if(e.target===rModal)closeRandom();});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){modal.classList.add('hidden');closeRandom();}
  if(e.key==='/'&&rModal.classList.contains('hidden')&&['INPUT','TEXTAREA'].indexOf(document.activeElement.tagName)<0){
    e.preventDefault();document.getElementById('q').focus();
  }
  if(!rModal.classList.contains('hidden')&&['ArrowRight','ArrowLeft',' '].indexOf(e.key)>=0){e.preventDefault();nextRandom();}
});

/* 语言分布 */
(function(){
  const c={};PAPERS.forEach(p=>c[p.lang]=(c[p.lang]||0)+1);
  const arr=Object.keys(c).sort((a,b)=>c[b]-c[a]).slice(0,12);
  if(!arr.length){document.getElementById('langBars').innerHTML='<span style="font-size:13px;color:var(--muted)">本期无数据</span>';return;}
  const max=Math.max.apply(null,arr.map(l=>c[l]));
  document.getElementById('langBars').innerHTML=arr.map(l=>
    `<div class="lb"><span>${langDot(l)}${esc(l)}</span>
      <span class="bar"><span class="fill" style="width:${Math.round(c[l]/max*100)}%;background:${LANG_COLOR[l]||'#98a2b3'}"></span></span>
      <span class="num">${c[l]}</span></div>`).join('');
})();

/* 榜单口径表 */
(function(){
  const meta=DATA.board_meta||{};
  const rows=DATA.boards.map(b=>{
    const m=meta[b.id]||{};
    const st=m.failed?('抓取失败：'+esc(m.failed)):(m.count||0)+' 个';
    return `<tr><td>${b.name}</td><td class="num">${(m.count||0)}</td><td class="q">${esc(m.query||'')}</td><td>${st}</td></tr>`;
  }).join('');
  document.getElementById('boardTable').innerHTML=
    `<thead><tr><th>榜单</th><th style="text-align:right">去重后候选</th><th>查询口径</th><th>状态</th></tr></thead><tbody>${rows}</tbody>`;
})();

/* 往期已推送 */
(function(){
  const reps=(DATA.repeats||[]).slice().sort((a,b)=>(a.first_seen||'').localeCompare(b.first_seen||''));
  if(!reps.length)return;
  document.getElementById('repeatBox').style.display='';
  if((DATA.papers||[]).length===0){document.getElementById('repeatBox').open=true;}
  document.getElementById('repeatSummary').textContent='往期已推送、本期跳过（'+reps.length+' 个）';
  const rows=reps.map(r=>{
    const name=r.url?`<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.full_name)}</a>`:esc(r.full_name);
    return `<tr><td>${name}</td><td class="num">${(r.stars||0).toLocaleString()}</td><td class="num">${esc(r.first_seen||'—')}</td></tr>`;
  }).join('');
  document.getElementById('repeatTable').innerHTML=
    `<thead><tr><th>仓库</th><th style="text-align:right">星数</th><th style="text-align:right">首次推送</th></tr></thead><tbody>${rows}</tbody>`;
})();

buildChips();
render();

/* ---- 外链统一处理 ----
   iframe 预览面板（沙箱未开 allow-popups）会拦下 target=_blank，点击就只剩“复制链接”。
   这里自己接管：能开新标签就直接开；开不了才降级为复制，并说明原因。 */
(function(){
  const tipEl=document.getElementById('tip');
  let tipTimer=null;
  function tip(html){
    tipEl.innerHTML=html;
    tipEl.classList.add('on');
    clearTimeout(tipTimer);
    tipTimer=setTimeout(()=>tipEl.classList.remove('on'),3600);
  }
  function legacyCopy(text){
    const ta=document.createElement('textarea');
    ta.value=text;
    ta.setAttribute('readonly','');
    ta.style.cssText='position:fixed;top:-1000px;left:-1000px;opacity:0';
    document.body.appendChild(ta);
    ta.select();
    let ok=false;
    try{ok=document.execCommand('copy');}catch(e){ok=false;}
    ta.remove();
    return ok;
  }
  function copy(text){
    if(navigator.clipboard&&navigator.clipboard.writeText){
      return navigator.clipboard.writeText(text).then(()=>true,()=>legacyCopy(text));
    }
    return Promise.resolve(legacyCopy(text));
  }
  function openExternal(url){
    let win=null;
    try{win=window.open(url,'_blank','noopener,noreferrer');}catch(e){win=null;}
    if(win&&!win.closed)return;                       // 正常开新标签，结束
    copy(url).then(ok=>{
      tip(ok
        ? '当前预览面板禁止打开新标签页，链接已<b>复制</b>。<br>粘贴到浏览器地址栏即可打开；用浏览器直接打开本页也能正常跳转。'
        : '当前预览面板禁止打开新标签页，也无法写入剪贴板。<br>请用浏览器打开本页，或手动访问：<b>'+url.replace(/&/g,'&amp;').replace(/</g,'&lt;')+'</b>');
    });
  }
  document.addEventListener('click',function(e){
    const a=e.target.closest('a[href]');
    if(!a)return;
    const href=a.getAttribute('href')||'';
    if(!/^https?:\/\//i.test(href))return;           // 站内锚点不管
    if(e.defaultPrevented||e.button!==0)return;
    if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;  // 用户想用浏览器原生行为，放行
    e.preventDefault();
    openExternal(href);
  },true);
})();
</script>
</body>
</html>
"""


def render_html(digest, out_path):
    total = len(digest["papers"])
    scores = [p.get("score", 0) for p in digest["papers"] if p.get("score")]
    top = f"{max(scores):.1f}" if scores else "—"
    repeats = digest.get("repeat_skipped") or 0
    skip_txt = f" · 略过往期 <b>{repeats}</b> 个" if repeats else ""
    flagged = sum(1 for p in digest["papers"] if p.get("flag"))
    flag_txt = f" · 标注可疑 <b>{flagged}</b> 个" if flagged else ""
    subtitle = (f"{digest['date']} · 本期 <b>{total}</b> 个{skip_txt}{flag_txt} · "
                f"{len(digest.get('boards') or [])} 个榜单 · 最高 <b>{top}</b> 分")
    payload = {k: digest.get(k) for k in
               ("date", "boards", "board_meta", "papers", "repeats",
                "fetched_total", "interests")}
    # "</" 会提前闭合 <script>，必须转义；顺便兜住 U+2028/2029
    data_json = (json.dumps(payload, ensure_ascii=False)
                 .replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    html = (TEMPLATE
            .replace("__TITLE__", f"{digest.get('page_title', 'GitHub 每日热门')} · {digest['date']}")
            .replace("__PAGETITLE__", digest.get("page_title", "GitHub 每日热门"))
            .replace("__SOURCE__", digest.get("source_note", "数据来源：GitHub 官方 Search API"))
            .replace("__SUBTITLE__", subtitle)
            .replace("__MODEL__", digest.get("model", ""))
            .replace("__GENERATED__", digest.get("generated_at", ""))
            .replace("__DATA__", data_json))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path


if __name__ == "__main__":
    date = sys.argv[1] if len(sys.argv) > 1 else ""
    if not date:
        from datetime import datetime
        date = datetime.now().strftime("%Y-%m-%d")
    cwd = os.getcwd()
    path = os.path.join(cwd, "data", date, "digest.json")
    with open(path, encoding="utf-8") as f:
        digest = json.load(f)
    out = render_html(digest, os.path.join(cwd, f"GitHub热门速览_{date}.html"))
    print("OK", out)
