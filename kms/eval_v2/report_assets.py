"""Shared CSS/JS/page shell for the three EVAL2 report pages. Owner: Engineer_1 (t4y).

Tone follows docs/architecture.html (Pretendard stack, #14213D ink, #EEF1F5 paper). Colour meaning is fixed across pages:
blue = pass/ahead, red = dropped/failed/behind, amber = pending/uncalibrated/needs a human.
"""
from __future__ import annotations

from html import escape

PAGES = [
    ("dataset_pipeline.html", "데이터셋 구성"),
    ("eval_pipeline.html", "평가 파이프라인"),
    ("results.html", "결과 비교"),
]

CSS = r"""
:root{
  --paper:#EEF1F5;--sheet:#FFFFFF;--ink:#14213D;--ink-2:#4A5672;--rule:#CBD3DF;--faint:#8A94A6;
  --red:#D7263D;--blue:#1F5FBF;--amber:#C98A00;--amber-ink:#7A5400;
  --red-t:#FBE8EB;--blue-t:#E4ECF8;--amber-t:#F7EDD2;--wash:#F6F8FB;
  --font:"Pretendard Variable",Pretendard,-apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;
  --src:ui-monospace,"SF Mono",Menlo,monospace;
  --fs-s:.875rem;--fs-b:1rem;--fs-m:1.125rem;--fs-l:1.5rem;--fs-xl:clamp(2rem,4.2vw,3rem);
  --r:6px;--gap:clamp(1.25rem,3vw,2.25rem);
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:400 var(--fs-b)/1.65 var(--font);font-variant-numeric:tabular-nums}
a{color:var(--blue);text-underline-offset:3px}
a:focus-visible,button:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--blue);outline-offset:2px;border-radius:3px}
h1,h2,h3{margin:0;line-height:1.2;letter-spacing:-.02em;font-weight:750;word-break:keep-all}
h1{font-size:var(--fs-xl);max-width:20ch;font-weight:800;letter-spacing:-.03em}
h2{font-size:var(--fs-l);margin-bottom:.35rem}
h3{font-size:var(--fs-m);margin-bottom:.25rem}
p{margin:0 0 .75rem;max-width:68ch}
.wrap{max-width:1160px;margin:0 auto;padding:0 clamp(1rem,4vw,2rem)}
.bar{border-bottom:1px solid var(--rule);background:var(--paper);position:sticky;top:0;z-index:5}
.bar .wrap{display:flex;gap:1.5rem;align-items:baseline;flex-wrap:wrap;padding-top:.7rem;padding-bottom:.7rem}
.bar b{font-weight:800;letter-spacing:-.02em;margin-right:auto}
.bar a{color:var(--ink-2);text-decoration:none;padding:.15rem 0;border-bottom:2px solid transparent}
.bar a:hover{color:var(--ink)}
.bar a[aria-current=page]{color:var(--ink);font-weight:650;border-bottom-color:var(--ink)}
.demo{background:var(--amber-t);color:var(--amber-ink);font-size:var(--fs-s);border-bottom:1px solid #E5D3A0}
.demo .wrap{padding-top:.5rem;padding-bottom:.5rem}
.uncal{display:inline-block;background:var(--amber-t);color:var(--amber-ink);border:1px solid #E5D3A0;border-radius:4px;padding:0 .45rem;font-size:var(--fs-s);font-weight:650}
header.top{padding:clamp(2rem,6vw,3.5rem) 0 1.25rem}
header.top .lead{font-size:var(--fs-m);color:var(--ink-2);margin-top:1rem;max-width:60ch}
section{padding:var(--gap) 0;border-top:1px solid var(--rule)}
section.first{border-top:0;padding-top:.5rem}
.sub{color:var(--ink-2);max-width:64ch}
.muted{color:var(--ink-2)}
.sheet{background:var(--sheet);border:1px solid var(--rule);border-radius:var(--r)}
.pad{padding:1.1rem 1.25rem}
.two{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:var(--gap);align-items:start}
.two.even{grid-template-columns:1fr 1fr}
@media(max-width:860px){.two,.two.even{grid-template-columns:minmax(0,1fr)}}
.src{font:400 .8125rem/1.7 var(--src);white-space:pre-wrap;overflow-wrap:anywhere;word-break:normal;margin:0;padding:1rem 1.25rem;color:#26324f}
mark{background:var(--amber-t);color:inherit;box-shadow:inset 0 -2px 0 var(--amber);padding:0 1px;border-radius:2px}
mark[data-s="s2"]{background:var(--blue-t);box-shadow:inset 0 -2px 0 var(--blue)}
mark[data-s="s3"]{background:var(--red-t);box-shadow:inset 0 -2px 0 var(--red)}
.cap{font-size:var(--fs-s);color:var(--ink-2);padding:.55rem 1.25rem;border-top:1px solid var(--rule);background:var(--wash);border-radius:0 0 var(--r) var(--r)}
.q{font-size:var(--fs-l);font-weight:700;line-height:1.4;letter-spacing:-.015em;margin:0 0 1rem;max-width:30ch}
dl.kv{display:grid;grid-template-columns:7.5rem 1fr;gap:.35rem 1rem;margin:0}
dl.kv dt{color:var(--ink-2);font-size:var(--fs-s);padding-top:.1rem}
dl.kv dd{margin:0}
.chip{display:inline-block;border:1px solid var(--rule);border-radius:4px;padding:0 .45rem;font-size:var(--fs-s);background:var(--sheet);margin:0 .25rem .25rem 0}
.chip.ok{background:var(--blue-t);border-color:#B7CBEA;color:#143F80}
.chip.bad{background:var(--red-t);border-color:#F0B7C0;color:#8E1425}
.chip.wait{background:var(--amber-t);border-color:#E5D3A0;color:var(--amber-ink)}
.chip.off{color:var(--ink-2);background:transparent}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:.55rem .75rem;border-bottom:1px solid var(--rule);vertical-align:top;font-size:.9375rem}
th{font-weight:650;color:var(--ink-2);font-size:var(--fs-s);background:var(--wash)}
td.n,th.n{text-align:right}
.tablewrap{padding:.2rem .3rem;overflow-x:auto;background:var(--sheet);border:1px solid var(--rule);border-radius:var(--r)}
.tablewrap.sticky table{min-width:560px}
tr:last-child td{border-bottom:0}
/* rail (gates / layers): a real sequence */
.stepper{display:grid;grid-template-columns:minmax(14rem,19rem) minmax(0,1fr);gap:var(--gap);align-items:start}
@media(max-width:860px){.stepper{grid-template-columns:minmax(0,1fr)}}
.rail{list-style:none;margin:0;padding:0;position:relative}
.rail::before{content:"";position:absolute;left:1.05rem;top:1.2rem;bottom:1.2rem;width:2px;background:var(--rule)}
.rail li{position:relative}
.rail button{all:unset;box-sizing:border-box;display:grid;grid-template-columns:2.1rem 1fr;gap:.6rem;width:100%;padding:.55rem .6rem .55rem 0;cursor:pointer;border-radius:var(--r)}
.rail button:hover .t{text-decoration:underline;text-underline-offset:3px}
.rail button:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.node{width:2.1rem;height:2.1rem;border-radius:50%;background:var(--sheet);border:2px solid var(--ink);display:grid;place-items:center;font-weight:750;font-size:.8125rem;position:relative;z-index:1}
.node.ok{border-color:var(--blue);color:var(--blue)}
.node.bad{border-color:var(--red);color:var(--red)}
.node.wait{border-color:var(--amber);color:var(--amber-ink)}
.node.off{border-color:var(--rule);color:var(--ink-2)}
.rail [aria-selected=true] .node{background:var(--ink);border-color:var(--ink);color:#fff}
.rail .t{font-weight:650;display:block;line-height:1.35}
.rail .d{display:block;font-size:var(--fs-s);color:var(--ink-2);line-height:1.45}
.rail .item{display:grid;grid-template-columns:2.1rem 1fr;gap:.6rem;padding:.55rem 0 .9rem}
.rail .item .body{min-width:0}
.rail.layers::before{bottom:2.2rem}
.zerotick{position:absolute;top:-3px;bottom:-3px;left:50%;border-left:1px solid var(--ink-2)}
.meter.delta{height:12px;background:var(--sheet);border:1px solid var(--rule);border-radius:3px;margin:.2rem 0}
.meter.delta i{top:2px;height:6px}.meter.delta u{top:0;height:10px}
.pane{padding:1.1rem 1.35rem}
.pane h3{margin-bottom:.5rem}
.js .pane[hidden]{display:none}
.versus{display:grid;grid-template-columns:1fr 1fr;gap:1rem;align-items:start}
@media(max-width:640px){.versus{grid-template-columns:1fr}}
.versus>div{background:var(--wash);border:1px solid var(--rule);border-radius:var(--r);padding:.75rem .9rem}
.versus h4,.mini{margin:0 0 .35rem;font-size:var(--fs-s);font-weight:650;color:var(--ink-2)}
ul.plain{margin:0;padding:0;list-style:none}
ul.plain li{padding:.2rem 0}
.verdict{font-weight:700}
.verdict.ok{color:var(--blue)}.verdict.bad{color:var(--red)}.verdict.wait{color:var(--amber-ink)}
/* funnel + bars */
.rows{display:grid;gap:.55rem}
.row{display:grid;grid-template-columns:minmax(7rem,12rem) 1fr 5.5rem;gap:.9rem;align-items:center}
.row .lab{font-size:.9375rem}
.row .val{text-align:right;font-weight:650}
.track{height:14px;background:var(--sheet);border:1px solid var(--rule);border-radius:3px;position:relative;overflow:hidden}
.fill{position:absolute;left:0;top:0;bottom:0;background:var(--ink)}
.fill.blue{background:var(--blue)}.fill.red{background:var(--red)}.fill.amber{background:var(--amber)}
.mark20{position:absolute;top:-2px;bottom:-2px;width:0;border-left:2px dashed var(--red)}
.stack{display:flex;height:16px;border-radius:3px;overflow:hidden;border:1px solid var(--rule);background:var(--sheet)}
.stack i{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:.25rem 1rem;font-size:var(--fs-s);color:var(--ink-2);margin-top:.5rem}
.legend span::before{content:"";display:inline-block;width:.7rem;height:.7rem;border-radius:2px;background:var(--c,var(--ink));margin-right:.35rem;vertical-align:-1px}
/* accuracy cell: value + interval whisker on a 0..100 axis */
.acc{min-width:7.5rem}
.acc b{font-weight:700;display:block;line-height:1.2}
.acc small{color:var(--ink-2);font-size:.75rem}
.meter{position:relative;height:8px;margin:.3rem 0 .15rem;background:linear-gradient(var(--rule),var(--rule)) center/100% 1px no-repeat}
.meter i{position:absolute;top:1px;height:6px;background:#AFC3E4;border-radius:3px}
.meter u{position:absolute;top:-1px;width:3px;height:10px;background:var(--ink);transform:translateX(-1px);border-radius:1px}
.pos{color:var(--blue);font-weight:700}.neg{color:var(--red);font-weight:700}.zero{font-weight:700}
.seg{display:inline-flex;border:1px solid var(--ink);border-radius:var(--r);overflow:hidden}
.seg button{all:unset;cursor:pointer;padding:.3rem .9rem;font-size:var(--fs-s);font-weight:650}
.seg button[aria-pressed=true]{background:var(--ink);color:#fff}
.seg button:focus-visible{outline:2px solid var(--blue);outline-offset:-2px}
body:not(.js) .seg{display:none}
.js[data-regime=offline] .on-online,.js[data-regime=online] .on-offline{display:none}
.pick{display:flex;flex-wrap:wrap;gap:.4rem;margin:0 0 1.1rem}
.pick button{all:unset;cursor:pointer;border:1px solid var(--rule);background:var(--sheet);border-radius:var(--r);padding:.35rem .7rem;font-size:var(--fs-s);line-height:1.35}
.pick button[aria-selected=true]{border-color:var(--ink);background:var(--ink);color:#fff}
.pick button:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.waterfall{list-style:none;margin:0;padding:0;display:grid;gap:.35rem}
.waterfall li{display:grid;grid-template-columns:2.4rem 1fr auto;gap:.75rem;align-items:baseline;padding:.45rem .7rem;border:1px solid var(--rule);border-radius:var(--r);background:var(--sheet)}
.waterfall li b{font-weight:750}
.waterfall li.pass{color:var(--ink-2);background:var(--wash)}
.waterfall li.stop{border-color:var(--red);background:var(--red-t)}
.waterfall li.skip{color:var(--ink-2);border-style:dashed;background:transparent}
.waterfall li.stop b,.waterfall li.stop .st{color:#8E1425}
.st{font-size:var(--fs-s);font-weight:650}
.note{border:1px solid var(--rule);background:var(--sheet);border-radius:var(--r);padding:.9rem 1.1rem}
.note.warn{background:var(--amber-t);border-color:#E5D3A0}
.note h3{font-size:var(--fs-b)}
.cols3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--gap)}
.comp{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:var(--gap);align-items:start}
.comp .stackcol>*+*{margin-top:1.5rem}
.comp .stackcol .tablewrap table{min-width:0}
@media(max-width:860px){.comp{grid-template-columns:minmax(0,1fr)}}
th.n{white-space:nowrap}
@media(max-width:860px){.cols3{grid-template-columns:minmax(0,1fr)}}
footer{border-top:1px solid var(--rule);padding:1.5rem 0 3rem;color:var(--ink-2);font-size:var(--fs-s)}
footer p{max-width:none}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}

details.more>summary{cursor:pointer;color:var(--ink-2)}
details.more[open]>summary{margin-bottom:.4rem}
.quote{white-space:pre-line;overflow-wrap:anywhere}
.src-more{margin-bottom:1rem}
@media(max-width:860px){.two.qfirst>.pad{order:-1}}
footer code{overflow-wrap:anywhere}
.skiplink{position:absolute;left:-9999px;top:.5rem;background:var(--sheet);color:var(--ink);padding:.5rem 1rem;border:2px solid var(--blue);border-radius:var(--r);z-index:20}
.skiplink:focus{left:1rem}
main:focus{outline:none}
.tablewrap.flat table{min-width:0}
.tablewrap.sticky thead th:first-child,.tablewrap.sticky tbody th[scope=row]{position:sticky;left:0;z-index:1;background:var(--sheet);box-shadow:1px 0 0 var(--rule)}
.tablewrap.sticky thead th:first-child{background:var(--wash)}
.swipe{display:none;margin:.4rem 0 .5rem;font-size:var(--fs-s);color:var(--ink-2)}
.delta-row{grid-template-columns:7rem minmax(0,1fr) 11rem}
.delta-note{margin:0 0 .6rem 7rem}
.attr{display:grid;gap:.9rem}
.attr-row{display:grid;grid-template-columns:5rem minmax(0,1fr) 14rem;gap:.9rem;align-items:center}
.attr-list{list-style:none;margin:0;padding:0;font-size:var(--fs-s);color:var(--ink-2);display:flex;flex-wrap:wrap;gap:.1rem .9rem}
.attr-list b{color:var(--ink)}
.stack i{flex:0 0 var(--p)}
@media(max-width:640px){
  .swipe{display:block}
  .delta-row{grid-template-columns:minmax(0,1fr)}.delta-note{margin-left:0}
  .attr{display:flex;gap:1.1rem;overflow-x:auto;padding-bottom:.4rem}
  .attr-row{display:flex;flex-direction:column;align-items:flex-start;min-width:7.5rem;gap:.5rem}
  .stack{flex-direction:column;width:44px;height:160px}
  .attr-list{flex-direction:column}
  dl.kv{grid-template-columns:1fr}
}
@media(prefers-reduced-motion:no-preference){.pane{animation:swap .18s ease-out}@keyframes swap{from{opacity:.4}to{opacity:1}}}
@media print{.bar{position:static}.js .pane[hidden]{display:block}}
"""

JS = r"""
(function(){
  var d=document, root=d.documentElement; root.classList.add('js'); d.body.classList.add('js');
  function select(group, id){
    group.querySelectorAll('[role=tab]').forEach(function(t){
      var on=t.getAttribute('data-for')===id; t.setAttribute('aria-selected',on?'true':'false'); t.tabIndex=on?0:-1;});
    var scope=group.getAttribute('data-panes'); d.querySelectorAll('[data-pane-of="'+scope+'"]').forEach(function(p){p.hidden=p.id!==id;});
  }
  d.querySelectorAll('[data-tabs]').forEach(function(g){
    var tabs=[].slice.call(g.querySelectorAll('[role=tab]'));
    tabs.forEach(function(t,i){
      t.addEventListener('click',function(){select(g,t.getAttribute('data-for'));});
      t.addEventListener('keydown',function(e){
        var k=e.key, n=(k==='ArrowDown'||k==='ArrowRight')?1:(k==='ArrowUp'||k==='ArrowLeft')?-1:0; if(!n)return;
        e.preventDefault(); var x=tabs[(i+n+tabs.length)%tabs.length]; x.focus(); select(g,x.getAttribute('data-for'));});
    });
    select(g,(tabs.find(function(t){return t.getAttribute('aria-selected')==='true';})||tabs[0]).getAttribute('data-for'));
  });
  d.querySelectorAll('[data-regime-switch]').forEach(function(sw){
    var btns=sw.querySelectorAll('button');
    function set(r){root.setAttribute('data-regime',r);btns.forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-r')===r?'true':'false');});}
    btns.forEach(function(b){b.addEventListener('click',function(){set(b.getAttribute('data-r'));});});
    set('offline');
  });
})();
"""


def shell(*, title: str, current: str, body: str, demo: bool = False, foot: str = "") -> str:
    cur = ' aria-current="page"'
    nav = "".join(f'<a href="{h}"{cur if h == current else ""}>{escape(t)}</a>' for h, t in PAGES)
    banner = (
        '<div class="demo" role="note"><div class="wrap"><strong>예시 데이터입니다.</strong> '
        "out/eval2 산출물이 아직 없어 계약 형식의 가짜 값으로 그렸습니다. 이 화면의 수치는 인용하지 마세요.</div></div>"
        if demo else ""
    )
    return (
        "<!doctype html>\n<html lang=\"ko\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{escape(title)}</title><style>{CSS}</style></head><body>"
        '<a class="skiplink" href="#main">본문으로 건너뛰기</a>'
        f'<nav class="bar" aria-label="평가 보고서"><div class="wrap"><b>평가 데이터셋 v2</b>{nav}</div></nav>'
        f"{banner}<main id=\"main\" tabindex=\"-1\">{body}</main>"
        f'<footer><div class="wrap">{foot}</div></footer><script>{JS}</script></body></html>\n'
    )
