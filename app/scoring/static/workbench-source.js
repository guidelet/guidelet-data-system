"use strict";
window.ScoringWorkbenchSource = function({form,state,catalog,targets,active,ids,lines,ranges,label,attach,readOnly,getMask,setMask,onAdvice}) {
  const data=JSON.parse(document.getElementById('template-data').textContent),scroll=document.querySelector('.source-scroll'),view=document.getElementById('code-view');
  const rawLines=data.code?data.code.replace(/\r\n|\r/g,'\n').split('\n'):[];if(rawLines.at(-1)==='')rawLines.pop();
  const notice=document.getElementById('template-notice'),mode=document.getElementById('template-mode');
  const candidates=[...data.candidates],expanded=new Set(),whyOpen=new Set(candidates.slice(0,1).map(c=>c.id)),hintPositions={};
  const rows=new Map(),flash=new Set();let aids=data.aids,marking=null,first=null,roving=1,blankFold=false,allEvidence=false,revision=0,renderedFolding='';
  const color={B1:'#d9604a',B2:'#c59220',B3:'#4f7fb0'};
  function element(tag,className,text){const e=document.createElement(tag);if(className)e.className=className;if(text!==undefined)e.textContent=text;return e;}
  function button(text,action,mutable=false){const b=element('button','',text);b.type='button';b.disabled=mutable&&readOnly;b.onclick=action;return b;}
  function message(text){notice.hidden=!text;notice.textContent=text;}
  const excluded=n=>getMask().confirmed.some(r=>r.start<=n&&n<=r.end);
  function folding(){
    const evidence=new Set(Object.keys(state).flatMap(k=>ids(k).flatMap(id=>lines(k,id)||[])));
    const b3Target=active()==='B3'&&!!targets.B3;
    const protectedBlanks=[...evidence].filter(n=>!rawLines[n-1]?.trim()).sort((a,b)=>a-b);
    return {evidence,b3Target,enabled:blankFold&&!b3Target,key:JSON.stringify([blankFold,b3Target,protectedBlanks])};
  }
  function sites(evidence){const executable=new Set(aids.executable_lines),groups=[];for(const n of [...new Set(evidence)].sort((a,b)=>a-b)){const last=groups.at(-1);let separate=!last;if(last)for(let i=last.at(-1)+1;i<n;i++)if(executable.has(i)){separate=true;break;}if(separate)groups.push([n]);else last.push(n);}return groups;}
  function conflict(a,b){return [...new Set(Object.keys(state).flatMap(k=>ids(k).flatMap(id=>lines(k,id)||[])))].filter(n=>a<=n&&n<=b);}
  function visibleNumbers(){return [...view.querySelectorAll('.line-number')].filter(b=>!b.closest('[hidden]'));}
  function setRoving(n,focus=false,preventScroll=false){const numbers=visibleNumbers();const selected=numbers.find(b=>+b.dataset.line===n)||numbers[0];if(!selected)return;roving=+selected.dataset.line;numbers.forEach(b=>b.tabIndex=b===selected?0:-1);if(focus)selected.focus({preventScroll});}
  function jump(n){
    if(!Number.isInteger(n)||n<1||n>rawLines.length)return;
    const region=getMask().confirmed.find(r=>r.start<=n&&n<=r.end);if(region)expanded.add(`${region.start}:${region.end}`);
    flash.clear();flash.add(n);render();const row=rows.get(n);if(row){const a=scroll.getBoundingClientRect(),b=row.getBoundingClientRect();scroll.scrollTop+=b.top-a.top-scroll.clientHeight/2;}
    setRoving(n);document.getElementById('indentation-message').textContent=`Gợi ý: dòng ${n}. Chỉ điều hướng, không gắn bằng chứng.`;
  }
  function lineLink(n){return button(`dòng ${n}`,()=>jump(n));}
  function explanation(c){
    const box=element('div','template-explanation');box.dataset.explanation=c.id;
    const info=c.explanation;if(!info){box.append(element('p','','Đang đọc dấu hiệu từ code…'));return box;}
    box.append(element('h4','','Đoạn này làm gì?'));
    for(const signal of info.signals){const p=element('p','',signal.label+': ');if(!signal.lines.length)p.append('không thấy dấu hiệu');for(const n of signal.lines)p.append(lineLink(n));box.append(p);}
    box.append(element('h4','','Phần giải gọi tới nó ở đâu?'));
    for(const item of info.calls){const p=element('p','',`${item.kind==='class'?'Lớp':'Hàm'} ${item.name}${item.kind==='class'?'':'()'} · khai báo `);(item.declarations||[item.line]).forEach(n=>p.append(lineLink(n)));p.append(' · gọi ngoài khối: ');if(!item.calls.length)p.append('không thấy');item.calls.forEach(n=>p.append(lineLink(n)));box.append(p);}
    if(!info.calls.length)box.append(element('p','','Không thấy lớp/hàm trong khoảng này.'));
    box.append(element('h4','','Có dùng biến/mảng khai báo ngoài khối không?'));
    if(info.external.length)for(const item of info.external){const p=element('p','',`Dùng ${item.name} ở `);item.lines.forEach(n=>p.append(lineLink(n)));p.append(' · khai báo ');p.append(lineLink(item.declared_at));box.append(p);}
    else box.append(element('p','',info.warnings.length?'Không xác định được đầy đủ; kiểm thủ công.':'Không dùng biến nào khai báo ngoài khối'));
    box.append(element('h4','','Phép thử'),element('p','','Thay cả khối bằng I/O chuẩn (Scanner / cin / input()): phần giải có phải sửa logic không? Không → template. Hàm đọc còn làm việc riêng của đề (trừ 1 đổi chỉ số, dựng mảng/đồ thị) → giữ để chấm.'));
    return box;
  }
  function endMark(){marking=null;first=null;mode.hidden=true;document.getElementById('manual-template').setAttribute('aria-pressed','false');render();}
  function beginMark(candidate=null){if(readOnly)return;marking=candidate||{manual:true};first=null;mode.hidden=false;document.getElementById('template-mode-message').textContent='Bấm dòng đầu, rồi dòng cuối';document.getElementById('manual-template').setAttribute('aria-pressed','true');}
  async function fetchExplanation(c){try{const url=new URL(data.explanation_url,location.href);url.searchParams.set('start',c.start);url.searchParams.set('end',c.end);const response=await fetch(url);if(!response.ok)throw new Error('Không đọc được giải thích');c.explanation=await response.json();render();}catch(e){message(e.message);}}
  function changeMask(mask){setMask(mask);render();refresh();}
  function confirm(c){
    if(readOnly)return;const clash=conflict(c.start,c.end);if(clash.length){message(`Xung đột bằng chứng ở dòng ${ranges(clash)}. Tự gỡ bằng chứng hoặc sửa biên; không có dòng nào bị xóa.`);return;}
    if(Object.keys(state).some(k=>ids(k).some(id=>lines(k,id)===null))){message('Sửa số dòng bằng chứng không hợp lệ trước.');return;}
    if(getMask().confirmed.some(r=>c.start<=r.end&&c.end>=r.start)){message('Khoảng template chồng nhau.');return;}
    expanded.delete(`${c.start}:${c.end}`);changeMask({...getMask(),confirmed:[...getMask().confirmed,{start:c.start,end:c.end,source:c.source||'candidate'}]});
  }
  function candidateFor(r){let c=candidates.find(c=>c.start===r.start&&c.end===r.end);if(!c){c={...r,id:`manual:${r.start}:${r.end}`,source:r.source||'manual'};candidates.push(c);}return c;}
  function band(c,kind){
    const box=element('section',`template-band ${kind}`);box.dataset.region=`${c.start}:${c.end}`;
    box.append(element('b','',kind==='confirmed'?`Template đã loại khỏi B1, B2, B3 · dòng ${c.start}–${c.end} · ${c.end-c.start+1} dòng`:kind==='kept'?`Đã giữ để chấm · dòng ${c.start}–${c.end}`:`Nghi template · dòng ${c.start}–${c.end} · ${c.end-c.start+1} dòng`));
    if(kind==='confirmed'){
      const key=`${c.start}:${c.end}`;
      box.append(button(expanded.has(key)?'Thu gọn':'Mở xem',()=>{expanded.has(key)?expanded.delete(key):expanded.add(key);render();}));
      if(!data.locked)box.append(button('Hủy xác nhận',()=>{candidateFor(c);changeMask({...getMask(),confirmed:getMask().confirmed.filter(r=>r!==c)});},true));
    }else if(kind==='kept')box.append(button('Xem lại',()=>{changeMask({...getMask(),kept:getMask().kept.filter(id=>id!==c.id)});},true));
    else{
      const why=button('Vì sao nghi?',()=>{whyOpen.has(c.id)?whyOpen.delete(c.id):whyOpen.add(c.id);if(!c.explanation)fetchExplanation(c);render();});why.setAttribute('aria-expanded',String(whyOpen.has(c.id)));
      box.append(why,button('Xác nhận template',()=>confirm(c),true),button('Giữ để chấm',()=>changeMask({...getMask(),kept:[...new Set([...getMask().kept,c.id])]}),true),button('Sửa biên',()=>beginMark(c),true));
      if(whyOpen.has(c.id))box.append(explanation(c));
    }
    return box;
  }
  function choose(n,event){
    if(readOnly)return;
    if(!marking){attach(n,event.shiftKey);return;}
    if(first===null){first=n;document.getElementById('template-mode-message').textContent=`Đầu: dòng ${n}. Bấm dòng cuối`;render();return;}
    const a=Math.min(first,n),b=Math.max(first,n),clash=conflict(a,b);
    if(clash.length){document.getElementById('template-mode-message').textContent=`Xung đột bằng chứng dòng ${ranges(clash)}. Tự gỡ trước hoặc Hủy.`;return;}
    if(getMask().confirmed.some(r=>a<=r.end&&b>=r.start)){document.getElementById('template-mode-message').textContent='Khoảng này chồng template đã xác nhận; hãy Hủy.';return;}
    let c=marking;
    if(c.manual){c={id:`manual:${a}:${b}`,start:a,end:b,source:'manual'};candidates.push(c);}else{c.start=a;c.end=b;delete c.explanation;}
    whyOpen.add(c.id);endMark();fetchExplanation(c);refresh();
  }
  function render(){
    const focused=document.activeElement?.closest('#code-view .line-number'),y=scroll.scrollTop,x=scroll.scrollLeft;view.replaceChildren();rows.clear();
    const fold=folding();renderedFolding=fold.key;
    const blankButton=document.getElementById('blank-toggle');blankButton.setAttribute('aria-pressed',String(fold.enabled));blankButton.title=blankFold&&fold.b3Target?'Tạm bỏ gộp khi B3 đang có đích gắn dòng; rời B3 sẽ khôi phục.':'Chỉ đổi hiển thị; dòng bằng chứng luôn hiện; B3 chấm trên nguồn gốc.';
    const original=[...document.querySelectorAll('#source-code .code-line')],mask=getMask(),bands=new Map();
    const add=(c,kind)=>{if(!bands.has(c.start))bands.set(c.start,[]);bands.get(c.start).push([c,kind]);};
    mask.confirmed.forEach(r=>add(r,'confirmed'));
    // Retain manual kept regions across reloads without adding schema fields.
    mask.kept.forEach(id=>{if(!candidates.some(c=>c.id===id)){const match=id.match(/^manual:(\d+):(\d+)/);if(match)candidates.push({id,start:+match[1],end:+match[2],source:'manual'});}});
    for(const c of candidates)if(!mask.confirmed.some(r=>c.start<=r.end&&c.end>=r.start))add(c,mask.kept.includes(c.id)?'kept':'candidate');
    const findings=new Map();for(const finding of aids.indentation_findings||[])if(finding.line>0){if(!findings.has(finding.line))findings.set(finding.line,[]);findings.get(finding.line).push(finding.message);}
    const signalLines=new Set(candidates.filter(c=>!mask.kept.includes(c.id)&&!excluded(c.start)).flatMap(c=>c.explanation?.signals.flatMap(s=>s.lines)||[]));
    for(let n=1;n<=rawLines.length;n++){
      for(const [c,kind] of bands.get(n)||[])view.append(band(c,kind));
      const region=mask.confirmed.find(r=>r.start<=n&&n<=r.end);
      if(region&&!expanded.has(`${region.start}:${region.end}`))continue;
      if(fold.enabled&&!rawLines[n-1].trim()&&!fold.evidence.has(n)&&!flash.has(n)&&!bands.has(n)){
        const firstBlank=n;while(n<rawLines.length&&!rawLines[n].trim()&&!fold.evidence.has(n+1)&&!flash.has(n+1)&&!bands.has(n+1)&&!excluded(n+1))n++;
        const gap=element('div','blank-gap');gap.title=`${n-firstBlank+1} dòng trống ẩn · dòng ${firstBlank}–${n}`;gap.setAttribute('aria-label',gap.title);view.append(gap);continue;
      }
      const row=element('div','code-row');row.dataset.line=n;row.classList.toggle('confirmed-template',!!region);row.classList.toggle('suggestion-flash',flash.has(n));row.classList.toggle('template-signal',signalLines.has(n));row.classList.toggle('mark-start',marking&&first===n);
      const number=button(String(n),e=>choose(n,e));number.className='line-number';number.dataset.line=n;number.tabIndex=-1;number.setAttribute('aria-label',`Dòng ${n}`);number.title=findings.get(n)?.join('; ')||'Enter/Space: gắn dòng; ↑/↓: di chuyển';number.classList.toggle('indentation-finding',findings.has(n));
      if(findings.has(n))number.append(element('span','finding-marker',' !'));
      number.addEventListener('focus',()=>{roving=n;setRoving(n);document.getElementById('indentation-message').textContent=findings.get(n)?.join('; ')||'';});
      const cell=element('div','number-cell');cell.append(number,element('span','evidence-bars'));
      const content=element('span','code-cell');
      if(original[n-1])content.append(original[n-1].cloneNode(true));
      // The legacy renderer splits on LF only. A source with lone CR line
      // endings can have fewer highlighted spans than original source lines;
      // retain its original text rather than dropping a line in that case.
      else content.textContent=rawLines[n-1]||' ';
      row.append(cell,content,element('span','evidence-tags'));view.append(row);rows.set(n,row);
    }
    setRoving(roving,!!focused,true);paint();scroll.scrollTop=y;scroll.scrollLeft=x;
    view.querySelectorAll('.template-band').forEach(b=>b.style.width=Math.max(250,scroll.clientWidth-2)+'px');
  }
  function paint(){
    if(folding().key!==renderedFolding){render();return;}
    for(const [n,row] of rows){const tags=row.querySelector('.evidence-tags'),bars=row.querySelector('.evidence-bars');tags.replaceChildren();bars.replaceChildren();const present=[];
      for(const k of ['B1','B2','B3']){if(!allEvidence&&k!==active())continue;for(const id of ids(k))if(lines(k,id)?.includes(n)){const tag=element('span','',label(k,id));tag.style.color=color[k];tags.append(tag);if(!present.includes(k))present.push(k);}}
      for(const k of present){const bar=element('i');bar.style.background=color[k];bars.append(bar);}
      row.classList.toggle('has-evidence',!!present.length);row.dataset.evidence=tags.textContent;
    }
  }
  view.addEventListener('keydown',event=>{
    if(event.ctrlKey||event.metaKey)return;
    const number=event.target.closest('.line-number');if(!number)return;
    if(['ArrowUp','ArrowDown','Home','End'].includes(event.key)){event.preventDefault();event.stopImmediatePropagation();const buttons=visibleNumbers(),i=buttons.indexOf(number);const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:Math.max(0,Math.min(buttons.length-1,i+(event.key==='ArrowDown'?1:-1)));setRoving(+buttons[next].dataset.line,true);}
    else if(['Enter',' '].includes(event.key)){event.preventDefault();event.stopImmediatePropagation();choose(+number.dataset.line,event);}
  });
  document.getElementById('manual-template').onclick=()=>marking?endMark():beginMark();document.getElementById('template-cancel').onclick=endMark;
  document.getElementById('manual-template').disabled=readOnly||data.locked===true;
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&marking){event.preventDefault();event.stopImmediatePropagation();endMark();}},true);
  document.addEventListener('keydown',event=>{if(event.key==='F6'){event.preventDefault();event.stopImmediatePropagation();if(event.target.closest('.source-column')){const panel=form.querySelector('.criterion.active');(panel.querySelector('[data-target][aria-pressed=true]')||panel.querySelector('[data-condition-tick]')).focus();}else setRoving(roving,true);}},true);
  document.getElementById('indentation-toggle').addEventListener('click',()=>scroll.classList.toggle('hints-hidden',document.getElementById('indentation-toggle').getAttribute('aria-pressed')==='false'));
  document.getElementById('blank-toggle').onclick=e=>{blankFold=!blankFold;e.currentTarget.setAttribute('aria-pressed',String(blankFold));render();};
  document.getElementById('all-evidence-toggle').onclick=e=>{allEvidence=!allEvidence;e.currentTarget.setAttribute('aria-pressed',String(allEvidence));paint();};
  form.addEventListener('template-render',render);
  const observer=new ResizeObserver(()=>view.querySelectorAll('.template-band').forEach(b=>b.style.width=Math.max(250,scroll.clientWidth-2)+'px'));observer.observe(scroll);
  function hintGroups(k){
    const unique=rows=>[...new Set(rows)];
    if(k==='B1')return [{name:`${aids.code_lines} dòng code ngoài template`,positions:[],items:[]},{name:`${aids.duplicates.length} cặp nghi lặp`,positions:unique(aids.duplicates.flatMap(p=>[...p.first,...p.second])),items:aids.duplicates.map(p=>({text:'Cặp nghi lặp',lines:[...p.first,...p.second]}))}];
    if(k==='B2')return [{name:`${aids.short_names.length} tên ngắn cần đối chiếu`,positions:unique(aids.short_names.map(n=>n.line)),items:aids.short_names.map(n=>({text:n.name,lines:[n.line]}))},{name:`${aids.declarations.filter(n=>n.builtin).length} tên trùng tên có sẵn`,positions:unique(aids.declarations.filter(n=>n.builtin).map(n=>n.line)),items:aids.declarations.filter(n=>n.builtin).map(n=>({text:n.name,lines:[n.line]}))}];
    const indent=aids.indentation;
    return [{name:indent.known?`Không thụt: ${indent.unindented}/${indent.total} khối`:'Thụt lề: Không xác định được',positions:[],items:[]},
      ...['depth','style'].map((kind,i)=>({name:`${i?'M8 UNIT/MIXED':'M3 DEPTH'}: ${indent[kind].length} dòng`,positions:unique(indent[kind].map(n=>n.line)),items:indent[kind].map(n=>({text:n.message,lines:[n.line],context:i?null:n.context}))})),
      {name:`${aids.unused.length} định danh chưa dùng`,positions:unique(aids.unused.map(n=>n.line)),items:aids.unused.map(n=>({text:n.name,lines:[n.line]}))},
      {name:`${aids.commented_code.length} chú thích giống code`,positions:unique(aids.commented_code.map(n=>n.line)),items:aids.commented_code.map(n=>({text:n.text,lines:[n.line]}))},
      {name:`${aids.numbers.length} hằng số cần đối chiếu`,positions:unique(aids.numbers.map(n=>n.line)),items:aids.numbers.map(n=>({text:n.value,lines:[n.line]}))}];
  }
  function advice(){
    for(const k of ['B1','B2','B3']){const holder=document.querySelector(`[data-hints=${k}]`),detail=document.querySelector(`[data-hint-detail=${k}]`);holder.replaceChildren();detail.replaceChildren();
      const groups=data.locked&&aids.v15_hints[k]?aids.v15_hints[k].map(hint=>({name:hint.label,positions:[hint.line],items:[]})):hintGroups(k);
      groups.forEach((hint,i)=>{const b=button(`Công cụ: ${hint.name}`,()=>{if(!hint.positions.length)return;const key=`${k}:${i}`,position=((hintPositions[key]??-1)+1)%hint.positions.length;hintPositions[key]=position;jump(hint.positions[position]);
        detail.replaceChildren(element('p','',`Gợi ý ${position+1}/${hint.positions.length}: dòng ${hint.positions[position]}. Chỉ điều hướng, không gắn bằng chứng.`));
        for(const item of hint.items){const p=element('p','',item.text+' · ');item.lines.forEach(n=>p.append(lineLink(n)));detail.append(p);if(item.context){const pre=element('pre');for(const line of item.context){pre.append(lineLink(line.line),document.createTextNode(': '+line.text+'\n'));}detail.append(pre);}}
      });b.disabled=!hint.positions.length;holder.append(b);});
    }
    const findings=(aids.indentation_findings||[]).filter(f=>f.line>0),count=new Set(findings.map(f=>f.line)).size;
    const toggle=document.getElementById('indentation-toggle');toggle.textContent=`Thụt lề (${count}) · I`;toggle.title=(aids.indentation_findings||[]).some(f=>f.line===0)?'Không xác định được cấu trúc khối':'Gợi ý trên nguồn gốc, ngoài template đã xác nhận';
  }
  async function refresh(){
    const current=++revision;message('Đang tính lại gợi ý…');document.getElementById('indentation-toggle').textContent='Thụt lề (…)';
    aids={...aids,indentation_findings:[]};render();
    try{const body=new URLSearchParams({csrf_token:form.elements.csrf_token.value,template_mask:JSON.stringify(getMask())});const response=await fetch(data.url,{method:'POST',body});const result=await response.json();if(current!==revision)return;if(!response.ok)throw new Error(result.error||'Không tính được gợi ý');aids=result;advice();render();onAdvice();message('');}
    catch(e){if(current===revision){document.querySelectorAll('[data-hints]').forEach(el=>el.replaceChildren(element('span','','Không xác định được; tải lại gợi ý.')));message(e.message);}}
  }
  render();advice();
  return {excluded,sites,paint,jump,focus:()=>setRoving(roving,true)};
};
