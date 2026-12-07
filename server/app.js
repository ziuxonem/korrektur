(function(){
"use strict";
var SRC = JSON.parse(document.getElementById('texsrc').textContent);
var BUILT = SRC.built, FILE = SRC.file;
var $ = function(s, r){ return (r||document).querySelector(s); };
var $$ = function(s, r){ return Array.prototype.slice.call((r||document).querySelectorAll(s)); };
function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
function norm(s){ return s.replace(/ /g,' ').replace(/[ \t\r\n]+/g,' ').trim(); }
var toastT; function toast(m){ var t=$('#toast'); t.textContent=m; t.classList.add('show'); clearTimeout(toastT); toastT=setTimeout(function(){t.classList.remove('show');},2600); }
function status(m, err){ var s=$('#status'); s.textContent=m; s.classList.toggle('err', !!err); }
function store(k, v){ try{ if(v===undefined) return JSON.parse(localStorage.getItem(k)||'null'); if(v===null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); }catch(e){ return null; } }
function hash(s){ var h=5381; for(var i=0;i<s.length;i++) h=((h<<5)+h+s.charCodeAt(i))|0; return (h>>>0).toString(36); }
function uid(){ return Date.now().toString(36)+Math.random().toString(36).slice(2,6); }

/* ---------- maths: keep the TeX before MathJax replaces it ---------- */
$$('span.math').forEach(function(s){ s.dataset.tex = s.textContent.replace(/^\\[\(\[]/, '').replace(/\\[\)\]]$/, ''); s.dataset.tex0 = s.dataset.tex; });

/* ---------- tokens: the page's words and locked atoms, in order ---------- */
var BOUNDARY = {EM:1, I:1, STRONG:1, B:1, A:1, U:1, SUB:1, SUP:1, SMALL:1, CODE:1, Q:1, LI:1, P:1, DIV:1};
function atomOf(n){
  var c=n.classList; if(!c) return null;
  if(c.contains('math')) return c.contains('newmath') ? ['a','math', n.dataset.tex||'', 'new'] : ['a','math', n.dataset.tex0||n.dataset.tex||''];
  if(c.contains('cite')) return ['a','cite', n.dataset.src||''];
  if(c.contains('xref')) return ['a','ref', n.textContent];
  if(c.contains('ph')) return ['a','ph', ''];
  if(c.contains('tc')) return ['a','mark', n.dataset.k];
  if(c.contains('footnote-ref')) return ['a','fn', n.textContent];
  if(n.tagName==='A' && c.contains('uri')) return ['a','url', n.getAttribute('href')||n.textContent];   // \url{...}: locked like a citation
  return null;
}
function toks(root){
  var out=[], cur='', lastK=null;
  function flush(){ if(cur){ cur.split(/\s+/).forEach(function(w){ if(w) out.push(['w', w.replace(/ /g,' ')]); }); cur=''; } }
  function walk(node){
    for(var n=node.firstChild; n; n=n.nextSibling){
      if(n.nodeType===3){ cur+=n.nodeValue.replace(/ /g,' ').replace(/​/g,''); continue; }
      if(n.nodeType===1 && n.classList.contains('pbreak')){ flush(); out.push(['p']); continue; }
      if(n.nodeType!==1) continue;
      var c=n.classList;
      if(c.contains('ln') || c.contains('fignum') || c.contains('secnum') || n.tagName==='MJX-ASSISTIVE-MML' || n.tagName==='BUTTON') continue;
      if(n.tagName==='BR'){ cur+=' '; continue; }
      var a=atomOf(n);
      if(a){ flush(); if(a[1]==='mark'){ if(lastK===a[2] && out.length && out[out.length-1][1]==='mark') continue; lastK=a[2]; } out.push(a); continue; }
      var bd=BOUNDARY[n.tagName]; if(bd) flush();
      walk(n);
      if(bd) flush();
    }
  }
  walk(root); flush();
  return out;
}
function tokText(ts){ return ts.map(function(t){ return t[0]==='p' ? '¶' : t[0]==='w' ? t[1] : t[1]==='math' ? '$'+t[2]+'$' : t[1]==='cite' ? t[2] : t[1]==='mark' ? '[change]' : t[1]==='ph' ? '[CI]' : '['+t[2]+']'; }).join(' '); }

/* ---------- blocks ---------- */
var blocks = {}, order = [], bySrc = {};
$$('.ln').forEach(function(ln){
  var el = ln.closest('p, figcaption, caption, li, h1.title, h2, h3, h4, h5, h6'); if(!el) return;
  var line = +ln.dataset.line, end = +ln.dataset.end;
  // col: the paragraph after a run-in heading starts mid-line; cut: that heading ends at its brace
  var col = ln.dataset.col ? +ln.dataset.col : 0, cut = ln.dataset.cut ? +ln.dataset.cut : null;
  if(!el._b){ var b = {el:el, id:'p'+line+(col ? 'r' : ''), line:line, end:end, col:col, cut:cut, edit:null, srcEdit:null, comments:[]}; el._b=b; el.classList.add('blk'); el.dataset.blk=b.id; blocks[b.id]=b; order.push(b); }
  else el._b.end = Math.max(el._b.end, end);
});
function textBeforeFirstLn(el){
  var ln=el.querySelector('.ln'); if(!ln) return false;
  var r=document.createRange(); r.setStart(el,0); r.setEndBefore(ln);
  var f=r.cloneContents(); $$('.fignum, .secnum', f).forEach(function(x){ x.parentNode.removeChild(x); }); return /\S/.test(f.textContent);
}
order.forEach(function(b){
  b.orig = b.el.innerHTML;
  if(textBeforeFirstLn(b.el)) b.noloc = true;   // part of the paragraph has no source line: LaTeX editing only
  b.toks = toks(b.el);
  b.before = tokText(b.toks);
  b.src = SRC.lines.slice(b.line-1, b.end).join('\n').slice(b.col, b.cut==null ? undefined : b.cut);
  b.hid = hash(b.src);
  bySrc[b.src] = bySrc[b.src] ? 'dup' : b;
});
function anchorOf(b){ return b.el.tagName==='CAPTION' ? b.el.closest('table').parentElement : b.el; }
function uiOf(b){
  if(!b.ui){ b.ui=document.createElement('div'); b.ui.className='blk-ui'; b.ui.contentEditable='false';
    var a=anchorOf(b); a.parentNode.insertBefore(b.ui, a.nextSibling); }
  return b.ui;
}
function typeset(el){
  var M=window.MathJax;
  if(M && M.startup && M.startup.promise && M.typesetPromise){ return M.startup.promise.then(function(){ return M.typesetPromise([el]); }).catch(function(){}); }
  return Promise.resolve();
}
function rawHTML(el){
  var c=el.cloneNode(true);
  $$('span.math', c).forEach(function(s){ var d=s.classList.contains('display'); s.textContent=(d?'\\[':'\\(')+s.dataset.tex+(d?'\\]':'\\)'); });
  return c.innerHTML;
}
function sanitize(html){
  var d=new DOMParser().parseFromString('<div>'+html+'</div>','text/html').body.firstChild;
  $$('script,iframe,object,embed,style,link,meta', d).forEach(function(x){x.remove();});
  $$('*', d).forEach(function(x){ Array.prototype.slice.call(x.attributes).forEach(function(a){ if(/^on/i.test(a.name) || /javascript:/i.test(a.value)) x.removeAttribute(a.name); }); });
  return d.innerHTML;
}

/* ---------- existing marks (from the .tex) ---------- */
var MK = SRC.marks || [], AUTH = SRC.authors || {};
var resolve = {};   // k -> 'accept' | 'reject' | 'resolve'  (pending until saved)
function markEls(k){ return $$('.tc[data-k="'+k+'"]'); }
function who(id){ return id ? (AUTH[id] && AUTH[id]!==id ? AUTH[id]+' ('+id+')' : id) : ''; }
function byWho(id){ var w=who(id); return w ? ' by '+w : ''; }
MK.forEach(function(m){
  var el = markEls(m.k)[0]; if(!el) return;
  var blkEl = el.closest('.blk'); m.blk = blkEl ? blkEl._b : null;
  if(m.kind==='comment' || (m.kind==='highlight' && m.comment)) { if(m.blk) (m.blk.marks = m.blk.marks||[]).push(m); }
  markEls(m.k).forEach(function(e){ e.title = (m.kind==='comment'||m.kind==='highlight') ? (who(m.id)||'Comment')+': '+(m.comment||m.text.replace(/^\\comment(\[[^\]]*\])?\{|\}$/g,'')) : m.kind+byWho(m.id)+' — click to accept or reject'; });
});
/* green text (\added, new part of \replaced) can be typed into in Edit mode */
var TEXESC={'\\':'\\textbackslash{}','{':'\\{','}':'\\}','%':'\\%','&':'\\&','#':'\\#','_':'\\_','$':'\\$','^':'\\^{}','~':'\\textasciitilde{}','–':'--','—':'---','\u00a0':'~'};
function texEsc(t){ return t.replace(/[\\{}%&#_$^~–—\u00a0]/g, function(c){ return TEXESC[c]; }); }
function serTex(el){   // the LaTeX for what an insertion shows now
  var out='';
  (function walk(n){
    for(var c=n.firstChild; c; c=c.nextSibling){
      if(c.nodeType===3){ out+=texEsc(c.nodeValue.replace(/\u200b/g,'')); continue; }
      if(c.nodeType!==1 || c.tagName==='MJX-ASSISTIVE-MML') continue;
      var cl=c.classList;
      if(cl.contains('math')){ out+='$'+c.dataset.tex+'$'; continue; }
      if(cl.contains('cite') || cl.contains('xref')){ out+=c.dataset.src||''; continue; }
      if(cl.contains('ph')){ out+='\\ci{}'; continue; }
      if(c.tagName==='A' && cl.contains('uri')){ out+='\\url{'+(c.getAttribute('href')||'')+'}'; continue; }
      if(c.tagName==='BR'){ out+=' '; continue; }
      if(c.tagName==='EM' || c.tagName==='I'){ out+='\\emph{'; walk(c); out+='}'; continue; }
      if(c.tagName==='STRONG' || c.tagName==='B'){ out+='\\textbf{'; walk(c); out+='}'; continue; }
      walk(c);
    }
  })(el);
  return out.replace(/[ \t\r\n]+/g,' ');
}
function insOf(b, k){ return b.el.querySelector('ins.tc[data-k="'+k+'"]'); }
MK.forEach(function(m){
  if(m.kind!=='added' && m.kind!=='replaced') return;
  var ins=$('ins.tc[data-k="'+m.k+'"]'); if(!ins || !m.blk) return;
  if(ins.querySelector('.tc, .math.display, .footnote-ref, figure, table')) return;   // these stay locked
  m.editable=true; m.orig=serTex(ins); m.origHTML=ins.innerHTML;
  (m.blk.edMarks=m.blk.edMarks||[]).push(m);
});
function markEditState(b){
  var on = mode==='edit' && b.srcEdit==null && !b.noloc && !b.del;
  (b.edMarks||[]).forEach(function(m){
    var ins=insOf(b, m.k); if(!ins) return;
    var ed = on && !resolve[m.k];
    ins.contentEditable = ed ? 'true' : 'false';
    ins.classList.toggle('tc-ed', ed);
    ins.classList.toggle('medited', !!(b.markEdits && b.markEdits[m.k]!=null));
    ins.title = ed ? 'Inserted'+byWho(m.id)+': type here to change it' : m.kind+byWho(m.id)+' — click to accept or reject';
  });
}
function markChanges(b){
  var out=null;
  (b.edMarks||[]).forEach(function(m){
    var ins=insOf(b, m.k), now=ins ? serTex(ins) : '';
    if(now!==m.orig){ out=out||{}; out[m.k]=now; }
  });
  return out;
}
/* tokens after editing; an insertion the browser removed completely keeps its place */
function afterToks(b){
  var t=toks(b.el);
  b.toks.forEach(function(tk, i){
    if(tk[0]!=='a' || tk[1]!=='mark') return;
    if(t.some(function(x){ return x[0]==='a' && x[1]==='mark' && x[2]===tk[2]; })) return;
    t.splice(Math.min(i, t.length), 0, tk);
  });
  return t;
}
function commentText(m){ if(m.kind==='highlight') return m.comment; var x=m.text.replace(/^\\comment\s*(\[[^\]]*\])?\s*\{/,''); return x.replace(/\}\s*$/,''); }
function texToPlain(s){ return s.replace(/\\([%&_#$\{\}])/g,'$1').replace(/---/g,'—').replace(/--/g,'–').replace(/~/g,' '); }
function applyResolveClasses(){
  MK.forEach(function(m){ markEls(m.k).forEach(function(e){ e.classList.remove('res-accept','res-reject','res-resolve'); if(resolve[m.k]) e.classList.add('res-'+resolve[m.k]); }); });
}

/* ---------- pending state (kept in the browser until Save) ---------- */
// Korrektur used to be called TEdit: carry its unsaved edits and settings over, once
try{ var oldKeys=[]; for(var i=0;i<localStorage.length;i++){ var k0=localStorage.key(i); if(k0 && k0.indexOf('tedit:')===0) oldKeys.push(k0); }
  oldKeys.forEach(function(k0){ var nk='korrektur:'+k0.slice(6); if(localStorage.getItem(nk)===null) localStorage.setItem(nk, localStorage.getItem(k0)); localStorage.removeItem(k0); }); }catch(e){}
var KEY = 'korrektur:'+location.pathname, errors = {};
var author = store('korrektur:author') || {id:'', name:''};
function persist(){
  var items=[];
  order.forEach(function(b){
    if(b.edit) items.push({t:'edit', src:b.src, html:b.edit.html, after:b.edit.after, track:b.edit.track, del:!!b.edit.del});
    if(b.srcEdit!=null) items.push({t:'srcedit', src:b.src, new:b.srcEdit, del:!!b.del});
    b.comments.forEach(function(c){ items.push({t:'comment', src:b.src, c:c}); });
    if(b.mathEdits) items.push({t:'qedit', src:b.src, edits:b.mathEdits});
    if(b.markEdits) items.push({t:'medit', src:b.src, html:rawHTML(b.el), edits:Object.keys(b.markEdits).map(function(k){ return {k:+k, text:MK[k].text, new:b.markEdits[k]}; })});
  });
  var res = Object.keys(resolve).map(function(k){ return {k:+k, text:MK[k].text, action:resolve[k]}; });
  store(KEY, (items.length||res.length) ? {items:items, resolve:res} : null);
}
(function restore(){
  var s = store(KEY); if(!s) return;
  var lost=0;
  (s.items||[]).forEach(function(it){
    var b = bySrc[it.src]; if(!b || b==='dup'){ lost++; return; }
    if(it.t==='edit'){ b.edit={html:it.html, after:it.after, track:it.track!==false, del:!!it.del}; b.el.innerHTML=sanitize(it.html); typeset(b.el); }
    else if(it.t==='srcedit') b.srcEdit=it.new;
    if(it.del){ b.del=true; b.el.classList.toggle('deleting', true); }
    else if(it.t==='comment') b.comments.push(it.c);
    else if(it.t==='qedit'){   // formula edits (the formula functions further down are hoisted)
      Object.keys(it.edits||{}).forEach(function(k){ var sp=spanFor(b, k), q=it.edits[k]; if(!sp){ lost++; return; }
        b.mathEdits=b.mathEdits||{}; b.mathEdits[k]=q; setMath(sp, previewTex(q.new, q.pre, sp.dataset.tex0)); sp.classList.add('mathedited'); });
    }
    else if(it.t==='medit'){
      var me={}; it.edits.forEach(function(x){ if(MK[x.k] && MK[x.k].text===x.text) me[x.k]=x.new; else lost++; });
      if(Object.keys(me).length){ b.markEdits=me; if(!b.edit){ b.el.innerHTML=sanitize(it.html); typeset(b.el); } }
    }
  });
  (s.resolve||[]).forEach(function(r){
    var k = (MK[r.k] && MK[r.k].text===r.text) ? r.k : MK.findIndex(function(m){ return m.text===r.text; });
    if(k>=0) resolve[k]=r.action; else lost++;
  });
  if(lost) setTimeout(function(){ toast(lost+' unsaved change'+(lost>1?'s were':' was')+' dropped: the paragraph changed in the .tex'); }, 800);
  persist();
})();

/* ---------- word diff for cards ---------- */
function diffHTML(a, b, C){
  var A=a.split(/(\s+)/), B=b.split(/(\s+)/), n=A.length, m=B.length, i, j;
  var L=[]; for(i=0;i<=n;i++){ L.push(new Int32Array(m+1)); }
  for(i=n-1;i>=0;i--) for(j=m-1;j>=0;j--) L[i][j] = A[i]===B[j] ? L[i+1][j+1]+1 : Math.max(L[i+1][j], L[i][j+1]);
  var ops=[]; i=0; j=0;
  while(i<n && j<m){ if(A[i]===B[j]){ ops.push(['=',A[i]]); i++; j++; } else if(L[i+1][j]>=L[i][j+1]){ ops.push(['-',A[i++]]); } else { ops.push(['+',B[j++]]); } }
  while(i<n) ops.push(['-',A[i++]]); while(j<m) ops.push(['+',B[j++]]);
  var keep=ops.map(function(){return false;}); C = C==null ? 8 : C;
  ops.forEach(function(o,k){ if(o[0]!=='='){ for(var q=Math.max(0,k-C); q<=Math.min(ops.length-1,k+C); q++) keep[q]=true; } });
  var out='', gap=false;
  ops.forEach(function(o,k){
    if(!keep[k]){ if(!gap){ out+='<span class="gap"> … </span>'; gap=true; } return; }
    gap=false;
    out += o[0]==='=' ? esc(o[1]) : o[0]==='-' ? '<del>'+esc(o[1])+'</del>' : '<ins>'+esc(o[1])+'</ins>';
  });
  return out;
}

/* ---------- cards under each block ---------- */
function errHTML(id){ return errors[id] ? '<div class="warn">Not saved: '+esc(errors[id])+'</div>' : ''; }
function render(b){
  var ui=uiOf(b), h='';
  b.el.classList.toggle('edited', !!(b.edit||b.srcEdit||b.comments.length));
  b.el.classList.toggle('err', !!(errors['e'+b.hid]||errors['s'+b.hid]||b.comments.some(function(c){return errors[c.id];})));
  if(b.edit && b.edit.del){
    h+='<div class="card"><div class="hd"><span class="tag">Delete '+kindName(b)+'</span> unsaved · L'+b.line+(b.edit.track?' · tracked':' · untracked')+
       '<span class="acts"><button class="lnk" data-act="undel">Undo</button></span></div>'+errHTML('e'+b.hid)+'</div>';
  } else if(b.del && b.srcEdit!=null){
    h+='<div class="card"><div class="hd"><span class="tag">Delete heading</span> unsaved · L'+b.line+' · not tracked'+
       '<span class="acts"><button class="lnk" data-act="undel">Undo</button></span></div>'+errHTML('s'+b.hid)+'</div>';
  } else if(b.edit){
    h+='<div class="card"><div class="hd"><span class="tag">Edited</span> unsaved · L'+b.line+(b.edit.track?' · tracked':' · untracked')+
       '<span class="acts"><button class="lnk" data-act="revert">Revert</button></span></div><div class="bd diff">'+diffHTML(b.before, b.edit.after)+'</div>'+errHTML('e'+b.hid)+'</div>';
  }
  if(b.srcEdit!=null && !b.del){
    h+='<div class="card"><div class="hd"><span class="tag">LaTeX edit</span> unsaved · L'+b.line+'–'+b.end+' · shows after Save'+
       '<span class="acts"><button class="lnk" data-act="src">Edit</button><button class="lnk" data-act="src-revert">Revert</button></span></div><div class="bd diff">'+diffHTML(norm(b.src), norm(b.srcEdit))+'</div>'+errHTML('s'+b.hid)+'</div>';
  }
  Object.keys(b.mathEdits||{}).forEach(function(k){
    var q=b.mathEdits[k];
    h+='<div class="card"><div class="hd"><span class="tag">Formula changed</span> unsaved · L'+b.line+' · not tracked'+
       '<span class="acts"><button class="lnk" data-act="q-undo" data-k="'+k+'">Undo</button></span></div>'+
       '<div class="bd diff mono"><del>'+esc(q.old)+'</del><br><ins>'+esc(q.new)+'</ins></div>'+errHTML('q'+b.hid+'_'+k)+'</div>';
  });
  Object.keys(b.markEdits||{}).forEach(function(k){
    var m=MK[k], mine=!m.id || !author.id || m.id===author.id;
    h+='<div class="card"><div class="hd"><span class="tag">Insertion changed</span> unsaved · L'+m.line+(mine?'':' · <span class="warn">editing '+esc(who(m.id))+'’s change</span>')+
       '<span class="acts"><button class="lnk" data-act="m-undo" data-mk="'+k+'">Undo</button></span></div><div class="bd diff">'+
       (b.markEdits[k]==='' ? '<del>'+esc(texToPlain(m.orig))+'</del> <span class="gap">(removed: same as Reject)</span>' : diffHTML(texToPlain(m.orig), texToPlain(b.markEdits[k])))+'</div>'+errHTML('m'+hash(m.text))+'</div>';
  });
  (b.marks||[]).forEach(function(m){
    var r=resolve[m.k];
    var hl = m.kind==='highlight' ? norm((markEls(m.k)[0]||{}).textContent||'') : '';
    h+='<div class="card cmt tcards'+(r?' done':'')+'" data-k="'+m.k+'"><div class="hd"><span class="tag">Comment</span>'+(m.id?' · <span class="who">'+esc(who(m.id))+'</span>':'')+' · L'+m.line+(r?' · resolved on Save':'')+
       '<span class="acts">'+(r?'<button class="lnk" data-act="unresolve">Undo</button>':'<button class="lnk" data-act="resolve">Resolve</button>')+'</span></div>'+
       (hl?'<div class="quote">“'+esc(hl.length>200?hl.slice(0,200)+'…':hl)+'”</div>':'')+
       '<div class="bd">'+esc(texToPlain(commentText(m)))+'</div></div>';
  });
  b.comments.forEach(function(c){
    h+='<div class="card cmt" data-c="'+esc(c.id)+'"><div class="hd"><span class="tag">New comment</span> unsaved'+(author.id?' · '+esc(author.id):'')+
       '<span class="acts"><button class="lnk" data-act="c-edit">Edit</button><button class="lnk" data-act="c-del">Delete</button></span></div>'+
       (c.quote?'<div class="quote">“'+esc(c.quote)+'”</div>':'')+'<div class="bd">'+esc(c.text).replace(/\n/g,'<br>')+'</div>'+errHTML(c.id)+'</div>';
  });
  ui.innerHTML=h;
  b.el.contentEditable = (mode==='edit' && b.srcEdit==null && !b.noloc && !b.del) ? 'true' : 'false';
  markEditState(b);
}
function count(){
  var n=0; order.forEach(function(b){ if(b.edit) n++; if(b.srcEdit!=null) n++; n+=b.comments.length; n+=Object.keys(b.markEdits||{}).length; n+=Object.keys(b.mathEdits||{}).length; });
  return n + Object.keys(resolve).length;
}
function refresh(){
  var n=count(), p=$('#pend');
  var label = n ? n+' unsaved change'+(n>1?'s':'') : 'No unsaved changes';
  $('#pendn').textContent = n ? String(n) : ''; p.title = label; p.setAttribute('aria-label', label); p.classList.toggle('has', !!n);
  $('#save').title = n ? 'Save '+label+' to .tex (⌘S)' : 'Nothing to save';
  $('#save').disabled = !n || saving;
  if(!$('#panel').hidden) fillPanel();
  applyResolveClasses(); persist();
}

/* ---------- modes ---------- */
var mode='read';
function setMode(m){
  mode=m; document.body.classList.toggle('editing', m==='edit');
  $('#m-read').classList.toggle('on', m==='read'); $('#m-edit').classList.toggle('on', m==='edit');
  order.forEach(function(b){ b.el.contentEditable = (m==='edit' && b.srcEdit==null && !b.noloc && !b.del) ? 'true' : 'false'; b.el.spellcheck = m==='edit'; markEditState(b); });
  store('korrektur:mode', m);
}
function setView(v){
  ['markup','final','original'].forEach(function(x){ document.body.classList.toggle('v-'+x, x===v); $('#v-'+x).classList.toggle('on', x===v); });
  store('korrektur:view', v);
}
$('#m-read').onclick=function(){ if(document.activeElement && document.activeElement._b) document.activeElement.blur(); setMode('read'); };
$('#m-edit').onclick=function(){ setMode('edit'); };
['markup','final','original'].forEach(function(v){ $('#v-'+v).onclick=function(){ setView(v); }; });
$('#track').checked = store('korrektur:track')!==false;
$('#track').onchange=function(){ store('korrektur:track', this.checked); };

/* ---------- text editing ---------- */
document.addEventListener('focusin', function(e){ var b=e.target._b; if(b && mode==='edit') b.focusHTML=b.el.innerHTML; });
document.addEventListener('focusout', function(e){ var b=e.target._b; if(b && mode==='edit') commit(b); });
document.addEventListener('keydown', function(e){
  var b=e.target._b;
  if((e.metaKey||e.ctrlKey) && e.key==='s'){ e.preventDefault(); if(b) b.el.blur(); doSave(); return; }
  if(b && (e.metaKey||e.ctrlKey) && /^[biu]$/i.test(e.key)){ e.preventDefault(); return; }
  if(e.key==='Escape' && sheetB){ closeForm(sheetB); return; }
  if(e.key==='Escape'){ hideMenu(); hidePop(); if(b && b.focusHTML!=null){ b.el.innerHTML=b.focusHTML; b.el.blur(); } return; }
  if(b && e.key==='Enter'){
    e.preventDefault();
    // a new paragraph: Shift+Enter with a keyboard, Return on a phone or tablet (tapping outside finishes there)
    if(e.shiftKey || TOUCHKB) newParagraph(b); else b.el.blur();
  }
});
document.addEventListener('paste', function(e){
  var el=e.target.closest && e.target.closest('.blk'); if(!el || mode!=='edit') return;
  e.preventDefault(); var t=(e.clipboardData||window.clipboardData).getData('text/plain').replace(/\s*\n\s*/g,' ');
  document.execCommand('insertText', false, t);
});
document.addEventListener('drop', function(e){ if(e.target.closest && e.target.closest('.blk')) e.preventDefault(); });
var TOUCHKB = window.matchMedia && matchMedia('(pointer: coarse)').matches;
function newParagraph(b){
  var s=getSelection(); if(!s || !s.rangeCount) return;
  var r=s.getRangeAt(0), n=r.startContainer, host=n.nodeType===1 ? n : n.parentElement;
  if(host && host.closest && host.closest('ins.tc, del.tc, mark.tc, .math, .cite, .xref')){ toast('A new paragraph cannot start inside a change, a formula or a citation'); return; }
  if(b.el.matches('h1, h2, h3, h4, h5, h6, figcaption, caption')){ toast('Headings and captions are one line: Enter finishes'); b.el.blur(); return; }
  r.deleteContents();
  var mk=document.createElement('span'); mk.className='pbreak'; mk.contentEditable='false'; mk.title='New paragraph (a blank line in the .tex)'; mk.textContent='¶';
  var br=document.createElement('br'), z=document.createTextNode('\u200b');
  r.insertNode(z); r.insertNode(br); r.insertNode(mk);
  var c=document.createRange(); c.setStart(z, 1); c.collapse(true); s.removeAllRanges(); s.addRange(c);
}
function commit(b){
  b.focusHTML=null;
  var me=markChanges(b), after=tokText(afterToks(b));
  if(after===b.before && !me){
    if(b.edit || b.markEdits){ b.edit=null; b.markEdits=null; b.el.innerHTML=b.orig; typeset(b.el);
      Object.keys(b.mathEdits||{}).forEach(function(k){ var sp=spanFor(b, k); if(sp){ setMath(sp, previewTex(b.mathEdits[k].new, b.mathEdits[k].pre, sp.dataset.tex0)); sp.classList.add('mathedited'); } });
      delete errors['e'+b.hid]; render(b); refresh(); }
    return;
  }
  var same = (b.edit ? b.edit.after : b.before)===after && JSON.stringify(me)===JSON.stringify(b.markEdits||null);
  if(same) return;
  b.edit = after===b.before ? null : {after:after, html:rawHTML(b.el), track:b.edit ? b.edit.track : $('#track').checked};
  b.markEdits = me;
  delete errors['e'+b.hid];
  render(b); refresh();
}
function undoMarkEdit(b, k){
  var m=MK[k], ins=insOf(b, k);
  if(ins){ ins.innerHTML=m.origHTML; typeset(ins); }
  else { b.el.innerHTML=b.orig; typeset(b.el); b.edit=null; toast('Restored the whole paragraph'); }
  delete errors['m'+hash(m.text)];
  commit(b);
  if(b.markEdits) delete b.markEdits[k];
  if(b.markEdits && !Object.keys(b.markEdits).length) b.markEdits=null;
  render(b); refresh();
}
/* deleting the last letter of an insertion keeps the (now empty) green spot alive */
/* typing over a fully selected insertion: browsers may put the new text next to the
   emptied element; put it inside instead */
function coveredIns(r){
  var host=r.commonAncestorContainer; host=host.nodeType===1 ? host : host.parentElement;
  var blk=host && host.closest && host.closest('.blk'); if(!blk) return null;
  var found=null;
  $$('ins.tc-ed', blk).forEach(function(ins){
    var ir=document.createRange(); ir.selectNodeContents(ins);
    if(r.compareBoundaryPoints(Range.START_TO_START, ir)<=0 && r.compareBoundaryPoints(Range.END_TO_END, ir)>=0){
      var extra=norm(r.toString().replace(/​/g,'')).length - norm(ins.textContent.replace(/​/g,'')).length;
      if(extra<=0) found=ins;
    }
  });
  return found;
}
document.addEventListener('beforeinput', function(e){
  if(e.inputType==='insertText' || e.inputType==='insertReplacementText'){
    var s0=getSelection(); if(!s0 || !s0.rangeCount || s0.isCollapsed) return;
    var ins0=coveredIns(s0.getRangeAt(0)); if(!ins0) return;
    var t=e.data || (e.dataTransfer && e.dataTransfer.getData('text/plain')) || '';
    e.preventDefault(); ins0.textContent=t || '​';
    var r0=document.createRange(); r0.setStart(ins0.firstChild, ins0.firstChild.length); r0.collapse(true); s0.removeAllRanges(); s0.addRange(r0);
    return;
  }
  if(!/^delete/.test(e.inputType||'')) return;
  var s=getSelection(); if(!s || !s.rangeCount) return;
  var n=s.anchorNode, ins=n && (n.nodeType===1 ? n : n.parentElement); ins=ins && ins.closest && ins.closest('ins.tc-ed'); if(!ins) return;
  var txt=ins.textContent.replace(/\u200b/g,'');
  var all = s.isCollapsed ? txt.length<=1 : s.toString().replace(/\u200b/g,'').length>=txt.length;
  if(!all) return;
  e.preventDefault(); ins.textContent='\u200b';
  var r=document.createRange(); r.setStart(ins.firstChild, 1); r.collapse(true); s.removeAllRanges(); s.addRange(r);
});
/* ---------- deleting a whole paragraph or heading ---------- */
function isHeading(b){ return /^H[2-6]$/.test(b.el.tagName); }
function kindName(b){ return isHeading(b) ? 'heading' : b.el.tagName==='H1' ? 'title' : /CAPTION/.test(b.el.tagName) ? 'caption' : 'paragraph'; }
function deleteBlock(b){
  if(document.activeElement && document.activeElement._b) document.activeElement.blur();
  if(b.del){ // undo
    if(b.edit && b.edit.del){ b.edit=null; } b.srcEdit=null; b.del=false;
    b.el.classList.toggle('deleting', false); delete errors['e'+b.hid]; delete errors['s'+b.hid]; render(b); refresh(); return;
  }
  if(b.edit){ b.el.innerHTML=b.orig; typeset(b.el); }
  b.del=true; b.el.classList.toggle('deleting', true);
  if(isHeading(b)){
    // a heading cannot be wrapped in a mark: remove the command, keep its \label so references still resolve
    var labels=(b.src.match(/\\label\{[^}]*\}/g)||[]).join('');
    b.edit=null; b.srcEdit=labels;
  } else {
    b.srcEdit=null; b.edit={after:'', html:b.orig, track:$('#track').checked, del:true};
  }
  render(b); refresh();
  toast((isHeading(b)?'Heading':'Paragraph')+' marked for deletion: Save to write it'+(isHeading(b)||!$('#track').checked?'':' as \\deleted'));
}
function revert(b){
  if(!b.edit) return;
  b.el.innerHTML=b.orig; typeset(b.el); b.edit=null; delete errors['e'+b.hid]; render(b); refresh(); toast('Reverted L'+b.line);
}

/* ---------- forms: comment and LaTeX source, in a sheet near the top of the screen ----------
   (under the paragraph they ended up below the screen on phones, under the keyboard) */
var sheet=$('#sheet'), sheetBg=$('#sheetbg'), sheetB=null, sheetStart='';
function placeSheet(){
  if(sheet.hidden) return;
  var vv=window.visualViewport, top=vv?vv.offsetTop:0, h=vv?vv.height:innerHeight;
  var bar=$('#bar').getBoundingClientRect().bottom;
  var y = (h < innerHeight*0.8) ? top+8 : Math.max(top+8, bar+8);   // keyboard open: use the space above it
  sheet.style.top=Math.round(y)+'px';
  sheet.style.maxHeight=Math.round(h-(y-top)-8)+'px';
}
if(window.visualViewport){ visualViewport.addEventListener('resize', placeSheet); visualViewport.addEventListener('scroll', placeSheet); }
window.addEventListener('resize', placeSheet);
function openSheet(b, html){
  setTimeout(function(){ if(typeof postDrag==='function') postDrag(); }, 0);
  if(sheetB && sheetB!==b) sheetB.el.classList.toggle('target', false);
  sheetB=b; sheet.innerHTML=html; sheet.hidden=false; sheetBg.hidden=false;
  b.el.classList.toggle('target', true);
  placeSheet();
  var ta=$('textarea', sheet); sheetStart=ta.value;
  // focus inside the tap that opened the sheet, so the iPhone keyboard comes up …
  focusSheet(ta);
  // … and again once the click is over: Safari/WebKit can drop the cursor after the
  // click that opened the box (focus moves back to the page or the selection is cleared)
  [0, 80, 250].forEach(function(ms){ setTimeout(function(){ if(!sheet.hidden && $('textarea', sheet)===ta && document.activeElement!==ta) focusSheet(ta); }, ms); });
  setTimeout(placeSheet, 350);
}
function focusSheet(ta){
  try{ ta.focus({preventScroll:true}); }catch(e){ ta.focus(); }
  try{ ta.setSelectionRange(ta.value.length, ta.value.length); }catch(e){}
}
function openComment(b, sel, existing){
  if(document.activeElement && document.activeElement._b) document.activeElement.blur();
  b.formKind='comment'; b.formSel = existing ? {range:existing.range, quote:existing.quote} : (sel||{range:null, quote:''}); b.formCid = existing ? existing.id : null;
  openSheet(b, '<div class="card cmt"><div class="hd"><span class="tag">Comment</span> L'+b.line+(b.formSel.quote?'':' · on the paragraph')+'</div>'+
    (b.formSel.quote?'<div class="quote">“'+esc(b.formSel.quote)+'”</div>':'<div class="quote">'+esc(norm(b.el.textContent).replace(/^\d+\s*/,'').slice(0,140))+'…</div>')+
    '<textarea rows="4" placeholder="Comment">'+esc(existing?existing.text:'')+'</textarea>'+
    (author.id ? '' : '<div class="formrow" style="justify-content:flex-start"><input id="sheet-initials" placeholder="Your initials" size="9" autocapitalize="characters" autocorrect="off"><span class="sp">shown with your comments and changes</span></div>')+
    '<div class="formrow"><span class="sp">⌘/Ctrl+Enter keeps it</span><button class="btn" data-act="form-cancel">Cancel</button><button class="btn pri" data-act="c-save">'+(existing?'Keep':'Add comment')+'</button></div></div>');
}
function openSrc(b){
  if(document.activeElement && document.activeElement._b) document.activeElement.blur();
  var val = b.srcEdit!=null ? b.srcEdit : b.src;
  var rows = Math.min(16, val.split('\n').length+1);
  b.formKind='src';
  openSheet(b, '<div class="card"><div class="hd"><span class="tag">LaTeX source</span> L'+b.line+'–'+b.end+'</div>'+
    '<textarea class="src" rows="'+rows+'" spellcheck="false" autocapitalize="off" autocorrect="off">'+esc(val)+'</textarea>'+
    '<div class="formrow"><span class="sp">'+(b.edit?'This replaces your text edit here. ':'')+'Written as you type it (not tracked).</span><button class="btn" data-act="form-cancel">Cancel</button><button class="btn pri" data-act="src-save">Keep</button></div></div>');
}
function closeForm(b){
  setTimeout(function(){ if(typeof postDrag==='function') postDrag(); }, 0);
  sheet.hidden=true; sheetBg.hidden=true; sheet.innerHTML='';
  if(b){ b.formKind=null; b.el.classList.toggle('target', false); render(b); }
  sheetB=null;
}
function sheetText(){ var ta=$('textarea', sheet); return ta ? ta.value : ''; }
function saveComment(b){
  var v=sheetText().replace(/[ \t]+/g,' ').trim(); if(!v){ closeForm(b); return; }
  var ini=$('#sheet-initials'), iv=ini ? ini.value.trim().replace(/[^A-Za-z0-9_-]/g,'') : '';
  if(iv){ author={id:iv, name:author.name||''}; store('korrektur:author', author); showAuthor();
    fetch('api/author', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(author)}).catch(function(){}); }
  var ex=b.comments.filter(function(x){return x.id===b.formCid;})[0];
  if(ex){ ex.text=v; delete errors[ex.id]; }
  else b.comments.push({id:'c'+uid(), text:v, range:b.formSel.range, quote:b.formSel.quote});
  toast('Comment added: Save to write it into the .tex');
  closeForm(b); refresh();
}
function saveSrc(b){
  var v=sheetText().replace(/\s+$/,'');
  delete errors['s'+b.hid];
  if(v===b.src.replace(/\s+$/,'')){ b.srcEdit=null; closeForm(b); refresh(); return; }
  if(b.edit){ b.el.innerHTML=b.orig; typeset(b.el); b.edit=null; }
  b.srcEdit=v; closeForm(b); refresh();
}
// tapping outside the sheet closes it only when nothing was typed
sheetBg.addEventListener('click', function(){ if(sheetB && sheetText()===sheetStart) closeForm(sheetB); else { var ta=$('textarea', sheet); if(ta) ta.focus(); } });
document.addEventListener('click', function(e){
  var t=e.target.closest('[data-act]'); if(!t) return;
  var ui=t.closest('.blk-ui'), b=null; if(ui) order.forEach(function(x){ if(x.ui===ui) b=x; });
  if(!b && t.closest('#sheet')) b=sheetB;
  var act=t.dataset.act;
  if(!b) return;
  if(act==='revert') revert(b);
  else if(act==='src') openSrc(b);
  else if(act==='undel') deleteBlock(b);
  else if(act==='m-undo') undoMarkEdit(b, +t.dataset.mk);
  else if(act==='q-undo') undoMathEdit(b, +t.dataset.k);
  else if(act==='src-revert'){ b.srcEdit=null; delete errors['s'+b.hid]; render(b); refresh(); }
  else if(act==='form-cancel') closeForm(b);
  else if(act==='c-save') saveComment(b);
  else if(act==='src-save') saveSrc(b);
  else if(act==='c-edit'){ var id=t.closest('[data-c]').dataset.c; openComment(b, null, b.comments.filter(function(x){return x.id===id;})[0]); }
  else if(act==='c-del'){ var id2=t.closest('[data-c]').dataset.c; b.comments=b.comments.filter(function(x){return x.id!==id2;}); delete errors[id2]; render(b); refresh(); }
  else if(act==='resolve'){ resolve[t.closest('[data-k]').dataset.k]='resolve'; render(b); refresh(); }
  else if(act==='unresolve'){ delete resolve[t.closest('[data-k]').dataset.k]; render(b); refresh(); }
});
document.addEventListener('keydown', function(e){
  if(e.key==='Enter' && (e.metaKey||e.ctrlKey) && e.target.tagName==='TEXTAREA'){
    if(e.target.closest('#sheet') && sheetB){ e.preventDefault(); sheetB.formKind==='comment'?saveComment(sheetB):saveSrc(sheetB); }
  }
});

/* ---------- paragraph menu, opened from the ⋯ button on the current paragraph ---------- */
var menu=$('#menu'), menuB=null;
function hideMenu(){ menu.hidden=true; blkbtn.classList.toggle('on', false); menuB=null; }
/* the ⋯ button follows the paragraph under the mouse, the one being edited, or the one tapped */
var blkbtn=document.createElement('button'); blkbtn.id='blkbtn'; blkbtn.type='button'; blkbtn.hidden=true;
blkbtn.title='Paragraph: comment, edit LaTeX source, copy line reference'; blkbtn.setAttribute('aria-label', 'Paragraph menu');
blkbtn.innerHTML='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/></svg>';
document.body.appendChild(blkbtn);
var handleB=null;
function showHandle(b){
  if(!b || (handleB===b && !blkbtn.hidden)) return;
  if(!menu.hidden) return;   // keep it where the open menu is
  handleB=b;
  var r=anchorOf(b).getBoundingClientRect(), er=b.el.getBoundingClientRect();
  blkbtn.style.top=Math.max(0, er.top+scrollY-20)+'px';
  blkbtn.style.left=Math.min(document.documentElement.clientWidth-30, r.right+scrollX-26)+'px';
  blkbtn.hidden=false;
}
function blkAt(t){ var el=t && t.closest && t.closest('.blk'); return el && el._b; }
document.addEventListener('mouseover', function(e){ var b=blkAt(e.target); if(b) showHandle(b); });
document.addEventListener('focusin', function(e){ var b=blkAt(e.target); if(b) showHandle(b); });
document.addEventListener('click', function(e){ var b=blkAt(e.target); if(b) showHandle(b); }, true);
window.addEventListener('resize', function(){ if(handleB){ var b=handleB; handleB=null; showHandle(b); } });
function place(box, r){
  box.style.left=Math.max(6, Math.min(innerWidth-box.offsetWidth-6, r.left))+'px'; box.style.top=(r.bottom+4)+'px';
  var mr=box.getBoundingClientRect(); if(mr.bottom>innerHeight-6) box.style.top=(r.top-mr.height-4)+'px';
}
document.addEventListener('click', function(e){
  var hb=e.target.closest('#blkbtn');
  if(hb){ e.preventDefault(); var b=handleB; if(!b) return;
    if(!menu.hidden && menuB===b){ hideMenu(); return; }
    hideMenu(); hidePop(); menuB=b; hb.classList.add('on');
    menu.innerHTML='<div class="sub">'+esc(FILE)+' L'+b.line+(b.end>b.line?'–'+b.end:'')+'</div>'+
      '<button data-m="comment">Comment on '+kindName(b)+'</button><button data-m="src">Edit LaTeX source</button>'+
      (b.el.matches('h1') ? '' : '<button data-m="del">'+(b.del?'Undo delete':'Delete '+kindName(b))+'</button>')+
      '<button data-m="copy">Copy reference</button>';
    menu.hidden=false; place(menu, hb.getBoundingClientRect());
    return; }
  var m=e.target.closest('#menu button');
  if(m && menuB){ var b2=menuB, k=m.dataset.m; hideMenu();
    if(k==='comment') openComment(b2, null);
    else if(k==='src') openSrc(b2);
    else if(k==='del') deleteBlock(b2);
    else { var txt=FILE+' L'+b2.line; try{ navigator.clipboard.writeText(txt).then(function(){toast('Copied “'+txt+'”');}, function(){toast(txt);}); }catch(err){ toast(txt); } }
    return; }
  if(!e.target.closest('#menu') && !e.target.closest('#blkbtn')) hideMenu();
});

/* ---------- accept / reject popup on a mark ---------- */
var pop=document.createElement('div'); pop.id='menu2'; pop.className='popmenu'; pop.hidden=true; document.body.appendChild(pop);
pop.style.cssText='position:fixed;z-index:30';
pop.innerHTML='';
function hidePop(){ pop.hidden=true; $$('.tc.sel').forEach(function(x){x.classList.remove('sel');}); }
document.addEventListener('click', function(e){
  var t=e.target.closest('.tc');
  if(t && t.isContentEditable && mode==='edit') return;   // typing into an insertion
  if(t && !document.body.classList.contains('v-final') && !document.body.classList.contains('v-original')){
    e.preventDefault(); hideMenu(); hidePop();
    var k=+t.dataset.k, m=MK[k]; if(!m) return;
    markEls(k).forEach(function(x){ x.classList.add('sel'); });
    var r=resolve[k], h='<div class="sub">'+esc(m.kind==='highlight'?'comment':m.kind)+(m.id?' · '+esc(who(m.id)):'')+' · L'+m.line+'</div>';
    if(m.kind==='comment' || m.kind==='highlight'){
      h+='<div class="sub" style="color:var(--fg);font-size:12px;max-width:22rem;white-space:normal">'+esc(texToPlain(commentText(m)||''))+'</div>';
      h+= r ? '<button data-p="undo">Undo resolve</button>' : '<button data-p="resolve">Resolve (remove comment)</button>';
    } else {
      h+= r ? '<button data-p="undo">Undo '+r+'</button>' : '<button data-p="accept">Accept</button><button data-p="reject">Reject</button>';
    }
    pop.innerHTML=h; pop.dataset.k=k; pop.hidden=false; place(pop, t.getBoundingClientRect());
    return;
  }
  var p=e.target.closest('#menu2 button');
  if(p){ var k2=+pop.dataset.k, a=p.dataset.p; if(a==='undo') delete resolve[k2]; else resolve[k2]=a;
    hidePop(); var mb=MK[k2].blk; if(mb) render(mb); refresh(); return; }
  if(!e.target.closest('#menu2')) hidePop();
});

/* ---------- selection → comment ---------- */
var selbtn=$('#selbtn'), selB=null, selInfo=null;
/* on touch screens the iPhone's own Copy/Look Up pop-up sits next to the selection, so the
   Comment button goes to a bar at the bottom of the screen (above the keyboard when it is up) */
var TOUCH = window.matchMedia && matchMedia('(pointer: coarse)').matches;
if(TOUCH){ selbtn.classList.add('bar'); selbtn.textContent='Comment on selection'; }
function placeSelBar(){
  var vv=window.visualViewport, bottomGap = vv ? Math.max(0, innerHeight-(vv.offsetTop+vv.height)) : 0;
  selbtn.style.left=''; selbtn.style.top='';
  selbtn.style.bottom=(bottomGap+14)+'px';
}
function prefixCount(b, node, off, partialBack){
  var r=document.createRange(); r.setStart(b.el, 0); r.setEnd(node, off);
  var f=r.cloneContents(), n=toks(f).length;
  if(partialBack){ var txt=f.textContent; if(n && txt && !/\s$/.test(txt)) n--; }
  return n;
}
function checkSel(){
  var s=getSelection(); if(!s || s.isCollapsed || !s.rangeCount){ selbtn.hidden=true; return; }
  var rg=s.getRangeAt(0);
  var node=rg.commonAncestorContainer; node = node.nodeType===1 ? node : node.parentElement;
  var el=node && node.closest && node.closest('.blk'); var q=norm(s.toString());
  if(!el || !q){ selbtn.hidden=true; return; }
  var b=el._b, i=prefixCount(b, rg.startContainer, rg.startOffset, true), j=prefixCount(b, rg.endContainer, rg.endOffset, false);
  if(j<=i){ selbtn.hidden=true; return; }
  selB=b; selInfo={range:[i,j], quote:q.length>300?q.slice(0,300)+'…':q};
  var r=rg.getBoundingClientRect();
  if(TOUCH){ placeSelBar(); selbtn.hidden=false; return; }
  selbtn.style.left=Math.min(innerWidth-120, Math.max(6, r.right-50))+'px'; selbtn.style.top=Math.min(innerHeight-40, r.bottom+6)+'px'; selbtn.hidden=false;
}
document.addEventListener('mouseup', function(e){ if(e.target===selbtn) return; setTimeout(checkSel, 0); });
var selT; document.addEventListener('selectionchange', function(){ clearTimeout(selT); selT=setTimeout(checkSel, 300); });  // touch screens
document.addEventListener('keyup', function(e){ if(e.shiftKey) checkSel(); });
window.addEventListener('scroll', function(){ if(!TOUCH) selbtn.hidden=true; }, {passive:true});
if(window.visualViewport){ visualViewport.addEventListener('resize', function(){ if(TOUCH && !selbtn.hidden) placeSelBar(); }); visualViewport.addEventListener('scroll', function(){ if(TOUCH && !selbtn.hidden) placeSelBar(); }); }
selbtn.addEventListener('mousedown', function(e){ e.preventDefault(); });
selbtn.addEventListener('pointerdown', function(e){ e.preventDefault(); });
selbtn.onclick=function(){
  selbtn.hidden=true; if(!selB) return;
  var b=selB, info=selInfo;
  if(document.activeElement && document.activeElement._b) document.activeElement.blur();
  if(b.edit || b.srcEdit!=null){ toast('This paragraph has an unsaved edit: the comment goes on the whole paragraph'); info={range:null, quote:info.quote}; }
  // clear the page selection first: in Safari/WebKit clearing it afterwards also removes
  // the cursor from the comment field
  try{ getSelection().removeAllRanges(); }catch(e){}
  openComment(b, info);
};

/* ---------- pending panel ---------- */
function flash(b){ var a=anchorOf(b); a.scrollIntoView({block:'center', behavior:'smooth'}); b.el.classList.remove('flash'); void b.el.offsetWidth; b.el.classList.add('flash'); }
function fillPanel(){
  var rows='';
  order.forEach(function(b){
    if(b.edit) rows+='<div class="row" data-go="'+b.id+'"><span class="k">L'+b.line+'</span><span class="v diff">Edit: '+diffHTML(b.before, b.edit.after, 3).replace(/^<span class="gap"> … <\/span>/,'…')+'</span></div>';
    if(b.srcEdit!=null) rows+='<div class="row" data-go="'+b.id+'"><span class="k">L'+b.line+'</span><span class="v diff">LaTeX: '+diffHTML(norm(b.src), norm(b.srcEdit), 3).replace(/^<span class="gap"> … <\/span>/,'…')+'</span></div>';
    b.comments.forEach(function(c){ rows+='<div class="row" data-go="'+b.id+'"><span class="k">L'+b.line+'</span><span class="v">Comment: '+esc(c.text.slice(0,140))+'</span></div>'; });
    Object.keys(b.markEdits||{}).forEach(function(k){ rows+='<div class="row" data-go="'+b.id+'"><span class="k">L'+b.line+'</span><span class="v diff">Insertion: '+diffHTML(texToPlain(MK[k].orig), texToPlain(b.markEdits[k]), 3)+'</span></div>'; });
  });
  Object.keys(resolve).forEach(function(k){ var m=MK[k]; rows+='<div class="row" data-gok="'+k+'"><span class="k">L'+m.line+'</span><span class="v">'+esc(resolve[k][0].toUpperCase()+resolve[k].slice(1))+' '+esc(m.kind==='highlight'?'comment':m.kind)+esc(byWho(m.id))+'</span></div>'; });
  var open = MK.filter(function(m, k){ return !resolve[k] && m.kind!=='comment' && m.kind!=='highlight'; }).length;
  $('#panel .box').innerHTML = (rows||'<div class="empty">No unsaved changes.</div>')+
    '<div class="foot">'+(open?'<button class="btn" data-all="accept">Accept all '+open+' changes</button> <button class="btn" data-all="reject">Reject all</button><br><br>':'')+
    'Nothing is written to '+esc(FILE)+' until you click <b>Save to .tex</b> (⌘S).</div>';
}
$('#pend').onclick=function(){ var p=$('#panel'); p.hidden=!p.hidden; if(!p.hidden) fillPanel(); };
document.addEventListener('click', function(e){
  var all=e.target.closest('[data-all]');
  if(all){ MK.forEach(function(m, k){ if(!resolve[k] && m.kind!=='comment' && m.kind!=='highlight') resolve[k]=all.dataset.all; }); order.forEach(function(b){ if(b.marks) render(b); }); refresh(); return; }
  var r=e.target.closest('[data-go]'); if(r){ $('#panel').hidden=true; flash(blocks[r.dataset.go]); return; }
  var rk=e.target.closest('[data-gok]'); if(rk){ $('#panel').hidden=true; var el=markEls(rk.dataset.gok)[0]; if(el) el.scrollIntoView({block:'center', behavior:'smooth'}); return; }
  if(!e.target.closest('#panel') && !e.target.closest('#pend')) $('#panel').hidden=true;
});

/* ---------- author ---------- */
function showAuthor(){ $('#whoid').textContent = author.id || ''; $('#who').title = author.id ? 'Author for new changes: '+(author.name||author.id)+' ('+author.id+')' : 'Set the author for new changes'; }
fetch('api/author').then(function(r){ return r.json(); }).then(function(a){
  if(a && a.id){ author=a; store('korrektur:author', a); showAuthor(); }
  else if(author.id) fetch('api/author', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(author)});
}).catch(function(){});
$('#who').onclick=function(){ var bx=$('#authorbox'); bx.hidden=!bx.hidden; if(!bx.hidden){ $('#a-id').value=author.id; $('#a-name').value=author.name; $('#a-id').focus(); } };
function setAuthor(){
  var id=$('#a-id').value.trim().replace(/[^A-Za-z0-9_-]/g,''), nm=$('#a-name').value.trim();
  author={id:id, name:nm}; store('korrektur:author', author); showAuthor();
  fetch('api/author', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(author)}).catch(function(){}); $('#authorbox').hidden=true; order.forEach(function(b){ if(b.comments.length) render(b); });
}
$('#a-ok').onclick=setAuthor;
$('#authorbox').addEventListener('keydown', function(e){ if(e.key==='Enter'){ e.preventDefault(); setAuthor(); } if(e.key==='Escape') $('#authorbox').hidden=true; });

/* ---------- save ---------- */
var saving=false;
function items(){
  var out=[];
  order.forEach(function(b){
    var base={line:b.line, end:b.end, col:b.col, cut:b.cut, src:b.src};
    if(b.edit) out.push(Object.assign({id:'e'+b.hid, kind:'text', before:b.toks, after:b.edit.del ? [] : afterToks(b), track:b.edit.track}, base));
    Object.keys(b.mathEdits||{}).forEach(function(k){
      out.push(Object.assign({id:'q'+b.hid+'_'+k, kind:'math', toks:b.toks, k:+k, new:b.mathEdits[k].new}, base));
    });
    Object.keys(b.markEdits||{}).forEach(function(k){
      var r=resolve[k];
      if(r==='reject') return;   // rejecting drops the edit too
      out.push({id:'m'+hash(MK[k].text), kind:'markedit', k:+k, text:MK[k].text, new:b.markEdits[k], accept:r==='accept'});
    });
    if(b.srcEdit!=null) out.push(Object.assign({id:'s'+b.hid, kind:'source', new:b.srcEdit}, base));
    b.comments.forEach(function(c){ out.push(Object.assign({id:c.id, kind:'comment', tokens:b.toks, range:c.range, text:c.text}, base)); });
  });
  Object.keys(resolve).forEach(function(k){
    var mb=MK[k].blk; if(resolve[k]==='accept' && mb && mb.markEdits && mb.markEdits[k]!=null) return;   // sent as an accepted edit
    out.push({id:'r'+hash(MK[k].text), kind:'resolve', k:+k, text:MK[k].text, action:resolve[k]==='reject'?'reject':'accept'}); });
  return out;
}
function doSave(){
  if(saving || !count()) return;
  if(document.activeElement && document.activeElement._b) document.activeElement.blur();
  saving=true; $('#save').disabled=true; status('Saving…');
  var its=items();
  fetch('api/save', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({built:BUILT, author:author.id, name:author.name, items:its})})
  .then(function(r){ return r.json(); }).then(function(res){
    saving=false;
    var ok={}; res.ok.forEach(function(id){ ok[id]=1; });
    errors={}; res.failed.forEach(function(f){ errors[f.id]=f.reason; });
    order.forEach(function(b){
      if(b.edit && ok['e'+b.hid]) b.edit=null;
      if(b.srcEdit!=null && ok['s'+b.hid]) b.srcEdit=null;
      b.comments=b.comments.filter(function(c){ return !ok[c.id]; });
      Object.keys(b.markEdits||{}).forEach(function(k){ if(ok['m'+hash(MK[k].text)] || (resolve[k]==='reject' && ok['r'+hash(MK[k].text)])) delete b.markEdits[k]; });
      if(b.markEdits && !Object.keys(b.markEdits).length) b.markEdits=null;
      Object.keys(b.mathEdits||{}).forEach(function(k){ if(ok['q'+b.hid+'_'+k]) delete b.mathEdits[k]; });
      if(b.mathEdits && !Object.keys(b.mathEdits).length) b.mathEdits=null;
    });
    Object.keys(resolve).forEach(function(k){ if(ok['r'+hash(MK[k].text)] || ok['m'+hash(MK[k].text)]) delete resolve[k]; });
    persist();
    if(res.failed.length){
      var msg=res.ok.length+' saved, '+res.failed.length+' not saved: '+res.failed[0].reason;
      status(msg, true);
      if(res.ok.length){ store('korrektur:errors', errors); location.reload(); }
      else { order.forEach(render); refresh(); }
      return;
    }
    store('korrektur:flash', 'Saved '+res.ok.length+' change'+(res.ok.length>1?'s':'')+' to '+FILE);
    location.reload();
  }).catch(function(e){ saving=false; status('Save failed: '+((e&&e.message)||e), true); refresh(); });
}
$('#save').onclick=doSave;

/* ---------- follow the .tex on disk ---------- */
var banner=$('#banner');
setInterval(function(){
  if(saving) return;
  fetch('api/state').then(function(r){ return r.json(); }).then(function(s){
    if(s.built && s.built!==BUILT){
      if(!count() && !(document.activeElement && document.activeElement._b)) location.reload();
      else { banner.innerHTML=esc(FILE)+' changed on disk.<button type="button" id="rl">Reload</button>'; banner.hidden=false; $('#rl').onclick=function(){ persist(); location.reload(); }; }
    }
    if(s.error) status('Build failed: '+s.error.slice(0,120), true);
  }).catch(function(){ status('Server not running', true); });
}, 1500);

/* ---------- blocks whose words the server cannot map to the .tex: LaTeX editing only ---------- */
fetch('api/check', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({blocks:order.map(function(b){ return {id:b.id, src:b.src, toks:b.toks}; })})})
.then(function(r){ return r.json(); }).then(function(r){
  order.forEach(function(b){ if(b.noloc && r.bad.indexOf(b.id)<0) r.bad.push(b.id); });
  r.bad.forEach(function(id){ var b=blocks[id]; b.noloc=true; b.el.classList.add('noloc'); b.el.title='This paragraph can only be changed with “Edit LaTeX source” (paragraph menu ⋯)'; render(b); });
  window.__korrektur_bad = r.bad;
}).catch(function(){});

/* ---------- open on another device: QR code ---------- */
var QRLIB='https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.min.js', qrLoading=null;
function loadQR(){
  if(window.qrcode) return Promise.resolve();
  if(!qrLoading) qrLoading=new Promise(function(res, rej){ var sc=document.createElement('script'); sc.src=QRLIB; sc.onload=res; sc.onerror=rej; document.head.appendChild(sc); });
  return qrLoading;
}
function qrSVG(text){ var q=qrcode(0,'M'); q.addData(text); q.make(); return q.createSvgTag({cellSize:4, margin:0, scalable:true}); }
function showShare(){
  var box=$('#sharebox'), body=$('#share-body');
  box.hidden=false; body.innerHTML='<p>Loading…</p>';
  fetch('api/share').then(function(r){ return r.json(); }).then(function(s){
    if(!s.lan || !s.hosts || !s.hosts.length){
      body.innerHTML='<p>Sharing on the local network is off.</p><p>Turn it on in Korrektur on the Mac: <b>File › Share on Local Network</b>. Then this button shows a QR code for your iPhone, iPad or another computer.</p>';
      return;
    }
    var path=location.pathname, urls=s.hosts.map(function(h){ return 'http://'+h+':'+s.port+path+'?k='+encodeURIComponent(s.key); });
    var main=urls[0];
    body.innerHTML='<div class="qr" aria-label="QR code for '+esc(main)+'"></div><div class="url">'+esc(main)+'</div>'+
      (urls.length>1?'<div class="alt">or '+urls.slice(1).map(esc).join('<br>')+'</div>':'')+
      '<div class="formrow" style="justify-content:center"><button class="btn" type="button" id="share-copy">Copy link</button></div>'+
      '<p>Scan with the iPhone or iPad camera, or open the link on a computer on the same network. It opens this paper; anyone with the link can read and edit your papers.</p>';
    $('#share-copy').onclick=function(){ try{ navigator.clipboard.writeText(main).then(function(){ toast('Link copied'); }, function(){ toast('Select the link and copy it'); }); }catch(e){ toast('Select the link and copy it'); } };
    loadQR().then(function(){ $('.qr', body).innerHTML=qrSVG(main); }, function(){ $('.qr', body).innerHTML='<p style="color:#555">The QR code needs the internet to load; use the link.</p>'; });
  }).catch(function(){ body.innerHTML='<p>Could not ask the server.</p>'; });
}
$('#share').onclick=function(){ var b=$('#sharebox'); if(!b.hidden){ b.hidden=true; return; } showShare(); };
$('#share-x').onclick=function(){ $('#sharebox').hidden=true; };
document.addEventListener('keydown', function(e){ if(e.key==='Escape') $('#sharebox').hidden=true; });

/* ---------- contents: jump to a section ---------- */
function tocEntries(){
  return $$('main h2, main h3').filter(function(h){ return !h.closest('.abstract'); }).map(function(h, i){
    if(!h.id){ var sec=h.closest('section[id]'); if(sec) h.id=sec.id+'-h'; else h.id='toc-'+i; }
    var n=$('.secnum', h), num=n?n.textContent:'';
    var c=h.cloneNode(true); $$('.ln, .secnum', c).forEach(function(x){ x.parentNode.removeChild(x); });
    var title=norm(c.textContent);
    return {h:h, id:h.id, num:num, title:title, lvl:h.tagName==='H3'?3:2};
  });
}
function showToc(){
  var box=$('#tocbox'), es=tocEntries();
  if(!es.length){ box.innerHTML='<div class="hd">No sections</div>'; box.hidden=false; return; }
  var y=scrollY+80, cur=null; es.forEach(function(e){ if(e.h.getBoundingClientRect().top+scrollY<=y) cur=e; });
  box.innerHTML='<div class="hd">Contents</div>'+es.map(function(e){
    return '<a href="#'+esc(e.id)+'" data-toc="'+esc(e.id)+'" class="l'+e.lvl+(e===cur?' cur':'')+'"><span class="n">'+esc(e.num)+'</span><span>'+esc(e.title)+'</span></a>';
  }).join('');
  box.hidden=false;
  var c=$('a.cur', box); if(c) c.scrollIntoView({block:'center'});
}
$('#toc').onclick=function(){ var b=$('#tocbox'); if(!b.hidden){ b.hidden=true; return; } $('#sharebox').hidden=true; belowBar(b); showToc(); };
/* popups open just below the toolbar, however many rows it has */
function belowBar(box){ box.style.top=Math.round($('#bar').getBoundingClientRect().bottom+6)+'px'; }
['#share', '#who'].forEach(function(sel){ $(sel).addEventListener('click', function(){ belowBar($('#sharebox')); belowBar($('#authorbox')); }); });
document.addEventListener('click', function(e){
  var a=e.target.closest('[data-toc]');
  if(a){ e.preventDefault(); $('#tocbox').hidden=true; var h=document.getElementById(a.dataset.toc);
    if(h) window.scrollTo(0, h.getBoundingClientRect().top+scrollY-$('#bar').getBoundingClientRect().height-10);
    return; }
  if(!e.target.closest('#tocbox') && !e.target.closest('#toc')) $('#tocbox').hidden=true;
});
document.addEventListener('keydown', function(e){ if(e.key==='Escape') $('#tocbox').hidden=true; });

/* ---------- previews of citations and cross-references (hover, or tap on a touch screen) ---------- */
var rp=document.createElement('div'); rp.id='refpop'; rp.hidden=true; rp.setAttribute('role','tooltip'); document.body.appendChild(rp);
var rpLink=null, rpShowT=null, rpHideT=null;
function cleanClone(el){
  var c=el.cloneNode(true);
  $$('.ln, .figx, .blk-ui, button, mjx-assistive-mml', c).forEach(function(x){ x.parentNode.removeChild(x); });
  [c].concat($$('*', c)).forEach(function(x){ x.removeAttribute('id'); x.removeAttribute('contenteditable'); x.classList && x.classList.remove('blk','edited','flash','target','err','noloc'); });
  return c;
}
function previewFor(id){
  var t=document.getElementById(id); if(!t) return null;
  var box=document.createElement('div'), head='', body=null;
  if(/^ref-/.test(id) && t.tagName==='LI'){
    var n=Array.prototype.indexOf.call(t.parentNode.children, t)+1;
    head='Reference '+n; body=cleanClone(t); body=Array.prototype.slice.call(body.childNodes);
  } else if(t.tagName==='FIGURE'){
    head='Figure'; var img=$('img', t), cap=$('figcaption', t);
    body=[]; if(img){ var i=img.cloneNode(); i.removeAttribute('id'); i.className='rpimg'; body.push(i); }
    if(cap) body.push(cleanClone(cap));
  } else if(t.tagName==='TABLE'){
    head='Table'; var tb=cleanClone(t); var w=document.createElement('div'); w.className='rptable'; w.appendChild(tb); body=[w];
  } else if(/^H[1-6]$/.test(t.tagName)){
    head='Section'; body=[cleanClone(t)];
    var nx=t.nextElementSibling; while(nx && !/^(P)$/.test(nx.tagName) && !/^H[1-6]$/.test(nx.tagName)) nx=nx.nextElementSibling;
    if(nx && nx.tagName==='P') body.push(cleanClone(nx));
  } else {
    // equations and propositions: an empty anchor right before the thing itself
    var nxt=t.nextElementSibling;
    if(nxt && nxt.classList.contains('math')){ head='Equation'; body=[cleanClone(nxt)]; }
    else { var p=t.closest('p, li, div'); head=/^prop:/.test(id)?'Proposition':''; body=[cleanClone(p||t)]; }
  }
  if(!body || !body.length) return null;
  box.innerHTML=head ? '<div class="rphd">'+esc(head)+'</div>' : '';
  var bd=document.createElement('div'); bd.className='rpbd'; body.forEach(function(x){ bd.appendChild(x); }); box.appendChild(bd);
  box.insertAdjacentHTML('beforeend', '<a class="rpgo" href="#'+esc(id)+'">Go to '+esc(head ? head.toLowerCase().replace(/ \d+$/,'') : 'it')+' →</a>');
  return box;
}
function refTarget(a){
  if(!a || !a.getAttribute) return null;
  var h=a.getAttribute('href')||''; if(h.charAt(0)!=='#' || h.length<2) return null;
  if(a.closest('#refpop, #tocbox, #panel, #bar')) return null;
  var id=decodeURIComponent(h.slice(1));
  return document.getElementById(id) ? id : null;
}
function showRef(a, id){
  clearTimeout(rpHideT);
  var box=previewFor(id); if(!box) return;
  rp.innerHTML=''; rp.appendChild(box); rpLink=a; rp.hidden=false;
  var r=a.getBoundingClientRect(), W=document.documentElement.clientWidth, w=rp.offsetWidth, h=rp.offsetHeight;
  var x=Math.max(8, Math.min(W-w-8, r.left+r.width/2-w/2));
  var below=r.bottom+8+h < innerHeight || r.top-8-h < 0;
  rp.style.left=(x+scrollX)+'px'; rp.style.top=((below ? r.bottom+8 : r.top-8-h)+scrollY)+'px';
}
function hideRef(){ clearTimeout(rpShowT); rp.hidden=true; rpLink=null; }
document.addEventListener('mouseover', function(e){
  if(TOUCH_REF) return;
  if(e.target.closest && e.target.closest('#refpop')){ clearTimeout(rpHideT); return; }
  var a=e.target.closest && e.target.closest('main a[href^="#"]'), id=refTarget(a);
  if(!id){ if(!rp.hidden){ clearTimeout(rpHideT); rpHideT=setTimeout(hideRef, 250); } return; }
  if(a===rpLink && !rp.hidden){ clearTimeout(rpHideT); return; }
  clearTimeout(rpShowT); rpShowT=setTimeout(function(){ showRef(a, id); }, 220);
});
document.addEventListener('mouseout', function(e){
  if(TOUCH_REF) return;
  var a=e.target.closest && e.target.closest('main a[href^="#"]');
  if(a){ clearTimeout(rpShowT); clearTimeout(rpHideT); rpHideT=setTimeout(hideRef, 250); }
});
var TOUCH_REF = window.matchMedia && matchMedia('(pointer: coarse)').matches;
document.addEventListener('click', function(e){
  var go=e.target.closest('#refpop .rpgo');
  if(go){ e.preventDefault(); var id=go.getAttribute('href').slice(1); hideRef(); var t=document.getElementById(decodeURIComponent(id));
    if(t){ window.scrollTo(0, t.getBoundingClientRect().top+scrollY-$('#bar').getBoundingClientRect().height-12); t.classList.add('rpflash'); setTimeout(function(){ t.classList.remove('rpflash'); }, 1600); }
    return; }
  if(e.target.closest('#refpop')) return;
  var a=e.target.closest('main a[href^="#"]'), id=refTarget(a);
  if(id && TOUCH_REF && a!==rpLink){ e.preventDefault(); showRef(a, id); return; }   // first tap previews, "Go to" jumps
  if(id && !TOUCH_REF){ hideRef(); return; }
  if(!rp.hidden) hideRef();
}, true);
window.addEventListener('scroll', function(){ if(!rp.hidden && !TOUCH_REF) hideRef(); }, {passive:true});
document.addEventListener('keydown', function(e){ if(e.key==='Escape') hideRef(); });

/* ---------- formulas: click one in Edit mode to edit its LaTeX (not tracked) ---------- */
function setMath(span, tex){   // show `tex` in a formula span and typeset it again
  var M=window.MathJax, disp=span.classList.contains('display');
  try{ if(M && M.typesetClear) M.typesetClear([span]); }catch(e){}
  span.dataset.tex=tex; span.textContent=(disp?'\\[':'\\(')+tex+(disp?'\\]':'\\)');
  typeset(span);
}
function mathSpans(b){   // the block's formulas that come from the .tex, with their token index
  var out=[], idx=[];
  b.toks.forEach(function(t, i){ if(t[0]==='a' && t[1]==='math') idx.push(i); });
  $$('span.math', b.el).filter(function(s){ return !s.closest('.tc') && !s.classList.contains('newmath'); })
    .forEach(function(s, n){ if(idx[n]!=null) out.push([s, idx[n]]); });
  return out;
}
function spanFor(b, k){ var x=mathSpans(b).filter(function(p){ return p[1]===+k; })[0]; return x ? x[0] : null; }
function previewTex(body, pre, tex0){
  var t=body.replace(/\\label\{[^}]*\}/g,'').trim();
  var m=/^\\begin\{([A-Za-z]+)\*?\}/.exec(pre||'');
  if(m && /^(align|flalign|alignat|eqnarray|multline)$/.test(m[1])) t='\\begin{aligned}'+t+'\\end{aligned}';
  else if(m && m[1]==='gather') t='\\begin{gathered}'+t+'\\end{gathered}';
  var tag=/\\tag\{[^}]*\}/.exec(tex0||''); if(tag && pre && pre!=='$' && pre!=='\\(') t+=tag[0];
  return t;
}
var med=document.createElement('div'); med.id='mathed'; med.hidden=true; med.setAttribute('role','dialog');
med.innerHTML='<div class="hd"><span class="tag">Formula</span> <span class="where"></span><span class="acts"><span class="sp">not tracked</span></span></div>'+
  '<div class="medrow"><span class="dl pre"></span><textarea spellcheck="false" autocapitalize="off" autocorrect="off" rows="1"></textarea><span class="dl suf"></span></div>'+
  '<div class="medprev"></div><div class="formrow"><span class="sp hint"></span><button class="btn" type="button" data-med="cancel">Cancel</button><button class="btn pri" type="button" data-med="keep">Keep</button></div>';
document.body.appendChild(med);
var medTa=$('textarea', med), medCur=null, medT=null;
function medFit(){ medTa.style.height='auto'; medTa.style.height=Math.min(240, medTa.scrollHeight+2)+'px'; }
function medPreview(){
  clearTimeout(medT);
  medT=setTimeout(function(){
    if(!medCur) return;
    var p=$('.medprev', med), t=previewTex(medTa.value, medCur.pre, medCur.tex0), disp=medCur.disp;
    try{ if(window.MathJax && MathJax.typesetClear) MathJax.typesetClear([p]); }catch(e){}
    p.textContent=(disp?'\\[':'\\(')+t+(disp?'\\]':'\\)'); typeset(p);
  }, 150);
}
function placeMed(){
  if(med.hidden || !medCur) return;
  var bar=$('#bar').getBoundingClientRect().bottom, vv=window.visualViewport, vh=vv?vv.height:innerHeight, vt=vv?vv.offsetTop:0;
  var h=med.offsetHeight, W=document.documentElement.clientWidth, w=med.offsetWidth;
  var r=medCur.span.getBoundingClientRect(), top;
  if(TOUCH_REF) top=Math.max(bar+6, vt+8);                     // phones: near the top, clear of the keyboard
  else { top=r.bottom+8; if(top+h>innerHeight-8) top=Math.max(bar+6, r.top-h-8); }
  med.style.top=Math.round(Math.min(top, vt+vh-h-8))+'px';
  med.style.left=Math.round(Math.max(8, Math.min(W-w-8, TOUCH_REF ? (W-w)/2 : r.left)))+'px';
}
window.addEventListener('resize', placeMed); window.addEventListener('scroll', placeMed, {passive:true});
if(window.visualViewport) visualViewport.addEventListener('resize', placeMed);
function openMath(span){
  var b=blkAt(span); if(!b || b.noloc || b.del) return;
  var isNew=span.classList.contains('newmath'), k=null;
  if(!isNew){ var pair=mathSpans(b).filter(function(p){ return p[0]===span; })[0]; if(!pair){ toast('This formula can only be changed with Edit LaTeX source'); return; } k=pair[1]; }
  var disp=span.classList.contains('display');
  medCur={b:b, span:span, k:k, isNew:isNew, disp:disp, pre:disp?'\\[':'$', suf:disp?'\\]':'$', tex0:span.dataset.tex0||span.dataset.tex, body0:null};
  var cur=medCur;
  function show(body){
    if(medCur!==cur) return;
    $('.pre', med).textContent=cur.pre; $('.suf', med).textContent=cur.suf;
    $('.where', med).textContent=cur.isNew ? '· new, unsaved' : '· L'+b.line+(b.end>b.line?'–'+b.end:'');
    $('.hint', med).textContent=cur.disp ? '⌘/Ctrl+Enter keeps · Esc cancels' : 'Enter keeps · Esc cancels';
    med.classList.toggle('disp', cur.disp);
    medTa.value=body; med.hidden=false; span.classList.add('mathediting'); medFit(); placeMed(); medPreview();
    try{ medTa.focus({preventScroll:true}); }catch(e){ medTa.focus(); }
    medTa.setSelectionRange(medTa.value.length, medTa.value.length);
    [0, 80, 250].forEach(function(ms){ setTimeout(function(){ if(!med.hidden && medCur===cur && document.activeElement!==medTa){ try{ medTa.focus({preventScroll:true}); }catch(e){ medTa.focus(); } } }, ms); });
  }
  if(isNew){ cur.body0=span.dataset.tex; show(span.dataset.tex); return; }
  var me=(b.mathEdits||{})[k];
  if(me){ cur.pre=me.pre; cur.suf=me.suf; cur.body0=me.old; cur.disp=cur.disp || me.pre.charAt(0)==='\\' && me.pre!=='\\('; show(me.new); return; }
  // the formula's own LaTeX, as it is in the .tex (with its \label, environment …)
  show(span.dataset.tex0||'');   // something to look at while the source loads
  medTa.readOnly=true;
  fetch('api/mathsrc', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({src:b.src, toks:b.toks, k:k})})
  .then(function(r){ return r.json(); }).then(function(r){
    medTa.readOnly=false;
    if(medCur!==cur) return;
    if(r.error){ closeMath(false); toast('This formula can only be changed with Edit LaTeX source'); return; }
    cur.pre=r.pre; cur.suf=r.suf; cur.body0=r.body; show(r.body);
  }).catch(function(){ medTa.readOnly=false; closeMath(false); toast('Could not read the formula from the .tex'); });
}
function closeMath(keep){
  var cur=medCur; if(!cur) return;
  medCur=null; med.hidden=true; cur.span.classList.remove('mathediting'); clearTimeout(medT);
  if(!keep) return;
  var v=medTa.value.replace(/\s+$/,'').replace(/^\s+/,'');
  if(!v){ toast('A formula cannot be empty: delete it in the text or with Edit LaTeX source'); return; }
  var b=cur.b;
  if(cur.isNew){ if(v!==cur.body0){ setMath(cur.span, v); commit(b); } return; }
  b.mathEdits=b.mathEdits||{};
  if(v===cur.body0){ delete b.mathEdits[cur.k]; setMath(cur.span, cur.tex0); cur.span.classList.remove('mathedited'); }
  else { b.mathEdits[cur.k]={new:v, old:cur.body0, pre:cur.pre, suf:cur.suf}; setMath(cur.span, previewTex(v, cur.pre, cur.tex0)); cur.span.classList.add('mathedited'); }
  if(!Object.keys(b.mathEdits).length) b.mathEdits=null;
  delete errors['q'+b.hid+'_'+cur.k];
  render(b); refresh();
}
function undoMathEdit(b, k){
  var s=spanFor(b, k); if(s){ setMath(s, s.dataset.tex0); s.classList.remove('mathedited'); }
  if(b.mathEdits) delete b.mathEdits[k]; if(b.mathEdits && !Object.keys(b.mathEdits).length) b.mathEdits=null;
  delete errors['q'+b.hid+'_'+k]; render(b); refresh();
}
med.addEventListener('click', function(e){ var x=e.target.closest('[data-med]'); if(x) closeMath(x.dataset.med==='keep'); });
medTa.addEventListener('input', function(){ medFit(); medPreview(); placeMed(); });
medTa.addEventListener('keydown', function(e){
  if(e.key==='Escape'){ e.preventDefault(); e.stopPropagation(); closeMath(false); return; }
  if(e.key==='Enter' && ((medCur && !medCur.disp && !e.shiftKey) || e.metaKey || e.ctrlKey)){ e.preventDefault(); closeMath(true); }
});
document.addEventListener('mousedown', function(e){ if(!med.hidden && !e.target.closest('#mathed') && !(medCur && medCur.span.contains(e.target))) closeMath(true); }, true);
document.addEventListener('click', function(e){
  if(mode!=='edit') return;
  var s=e.target.closest && e.target.closest('span.math');
  if(!s || !s.closest('.blk') || s.closest('.tc, #refpop, #sheet, #mathed, #figview')) return;
  e.preventDefault(); e.stopPropagation();
  if(medCur && medCur.span===s) return;
  closeMath(true); openMath(s);
}, true);

/* typing $…$ in the text turns it into a formula (the same rule as pandoc: no space just inside the dollars) */
document.addEventListener('input', function(e){
  if(mode!=='edit' || !e.data || e.data.indexOf('$')<0) return;
  var b=blkAt(e.target); if(!b) return;
  var s=getSelection(); if(!s || !s.rangeCount || !s.isCollapsed) return;
  var n=s.anchorNode, off=s.anchorOffset; if(!n || n.nodeType!==3) return;
  if(n.parentElement && n.parentElement.closest('.math, .tc:not(.tc-ed)')) return;
  // the last complete $…$ before the cursor: no space just inside the dollars, no digit right after
  var before=n.nodeValue.slice(0, off), re=/(^|[^\\$])\$([^\s$](?:[^$]*[^\s$\\])?)\$(?!\d)/g, m, last=null;
  while((m=re.exec(before))){ last=m; re.lastIndex=m.index+m[0].length; }
  if(!last) return;
  var start=last.index+last[1].length, end=last.index+last[0].length, tex=last[2];
  var tailLen=n.nodeValue.length-off, after=n.splitText(end), mid=n.splitText(start);   // n | mid="$tex$" | after
  var sp=document.createElement('span'); sp.className='math inline newmath'; sp.contentEditable='false'; sp.title='New formula: click to edit its LaTeX';
  sp.dataset.tex=tex; sp.textContent='\\('+tex+'\\)';
  mid.parentNode.replaceChild(sp, mid);
  // keep the cursor where it was: after the text typed behind the formula
  var z=document.createTextNode('​'); after.parentNode.insertBefore(z, after);
  var r=document.createRange();
  if(after.nodeValue.length>tailLen) r.setStart(after, after.nodeValue.length-tailLen); else r.setStart(z, 1);
  r.collapse(true); s.removeAllRanges(); s.addRange(r);
  typeset(sp);
});

/* ---------- wide tables scroll inside the page instead of widening it ---------- */
$$('main table').forEach(function(t){
  if(t.parentElement.classList.contains('tablewrap')) return;
  var w=document.createElement('div'); w.className='tablewrap'; t.parentNode.insertBefore(w, t); w.appendChild(t);
});

/* ---------- start ---------- */

var INAPP=false;
try{ if(/[?&]app=1/.test(location.search)) sessionStorage.setItem('korrektur:app','1'); INAPP=!!sessionStorage.getItem('korrektur:app'); }catch(e){ INAPP=/[?&]app=1/.test(location.search); }
if(INAPP){ document.body.classList.add('inapp'); $('#home').href='../../?app=1'; }
window.__korrektur = {toks:toks, tokText:tokText, blocks:blocks, commit:function(id){ commit(blocks[id]); }, path:SRC.path||'', file:FILE};

/* ---------- Mac app: the toolbar's empty space drags the window (the app has no title bar) ---------- */
var NATIVE = window.webkit && webkit.messageHandlers && webkit.messageHandlers.korrektur;
function postDrag(){
  if(!NATIVE) return;
  if(document.documentElement.classList.contains('fvopen') || !$('#sheet').hidden){ NATIVE.postMessage({cmd:'drag', drag:[], holes:[]}); return; }
  var bar=$('#bar'), r=bar.getBoundingClientRect(), holes=[];
  $$('a, button, input, label, select, textarea, .seg', bar).forEach(function(x){ var q=x.getBoundingClientRect(); if(q.width) holes.push([q.left, q.top, q.width, q.height]); });
  NATIVE.postMessage({cmd:'drag', drag:[[r.left, r.top, r.width, r.height]], holes:holes});
}
window.addEventListener('resize', postDrag); setTimeout(postDrag, 50); setTimeout(postDrag, 800);
if(window.MutationObserver) new MutationObserver(function(){ clearTimeout(postDrag.t); postDrag.t=setTimeout(postDrag, 120); }).observe($('#bar'), {subtree:true, childList:true, attributes:true, characterData:true});

/* ---------- figures: expand to the whole screen, with zoom ---------- */
var FIGX='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/></svg>';
$$('main figure').forEach(function(f){
  var img=$('img', f); if(!img) return;
  f.classList.add('zfig');
  var b=document.createElement('button'); b.type='button'; b.className='figx'; b.title='Expand figure'; b.setAttribute('aria-label','Expand figure'); b.innerHTML=FIGX;
  b.contentEditable='false';
  f.insertBefore(b, f.firstChild);
  b.addEventListener('click', function(e){ e.preventDefault(); e.stopPropagation(); openFig(f); });
  img.addEventListener('click', function(){ openFig(f); });
});
var fv=null, fz={s:1, x:0, y:0, w:0, h:0};
function figViewer(){
  if(fv) return fv;
  fv=document.createElement('div'); fv.id='figview'; fv.hidden=true; fv.setAttribute('role','dialog'); fv.setAttribute('aria-modal','true');
  fv.innerHTML='<div class="fvstage"><img alt=""></div>'+
    '<div class="fvbar"><button type="button" data-z="out" title="Zoom out (−)">−</button><span class="fvpct">100%</span><button type="button" data-z="in" title="Zoom in (+)">+</button>'+
    '<button type="button" data-z="fit" title="Fit to screen (0)">Fit</button><button type="button" data-z="close" title="Close (Esc)">✕</button></div><div class="fvcap"></div>';
  document.body.appendChild(fv);
  var stage=$('.fvstage', fv), im=$('img', fv);
  function apply(){ im.style.transform='translate('+fz.x+'px,'+fz.y+'px) scale('+fz.s+')'; $('.fvpct', fv).textContent=Math.round(fz.s*100)+'%'; }
  function zoomAt(ns, px, py){
    ns=Math.max(0.25, Math.min(16, ns));
    fz.x = px-(px-fz.x)*(ns/fz.s); fz.y = py-(py-fz.y)*(ns/fz.s); fz.s=ns; apply();
  }
  function center(){ var W=stage.clientWidth, H=stage.clientHeight; return [W/2, H/2]; }
  fv.fit=function(){
    var W=stage.clientWidth, H=stage.clientHeight, nw=im.naturalWidth||fz.w||W, nh=im.naturalHeight||fz.h||H;
    var k=Math.min(W*0.94/nw, H*0.94/nh);
    im.style.width=nw+'px'; im.style.height=nh+'px';
    fz.s=k; fz.x=(W-nw*k)/2; fz.y=(H-nh*k)/2; apply();
  };
  fv.addEventListener('click', function(e){
    var b=e.target.closest('[data-z]'); if(!b) return;
    var c=center(), z=b.dataset.z;
    if(z==='in') zoomAt(fz.s*1.4, c[0], c[1]); else if(z==='out') zoomAt(fz.s/1.4, c[0], c[1]);
    else if(z==='fit') fv.fit(); else closeFig();
  });
  stage.addEventListener('wheel', function(e){
    e.preventDefault();
    var r=stage.getBoundingClientRect(), k=Math.exp(-e.deltaY*(e.ctrlKey?0.01:0.0025));
    zoomAt(fz.s*k, e.clientX-r.left, e.clientY-r.top);
  }, {passive:false});
  // trackpad pinch in Safari / the Mac app
  var g0=1;
  stage.addEventListener('gesturestart', function(e){ e.preventDefault(); g0=fz.s; });
  stage.addEventListener('gesturechange', function(e){ e.preventDefault(); var r=stage.getBoundingClientRect(); zoomAt(g0*e.scale, e.clientX-r.left, e.clientY-r.top); });
  // drag to pan, two fingers to pinch
  var pts={}, last=null, pinch=null;
  stage.addEventListener('pointerdown', function(e){ stage.setPointerCapture(e.pointerId); pts[e.pointerId]=[e.clientX, e.clientY]; last=[e.clientX, e.clientY]; pinch=null; });
  stage.addEventListener('pointermove', function(e){
    if(!pts[e.pointerId]) return;
    pts[e.pointerId]=[e.clientX, e.clientY];
    var ids=Object.keys(pts), r=stage.getBoundingClientRect();
    if(ids.length>=2){
      var a=pts[ids[0]], b=pts[ids[1]], d=Math.hypot(a[0]-b[0], a[1]-b[1]), mx=(a[0]+b[0])/2-r.left, my=(a[1]+b[1])/2-r.top;
      if(pinch){ zoomAt(pinch.s*d/pinch.d, mx, my); fz.x+=mx-pinch.mx; fz.y+=my-pinch.my; apply(); }
      pinch={d:d, s:fz.s, mx:mx, my:my};
      return;
    }
    if(last){ fz.x+=e.clientX-last[0]; fz.y+=e.clientY-last[1]; last=[e.clientX, e.clientY]; apply(); }
  });
  function up(e){ delete pts[e.pointerId]; pinch=null; var ids=Object.keys(pts); last=ids.length ? pts[ids[0]] : null; }
  stage.addEventListener('pointerup', up); stage.addEventListener('pointercancel', up);
  stage.addEventListener('dblclick', function(e){ var r=stage.getBoundingClientRect(); zoomAt(fz.s<1.5*fz.fitS ? fz.s*2.5 : fz.fitS, e.clientX-r.left, e.clientY-r.top); });
  document.addEventListener('keydown', function(e){
    if(fv.hidden) return;
    var c=center();
    if(e.key==='Escape'){ e.stopPropagation(); closeFig(); }
    else if(e.key==='+' || e.key==='='){ zoomAt(fz.s*1.4, c[0], c[1]); }
    else if(e.key==='-'){ zoomAt(fz.s/1.4, c[0], c[1]); }
    else if(e.key==='0'){ fv.fit(); }
  }, true);
  window.addEventListener('resize', function(){ if(!fv.hidden) fv.fit(); });
  return fv;
}
function openFig(f){
  var v=figViewer(), src=$('img', f), im=$('.fvstage img', v);
  var cap=$('figcaption', f), c=cap ? cap.cloneNode(true) : null;
  if(c) $$('.ln', c).forEach(function(x){ x.parentNode.removeChild(x); });
  $('.fvcap', v).textContent = c ? norm(c.textContent) : '';
  var r=src.getBoundingClientRect(); fz.w=r.width; fz.h=r.height;
  v.hidden=false; document.documentElement.classList.add('fvopen');
  im.onload=function(){ v.fit(); fz.fitS=fz.s; };
  im.src=src.currentSrc || src.src;
  postDrag();
  if(im.complete){ v.fit(); fz.fitS=fz.s; }
}
function closeFig(){ if(fv){ fv.hidden=true; document.documentElement.classList.remove('fvopen'); } if(typeof postDrag==='function') postDrag(); }
var e0=store('korrektur:errors'); if(e0){ errors=e0; store('korrektur:errors', null);
  var nf=Object.keys(e0).length; status(nf+' change'+(nf>1?'s':'')+' not saved, see the red notes', true);
}
var f0=store('korrektur:flash'); if(f0){ store('korrektur:flash', null); setTimeout(function(){ toast(f0); }, 300); status('Saved'); }
showAuthor();
setMode(store('korrektur:mode')==='edit' ? 'edit' : 'read');
setView(store('korrektur:view')||'markup');
order.forEach(render); refresh();
})();
