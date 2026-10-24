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
