"""The JavaScript run inside Jarvis's own tab."""

# the name a person would call a control, and whether clicking it can send or submit something
NAMES = r"""
const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 80);
const labelled = e => (e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => e.ownerDocument.getElementById(i)?.innerText || '').join(' ');
const textBox = e => e.matches('input:not([type=button]):not([type=submit]):not([type=reset]):not([type=image]):not([type=checkbox]):not([type=radio]),textarea,[contenteditable=""],[contenteditable=true],[role=textbox],[role=searchbox]');
const nameOf = e => clean(e.getAttribute('aria-label')) || clean(labelled(e)) || clean([...(e.labels || [])].map(l => l.innerText).join(' '))
  || (e.matches('input[type=button],input[type=submit],input[type=reset]') ? clean(e.value) : '')
  || (textBox(e) || e.matches('select') ? '' : clean(e.innerText)) || clean(e.placeholder) || clean(e.getAttribute('title'))
  || clean(e.querySelector('img[alt]')?.alt) || clean(e.getAttribute('alt')) || clean(e.getAttribute('name')) || clean(e.id);
const roleOf = e => e.getAttribute('role') || (e.matches('a[href]') ? 'link' : e.matches('select') ? 'list' : e.matches('canvas') ? 'canvas'
  : e.matches('input[type=checkbox]') ? 'checkbox' : e.matches('input[type=radio]') ? 'radio' : textBox(e) ? 'textbox' : 'button');
const factsOf = e => {
  const form = e.closest('form'), type = (e.getAttribute('type') || '').toLowerCase();
  const submits = !!form && ((e.matches('button') && (type === '' || type === 'submit')) || type === 'submit' || type === 'image');
  const fields = form ? [...form.querySelectorAll('input,textarea,select')].filter(f => !['hidden', 'submit', 'button'].includes(f.type)) : [];
  const search = type === 'search' || e.getAttribute('role') === 'searchbox' || !!e.closest('[role=search],search')
    || (!!form && (form.method || 'get').toLowerCase() === 'get' && fields.length <= 1)
    || (textBox(e) && /^(q|query|search)$/i.test(e.getAttribute('name') || ''));
  const secret = type === 'password' || /^cc-|one-time-code|password/i.test(e.getAttribute('autocomplete') || '');
  return { name: nameOf(e), role: roleOf(e), type, submits, inForm: !!form, search, secret, text: textBox(e),
           href: e.matches('a[href]') ? e.getAttribute('href').slice(0, 200) : '' };
};
"""

SNAPSHOT = "(start) => {" + NAMES + r"""
const WANT = 'a[href],button,input:not([type=hidden]),select,textarea,summary,canvas,[role=button],[role=link],[role=tab],[role=checkbox],'
  + '[role=menuitem],[role=option],[role=switch],[role=radio],[role=combobox],[role=textbox],[role=searchbox],[onclick],[contenteditable=""],[contenteditable=true]';
const found = [];
const walk = root => { for (const e of root.querySelectorAll('*')) { if (e.matches(WANT)) found.push(e); else e.removeAttribute('data-jarvis'); if (e.shadowRoot) walk(e.shadowRoot); } };
walk(document);
const elements = [];
for (const e of found) {
  const box = e.getBoundingClientRect(), style = getComputedStyle(e);
  if (box.width < 2 || box.height < 2 || style.visibility === 'hidden' || e.disabled) { e.removeAttribute('data-jarvis'); continue; }
  if (elements.length >= 200) break;
  const n = start + elements.length, f = factsOf(e);
  e.setAttribute('data-jarvis', n);
  const value = f.secret ? '' : f.text ? clean(e.value ?? e.innerText) : e.matches('select') ? clean(e.selectedOptions[0]?.text) : '';
  const state = [e.checked ? 'checked' : '', e.getAttribute('aria-expanded') === 'true' ? 'open' : '',
                 e.getAttribute('aria-pressed') === 'true' || e.getAttribute('aria-selected') === 'true' ? 'on' : ''].filter(Boolean).join(' ');
  elements.push({ n, ...f, value, state, seen: box.bottom > 0 && box.top < innerHeight });
}
const headings = [...document.querySelectorAll('h1,h2,h3')].map(h => clean(h.innerText)).filter(Boolean).slice(0, 15);
const text = (document.body?.innerText || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
return { elements, headings, text };
}"""

# what counts as "something happened": address, title, words, and the state of every control
SIGNATURE = r"""() => {
const states = [...document.querySelectorAll('input,textarea,select,[aria-expanded],[aria-pressed],[aria-selected],[aria-checked],details')]
  .map(e => [e.type === 'password' ? '' : e.value, e.checked, e.open, e.getAttribute('aria-expanded'), e.getAttribute('aria-pressed'), e.getAttribute('aria-selected'), e.getAttribute('aria-checked')].join('|'));
return [location.href, document.title, document.body?.innerText, states.join(';'), Math.round(scrollY), document.querySelectorAll('*').length].join('\n');
}"""

FOCUSED = "() => {" + NAMES + r"""
let e = document.activeElement;
while (e?.shadowRoot?.activeElement) e = e.shadowRoot.activeElement;
return !e || e === document.body ? null : factsOf(e);
}"""

# the page's code with the noise and anything secret removed
CODE = r"""(find) => {
const copy = document.documentElement.cloneNode(true);
copy.querySelectorAll('script,style,noscript,template,iframe,svg>*,input[type=hidden],meta,link').forEach(e => e.remove());
copy.querySelectorAll('*').forEach(e => { for (const a of [...e.attributes]) {
  if (a.name === 'value' || a.name === 'data-jarvis' || a.name === 'style' || a.name === 'nonce' || /token|csrf|session/i.test(a.name)) e.removeAttribute(a.name);
  else if (a.value.length > 120) e.setAttribute(a.name, a.value.slice(0, 120) + '...');
} });
const code = copy.outerHTML.replace(/\n\s*\n+/g, '\n');
if (!find) return code.slice(0, 6000);
const low = code.toLowerCase(), want = find.toLowerCase(), parts = [];
for (let at = low.indexOf(want); at >= 0 && parts.length < 4; at = low.indexOf(want, at + 1200)) parts.push(code.slice(Math.max(0, at - 400), at + 1000));
return parts.join('\n...\n');
}"""

# "watch me": your clicks and typed words in Jarvis's tab. Password and card boxes are never read.
RECORDER = "(() => {" + NAMES + r"""
if (window.__jarvisWatching) return; window.__jarvisWatching = true;
const tell = step => window.jarvisRecord && window.jarvisRecord(step);
const target = e => e.composedPath()[0]?.closest?.('a[href],button,input,select,textarea,summary,[role],[onclick],[contenteditable=""],[contenteditable=true]');
addEventListener('click', ev => { const e = target(ev); if (!e || !ev.isTrusted) return; const f = factsOf(e); if (!f.text && !f.secret && !e.matches('select') && f.name) tell({ kind: 'click', ...f }); }, true);
const typed = (e, enter) => { const f = factsOf(e); if (f.secret) return tell({ kind: 'secret' }); tell({ kind: 'type', ...f, value: (e.matches('select') ? e.selectedOptions[0]?.text ?? '' : e.value ?? e.innerText ?? '').slice(0, 300), enter }); };
addEventListener('change', ev => { const e = target(ev); if (e && ev.isTrusted && (factsOf(e).text || e.matches('select'))) typed(e, false); }, true);
addEventListener('keydown', ev => { const e = target(ev); if (e && ev.isTrusted && ev.key === 'Enter' && factsOf(e).text) typed(e, true); }, true);
})()"""
