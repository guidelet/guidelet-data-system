"use strict";
document.addEventListener("DOMContentLoaded", () => {
  renderMathInElement(document.querySelector("main"), {
    delimiters: [
      {left: "$$$", right: "$$$", display: false},
      {left: "$$", right: "$$", display: true},
      {left: "$", right: "$", display: false},
      {left: "\\(", right: "\\)", display: false},
      {left: "\\[", right: "\\]", display: true}
    ],
    trust: false, throwOnError: false, strict: "warn", maxExpand: 1000,
    maxSize: 20, output: "htmlAndMathml"
  });
  document.documentElement.dataset.mathReady = "true";
});
