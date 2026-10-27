"use strict";
const toggle = document.getElementById("whitespace-toggle");
const source = document.getElementById("source-code");
if (toggle && source) {
  const original = source.cloneNode(true);
  toggle.addEventListener("click", () => {
    const visible = toggle.getAttribute("aria-pressed") !== "true";
    source.replaceChildren(...Array.from(original.childNodes, node => node.cloneNode(true)));
    if (visible) {
      const walker = document.createTreeWalker(source, NodeFilter.SHOW_TEXT);
      let column = 0;
      while (walker.nextNode()) {
        // Arrow plus three spaces occupies the same four-column tab stop.
        walker.currentNode.textContent = walker.currentNode.textContent.replace(/[ \t\n]|[^ \t\n]+/g, text => {
          if (text === "\n") { column = 0; return text; }
          if (text === "\t") { const width = 4 - column % 4; column += width; return "→" + " ".repeat(width - 1); }
          column += text.length;
          return text === " " ? "·" : text;
        });
      }
    }
    toggle.setAttribute("aria-pressed", String(visible));
  });
}
document.querySelectorAll("details.criterion").forEach(details => {
  details.addEventListener("focusin", event => {
    if (!event.target.closest("summary")) details.open = true;
  });
});

document.addEventListener("invalid", event => {
  const criterion = event.target.closest("details.criterion");
  if (criterion) criterion.open = true;
}, true);

const hintToggle = document.getElementById("indentation-toggle");
if (hintToggle) hintToggle.addEventListener("click", () => {
  const enabled = hintToggle.getAttribute("aria-pressed") !== "true";
  hintToggle.setAttribute("aria-pressed", String(enabled));
  document.querySelector(".line-numbers").classList.toggle("hints-hidden", !enabled);
});

let activeCriterion = document.querySelector("details.criterion");
let lastLine = null;
const targetStatus = document.getElementById("evidence-target");
function selectCriterion(details) {
  activeCriterion = details;
  if (targetStatus) targetStatus.textContent = `Đang thêm bằng chứng vào ${details.dataset.criterion}. Shift + bấm số dòng để thêm khoảng.`;
}
document.querySelectorAll("details.criterion").forEach(details => {
  details.addEventListener("focusin", () => selectCriterion(details));
  details.querySelector("summary").addEventListener("click", () => selectCriterion(details));
});
document.querySelectorAll("[data-line]").forEach(button => {
  button.addEventListener("focus", () => {
    document.getElementById("indentation-message").textContent = button.classList.contains("indentation-finding") ? `Dòng ${button.dataset.line}: ${button.title}` : "";
  });
  button.addEventListener("click", event => {
    if (!activeCriterion) return;
    const input = activeCriterion.querySelector("input[name$='_evidence']");
    const selected = new Set();
    const parts = input.value.trim() ? input.value.split(",") : [];
    for (const part of parts) {
      const match = part.trim().match(/^(\d+)(?:\.\.(\d+))?$/);
      if (!match || +match[1] < 1 || +(match[2] || match[1]) < +match[1] || +(match[2] || match[1]) > document.querySelectorAll("[data-line]").length) {
        targetStatus.textContent = "Sửa định dạng bằng chứng hiện tại (ví dụ 12,15..18) trước khi thêm dòng.";
        return;
      }
      for (let n = +match[1]; n <= +(match[2] || match[1]); n++) selected.add(n);
    }
    const line = +button.dataset.line;
    const start = event.shiftKey && lastLine !== null ? Math.min(lastLine, line) : line;
    const end = event.shiftKey && lastLine !== null ? Math.max(lastLine, line) : line;
    for (let n = start; n <= end; n++) selected.add(n);
    const sorted = [...selected].sort((a, b) => a - b);
    const ranges = [];
    for (let i = 0; i < sorted.length; i++) {
      const first = sorted[i];
      let last = first;
      while (sorted[i + 1] === last + 1) last = sorted[++i];
      ranges.push(first === last ? String(first) : `${first}..${last}`);
    }
    input.value = ranges.join(",");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    lastLine = line;
    activeCriterion.open = true;
    selectCriterion(activeCriterion);
  });
});

document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const target = event.target;
  if (target.closest("input:not([type='radio']):not([type='checkbox']):not([type='button']):not([type='submit']):not([type='reset']), textarea, select, [contenteditable]:not([contenteditable='false']), [role='textbox']")) return;
  const key = event.key.toLowerCase();
  if (!activeCriterion || !(/^[1-4]$/.test(key) || (key === "n" && activeCriterion.dataset.criterion === "B1"))) return;
  const value = key === "n" ? "NOT_APPLICABLE_BY_RUBRIC" : key;
  const radio = activeCriterion.querySelector(`input[type='radio'][value='${value}']`);
  if (!radio) return;
  event.preventDefault();
  radio.checked = true;
  radio.dispatchEvent(new Event("change", { bubbles: true }));
  const criteria = [...document.querySelectorAll("details.criterion")];
  const next = criteria[criteria.indexOf(activeCriterion) + 1];
  if (next) {
    next.open = true;
    selectCriterion(next);
    next.querySelector("summary").focus();
  } else {
    activeCriterion.open = true;
    activeCriterion.querySelector("summary").focus();
  }
});
