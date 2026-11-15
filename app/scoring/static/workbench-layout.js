"use strict";
(() => {
  const page=document.getElementById('scoring-page'),layout=page.querySelector('.scoring-layout'),split=document.getElementById('workspace-splitter');
  let width=58,drag=false;
  try{const stored=localStorage.getItem('scoring-v14-code-width');if(stored!==null&&Number.isFinite(+stored))width=Math.min(75,Math.max(35,+stored));}catch{}
  function set(value){width=Math.min(75,Math.max(35,value));layout.style.setProperty('--code-width',width+'fr');layout.style.setProperty('--score-width',(100-width)+'fr');split.setAttribute('aria-valuenow',String(Math.round(width)));try{localStorage.setItem('scoring-v14-code-width',String(width));}catch{}}
  set(width);
  split.onpointerdown=e=>{drag=true;split.classList.add('drag');split.setPointerCapture(e.pointerId);};
  split.onpointermove=e=>{if(drag){const rect=layout.getBoundingClientRect();set((e.clientX-rect.left)/rect.width*100);}};
  const end=()=>{drag=false;split.classList.remove('drag');};split.onpointerup=end;split.onpointercancel=end;
  split.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();e.stopPropagation();set(e.key==='Home'?35:e.key==='End'?75:width+(e.key==='ArrowRight'?3:-3));}};
})();
