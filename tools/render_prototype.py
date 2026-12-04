"""把一天的简报渲染成「晨报」设计原型（单文件 HTML，零外部依赖）。

用法：python3 -I tools/render_prototype.py DB路径 输出.html [--date YYYY-MM-DD]
仓库里只提交用 fake 库生成的版本；真实数据生成的原型只给用户本人看。
"""
import html, json, sqlite3, sys, time
from datetime import datetime, timezone, timedelta

db, out = sys.argv[1], sys.argv[2]
day = sys.argv[sys.argv.index("--date") + 1] if "--date" in sys.argv else None
c = sqlite3.connect(db)
if not day:
    day = c.execute("select max(run_date) from brief_items").fetchone()[0]
rows = c.execute("""select b.id,b.source,b.card,b.score_detail,b.status,b.note,v.title,v.author_name,
  v.likes,v.collects,v.comments,v.shares,v.publish_ts from brief_items b join videos v on v.id=b.video_id
  where b.run_date=? order by b.rank""", (day,)).fetchall()

def esc(s): return html.escape(str(s or ""), quote=True)
def wan(n):
    n = n or 0
    return f"{n/10000:.1f}".rstrip("0").rstrip(".") + "万" if n >= 10000 else f"{n:,}"
def strip_beat(b):
    for p in ("开头：", "中段：", "结尾：", "开头:", "中段:", "结尾:"):
        if b.startswith(p): return b[len(p):]
    return b

items, saves = [], []
for r in rows:
    card = json.loads(r[2]) if r[2] else None
    sd = json.loads(r[3] or "{}")
    save = (r[9] or 0) / max(r[8] or 1, 1)
    saves.append(save)
    items.append(dict(id=r[0], source=("收藏" if r[1] == "favorite" else r[1].split(":", 1)[1]), card=card,
        viral=sd.get("viral_ratio"), unk=sd.get("followers_unknown"), age=sd.get("age_days") or 0,
        title=r[6], author=r[7], likes=r[8], collects=r[9], comments=r[10], shares=r[11], save=save))
smax = max(saves or [1]) or 1

def item_html(i, it):
    c = it["card"] or {}
    head = c.get("headline") or it["title"]
    why = "".join(f"<li>{esc(w)}</li>" for w in c.get("why_viral", []))
    take = "".join(f"<p>{esc(t)}</p>" for t in c.get("takeaways", []))
    beats = c.get("beats", [])
    tl = "".join(f'<li><span class="node"></span><b>{lab}</b><span>{esc(strip_beat(b))}</span></li>'
                 for lab, b in zip(("开头", "中段", "结尾"), beats))
    risk = "、".join(c.get("risk", []))
    bar = round(it["save"] / smax * 100)
    ratio = it["save"]
    save_note = "比赞还多" if ratio >= 1 else f"赞的 {round(ratio*100)}%"
    days = max(it["age"], 1)
    third = (f'<small>赞/粉丝</small><b>{it["viral"]:.1f}×</b>' if not it["unk"] and it["viral"]
             else f'<small>日均赞</small><b>{wan(round((it["likes"] or 0)/days))}</b>')
    age = f'{max(1, round(it["age"]))} 天前'
    return f"""
<article class="item" data-i="{i}" id="it{i}">
  <div class="fold"><span class="mark"></span><span class="ft">{esc(head)}</span><button class="reopen" type="button">展开</button></div>
  <div class="body">
  <p class="kicker"><span class="no">{i+1:02d}</span><span class="src">{'★ 收藏' if it['source']=='收藏' else '# '+esc(it['source'])}</span><span>{esc(it['author'])}</span><span>{age}</span><em class="hook">{esc(c.get('hook_type',''))}</em></p>
  <h2>{esc(head)}</h2>
  <p class="evidence" aria-label="互动数据">
    <span class="ev hero"><small>收藏 · {save_note}</small><b>{wan(it['collects'])}</b><i class="bar"><i style="width:{bar}%"></i></i></span>
    <span class="ev"><small>点赞</small><b>{wan(it['likes'])}</b></span>
    <span class="ev">{third}</span>
  </p>
  <h3>为什么起量</h3><ol class="why">{why}</ol>
  <div class="take"><h3>你可以借</h3>{take}</div>
  <details class="structure"><summary>结构、痛点与原作品</summary>
    <ol class="timeline">{tl}</ol>
    <dl><dt>选题角度</dt><dd>{esc(c.get('angle'))}</dd><dt>受众痛点</dt><dd>{esc(c.get('pain_point'))}</dd>
    <dt>原标题</dt><dd>{esc(it['title'])}</dd><dt>数据</dt><dd class="num">点赞 {it['likes']:,} · 收藏 {it['collects'] or 0:,} · 评论 {it['comments'] or 0:,} · 分享 {it['shares'] or 0:,}</dd></dl>
  </details>
  {f'<p class="risk">留意 · {esc(risk)}</p>' if risk else ''}
  </div>
</article>"""

hooks = {}
for it in items:
    h = (it["card"] or {}).get("hook_type") or "其他"
    hooks[h] = hooks.get(h, 0) + 1
total = sum(hooks.values()) or 1
seg = "".join(f'<i style="flex:{n}" title="{esc(h)} {n}"></i>' for h, n in sorted(hooks.items(), key=lambda x: -x[1]))
legend = "".join(f'<button type="button" class="tab">{esc(h)}<sup>{n}</sup></button>' for h, n in sorted(hooks.items(), key=lambda x: -x[1]))
rowsk = "".join(f"""<li><em class="hook">{esc((it['card'] or {}).get('hook_type',''))}</em><div><b>{esc((it['card'] or {}).get('headline') or it['title'])}</b><span>{esc((it['card'] or {}).get('angle',''))}</span><time>12/04 入库</time></div></li>""" for it in items[:7])

d = datetime.strptime(day, "%Y-%m-%d")
wk = "一二三四五六日"[d.weekday()]
date_cn = f"{d.month} 月 {d.day} 日 · 周{wk}"
n = len(items)
body_items = "".join(item_html(i, it) for i, it in enumerate(items))

CSS = r"""
.proto{--paper:#F6F3EC;--sheet:#FBF9F4;--ink:#1C1B18;--ink2:#5D584E;--ink3:#8C867A;--rule:#E0D9CB;--accent:#A8432A;--accent-wash:#F1E2D8;--shadow:0 -1px 0 var(--rule);
 color-scheme:light;background:var(--paper);color:var(--ink);font:15.5px/1.75 -apple-system,"PingFang SC","Hiragino Sans GB","Noto Sans CJK SC","Microsoft YaHei",sans-serif;
 -webkit-font-smoothing:antialiased;text-spacing-trim:trim-start;}
.proto.dark{--paper:#16150F;--sheet:#1C1B15;--ink:#ECE6D8;--ink2:#B3AC9C;--ink3:#7E786B;--rule:#33302A;--accent:#E0866A;--accent-wash:#33221B;color-scheme:dark}
.proto *{box-sizing:border-box}
.proto .serif,.proto h1,.proto h2,.proto .fold .ft,.proto .kb b,.proto .done strong{font-family:"Songti SC","STSong","Noto Serif CJK SC","Source Han Serif SC","Noto Serif SC",serif}
.proto .phone{max-width:390px;margin:0 auto;background:var(--paper);position:relative;min-height:760px;padding-bottom:96px}
.proto .bar-top{position:sticky;top:0;z-index:5;background:color-mix(in srgb,var(--paper) 88%,transparent);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px)}
.proto .mast{display:flex;align-items:baseline;justify-content:space-between;padding:22px 20px 8px}
.proto h1{font-size:30px;font-weight:700;letter-spacing:.02em;margin:0;line-height:1}
.proto .date{font-size:12.5px;color:var(--ink2)}
.proto .count{font-variant-numeric:tabular-nums;font-size:13px;color:var(--ink2)}
.proto .count b{color:var(--ink);font-weight:600}
.proto .prog{height:2px;background:var(--rule)}
.proto .prog i{display:block;height:2px;background:var(--accent);width:0;transition:width .35s ease}
.proto nav.views{display:flex;align-items:center;gap:18px;padding:4px 20px 0;font-size:13.5px;height:42px}
.proto nav.views .count{margin-left:auto}
.proto nav.views button{all:unset;cursor:pointer;color:var(--ink3);padding:6px 0;border-bottom:1.5px solid transparent}
.proto nav.views button[aria-pressed=true]{color:var(--ink);border-color:var(--ink)}
.proto .lede{padding:16px 20px 4px;color:var(--ink2);font-size:13.5px;line-height:1.7}
.proto .item{padding:26px 20px 24px;border-top:1px solid var(--rule);scroll-margin-top:52px;transition:background .25s}
.proto .item.focus{background:var(--sheet)}
.proto .kicker{display:flex;flex-wrap:wrap;gap:0 10px;align-items:baseline;margin:0 0 8px;font-size:12.5px;color:var(--ink3)}
.proto .kicker .no{font-family:"Songti SC","Noto Serif CJK SC",serif;font-size:15px;color:var(--accent);font-variant-numeric:tabular-nums;margin-right:2px}
.proto .hook{font-style:normal;margin-left:auto;color:var(--ink2);font-size:12px;letter-spacing:.08em}
.proto h2{font-size:21px;line-height:1.45;font-weight:700;margin:0 0 12px;letter-spacing:.01em;text-wrap:balance}
.proto .src{color:var(--ink2)}
.proto .evidence{display:grid;grid-template-columns:auto auto auto;justify-content:start;gap:22px;align-items:start;margin:0 0 18px;font-variant-numeric:tabular-nums}
.proto .ev{display:flex;flex-direction:column;gap:1px}
.proto .ev small{font-size:11.5px;color:var(--ink3);letter-spacing:.04em}
.proto .ev b{font-size:16px;font-weight:600;line-height:1.2}
.proto .ev.hero b{color:var(--accent)}
.proto .bar{display:block;width:72px;height:3px;background:var(--rule);margin-top:5px}
.proto .bar i{display:block;height:3px;background:var(--accent)}
.proto h3{font-size:12px;font-weight:600;color:var(--ink3);letter-spacing:.12em;margin:0 0 6px}
.proto ol.why{margin:0 0 18px;padding:0;list-style:none;counter-reset:w}
.proto ol.why li{counter-increment:w;padding-left:22px;position:relative;margin:2px 0;text-wrap:pretty}
.proto ol.why li::before{content:counter(w);position:absolute;left:0;top:.05em;font-size:12px;color:var(--ink3);font-variant-numeric:tabular-nums}
.proto .take{border-left:2px solid var(--accent);padding:2px 0 2px 14px;margin:0 0 16px}
.proto .take h3{color:var(--accent)}
.proto .take p{margin:4px 0;text-wrap:pretty}
.proto details.structure{margin:0 0 10px}
.proto details.structure summary{cursor:pointer;font-size:13px;color:var(--ink2);list-style:none;padding:6px 0}
.proto details.structure summary::after{content:" ↓";color:var(--ink3)}
.proto details[open].structure summary::after{content:" ↑"}
.proto ol.timeline{list-style:none;margin:10px 0 16px;padding:0;position:relative}
.proto ol.timeline::before{content:"";position:absolute;left:4px;top:10px;bottom:10px;width:1px;background:var(--rule)}
.proto ol.timeline li{position:relative;padding-left:22px;margin:0 0 10px;display:grid;grid-template-columns:2.6em 1fr;gap:6px}
.proto ol.timeline .node{position:absolute;left:0;top:.62em;width:9px;height:9px;border-radius:50%;background:var(--paper);border:1.5px solid var(--ink2)}
.proto ol.timeline b{font-size:12.5px;color:var(--ink3);font-weight:600}
.proto dl{display:grid;grid-template-columns:4.5em 1fr;gap:6px 10px;margin:0;font-size:14px}
.proto dt{color:var(--ink3);font-size:12.5px;padding-top:.15em}
.proto dd{margin:0;color:var(--ink2)}
.proto .num{font-variant-numeric:tabular-nums}
.proto .risk{font-size:12.5px;color:var(--ink3);margin:6px 0 0}
.proto .fold{display:none;align-items:center;gap:10px;font-size:14.5px;color:var(--ink3)}
.proto .item.acted{padding-top:14px;padding-bottom:14px}
.proto .item.acted .body{display:none}
.proto .item.acted .fold{display:flex}
.proto .fold .ft{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.proto .item.kept .mark::before{content:"入库";color:var(--accent)}
.proto .item.skipped .mark::before{content:"跳过"}
.proto .item.skipped .ft{text-decoration:line-through;text-decoration-color:var(--rule)}
.proto .mark{font-size:12px;letter-spacing:.1em;min-width:2.6em}
.proto .reopen{all:unset;cursor:pointer;font-size:12px;color:var(--ink3)}
.proto .dock{position:sticky;bottom:0;z-index:6;display:grid;grid-template-columns:1fr 1fr 1.35fr;gap:10px;padding:12px 16px calc(12px + env(safe-area-inset-bottom));
 background:color-mix(in srgb,var(--paper) 96%,transparent);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border-top:1px solid var(--rule)}
.proto .dock button{all:unset;cursor:pointer;text-align:center;height:48px;line-height:48px;border-radius:12px;font-size:15px;color:var(--ink);background:var(--sheet);border:1px solid var(--rule)}
.proto .dock button.keep{background:var(--ink);color:var(--paper);border-color:var(--ink);font-weight:600}
.proto .dock button:active{transform:scale(.98)}
.proto .dock .which{position:absolute;top:-22px;left:20px;font-size:11.5px;color:var(--ink3);font-variant-numeric:tabular-nums}
.proto .toast{position:sticky;bottom:84px;box-shadow:0 6px 20px rgba(0,0,0,.18);margin:0 auto;width:max-content;max-width:90%;z-index:7;background:var(--ink);color:var(--paper);font-size:13.5px;padding:9px 14px;border-radius:999px;opacity:0;transform:translateY(8px);transition:.25s;pointer-events:none}
.proto .toast.on{opacity:1;transform:none;pointer-events:auto}
.proto .toast button{all:unset;cursor:pointer;margin-left:12px;color:var(--accent-wash);text-decoration:underline;text-underline-offset:3px}
.proto .sheet{position:sticky;bottom:0;z-index:8;display:none;background:var(--sheet);border-top:1px solid var(--rule);padding:16px 18px calc(16px + env(safe-area-inset-bottom))}
.proto .sheet.on{display:block}
.proto .sheet p{font-size:12.5px;color:var(--ink3);margin:0 0 8px}
.proto .sheet textarea{width:100%;min-height:76px;border:0;border-bottom:1px solid var(--rule);background:transparent;color:var(--ink);font:inherit;resize:none;outline:none}
.proto .sheet .row{display:flex;justify-content:flex-end;gap:16px;margin-top:10px}
.proto .sheet button{all:unset;cursor:pointer;font-size:14.5px;color:var(--ink2)}
.proto .sheet button.save{color:var(--accent);font-weight:600}
.proto .done{display:none;padding:40px 20px 30px;border-top:1px solid var(--rule);text-align:left}
.proto .done.on{display:block}
.proto .done strong{display:block;font-size:24px;margin-bottom:8px}
.proto .done p{color:var(--ink2);margin:0 0 14px;font-variant-numeric:tabular-nums}
.proto a{color:var(--accent);text-underline-offset:3px}
.proto .kb{display:none;padding:6px 20px 40px}
.proto .kb.on{display:block}
.proto .kb .dist{display:flex;height:6px;gap:2px;margin:16px 0 8px}
.proto .kb .dist i{background:var(--ink2);opacity:.85}
.proto .kb .dist i:first-child{background:var(--accent)}
.proto .kb .tabs{display:flex;flex-wrap:wrap;gap:4px 14px;margin:0 0 14px}
.proto .kb .tab{all:unset;cursor:pointer;font-size:13px;color:var(--ink2);padding:4px 0}
.proto .kb .tab sup{font-size:10px;color:var(--ink3);margin-left:2px}
.proto .kb input{width:100%;border:0;border-bottom:1px solid var(--rule);background:transparent;padding:8px 0;font:inherit;color:var(--ink);outline:none;margin-bottom:6px}
.proto .kb ul{list-style:none;margin:0;padding:0}
.proto .kb li{display:grid;grid-template-columns:4.6em 1fr;gap:10px;padding:14px 0;border-top:1px solid var(--rule);align-items:baseline}
.proto .kb li b{display:block;font-size:16.5px;line-height:1.45;font-weight:700;text-wrap:balance}
.proto .kb li span{display:block;font-size:13px;color:var(--ink3);margin-top:2px;text-wrap:pretty}
.proto .kb time{display:block;font-size:11.5px;color:var(--ink3);font-variant-numeric:tabular-nums;margin-top:4px}
.proto .kb .hook{margin:0}
.proto .toggle{all:unset;cursor:pointer;font-size:12px;color:var(--ink3);margin-left:12px}
@media (prefers-reduced-motion:reduce){.proto *{transition:none!important}}
"""

JS = r"""
(()=>{const P=document.querySelector('.proto');const items=[...P.querySelectorAll('.item')];let cur=0,last=null;
const prog=P.querySelector('.prog i'),cnt=P.querySelector('.count b'),toast=P.querySelector('.toast'),tmsg=toast.querySelector('span'),sheet=P.querySelector('.sheet'),done=P.querySelector('.done');
const t0=Date.now();
function upd(){const n=items.filter(x=>x.classList.contains('acted')).length;cnt.textContent=n;prog.style.width=(n/items.length*100)+'%';
 items.forEach((x,i)=>x.classList.toggle('focus',i===cur));
 if(n===items.length){done.classList.add('on');const s=Math.round((Date.now()-t0)/1000);done.querySelector('p').textContent=`用时 ${Math.floor(s/60)} 分 ${s%60} 秒 · 入库 ${items.filter(x=>x.classList.contains('kept')).length} 条 · 灵感 ${items.filter(x=>x.dataset.note).length} 条`;}else done.classList.remove('on');}
function next(){const i=items.findIndex((x,i)=>i>cur&&!x.classList.contains('acted'));const j=i>=0?i:items.findIndex(x=>!x.classList.contains('acted'));if(j>=0){cur=j;items[j].scrollIntoView({behavior:'smooth',block:'start'})}upd()}
function act(kind){const it=items[cur];if(!it||it.classList.contains('acted'))return next();it.classList.add('acted',kind);last=it;
 tmsg.textContent=kind==='kept'?'已入库':'已跳过';toast.classList.add('on');clearTimeout(act.t);act.t=setTimeout(()=>toast.classList.remove('on'),4000);next()}
P.querySelector('.keep').onclick=()=>act('kept');P.querySelector('.skip').onclick=()=>act('skipped');
P.querySelector('.idea').onclick=()=>{sheet.classList.add('on');sheet.querySelector('textarea').focus()};
sheet.querySelector('.cancel').onclick=()=>sheet.classList.remove('on');
sheet.querySelector('.save').onclick=()=>{items[cur].dataset.note=sheet.querySelector('textarea').value||'1';sheet.classList.remove('on');sheet.querySelector('textarea').value='';act('kept')};
toast.querySelector('button').onclick=()=>{if(last){last.classList.remove('acted','kept','skipped');cur=items.indexOf(last);last.scrollIntoView({behavior:'smooth',block:'start'});last=null;toast.classList.remove('on');upd()}};
items.forEach((it,i)=>{it.addEventListener('click',e=>{if(e.target.closest('summary'))return;cur=i;upd()});it.querySelector('.reopen').onclick=e=>{e.stopPropagation();it.classList.remove('acted','kept','skipped');cur=i;upd()}});
const io=new IntersectionObserver(es=>{es.forEach(e=>{if(e.isIntersecting&&!items[+e.target.dataset.i].classList.contains('acted')){cur=+e.target.dataset.i;upd()}})},{rootMargin:'-35% 0px -55% 0px'});items.forEach(x=>io.observe(x));
P.querySelectorAll('nav.views button').forEach(b=>b.onclick=()=>{P.querySelectorAll('nav.views button').forEach(x=>x.setAttribute('aria-pressed',x===b));const kb=b.dataset.v==='kb';P.querySelector('.kb').classList.toggle('on',kb);P.querySelector('.brief').style.display=kb?'none':'';P.querySelector('.dock').style.display=kb?'none':'';toast.classList.remove('on')});
P.querySelector('.toggle').onclick=()=>P.classList.toggle('dark');
document.addEventListener('keydown',e=>{if(e.target.tagName==='TEXTAREA'||e.target.tagName==='INPUT')return;const k=e.key.toLowerCase();
 if(k==='j'){cur=Math.min(items.length-1,cur+1);items[cur].scrollIntoView({behavior:'smooth',block:'start'});upd()}
 if(k==='k'){cur=Math.max(0,cur-1);items[cur].scrollIntoView({behavior:'smooth',block:'start'});upd()}
 if(k==='a')act('kept');if(k==='s')act('skipped');if(k==='n'){e.preventDefault();P.querySelector('.idea').click()}if(k==='u')toast.querySelector('button').click()});
upd()})();
"""

page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>晨报 · 设计原型</title><style>body{{margin:0;background:var(--background,#ece8df)}}{CSS}</style></head><body>
<div class="proto"><div class="phone">
 <header class="mast"><h1>晨报</h1><div class="date">{date_cn}<button class="toggle" type="button">夜读</button></div></header>
 <div class="bar-top">
  <nav class="views"><button type="button" data-v="brief" aria-pressed="true">今日</button><button type="button" data-v="kb" aria-pressed="false">结构库</button><button type="button" disabled>设置</button><span class="count"><b>0</b> / {n}</span></nav>
  <div class="prog"><i></i></div>
 </div>
 <div class="brief">
  <p class="lede">今天从收藏和 5 个关键词里挑出 {n} 条。先看「你可以借」，值得留就入库，有想法就记一句。</p>
  {body_items}
  <section class="done"><strong>今天的看完了。</strong><p></p><a href="#" onclick="document.querySelector('[data-v=kb]').click();return false">去结构库翻翻 →</a></section>
 </div>
 <section class="kb"><p class="lede" style="padding:10px 0 0">你收的 {n} 条里，哪种开头最多：</p><div class="dist">{seg}</div><div class="tabs">{legend}</div>
  <input placeholder="搜标题、角度、痛点"><ul>{rowsk}</ul></section>
 <div class="toast" role="status"><span>已入库</span><button type="button">撤销</button></div>
 <div class="sheet"><p>记一句：这条给你什么灵感？（保存后自动入库）</p><textarea maxlength="200"></textarea><div class="row"><button class="cancel" type="button">取消</button><button class="save" type="button">入库并记下</button></div></div>
 <div class="dock"><button class="skip" type="button">跳过</button><button class="idea" type="button">记灵感</button><button class="keep" type="button">入库</button></div>
</div></div><script>{JS}</script></body></html>"""
open(out, "w", encoding="utf-8").write(page)
print(out, len(page.encode()), "bytes,", n, "items")
