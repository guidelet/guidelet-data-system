"use strict";
(() => {
  const form=document.getElementById('score-form'), data=JSON.parse(document.getElementById('conditions-data').textContent);
  const readOnly=document.getElementById('scoring-page').dataset.readOnly==='true', holder=document.getElementById('checklist-json');
  const keys=['B1','B2','B3'], state={}, targets={}, anchors={}, catalog={}, panels={}, showClean={};
  const v15 = data.version === 'v1.5';
  const copyIndexes = {};
  let source=null, pending=false;
  const notice=document.getElementById('conditions-notice');
  for(const k of keys){
    catalog[k]=Object.fromEntries(data.catalog[k].levels.flatMap(level=>level.conditions.map(row=>[row.id,row])));
    panels[k]=form.querySelector(`[data-criterion=${k}]`);
    const saved=data.criteria[k]||{};
    state[k]={conditions:(saved.conditions||[]).filter(id=>catalog[k][id]),evidence:saved.evidence||{},extras:saved.extras||{},unmatched:saved.unmatched===true,level:saved.level||null};
    if (v15) {
      state[k].copies = Object.fromEntries(Object.entries(saved.copies || {}).filter(
        ([id, copies]) => catalog[k][id]?.repeat && Array.isArray(copies) && copies.every(
          pair => Array.isArray(pair) && pair.length === 2 && pair.every(Number.isInteger)
            && pair[0] >= 1 && pair[1] >= pair[0] && pair[1] <= data.line_count)));
    }
    targets[k]=null;anchors[k]=null;showClean[k]=false;
  }
  let mask=JSON.parse(document.getElementById('template-data').textContent).mask;
  const active=()=>form.querySelector('.criterion.active')?.dataset.criterion||'B1';
  function parse(value){
    if(!value.trim())return [];
    const result=new Set();
    for(const part of value.split(',')){
      const m=part.trim().match(/^(\d+)(?:\.\.(\d+))?$/);if(!m)return null;
      const a=Number(m[1]),b=Number(m[2]||m[1]);if(a<1||b<a||b>data.line_count)return null;
      for(let n=a;n<=b;n++)result.add(n);
    }
    return [...result].sort((a,b)=>a-b);
  }
  function ranges(value){
    if(!Array.isArray(value))return String(value||'');
    const sorted=[...new Set(value)].sort((a,b)=>a-b),out=[];
    for(let i=0;i<sorted.length;i++){const a=sorted[i];let b=a;while(sorted[i+1]===b+1)b=sorted[++i];out.push(a===b?String(a):`${a}..${b}`);}
    return out.join(', ');
  }
  const ids=k=>state[k].unmatched?['unmatched']:state[k].conditions;
  function lines(k,id){
    if (v15 && catalog[k][id]?.repeat) {
      return (state[k].copies[id] || []).flatMap(([first, last]) =>
        Array.from({length: last - first + 1}, (_, n) => first + n));
    }
    const value = state[k].evidence[id];
    return Array.isArray(value) ? value : parse(typeof value === 'string' ? value : '');
  }
  function label(k,id){
    if(v15)return id;
    if(id==='unmatched')return `${k} chưa bao phủ`;
    if(k==='B3')return `${k} ${catalog[k][id].tag==='4'?'sạch':catalog[k][id].tag}`;
    const names={'B1-L1-0':'lặp ≥3','B1-L1-1':'gộp trách nhiệm','B1-L2-0':'lặp 2','B1-L2-1':'lặp khó gộp','B1-L2-2':'tách chưa nhất quán',
      'B2-L1-0':'>½ không thông tin','B2-L1-1':'gây hiểu nhầm','B2-L2-0':'không thông tin','B2-L2-1':'biểu thức khó đọc'};
    return `${k} ${names[id]||'sạch'}`;
  }
  function level(k){
    if(state[k].unmatched)return state[k].level;
    return state[k].conditions.map(id=>catalog[k][id].level).sort((a,b)=>(a==='N/A'?0:+a)-(b==='N/A'?0:+b))[0]||null;
  }
  function errors(k){
    const result=[],s=state[k],lv=level(k);if(!lv)result.push('Chưa chấm');
    for(const id of ids(k)){
      const row=catalog[k][id],ev=lines(k,id),required=id==='unmatched'?['1','2'].includes(lv):row.evidence_required;
      if(ev===null)result.push('Số dòng không hợp lệ');
      else if(ev.some(n=>source?.excluded(n)))result.push('Bằng chứng thuộc template đã xác nhận');
      else if(required&&!ev.length)result.push('Thiếu bằng chứng');
      if(v15 && ev && row?.evidence_required){
        if(new Set(ev).size < row.min_lines)result.push('Thiếu bằng chứng');
        if(id === 'B3-2' && source && source.sites(ev).length < 2)result.push('Cần ít nhất hai chỗ');
        if(row.repeat){
          const copies=state[k].copies[id] || [], [minimum, maximum]=row.repeat;
          if(copies.length < minimum || (maximum !== null && copies.length > maximum))result.push('Số bản lặp không hợp lệ');
          if(new Set(ev).size !== ev.length)result.push('Các bản lặp không được trùng dòng');
        }
      }
      if(row?.extra&&!String(s.extras[id]?.[row.extra]||'').trim())result.push(row.extra==='names'?'Cần ghi tên':'Cần lý do khó gộp');
    }
    if(s.unmatched&&!form.elements.uncoveredNotes.value.trim())result.push('Cần ghi Barem chưa bao phủ');
    return [...new Set(result)];
  }
  function paint(){
    const k=active(),id=targets[k];
    document.getElementById('condition-target').textContent=id?`Đang gắn dòng: ${label(k,id)}`:`${k} · chưa chọn đích gắn dòng`;
    source?.paint();
  }
  function openNote(name){form.querySelector(`[data-note-field=${name}]`).hidden=false;}
  function sync(dirty=true){
    const total=new Set();
    for(const k of keys){
      const p=panels[k],s=state[k],lv=level(k),issues=errors(k);
      s.level=lv;p.dataset.ready=String(!issues.length);
      const badge=p.querySelector('.current-level');badge.textContent=lv?(lv==='N/A'?'N/A':`Mức ${lv}`):'Chưa chấm';badge.dataset.level=lv||'';
      p.querySelectorAll('[data-condition]').forEach(row=>{
        const id=row.dataset.condition,on=s.conditions.includes(id),ev=lines(k,id),cur=on&&targets[k]===id;
        row.querySelector('[data-condition-tick]').checked=on;
        row.classList.toggle('on',on);row.classList.toggle('target',cur);row.querySelector('.condition-selected').hidden=!on;
        const text=row.querySelector('.condition-lines');
        text.textContent=ev?.length?`Dòng ${ranges(ev)}`:'Chưa có dòng';
        if(v15 && catalog[k][id].repeat){
          const copies=s.copies[id] || [];
          text.textContent = copies.map(([first,last], i) => `Bản ${i+1}: ${first}–${last}`).join(' · ') + ` · ${copies.length} bản`;
          row.querySelector('.condition-edit').hidden=true;
        }
        if(['B3-M2','B3-M4'].includes(id))text.textContent+=` · ${source?.sites(ev||[]).length||0} chỗ`;
        text.classList.toggle('missing',on&&catalog[k][id].evidence_required&&!ev?.length);
        const input=row.querySelector('[data-condition-lines]');input.disabled=readOnly||pending||!on;
        if(document.activeElement!==input)input.value=ranges(s.evidence[id]||[]);
        const pin=row.querySelector('[data-target]');if(pin){pin.disabled=readOnly||pending||!on;pin.textContent=v15&&catalog[k][id].repeat?'Gắn dòng · bản mới':cur?'Đang gắn dòng':'Gắn dòng vào đây';pin.setAttribute('aria-pressed',String(cur));}
        const extra=row.querySelector('[data-extra]');if(extra){extra.disabled=readOnly||pending||!on;extra.required=on;if(document.activeElement!==extra)extra.value=s.extras[id]?.[extra.dataset.extra]||'';}
      });
      p.querySelector('[data-unmatched]').checked=s.unmatched;p.querySelector('.unmatched-fields').hidden=!s.unmatched;
      p.querySelectorAll('[name$=_unmatched_level]').forEach(r=>{r.checked=s.unmatched&&r.value===lv;r.disabled=readOnly||pending||!s.unmatched;});
      const unmatched=p.querySelector('[data-unmatched-lines]');unmatched.disabled=readOnly||pending||!s.unmatched;if(document.activeElement!==unmatched)unmatched.value=ranges(s.evidence.unmatched||[]);
      const unmatchedPin=p.querySelector('[data-target=unmatched]'),unmatchedTarget=targets[k]==='unmatched';
      unmatchedPin.textContent=unmatchedTarget?'Đang gắn dòng':'Gắn dòng vào đây';unmatchedPin.setAttribute('aria-pressed',String(unmatchedTarget));unmatchedPin.disabled=readOnly||pending||!s.unmatched;
      const union=[...new Set(ids(k).flatMap(id=>lines(k,id)||[]))].sort((a,b)=>a-b);union.forEach(n=>total.add(n));
      form.elements[`${k}_evidence`].value=ranges(union);form.elements[`${k}_level`].value=lv==='N/A'?'NOT_APPLICABLE_BY_RUBRIC':lv||'';
      p.querySelector('.criterion-error').textContent=issues.filter(s=>s!=='Chưa chấm').join(' · ');
      const tab=document.querySelector(`[data-step=${k}]`);tab.classList.toggle('invalid',issues.length>0&&!!lv);tab.querySelector('.step-status').textContent=issues.includes('Thiếu bằng chứng')?'! Thiếu dòng':lv?`● ${lv==='N/A'?'N/A':'Mức '+lv}`:'○ Chưa chấm';
      const hasDefect=s.conditions.some(id=>!catalog[k][id].clean);let folded=0;
      p.querySelectorAll('.condition-level').forEach(section=>{const rows=[...section.querySelectorAll('[data-condition]')];section.hidden=hasDefect&&!showClean[k]&&rows.every(row=>catalog[k][row.dataset.condition].clean);if(section.hidden)folded++;});
      const clean=p.querySelector('.clean-fold');clean.hidden=!folded;clean.querySelector('span').textContent=`Đã có lỗi nên ẩn ${folded} mức sạch ·`;
      const warnings=[];
      if(s.conditions.includes('B3-M2')&&s.conditions.includes('B3-M4'))warnings.push('M2 (≥ 2 chỗ) và M4 (đúng 1 chỗ) loại trừ nhau; kiểm lại số chỗ');
      if(s.conditions.includes('B3-M5')&&s.conditions.includes('B3-M10'))warnings.push('M5 (≥ 2 magic number) và M10 (đúng 1 magic number) loại trừ nhau; kiểm lại số lượng');
      p.querySelector('[data-warning]').hidden=!warnings.length;p.querySelector('[data-warning]').textContent=warnings.join(' · ');
    }
    const ready=keys.every(k=>!errors(k).length);form.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=readOnly||pending||!ready);
    document.getElementById('evidence-total').textContent=ranges([...total])||'—';
    document.getElementById('conditions-save-status').textContent=ready?'Đủ điều kiện lưu.':v15?'Chọn điều kiện cho đủ B1, B2, B3 và gắn dòng cho mỗi lỗi.':'Chọn điều kiện cho đủ B1, B2, B3; mức 1–2 cần dòng.';
    form.elements.uncoveredNotes.required=keys.some(k=>state[k].unmatched);
    if(form.elements.uncoveredNotes.required)openNote('uncoveredNotes');
    if(v15){
      const criteria = Object.fromEntries(keys.map(k => [k, {
        selected: Object.fromEntries(ids(k).map(id => [id, catalog[k][id].repeat ? state[k].copies[id] || [] : lines(k,id)])),
      }]));
      holder.value=JSON.stringify({schema_version:5,criteria,repeat_reason:state.B1.extras['B1-5']?.merge_reason || ''});
    }else{
      holder.value=JSON.stringify({schema_version:4,criteria:state,template_mask:mask});
    }
    paint();
    if(dirty)holder.dispatchEvent(new Event('input',{bubbles:true}));
  }
  function confirmLoss(k,removed,action){
    const lost=removed.filter(id=>state[k].evidence[id]?.length||Object.values(state[k].extras[id]||{}).some(s=>String(s).trim()));
    if(!lost.length){action();return;}
    pending=true;sync(false);
    const dialog=document.createElement('section');dialog.id='condition-loss';dialog.setAttribute('role','alertdialog');dialog.setAttribute('aria-label','Xác nhận bỏ dữ liệu điều kiện');
    const message=document.createElement('p');message.textContent='Thao tác sẽ bỏ: '+lost.map(id=>`${label(k,id)}: ${lines(k,id)?.length??'không xác định'} dòng`+(Object.values(state[k].extras[id]||{}).filter(s=>String(s).trim()).length?`; tên/trường phụ: ${Object.values(state[k].extras[id]).join(', ')}`:'')).join(' · ');dialog.append(message);
    const disabled=[...form.querySelectorAll('input,button,textarea')].map(el=>[el,el.disabled]);disabled.forEach(([el])=>el.disabled=true);
    for(const [name,accept] of [['Hủy',false],['Đồng ý bỏ',true]]){const b=document.createElement('button');b.type='button';b.textContent=name;b.onclick=()=>{dialog.remove();pending=false;disabled.forEach(([el,was])=>el.disabled=was);if(accept)action();sync();};dialog.append(b);}
    notice.after(dialog);dialog.querySelector('button').focus();
  }
  function toggle(k,id,on){
    const s=state[k],removed=on?[...s.conditions.filter(other=>catalog[k][id].clean||catalog[k][other].clean),...(s.unmatched?['unmatched']:[])]:[id];
    confirmLoss(k,removed,()=>{
      for(const other of removed){s.conditions=s.conditions.filter(value=>value!==other);delete s.evidence[other];delete s.extras[other];if(v15)delete s.copies[other];if(targets[k]===other)targets[k]=null;}
      if(on){s.conditions.push(id);s.unmatched=false;}
      // Ticking changes conditions only. The separate pin is the only way to
      // select an evidence destination, including after a removal.
      sync();
    });
  }
  for(const k of keys){
    const p=panels[k];
    p.querySelectorAll('[data-condition]').forEach(row=>{
      const id=row.dataset.condition;row.querySelector('[data-condition-tick]').onchange=e=>{if(!readOnly&&!pending)toggle(k,id,e.target.checked);};
      row.querySelector('[data-condition-lines]').oninput=e=>{state[k].evidence[id]=parse(e.target.value)??e.target.value;sync();};
      row.querySelector('[data-extra]')?.addEventListener('input',e=>{state[k].extras[id]={[e.target.dataset.extra]:e.target.value};sync();});
    });
    p.querySelectorAll('[data-target]').forEach(b=>b.onclick=()=>{if(readOnly||pending)return;targets[k]=b.dataset.target;anchors[k]=null;if(v15)copyIndexes[k]=null;sync();});
    p.querySelectorAll('.level-info').forEach(b=>b.onclick=()=>{const body=b.closest('.condition-level').querySelector('.condition-not');body.hidden=!body.hidden;b.setAttribute('aria-expanded',String(!body.hidden));});
    p.querySelector('[data-show-clean]').onclick=()=>{showClean[k]=true;sync(false);};
    p.querySelector('[data-unmatched]').onchange=e=>{const on=e.target.checked,s=state[k];confirmLoss(k,on?s.conditions:['unmatched'],()=>{s.unmatched=on;s.conditions=[];s.evidence={};s.extras={};s.level=null;targets[k]=null;if(on)openNote('uncoveredNotes');sync();});};
    p.querySelectorAll('[name$=_unmatched_level]').forEach(r=>r.onchange=()=>{state[k].level=r.value;sync();});
    p.querySelector('[data-unmatched-lines]').oninput=e=>{state[k].evidence.unmatched=parse(e.target.value)??e.target.value;sync();};
  }
  function attach(n,shift){
    if(readOnly||pending)return;const k=active(),id=targets[k];
    if(!id){notice.textContent='Bấm “Gắn dòng vào đây” ở điều kiện đã tick trước.';return;}
    if(source.excluded(n)){notice.textContent='Không gắn bằng chứng vào template đã xác nhận.';return;}
    if(v15 && catalog[k][id]?.repeat){
      const copies = state[k].copies[id] ||= [];
      const index = copyIndexes[k];
      const first = shift && Number.isInteger(anchors[k]) ? anchors[k] : n;
      const range = [Math.min(first,n), Math.max(first,n)];
      if (Array.from({length: range[1]-range[0]+1}, (_, i)=>range[0]+i).some(source.excluded)){
        notice.textContent='Khoảng dòng đi qua template đã thống nhất.';
        return;
      }
      if (index == null){
        copyIndexes[k] = copies.length;
        copies.push(range);
      }else{
        copies[index] = range;
      }
      if (!shift || anchors[k] == null) anchors[k]=n;
      sync();
      return;
    }
    const selected=new Set(lines(k,id)||[]);
    if(shift&&Number.isInteger(anchors[k]))for(let i=Math.min(n,anchors[k]);i<=Math.max(n,anchors[k]);i++){if(!source.excluded(i))selected.add(i);}
    else selected.has(n)?selected.delete(n):selected.add(n);
    anchors[k]=n;state[k].evidence[id]=[...selected].sort((a,b)=>a-b);sync();
  }
  form.addEventListener('criterion-change',paint);
  form.addEventListener('conditions-highlight',paint);
  form.addEventListener('conditions-validate',e=>{sync(false);for(const k of keys)if(errors(k).length){e.preventDefault();form.dispatchEvent(new CustomEvent('scoring-select',{detail:k}));panels[k].querySelector('[data-condition-tick]').focus();notice.textContent=errors(k).join(' · ');break;}});
  form.querySelectorAll('[data-note]').forEach(b=>b.onclick=()=>{const name=b.dataset.note,field=form.querySelector(`[data-note-field=${name}]`);field.hidden=!field.hidden&&!form.elements[name].value.trim()&&!(name==='uncoveredNotes'&&keys.some(k=>state[k].unmatched));if(!field.hidden)form.elements[name].focus();});
  form.querySelectorAll('.article-note textarea').forEach(input=>input.addEventListener('input',()=>{if(input.value.trim())openNote(input.name);sync();}));
  source=window.ScoringWorkbenchSource({form,state,catalog,targets,active,ids,lines,ranges,label,attach,readOnly,getMask:()=>mask,setMask:value=>{mask=value;sync();},onAdvice:()=>sync(false)});
  if(readOnly)form.querySelectorAll('input,textarea,button').forEach(e=>e.disabled=true);
  sync(false);form.dispatchEvent(new Event('checklist-ready'));
})();
