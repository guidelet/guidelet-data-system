"use strict";
(() => {
  const page = document.getElementById("scoring-page");
  if (!page) return;
  const readOnly = page.dataset.readOnly === "true";
  const checklistMode = Boolean(document.getElementById("checklist-data"));
  const conditionsMode = page.dataset.conditions === "true";
  const workbenchMode = page.dataset.workbench === "true";
  const templateMode = Boolean(document.getElementById('template-data'));
  const compactMode = page.dataset.compact === "true";
  document.documentElement.classList.add("js");
  const form = document.getElementById("score-form");
  const criteria = [...document.querySelectorAll("details.criterion")];
  const source = document.getElementById("source-code"), original = source.cloneNode(true);
  const lineCount = source.textContent ? source.textContent.split(/\r\n|\r|\n/).length - (/(?:\r\n|\r|\n)$/.test(source.textContent) ? 1 : 0) : 0;
  const drawer = document.getElementById("rubric-drawer");
  const originalTitle = document.title;
  let active = criteria[0], lastLine = null, whitespace = false, showProblem = false;
  let dirty = false, submitting = false, attempted = false;
  const snapshot = () => JSON.stringify([...new FormData(form)].filter(([name]) => !["csrf_token", "action"].includes(name)));
  let baseline = snapshot();
  form.addEventListener("checklist-ready", () => { baseline=snapshot(); dirty=false; });
  function changed() { if (readOnly) return; dirty = snapshot() !== baseline; document.title = (dirty ? "• " : "") + originalTitle; }
  function select(criterion, focus = false) {
    active = criterion;
    criteria.forEach(item => { item.open = checklistMode || item === active; item.classList.toggle("active", item === active); });
    if (compactMode || conditionsMode) criteria.forEach(item=>{item.hidden=item!==active;});
    if (checklistMode && focus) active.scrollIntoView({block:"start"});
    document.querySelectorAll("[data-step]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.step === active.dataset.criterion)));
    if (compactMode || conditionsMode) document.querySelectorAll("[data-step]").forEach(button=>{button.setAttribute("aria-selected",String(button.dataset.step===active.dataset.criterion));button.tabIndex=button.dataset.step===active.dataset.criterion?0:-1;});
    drawer.querySelectorAll(".drawer-criterion").forEach(item => { item.hidden = item.dataset.criterion !== active.dataset.criterion; });
    if (focus) active.querySelector("summary").focus();
    if (workbenchMode) form.dispatchEvent(new CustomEvent('criterion-change',{detail:active.dataset.criterion}));
  }

  form.addEventListener("scoring-select",event=>{const item=criteria.find(c=>c.dataset.criterion===event.detail);if(item)select(item,true);});
  if (checklistMode) criteria.forEach(item => item.querySelector(":scope > summary").addEventListener("click", event => event.preventDefault()));
  function parseEvidence(text) {
    const result = new Set();
    if (!text.trim()) return result;
    for (const part of text.split(",")) {
      const match = part.trim().match(/^(\d+)(?:\.\.(\d+))?$/);
      if (!match) return null;
      const first = Number(match[1]), last = Number(match[2] || match[1]);
      if (first < 1 || last < first || last > lineCount || !Number.isSafeInteger(last)) return null;
      for (let n = first; n <= last; n++) result.add(n);
    }
    return result;
  }
  function ranges(lines) {
    const sorted = [...lines].sort((a,b) => a-b), result = [];
    for (let i = 0; i < sorted.length; i++) {
      const first = sorted[i]; let last = first;
      while (sorted[i+1] === last+1) last = sorted[++i];
      result.push([first,last]);
    }
    return result;
  }
  const serialize = lines => ranges(lines).map(([a,b]) => a === b ? String(a) : `${a}..${b}`).join(",");
  const evidence = criterion => criterion.querySelector("[name$='_evidence']");
  function validate(criterion) {
    if (conditionsMode) return criterion.dataset.ready === "true";
    const level = criterion.querySelector("input[type=radio]:checked")?.value;
    const lines = parseEvidence(evidence(criterion).value);
    const message = !level && attempted ? "Chọn một mức cho tiêu chí này." : lines === null ? "Bằng chứng phải có dạng 12,15..18 và nằm trong số dòng của bài." : ["1","2"].includes(level) && !lines.size ? "Mức 1–2 cần số dòng bằng chứng" : "";
    criterion.classList.toggle("invalid", Boolean(message));
    criterion.querySelector(".criterion-error").textContent = message;
    const step = document.querySelector(`[data-step="${criterion.dataset.criterion}"]`);
    step.classList.toggle("invalid", Boolean(message));
    step.querySelector(".step-status").textContent = message ? (level ? "! Thiếu bằng chứng" : "! Chưa chọn mức") : level ? (level === "NOT_APPLICABLE_BY_RUBRIC" ? "● N/A" : `● Mức ${level}`) : "○ Chưa chấm";
    return Boolean(level) && !message;
  }
  function highlight() {
    if (conditionsMode) {form.dispatchEvent(new Event("conditions-highlight"));return;}
    const sets = criteria.map(item => parseEvidence(evidence(item).value) || new Set());
    source.querySelectorAll(".code-line").forEach(line => {
      const labels = [];
      sets.forEach((set,index) => { const on = set.has(Number(line.dataset.line)); line.classList.toggle(`b${index+1}`,on); if (on) labels.push(`B${index+1}`); });
      line.dataset.evidence = labels.join(" ");
    });
  }
  function syncEvidence(criterion) {
    const input = evidence(criterion), manual = criterion.querySelector(".evidence-manual");
    if (manual && manual.value !== input.value) manual.value = input.value;
    const chips = criterion.querySelector(".evidence-chips"); chips.replaceChildren();
    const parsed = parseEvidence(input.value);
    if (parsed) for (const [first,last] of ranges(parsed)) {
      const button = document.createElement("button"); button.type = "button";
      button.textContent = (first === last ? String(first) : `${first}..${last}`) + " ×";
      button.setAttribute("aria-label", `Gỡ bằng chứng ${first === last ? first : `${first}..${last}`}`);
      button.addEventListener("click", () => { for (let n=first; n<=last; n++) parsed.delete(n); input.value=serialize(parsed); input.dispatchEvent(new Event("input",{bubbles:true})); });
      chips.append(button);
    }
    validate(criterion); highlight();
  }
  function picked(criterion) {
    validate(criterion); changed();
  }
  criteria.forEach(criterion => {
    criterion.addEventListener("focusin", () => { if (checklistMode && active!==criterion) select(criterion); });
    const input = evidence(criterion); input.hidden = true;
    if (!conditionsMode) {
    const manual = document.createElement("input"); manual.type="text"; manual.className="evidence-manual"; manual.value=input.value;
    manual.setAttribute("aria-label", `Gõ bằng chứng ${criterion.dataset.criterion}`); input.after(manual);
    manual.addEventListener("input", () => { input.value=manual.value; syncEvidence(criterion); changed(); });
    }
    input.addEventListener("input", () => syncEvidence(criterion));
    criterion.querySelector("summary").addEventListener("click", event => { event.preventDefault(); select(criterion,true); });
    criterion.querySelectorAll("input[type=radio]").forEach(radio => {
      radio.addEventListener("click",()=>{ if (checklistMode && active!==criterion) select(criterion); if (compactMode || active===criterion) picked(criterion); });
      radio.addEventListener("change",()=>{ if (checklistMode && active!==criterion) select(criterion); if (compactMode || active===criterion) picked(criterion); });
    });
    criterion.querySelector(".criterion-help")?.addEventListener("click", () => { select(criterion); rubric(true); });
    criterion.querySelectorAll(".snippet").forEach(button => button.addEventListener("click", () => {
      const textarea=criterion.querySelector("[name$='_rationale']");
      textarea.value += (textarea.value && !textarea.value.endsWith("\n") ? "\n" : "") + button.dataset.snippet;
      criterion.querySelector(".snippet-picker").open=false; textarea.focus(); textarea.dispatchEvent(new Event("input",{bubbles:true}));
    }));
    syncEvidence(criterion);
  });
  document.querySelectorAll("[data-step]").forEach(button => {
    const criterion=criteria.find(item => item.dataset.criterion===button.dataset.step);
    button.addEventListener("click",()=>{select(criterion,!(compactMode||conditionsMode));if(compactMode||conditionsMode)button.focus();});
    button.addEventListener("focus",()=>select(criterion));
  });
  // Clone syntax-token ancestors per line; never reconstruct source via innerHTML.
  function renderCode() {
    const lines=[document.createElement("span")];
    function walk(node,ancestors) {
      if (node.nodeType===Node.TEXT_NODE) node.textContent.split("\n").forEach((part,index) => {
        if (index) lines.push(document.createElement("span"));
        let content=document.createTextNode(part);
        for (let j=ancestors.length-1;j>=0;j--) { const wrapper=ancestors[j].cloneNode(false); wrapper.append(content); content=wrapper; }
        lines.at(-1).append(content);
      });
      else if (node.nodeType===Node.ELEMENT_NODE) for (const child of node.childNodes) walk(child,[...ancestors,node]);
    }
    for (const child of original.childNodes) walk(child,[]);
    const fragment=document.createDocumentFragment();
    lines.forEach((line,index) => {
      line.className="code-line"; line.dataset.line=String(index+1);
      if (whitespace) {
        const walker=document.createTreeWalker(line,NodeFilter.SHOW_TEXT); let column=0;
        while (walker.nextNode()) walker.currentNode.textContent=walker.currentNode.textContent.replace(/\t| |[^\t ]+/g,part => {
          if (part==="\t") { const width=4-column%4; column+=width; return "→"+" ".repeat(width-1); }
          column+=part.length; return part===" " ? "·" : part;
        });
      }
      if (templateMode) {
        if (index<lines.length-1) {const br=document.createElement('span');br.className='source-newline';br.textContent='\n';line.append(br);}
        line.classList.add('template-code-line');fragment.append(line);
      } else {fragment.append(line);if(index<lines.length-1)fragment.append(document.createTextNode('\n'));}
    });
    source.replaceChildren(fragment); highlight(); form.dispatchEvent(new Event("template-render"));
  }
  renderCode();
  form.addEventListener("source-render",()=>form.dispatchEvent(new Event("template-render")));
  document.querySelectorAll("button.line-number").forEach(button => {
    button.disabled=Number(button.dataset.line)>lineCount;
    button.addEventListener("pointerdown",event => { if (event.shiftKey) event.preventDefault(); });
    button.addEventListener("click",event => {
      if (readOnly) return;
      const line=Number(button.dataset.line); if (line>lineCount) return;
      const parsed=parseEvidence(evidence(active).value); if (!parsed) { active.querySelector(".evidence-manual").focus(); return; }
      if (event.shiftKey && lastLine !== null) for (let n=Math.min(lastLine,line);n<=Math.max(lastLine,line);n++) parsed.add(n);
      else if (parsed.has(line)) parsed.delete(line); else parsed.add(line);
      evidence(active).value=serialize(parsed); evidence(active).dispatchEvent(new Event("input",{bubbles:true})); lastLine=line;
    });
    button.addEventListener("focus",() => { document.getElementById("indentation-message").textContent=button.classList.contains("indentation-finding") ? button.title : ""; });
  });
  document.getElementById("whitespace-toggle").addEventListener("click",event => { whitespace=!whitespace; event.currentTarget.setAttribute("aria-pressed",String(whitespace)); renderCode(); });
  document.getElementById("indentation-toggle").addEventListener("click",event => { const on=event.currentTarget.getAttribute("aria-pressed")!=="true"; event.currentTarget.setAttribute("aria-pressed",String(on)); document.querySelector(".line-numbers").classList.toggle("hints-hidden",!on); });
  function tab(problem) {
    showProblem=problem; document.getElementById("problem-panel").hidden=!problem; document.getElementById("code-panel").hidden=problem;
    document.getElementById("code-tab").setAttribute("aria-selected",String(!problem)); document.getElementById("problem-tab").setAttribute("aria-selected",String(problem));
  }
  ["code","problem"].forEach(name => document.getElementById(`${name}-tab`).addEventListener("click",event => { event.preventDefault(); tab(name==="problem"); })); tab(false);
  function rubric(open) { drawer.open=open; document.getElementById("rubric-toggle").setAttribute("aria-expanded",String(open)); if (open) document.getElementById("drawer-close").focus(); }
  document.getElementById("rubric-toggle").addEventListener("click",() => rubric(!drawer.open));
  document.getElementById("drawer-close").addEventListener("click",() => { rubric(false); document.getElementById("rubric-toggle").focus(); });
  drawer.addEventListener("toggle",() => document.getElementById("rubric-toggle").setAttribute("aria-expanded",String(drawer.open)));
  const notes=document.querySelector('[name=freeNotes]');
  function resizeNotes() { if(!notes)return; notes.style.height="auto"; notes.style.height=Math.max(34,notes.scrollHeight)+"px"; }
  notes?.addEventListener("input",() => { resizeNotes(); changed(); }); resizeNotes();
  form.addEventListener("input",changed); form.addEventListener("change",changed);
  function navigate(url) { if (!url) return; if (dirty && !confirm("Có thay đổi chưa lưu. Bạn muốn rời trang?")) return; dirty=false; location.assign(url); }
  document.addEventListener("click",event => {
    const link=event.target.closest("a[href]");
    if (dirty && link && link.target!=="_blank" && !link.getAttribute("href").startsWith("#") && !event.ctrlKey && !event.metaKey) { event.preventDefault(); navigate(link.href); }
  });
  document.querySelector("header form")?.addEventListener("submit",event => { if (dirty && !confirm("Đăng xuất khi có thay đổi chưa lưu?")) event.preventDefault(); else dirty=false; });
  window.addEventListener("beforeunload",event => { if (dirty) { event.preventDefault(); event.returnValue=""; } });
  function checkForm() {
    if (conditionsMode && !form.dispatchEvent(new Event("conditions-validate",{cancelable:true}))) return false;
    if(compactMode && !form.dispatchEvent(new Event("compact-validate",{cancelable:true}))) return false;
    attempted=true;
    const invalid=criteria.filter(item => !validate(item));
    if (invalid.length) { select(invalid[0]); const radio=active.querySelector("input[type=radio]:checked"); (radio ? active.querySelector(".evidence-manual") : active.querySelector("input[type=radio]")).focus(); return false; }
    return true;
  }
  // Disable native early validation only after enhancement, so hidden steps can
  // be opened before focusing errors. The native POST and server rules stay intact.
  form.noValidate=true;
  form.addEventListener("submit",event => { if (readOnly || submitting || !checkForm()) { event.preventDefault(); return; } submitting=true; dirty=false; });
  function submit(action) { if (!readOnly && !submitting && checkForm()) form.requestSubmit(form.querySelector(`[name=action][value=${action}]`)); }
  document.addEventListener("keydown",event => {
    if (event.defaultPrevented || event.repeat) return;
    const key=event.key.toLowerCase(), command=event.ctrlKey || event.metaKey;
    if (readOnly && (command && ["s","enter"].includes(key) || ["1","2","3","4","n","backspace","enter","e"].includes(key))) { event.preventDefault(); return; }
    if (command && !event.altKey && ["s","enter"].includes(key)) { event.preventDefault(); submit(key==="s" ? "save" : "next"); return; }
    if (workbenchMode && key==="enter" && !command) {
      // Keep native activation of non-submit controls and textarea newlines;
      // suppress both the global shortcut and implicit form submission.
      if (!event.target.closest('textarea,[contenteditable]:not([contenteditable=false]),button:not([type=submit]),summary,a[href]')) event.preventDefault();
      return;
    }
    if (workbenchMode && event.altKey && ["arrowleft","arrowright"].includes(key)) {event.preventDefault();navigate(document.getElementById((key==='arrowleft'?'previous':'next')+'-link')?.href);return;}
    if (command || event.altKey) return;
    if (key==="tab") return;
    if (["arrowleft","arrowright"].includes(key) && event.target.closest('input,textarea,select,[contenteditable]:not([contenteditable=false])')) return;
    if (["arrowleft","arrowright","home","end"].includes(key) && event.target.closest('[role=tablist].criterion-steps')) {
      event.preventDefault();
      const buttons=[...document.querySelectorAll('.criterion-steps [data-step]')],index=buttons.indexOf(event.target.closest('[data-step]'));
      buttons[key==="home"?0:key==="end"?buttons.length-1:(index+(key==="arrowright"?1:-1)+buttons.length)%buttons.length].focus();return;
    }
    if (workbenchMode && ['arrowleft','arrowright'].includes(key)) return;
    if (compactMode && key==="enter" && event.target.closest(".confirm-group,.confirm-names,summary")) return;
    if (conditionsMode && (["1","2","3","4","n","backspace","e"].includes(key) || key==="enter" && event.target.closest("button,input,summary,label,dfn"))) return;
    if (key==="escape") { if (drawer.open) { rubric(false); active.querySelector("summary").focus(); } else active.querySelectorAll(".snippet-picker[open]").forEach(item => { item.open=false; }); return; }
    if (event.target.closest("input:not([type=radio]):not([type=checkbox]),textarea,select,[contenteditable]:not([contenteditable=false])")) return;
    if (drawer.open) { if (key==="?") { event.preventDefault(); rubric(false); } return; }
    if (key==="?") { event.preventDefault(); rubric(true); return; }
    if (event.shiftKey && key!=="tab") return;
    if (/^[1-4]$/.test(key) || (key==="n" && active.dataset.criterion==="B1")) {
      event.preventDefault(); const radio=active.querySelector(`input[value="${key==="n" ? "NOT_APPLICABLE_BY_RUBRIC" : key}"]`);const was=radio.checked; radio.checked=true;if(compactMode&&!was)radio.dispatchEvent(new Event("change",{bubbles:true})); picked(active);
    } else if (key==="backspace") { event.preventDefault(); active.querySelectorAll("input[type=radio]").forEach(input => { input.checked=false; });if(compactMode)form.dispatchEvent(new CustomEvent("compact-manual-clear",{detail:active.dataset.criterion})); validate(active); changed(); }

    else if (key==="e") { event.preventDefault(); const reason=active.querySelector("[name$='_rationale']") || active.querySelector("[name$='_override_reason']");if(reason&&!reason.closest('[hidden]'))reason.focus(); }
    else if (key==="enter") { event.preventDefault(); submit("next"); }
    else if (key==="d") { event.preventDefault(); tab(!showProblem); }
    else if (key==="w") { event.preventDefault(); document.getElementById("whitespace-toggle").click(); }
    else if (key==="i") { event.preventDefault(); document.getElementById("indentation-toggle").click(); }
    else if (workbenchMode && key==="g") {event.preventDefault();document.getElementById('blank-toggle').click();}
    else if (["arrowleft","arrowright","z"].includes(key)) { event.preventDefault(); navigate(document.getElementById(({arrowleft:"previous",arrowright:"next",z:"unscored"})[key]+"-link")?.href); }
  });
  select(active);
  function fitWorkspace() {
    if (workbenchMode) return;
    const layout=document.querySelector(".scoring-layout");
    const wide=window.innerWidth>=1024;
    layout.style.height=wide ? Math.max(320,innerHeight-layout.getBoundingClientRect().top-12)+"px" : "";
    document.querySelectorAll(".source-column,.scoring-controls").forEach(column=>{ column.style.height=wide ? "100%" : ""; });
  }
  fitWorkspace();window.addEventListener("resize",fitWorkspace);
})();
