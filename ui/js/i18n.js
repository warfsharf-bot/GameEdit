/** Internationalization engine with live DOM & template translation (active: RU & EN). */

// Active languages shown in Settings (additional locale files are preserved in ui/locales/ for later)
export const SUPPORTED_LANGUAGES = [
  { code: "ru", badge: "RU", nativeName: "Русский", englishName: "Russian" },
  { code: "en", badge: "EN", nativeName: "English", englishName: "English" },
];

const VALID_LANG_SET = new Set(SUPPORTED_LANGUAGES.map((l) => l.code));
const CYRILLIC_RE = /[А-Яа-яЁё]/;
const TRANSLATABLE_ATTRS = ["placeholder", "title", "aria-label", "alt", "label"];
const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "CODE", "PRE", "TEXTAREA", "SVG"]);

const ORIG_TEXT = new WeakMap();
const LAST_APPLIED_TEXT = new WeakMap();
const ORIG_ATTRS = new WeakMap();
const LAST_APPLIED_ATTRS = new WeakMap();
const LOCALE_CACHE = new Map();
const LISTENERS = new Set();

const SKIP_ANCESTOR_SELECTOR = ".no-i18n, [data-no-i18n='1'], script, style, code, pre, textarea, svg";

let currentLang = "ru";
let activeDict = { strings: {}, patterns: [] };
let observer = null;
let observerConnected = false;
let hasTranslatedOnce = false;
let isApplying = false;
let pendingRoots = new Set();
let flushScheduled = false;
let langSwitchSeq = 0;

export function getLanguage() {
  return currentLang;
}

export function getLanguageMeta(code = currentLang) {
  return SUPPORTED_LANGUAGES.find((l) => l.code === code) || SUPPORTED_LANGUAGES[0];
}

export function onLanguageChange(fn) {
  if (typeof fn === "function") LISTENERS.add(fn);
  return () => LISTENERS.delete(fn);
}

function compileLocale(raw) {
  const strings = raw && typeof raw.strings === "object" && raw.strings ? raw.strings : {};
  const patterns = [];
  if (Array.isArray(raw?.patterns)) {
    for (const item of raw.patterns) {
      if (!Array.isArray(item) || item.length < 2) continue;
      try {
        patterns.push([new RegExp(item[0]), String(item[1])]);
      } catch {
        // Ignore malformed pattern defensively
      }
    }
  }
  return { strings, patterns };
}

async function loadLocale(code) {
  if (code === "ru") {
    return { strings: {}, patterns: [] };
  }
  if (LOCALE_CACHE.has(code)) {
    return LOCALE_CACHE.get(code);
  }
  try {
    const resp = await fetch(`locales/${code}.json`, { cache: "no-cache" });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const raw = await resp.json();
    const compiled = compileLocale(raw);
    LOCALE_CACHE.set(code, compiled);
    return compiled;
  } catch {
    return { strings: {}, patterns: [] };
  }
}

function normalizeSpace(str) {
  return str.replace(/\s+/g, " ").trim();
}

function applyPatterns(text, depth = 0) {
  if (depth > 2 || !CYRILLIC_RE.test(text)) return text;
  const { strings, patterns } = activeDict;

  if (Object.prototype.hasOwnProperty.call(strings, text)) {
    return strings[text];
  }

  for (const [re, tpl] of patterns) {
    const m = re.exec(text);
    if (m) {
      const replaced = tpl.replace(/\$(\d+)/g, (_, idxStr) => {
        const idx = Number(idxStr);
        const cap = m[idx] ?? "";
        if (cap && CYRILLIC_RE.test(cap) && cap !== text) {
          return translateCore(cap, depth + 1);
        }
        return cap;
      });
      return replaced;
    }
  }
  return text;
}

function translateCore(trimmed, depth = 0) {
  if (!trimmed || currentLang === "ru" || !CYRILLIC_RE.test(trimmed)) {
    return trimmed;
  }
  const { strings } = activeDict;

  // 1. Direct exact lookup
  if (Object.prototype.hasOwnProperty.call(strings, trimmed)) {
    return strings[trimmed];
  }

  // 2. Regex template patterns
  const byPattern = applyPatterns(trimmed, depth);
  if (byPattern !== trimmed) {
    return byPattern;
  }

  if (depth >= 2) return trimmed;

  // 3. Compound segments joined with " · "
  if (trimmed.includes(" · ")) {
    const parts = trimmed.split(" · ");
    let changed = false;
    const mapped = parts.map((part) => {
      const p = part.trim();
      const tr = translateCore(p, depth + 1);
      if (tr !== p) changed = true;
      return tr;
    });
    if (changed) return mapped.join(" · ");
  }

  // 4. Parenthesized suffix e.g. "Foo (Каталог)" or "Оптимизация (15)"
  const parenMatch = /^(.+?)\s+\(([^()]+)\)$/.exec(trimmed);
  if (parenMatch) {
    const left = parenMatch[1].trim();
    const inside = parenMatch[2].trim();
    const trLeft = translateCore(left, depth + 1);
    const trInside = translateCore(inside, depth + 1);
    if (trLeft !== left || trInside !== inside) {
      return `${trLeft} (${trInside})`;
    }
  }

  // 5. Key: Value pairs e.g. "Аккаунт: email@example.com"
  const colonIdx = trimmed.indexOf(": ");
  if (colonIdx > 0 && colonIdx < 64) {
    const k = trimmed.slice(0, colonIdx).trim();
    const v = trimmed.slice(colonIdx + 2).trim();
    const trK = translateCore(k, depth + 1);
    const trV = CYRILLIC_RE.test(v) ? translateCore(v, depth + 1) : v;
    if (trK !== k || trV !== v) {
      return `${trK}: ${trV}`;
    }
  }

  return trimmed;
}

export function translateText(raw) {
  if (raw == null) return "";
  const str = String(raw);
  if (currentLang === "ru" || !CYRILLIC_RE.test(str)) {
    return str;
  }
  const lead = /^\s*/.exec(str)?.[0] || "";
  const trail = /\s*$/.exec(str)?.[0] || "";
  const core = normalizeSpace(str);
  if (!core) return str;
  const translated = translateCore(core, 0);
  if (translated === core) return str;
  return `${lead}${translated}${trail}`;
}

export const t = translateText;

/**
 * Translates Russian comment lines inside generated game config previews
 * (e.g. `// --- Мышь и чувствительность ---`, `; ...`, `# ...`, echo banner)
 * while leaving actual CVARs, keybinds, and numeric values untouched.
 */
export function translateConfigComments(text) {
  if (text == null) return "";
  const str = String(text);
  if (currentLang === "ru" || !CYRILLIC_RE.test(str)) {
    return str;
  }
  return str
    .split("\n")
    .map((line) => {
      if (!CYRILLIC_RE.test(line)) return line;
      const mComment = /^(\s*(?:\/\/|#|;)(\s*))(.*)$/.exec(line);
      if (mComment) {
        const [, prefix, , body] = mComment;
        const trimmedBody = body.trim();
        // Try full line first, then comment body
        const fullTr = translateText(line.trim());
        if (fullTr !== line.trim() && !CYRILLIC_RE.test(fullTr)) {
          return line.replace(line.trim(), fullTr);
        }
        const bodyTr = translateText(trimmedBody);
        if (bodyTr !== trimmedBody) {
          return `${prefix}${bodyTr}`;
        }
        return line;
      }
      const mEcho = /^(\s*echo\s+")([^"]+)("\s*)$/.exec(line);
      if (mEcho) {
        const tr = translateText(mEcho[2]);
        return `${mEcho[1]}${tr}${mEcho[3]}`;
      }
      return translateText(line);
    })
    .join("\n");
}

function shouldSkipElement(el) {
  if (!el || el.nodeType !== Node.ELEMENT_NODE) return false;
  if (SKIP_TAGS.has(el.tagName)) return true;
  if (el.classList?.contains("no-i18n") || el.dataset?.noI18n === "1") return true;
  if (typeof el.closest === "function" && el.closest(SKIP_ANCESTOR_SELECTOR)) return true;
  return false;
}

function translateAttributes(el) {
  if (!el || el.nodeType !== Node.ELEMENT_NODE || shouldSkipElement(el)) return;
  let saved = ORIG_ATTRS.get(el);
  let lastApplied = LAST_APPLIED_ATTRS.get(el);

  for (const attr of TRANSLATABLE_ATTRS) {
    if (!el.hasAttribute(attr)) continue;
    const curVal = el.getAttribute(attr) || "";
    const hadSaved = Boolean(saved && Object.prototype.hasOwnProperty.call(saved, attr));
    const prevApplied = lastApplied && Object.prototype.hasOwnProperty.call(lastApplied, attr)
      ? lastApplied[attr]
      : undefined;

    let origVal;
    if (!hadSaved) {
      if (!CYRILLIC_RE.test(curVal)) continue;
      origVal = curVal;
      if (!saved) {
        saved = {};
        ORIG_ATTRS.set(el, saved);
      }
      saved[attr] = origVal;
    } else {
      origVal = saved[attr];
      // Only refresh the Russian baseline if external JS genuinely mutated this attribute
      // (i.e. curVal is NOT the value that i18n itself wrote on the previous pass).
      if (curVal !== prevApplied && (currentLang === "ru" || CYRILLIC_RE.test(curVal))) {
        origVal = curVal;
        saved[attr] = origVal;
      }
    }

    const nextVal = currentLang === "ru" ? origVal : translateText(origVal);
    if (!lastApplied) {
      lastApplied = {};
      LAST_APPLIED_ATTRS.set(el, lastApplied);
    }
    lastApplied[attr] = nextVal;
    if (nextVal !== curVal) {
      el.setAttribute(attr, nextVal);
    }
  }
}

function translateTextNode(node) {
  const parent = node.parentElement;
  if (!parent || shouldSkipElement(parent)) return;
  const curVal = node.nodeValue || "";
  let origVal = ORIG_TEXT.get(node);
  const prevApplied = LAST_APPLIED_TEXT.get(node);

  if (origVal === undefined) {
    if (!CYRILLIC_RE.test(curVal)) return;
    origVal = curVal;
    ORIG_TEXT.set(node, origVal);
  } else if (curVal !== prevApplied && (currentLang === "ru" || CYRILLIC_RE.test(curVal))) {
    // Only update baseline when external JS wrote a new value (never overwrite with i18n's own output)
    origVal = curVal;
    ORIG_TEXT.set(node, origVal);
  }

  const nextVal = currentLang === "ru" ? origVal : translateText(origVal);
  LAST_APPLIED_TEXT.set(node, nextVal);
  if (nextVal !== curVal) {
    node.nodeValue = nextVal;
  }
}

export function translateDom(root = document.body) {
  if (!root) return;
  if (currentLang === "ru" && !hasTranslatedOnce) return;
  if (currentLang !== "ru") hasTranslatedOnce = true;
  const prevApplying = isApplying;
  isApplying = true;
  try {
    if (root.nodeType === Node.TEXT_NODE) {
      translateTextNode(root);
      return;
    }
    if (root.nodeType === Node.ELEMENT_NODE) {
      if (shouldSkipElement(root)) return;
      translateAttributes(root);
    }

    const walker = document.createTreeWalker(
      root,
      NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
      {
        acceptNode(node) {
          if (node.nodeType === Node.ELEMENT_NODE && shouldSkipElement(node)) {
            return NodeFilter.FILTER_REJECT;
          }
          return NodeFilter.FILTER_ACCEPT;
        },
      }
    );

    let cur;
    while ((cur = walker.nextNode())) {
      if (cur.nodeType === Node.TEXT_NODE) {
        translateTextNode(cur);
      } else if (cur.nodeType === Node.ELEMENT_NODE) {
        translateAttributes(cur);
      }
    }
  } finally {
    // Discard MutationObserver records produced by i18n's own DOM mutations so
    // the observer never loops back onto translated nodes after isApplying resets.
    if (!prevApplying && observer && typeof observer.takeRecords === "function") {
      observer.takeRecords();
    }
    isApplying = prevApplying;
  }
}

function scheduleFlush(node) {
  if (!node) return;
  pendingRoots.add(node);
  if (flushScheduled) return;
  flushScheduled = true;
  queueMicrotask(() => {
    flushScheduled = false;
    const batch = [...pendingRoots];
    pendingRoots.clear();
    if (currentLang === "ru") return;
    for (const target of batch) {
      if (target && target.isConnected) {
        translateDom(target);
      }
    }
  });
}

export function startI18nObserver() {
  if (typeof MutationObserver === "undefined" || !document.body) return;
  if (currentLang === "ru") {
    if (observer && observerConnected) {
      observer.disconnect();
      observerConnected = false;
    }
    return;
  }
  if (!observer) {
    observer = new MutationObserver((mutations) => {
      if (isApplying || currentLang === "ru") return;
      for (const m of mutations) {
        if (m.type === "childList") {
          for (const added of m.addedNodes) {
            if (added.nodeType === Node.ELEMENT_NODE || added.nodeType === Node.TEXT_NODE) {
              scheduleFlush(added);
            }
          }
        } else if (m.type === "characterData") {
          scheduleFlush(m.target);
        } else if (m.type === "attributes") {
          scheduleFlush(m.target);
        }
      }
    });
  }
  if (!observerConnected) {
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: TRANSLATABLE_ATTRS,
    });
    observerConnected = true;
  }
}

export async function setLanguage(code, { silent = false } = {}) {
  const reqId = ++langSwitchSeq;
  const clean = String(code || "ru").trim().toLowerCase();
  const next = VALID_LANG_SET.has(clean) ? clean : "ru";
  const dict = await loadLocale(next);
  if (reqId !== langSwitchSeq) {
    return currentLang;
  }
  activeDict = dict;
  currentLang = next;
  pendingRoots.clear();
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.lang = next;
  }
  startI18nObserver();
  translateDom(document.body);
  if (!silent) {
    for (const fn of LISTENERS) {
      try {
        fn(next);
      } catch {
        // ignore listener errors
      }
    }
  }
  return next;
}

export async function initI18n(langCode = "ru") {
  startI18nObserver();
  return setLanguage(langCode, { silent: true });
}
