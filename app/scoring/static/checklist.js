"use strict";
(() => {
  const element = document.getElementById("checklist-data");
  if (!element) return;
  const data = JSON.parse(element.textContent), form = document.getElementById("score-form");
  const readOnly = document.getElementById("scoring-page").dataset.readOnly === "true";
  document.querySelectorAll(".checklist-answer-fields").forEach(fieldset=>{fieldset.disabled=readOnly;});
  const holder = document.getElementById("checklist-json"), namesBody = document.getElementById("name-candidates");
  const params = {...data.support.parameters, ...data.parameters};
  let suggestions = null, requestNumber = 0, timer;
  function node(tag, properties={}) { return Object.assign(document.createElement(tag), properties); }
  function nameRow(candidate, saved) {
    const tr = node("tr");
    const important = node("input", {type:"checkbox", checked:Boolean(saved)});
    const name = node("input", {type:"text", value:saved?.name || candidate.name || ""});
    const line = node("input", {type:"number", min:"1", step:"1", value:saved?.line || candidate.line || 1});
    const label = node("select"); label.append(node("option", {value:"", textContent:"Chọn nhãn"}));
    Object.entries(data.support.name_labels).forEach(([value,textContent]) => label.append(node("option", {value,textContent})));
    label.value = saved?.label || "";
    const domain = node("input", {type:"checkbox", checked:saved?.domain || false});
    const warning = node("span", {className:"name-warning"});
    const inputs = [important,name,line,label,domain];
    inputs.forEach((input,index) => { const td=node("td"); td.append(input);
      if(index===1) td.append(node("small",{textContent:data.support.declaration_kinds[candidate.kind] || "Thêm thủ công"}),warning);
      tr.append(td);input.disabled=readOnly; });
    function refresh() {
      name.required=line.required=label.required=important.checked;
      warning.textContent=[(data.support.builtins[data.aids.language] || []).includes(name.value) ? "Trùng tên có sẵn — cần đối chiếu vai trò" : "",candidate.template ? "Template đầu tệp — chọn nếu tên có vai trò quan trọng." : ""].filter(Boolean).join(" ");
    }
    tr.addEventListener("input",refresh); tr.addEventListener("change",refresh); refresh();
    tr.answer=() => important.checked ? {name:name.value,line:Number(line.value),label:label.value,domain:domain.checked} : null;
    namesBody.append(tr);
  }
  const savedNames=data.answers.B2?.names || [], seen=new Set();
  [...data.aids.declarations,...savedNames].forEach(candidate => {
    const key=JSON.stringify([candidate.name,candidate.line]); if(seen.has(key)) return; seen.add(key);
    nameRow(candidate,savedNames.find(n=>n.name===candidate.name && n.line===candidate.line));
  });
  document.getElementById("add-name").addEventListener("click",()=>{ if(!readOnly) nameRow({},null); });
  function collect() {
    const answers={};
    document.querySelectorAll("[data-checklist]").forEach(section=>{
      const a={};
      data.support.fields[section.dataset.checklist].forEach(field=>{
        const input=section.querySelector(`[data-answer="${field.key}"]`);
        a[field.key]=field.type==="boolean" ? (input.value==="" ? null : input.value==="true") : field.type==="number" ? (input.value==="" ? null : Number(input.value)) : input.value;
      });
      if(section.dataset.checklist==="B2") a.names=[...namesBody.children].map(row=>row.answer()).filter(Boolean);
      if(section.dataset.checklist==="B1") {
        section.querySelector('[data-answer="repeat_lines"]').required=a.repeat_count>0;
        section.querySelector('[data-answer="merge_reason"]').required=a.repeat_count>0 && a.mergeable===false;
      }
      if(section.dataset.checklist==="B2") section.querySelector('[data-answer="expression_lines"]').required=a.hard_expression===true;
      if(section.dataset.checklist==="B3") {
        a.items={};section.querySelectorAll("[data-item]").forEach(row=>{
          const present=row.querySelector("[data-present]"), lines=row.querySelector("[data-lines]");
          lines.required=present.value==="true";
          a.items[row.dataset.item]={present:present.value==="" ? null : present.value==="true",lines:lines.value};
        });
      }
      answers[section.dataset.checklist]=a;
    });
    holder.value=JSON.stringify({answers}); return answers;
  }
  function overrideRequirements() {
    for(const key of ["B1","B2","B3"]) {
      const selected=form.querySelector(`[name="${key}_level"]:checked`)?.value;
      const suggested=suggestions?.[key]?.level;
      form.querySelector(`[name="${key}_override_reason"]`).required=Boolean(suggested && selected && (selected==="NOT_APPLICABLE_BY_RUBRIC" ? "N/A" : selected)!==suggested);
    }
  }
  async function suggest() {
    collect(); const serial=++requestNumber;
    const body=new URLSearchParams({checklist:holder.value,csrf_token:form.querySelector("[name=csrf_token]").value});
    try {
      const response=await fetch(data.suggest_url,{method:"POST",body,credentials:"same-origin"});
      const result=await response.json(); if(serial!==requestNumber) return;
      suggestions=response.ok ? result : null;
      for(const key of ["B1","B2","B3"]) {
        const target=document.querySelector(`[data-suggestion="${key}"]`);target.replaceChildren(node("h3",{textContent:"Mức gợi ý"}));
        if(!response.ok) target.append(node("p",{textContent:result.error || "Cần trả lời đầy đủ checklist."}));
        else {
          target.append(node("strong",{textContent:`${key}: ${result[key].level}`}));
          const reasons=node("ul");result[key].reasons_html.forEach(html=>{const li=node("li");li.innerHTML=html;reasons.append(li);}); target.append(reasons);
        }
      }
      overrideRequirements();
    } catch (_) { /* Saving recomputes and validates on the server even offline. */ }
  }
  form.addEventListener("input",event=>{
    if(readOnly) return;
    if(event.target.matches('[data-answer="dead_sites"]')) {
      const count=Number(event.target.value);
      for(const [key,present] of [["M2",count>params.dead_code_level2_max_sites],["M4",count>0 && count<=params.dead_code_level2_max_sites]]) {
        document.querySelector(`[data-item="${key}"] [data-present]`).value=String(present);
      }
    }
    collect(); overrideRequirements(); clearTimeout(timer); timer=setTimeout(suggest,250);
  },true);
  form.addEventListener("change",()=>{if(!readOnly){collect();overrideRequirements();clearTimeout(timer);timer=setTimeout(suggest,250);}},true);
  form.addEventListener("submit",()=>collect(),true);
  const reviewed=document.querySelector('[data-checklist="B2"] [data-answer="statement_reviewed"]');
  document.getElementById("problem-tab").addEventListener("click",()=>{if(!readOnly){reviewed.value="true";reviewed.dispatchEvent(new Event("input",{bubbles:true}));}});
  data.aids.encoding_lines.forEach(number=>document.querySelector(`.code-line[data-line="${number}"]`)?.classList.add("encoding-suspect"));
  function markEncoding() {
    document.querySelectorAll(".code-line").forEach(line=>{
      if(!data.aids.encoding_lines.includes(Number(line.dataset.line))) return;
      line.classList.add("encoding-suspect");
      const walker=document.createTreeWalker(line,NodeFilter.SHOW_TEXT), texts=[];
      while(walker.nextNode()) if(!walker.currentNode.parentElement.closest(".encoding-suspect-run") && /\?{2,}/.test(walker.currentNode.textContent)) texts.push(walker.currentNode);
      texts.forEach(text=>{
        const fragment=document.createDocumentFragment();
        text.textContent.split(/(\?{2,})/).forEach(part=>fragment.append(/^\?{2,}$/.test(part) ? node("mark",{className:"encoding-suspect-run",textContent:part,title:"Nghi lỗi mã hóa — bỏ qua"}) : document.createTextNode(part)));
        text.replaceWith(fragment);
      });
    });
  }
  markEncoding();new MutationObserver(markEncoding).observe(document.getElementById("source-code"),{subtree:true,childList:true});
  collect(); form.dispatchEvent(new Event("checklist-ready")); if(!readOnly && Object.keys(data.answers).length) suggest();
})();
