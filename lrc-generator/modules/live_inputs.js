export default function ({ data, setStateValue }) {
  const selector = `.st-key-${CSS.escape(data.field)} textarea`;
  let field;
  let timer;
  let composing = false;
  let lastSent = data.value;
  const publish = () => {
    clearTimeout(timer);
    if (!field || composing || field.value === lastSent) return;
    lastSent = field.value;
    setStateValue("text", lastSent);
  };
  const input = () => {
    clearTimeout(timer);
    if (!composing) timer = setTimeout(publish, 180);
  };
  const compositionStart = () => { composing = true; clearTimeout(timer); };
  const compositionEnd = () => { composing = false; input(); };
  const detach = () => {
    if (!field) return;
    field.removeEventListener("input", input);
    field.removeEventListener("blur", publish);
    field.removeEventListener("compositionstart", compositionStart);
    field.removeEventListener("compositionend", compositionEnd);
  };
  const attach = () => {
    const next = document.querySelector(selector);
    if (next === field) return;
    detach();
    field = next;
    if (!field) return;
    field.addEventListener("input", input);
    field.addEventListener("blur", publish);
    field.addEventListener("compositionstart", compositionStart);
    field.addEventListener("compositionend", compositionEnd);
  };
  attach();
  const observer = new MutationObserver(attach);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => {
    clearTimeout(timer);
    observer.disconnect();
    detach();
  };
}
