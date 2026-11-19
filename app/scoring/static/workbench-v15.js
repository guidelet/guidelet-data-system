for (const input of document.querySelectorAll("[data-repeat]")) {
  const output = input.nextElementSibling;
  const update = () => {
    const count = input.value.split(",").filter(part => part.trim()).length;
    output.textContent = count + " bản";
  };
  input.addEventListener("input", update);
  update();
}
