// Priority suggestion on the ticket form
(function () {
  const hint = document.getElementById("suggest");
  if (!hint) return;
  const form = hint.closest("form");
  let timer;
  form.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = new URLSearchParams({
        category: form.category.value,
        text: form.subject.value + " " + form.description.value,
      });
      const res = await fetch("/tickets/suggest-priority?" + q);
      if (res.ok) hint.textContent = "Suggested priority: " + (await res.json()).priority;
    }, 300);
  });
})();
