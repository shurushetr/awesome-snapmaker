import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getLocalizedIssueTemplateUrl,
  getLocalizedTranslateUrl,
  normalizeLocaleCode,
  safeExternalUrl,
  safeImageSrc,
  safeMarkdownHref,
} from "../js/config.js";
import { setupHelpModal } from "../js/help-modal.js";
import { createTranslator, detectLocale } from "../js/i18n.js";
import { attachCardDelegation, renderRecordsList } from "../js/render.js";
import { compileRecordDescription, parseSafeHtmlFragment } from "../js/sanitize.js";
import {
  buildUrlSearch,
  clearFilterState,
  createDebounce,
  createFilterState,
  cycleFilterTag,
  filterAndSortRecords,
  parseUrlState,
  readFavorites,
  safeReplaceHistoryState,
  toggleFavoriteId,
} from "../js/state.js";
import { parseFreeTags } from "../js/submit-modal.js";

/** Lightweight zero-dependency DOM mock for Node Vitest unit testing. */
function createMockDocument() {
  class MockClassList {
    constructor(el) {
      this.el = el;
    }
    _set() {
      return new Set((this.el.attrs.get("class") || "").split(/\s+/).filter(Boolean));
    }
    _save(set) {
      const val = Array.from(set).join(" ");
      if (val) this.el.attrs.set("class", val);
      else this.el.attrs.delete("class");
    }
    add(...cls) {
      const s = this._set();
      cls.forEach((c) => s.add(c));
      this._save(s);
    }
    remove(...cls) {
      const s = this._set();
      cls.forEach((c) => s.delete(c));
      this._save(s);
    }
    toggle(c, force) {
      const s = this._set();
      const next = force !== undefined ? Boolean(force) : !s.has(c);
      if (next) s.add(c);
      else s.delete(c);
      this._save(s);
      return next;
    }
    contains(c) {
      return this._set().has(c);
    }
  }

  class MockNode {
    constructor(nodeType, tagName = "") {
      this.nodeType = nodeType;
      this.tagName = tagName;
      this.parentNode = null;
      this.childNodes = [];
      this.attrs = new Map();
      this.dataset = {};
      this.listeners = new Map();
      this.nodeValue = "";
      this.classList = new MockClassList(this);
    }
    get className() {
      return this.attrs.get("class") || "";
    }
    set className(val) {
      this.attrs.set("class", String(val));
    }
    get textContent() {
      if (this.nodeType === 3) return this.nodeValue;
      return this.childNodes.map((c) => c.textContent).join("");
    }
    set textContent(val) {
      this.childNodes = [];
      if (this.nodeType === 3) {
        this.nodeValue = String(val);
      } else if (String(val)) {
        const t = new MockNode(3);
        t.nodeValue = String(val);
        t.parentNode = this;
        this.childNodes.push(t);
      }
    }
    setAttribute(k, v) {
      this.attrs.set(String(k), String(v));
    }
    getAttribute(k) {
      return this.attrs.has(String(k)) ? this.attrs.get(String(k)) : null;
    }
    appendChild(child) {
      if (child.nodeType === 11) {
        for (const grand of child.childNodes) {
          grand.parentNode = this;
          this.childNodes.push(grand);
        }
        child.childNodes = [];
        return child;
      }
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    replaceChildren(...nodes) {
      this.childNodes = [];
      for (const n of nodes) this.appendChild(n);
    }
    cloneNode(deep = false) {
      const copy = new MockNode(this.nodeType, this.tagName);
      copy.nodeValue = this.nodeValue;
      copy.attrs = new Map(this.attrs);
      copy.dataset = { ...this.dataset };
      if (deep) {
        for (const child of this.childNodes) {
          copy.appendChild(child.cloneNode(true));
        }
      }
      return copy;
    }
    addEventListener(type, fn) {
      const list = this.listeners.get(type) || [];
      list.push(fn);
      this.listeners.set(type, list);
    }
    removeEventListener(type, fn) {
      const list = this.listeners.get(type) || [];
      this.listeners.set(
        type,
        list.filter((item) => item !== fn),
      );
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      for (const fn of this.listeners.get(event.type) || []) {
        fn(event);
      }
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    matches(selector) {
      return selector.split(",").some((part) => {
        const trimmed = part.trim();
        if (trimmed.startsWith(".")) {
          return this.classList.contains(trimmed.slice(1));
        }
        return this.tagName.toLowerCase() === trimmed.toLowerCase();
      });
    }
    closest(selector) {
      let cur = this;
      while (cur) {
        if (cur.nodeType === 1 && cur.matches(selector)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
  }

  const doc = {
    createDocumentFragment() {
      return new MockNode(11);
    },
    createTextNode(text) {
      const n = new MockNode(3);
      n.nodeValue = String(text);
      return n;
    },
    createElement(tag) {
      const el = new MockNode(1, String(tag).toUpperCase());
      if (String(tag).toLowerCase() === "template") {
        el.content = doc.createDocumentFragment();
      }
      return el;
    },
    createElementNS(_ns, tag) {
      return new MockNode(1, String(tag));
    },
  };
  return { doc, MockNode };
}

function createMemoryStorage() {
  const map = new Map();
  return {
    getItem(k) {
      return map.has(k) ? map.get(k) : null;
    },
    setItem(k, v) {
      map.set(k, String(v));
    },
    removeItem(k) {
      map.delete(k);
    },
  };
}

afterEach(() => {
  vi.useRealTimers();
});

describe("js/config.js — URL & Locale Hardening", () => {
  it("validates public http(s) URLs and rejects unsafe schemes, credentials, and traversal", () => {
    expect(safeExternalUrl("https://github.com/shurushetr/awesome-snapmaker")).toBe(
      "https://github.com/shurushetr/awesome-snapmaker",
    );
    expect(safeExternalUrl("javascript:alert(1)")).toBeNull();
    expect(safeExternalUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(safeExternalUrl("https://user:pass@example.com/")).toBeNull();

    expect(safeMarkdownHref("mailto:maker@example.com")).toBe("mailto:maker@example.com");
    expect(safeMarkdownHref("mailto:a\x00@example.com")).toBeNull();
    expect(safeMarkdownHref("vbscript:msgbox(1)")).toBeNull();

    expect(safeImageSrc("/images/Cards_Files/a/1.jpg", { isFileProtocol: false })).toBe(
      "/images/Cards_Files/a/1.jpg",
    );
    expect(
      safeImageSrc("/images/Cards_Files/a/1.jpg", { isFileProtocol: true, isLocalized: true }),
    ).toBe("../images/Cards_Files/a/1.jpg");
    expect(safeImageSrc("/images/%2e%2e/data.yml", { isFileProtocol: false })).toBeNull();
    expect(safeImageSrc("/images/../secret.jpg", { isFileProtocol: false })).toBeNull();
    expect(safeImageSrc("/images/./secret.jpg", { isFileProtocol: false })).toBeNull();
    expect(safeImageSrc("/images/a\u202e.jpg", { isFileProtocol: false })).toBeNull();
    expect(safeImageSrc("http://insecure.example.com/pic.jpg", { isFileProtocol: false })).toBeNull();
    expect(safeImageSrc("https://cdn.example.com/pic.jpg", { isFileProtocol: false })).toBe(
      "https://cdn.example.com/pic.jpg",
    );
  });

  it("normalizes BCP-47 locale tags and builds localized GitHub links", () => {
    expect(normalizeLocaleCode("zh_TW")).toBe("zh-hk");
    expect(normalizeLocaleCode("zh-Hans-CN")).toBe("zh-cn");
    expect(normalizeLocaleCode("de-AT")).toBe("de");
    expect(normalizeLocaleCode("EN-PIRATE")).toBe("en-pirate");
    expect(normalizeLocaleCode("xx-unknown")).toBeNull();
    expect(normalizeLocaleCode("constructor")).toBeNull();
    expect(normalizeLocaleCode("toString")).toBeNull();
    expect(normalizeLocaleCode("__proto__")).toBeNull();

    expect(getLocalizedIssueTemplateUrl("de", null)).toContain("04-submit-resource-de.yml");
    expect(getLocalizedTranslateUrl("ar", null)).toContain("/blob/main/locales/ar.yml");
  });
});

describe("js/sanitize.js — Strict Allow-List DOM Fragment Parsing", () => {
  it("strips dangerous subtrees/attributes and enforces safe link, img, and table-scroll contracts", () => {
    const { doc } = createMockDocument();

    class StubDOMParser {
      parseFromString() {
        const body = doc.createElement("body");

        // Dangerous script + svg subtrees must disappear completely.
        const script = doc.createElement("script");
        script.textContent = "alert(1)";
        body.appendChild(script);

        const svg = doc.createElement("svg");
        svg.setAttribute("onload", "alert(1)");
        body.appendChild(svg);

        // Safe paragraph with safe link, evil link, and event handler attribute.
        const p = doc.createElement("p");
        p.setAttribute("onclick", "evil()");
        const goodA = doc.createElement("a");
        goodA.setAttribute("href", "https://forum.snapmaker.com/t/1");
        goodA.setAttribute("onclick", "steal()");
        goodA.textContent = "Forum";
        p.appendChild(goodA);

        const badA = doc.createElement("a");
        badA.setAttribute("href", "javascript:alert(1)");
        badA.textContent = "Evil";
        p.appendChild(badA);
        body.appendChild(p);

        // Safe img + traversal img.
        const goodImg = doc.createElement("img");
        goodImg.setAttribute("src", "/images/Cards_Files/a/1.jpg");
        goodImg.setAttribute("alt", "PCB");
        goodImg.setAttribute("class", "float-right injected-class");
        goodImg.setAttribute("width", "640");
        goodImg.setAttribute("height", "not-digits");
        goodImg.setAttribute("onerror", "alert(1)");
        body.appendChild(goodImg);

        const badImg = doc.createElement("img");
        badImg.setAttribute("src", "/images/%2e%2e/data.yml");
        body.appendChild(badImg);

        // Accessible table-scroll wrapper.
        const wrap = doc.createElement("div");
        wrap.setAttribute("class", "table-scroll extra");
        wrap.setAttribute("tabindex", "0");
        wrap.setAttribute("role", "region");
        wrap.setAttribute("aria-label", "Resource reference table");
        wrap.setAttribute("style", "color:red");
        body.appendChild(wrap);

        return { body };
      }
    }

    const frag = parseSafeHtmlFragment("<ignored>", "fallback", {
      doc,
      DOMParserClass: StubDOMParser,
      isFileProtocol: false,
    });

    // Only p, goodImg, and table-scroll div survive (script, svg, badImg dropped).
    expect(frag.childNodes).toHaveLength(3);

    const pOut = frag.childNodes[0];
    expect(pOut.tagName).toBe("P");
    expect(pOut.getAttribute("onclick")).toBeNull();
    const goodAOut = pOut.childNodes[0];
    expect(goodAOut.getAttribute("href")).toBe("https://forum.snapmaker.com/t/1");
    expect(goodAOut.getAttribute("target")).toBe("_blank");
    expect(goodAOut.getAttribute("rel")).toBe("noopener noreferrer");
    expect(goodAOut.getAttribute("onclick")).toBeNull();

    const badAOut = pOut.childNodes[1];
    expect(badAOut.getAttribute("href")).toBeNull();
    expect(badAOut.textContent).toBe("Evil");

    const imgOut = frag.childNodes[1];
    expect(imgOut.tagName).toBe("IMG");
    expect(imgOut.getAttribute("src")).toBe("/images/Cards_Files/a/1.jpg");
    expect(imgOut.getAttribute("class")).toBe("float-right");
    expect(imgOut.getAttribute("width")).toBe("640");
    expect(imgOut.getAttribute("height")).toBeNull();
    expect(imgOut.getAttribute("onerror")).toBeNull();
    expect(imgOut.getAttribute("loading")).toBe("lazy");

    const wrapOut = frag.childNodes[2];
    expect(wrapOut.getAttribute("class")).toBe("table-scroll");
    expect(wrapOut.getAttribute("tabindex")).toBe("0");
    expect(wrapOut.getAttribute("role")).toBe("region");
    expect(wrapOut.getAttribute("style")).toBeNull();
  });

  it("fails closed to plain text when DOMParser is unavailable or description_html is empty", () => {
    const { doc } = createMockDocument();
    const tpl = compileRecordDescription(
      { description: "<script>raw</script> plain text", description_html: "" },
      { doc, DOMParserClass: undefined },
    );
    expect(tpl).not.toBeNull();
    expect(tpl.content.childNodes).toHaveLength(1);
    expect(tpl.content.childNodes[0].tagName).toBe("P");
    expect(tpl.content.childNodes[0].textContent).toBe("<script>raw</script> plain text");
  });
});

describe("js/state.js — Debounce, Safe History, Filtering, URL Round-Trip & Favorites", () => {
  it("coalesces rapid calls via createDebounce and supports flush() and cancel()", () => {
    vi.useFakeTimers();
    const spy = vi.fn();
    const debounced = createDebounce(spy, 150);

    debounced.call("a");
    vi.advanceTimersByTime(100);
    debounced.call("b");
    vi.advanceTimersByTime(100);
    expect(spy).not.toHaveBeenCalled();

    vi.advanceTimersByTime(50);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenLastCalledWith("b");

    debounced.call("c");
    debounced.flush();
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy).toHaveBeenLastCalledWith("c");

    debounced.call("d");
    debounced.cancel();
    vi.advanceTimersByTime(300);
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("guards history.replaceState against Safari SecurityError exceptions", () => {
    const throwingHistory = {
      replaceState() {
        throw new Error("SecurityError: Attempt to use history.replaceState() more than 100 times");
      },
    };
    expect(safeReplaceHistoryState("/?q=u1", throwingHistory)).toBe(false);

    const replaceSpy = vi.fn();
    expect(safeReplaceHistoryState("/?q=u1", { replaceState: replaceSpy })).toBe(true);
    expect(replaceSpy).toHaveBeenCalledWith(null, "", "/?q=u1");
  });

  it("filters, excludes, sorts, limits, and falls back gracefully when Fuse is null", () => {
    const records = [
      {
        id: "r-old",
        title: "U1 Input Shaper Guide",
        description: "Calibration steps",
        date_added: "2025-01-10",
        difficulty: "BEGINNER",
        cost: "FREE",
        language: "EN",
        tags: { machine_type: ["U1"], machine_tool_type: ["FDM"], record_type: ["ARTICLE"], official_flag: ["UNOFFICIAL"] },
      },
      {
        id: "r-new",
        title: "Artisan Laser Guide",
        description: "Laser cutting settings",
        date_added: "2026-06-01",
        difficulty: "INTERMEDIATE",
        cost: "PAID",
        language: "EN",
        tags: { machine_type: ["ARTISAN"], machine_tool_type: ["LASER"], record_type: ["ARTICLE"], official_flag: ["OFFICIAL"] },
      },
    ];

    const state = createFilterState();
    expect(cycleFilterTag(state, "machine", "U1")).toBe("included");
    let res = filterAndSortRecords(records, { filterState: state, sortOrder: "newest" });
    expect(res.map((r) => r.id)).toEqual(["r-old"]);

    expect(cycleFilterTag(state, "machine", "U1")).toBe("excluded");
    res = filterAndSortRecords(records, { filterState: state, sortOrder: "newest" });
    expect(res.map((r) => r.id)).toEqual(["r-new"]);

    expect(cycleFilterTag(state, "machine", "U1")).toBe("none");
    clearFilterState(state);

    // Offline substring fallback when fuse === null.
    res = filterAndSortRecords(records, {
      query: "shaper",
      fuse: null,
      filterState: state,
      sortOrder: "relevance",
    });
    expect(res.map((r) => r.id)).toEqual(["r-old"]);

    // Favorites filter + limit.
    res = filterAndSortRecords(records, {
      filterState: state,
      showFavorites: true,
      favoritesSet: new Set(["r-new"]),
      sortOrder: "oldest",
      limitStr: "1",
    });
    expect(res.map((r) => r.id)).toEqual(["r-new"]);
  });

  it("round-trips URL query params and safely persists favorites", () => {
    const parsed = parseUrlState("?q=laser&sort=oldest&limit=5&fav=true&inc_machine=U1|RAY&exc_cost=PAID");
    expect(parsed.query).toBe("laser");
    expect(parsed.sort).toBe("oldest");
    expect(parsed.limit).toBe("5");
    expect(parsed.showFavorites).toBe(true);
    expect(Array.from(parsed.filterState.active.machine)).toEqual(["U1", "RAY"]);
    expect(Array.from(parsed.filterState.excluded.cost)).toEqual(["PAID"]);

    const qs = buildUrlSearch({
      query: parsed.query,
      sortOrder: parsed.sort,
      limitStr: parsed.limit,
      showFavorites: parsed.showFavorites,
      filterState: parsed.filterState,
    });
    expect(qs).toContain("q=laser");
    expect(qs).toContain("sort=oldest");
    expect(qs).toContain("limit=5");
    expect(qs).toContain("fav=true");

    const storage = createMemoryStorage();
    expect(readFavorites(storage)).toEqual([]);
    expect(toggleFavoriteId("r-1", storage)).toBe(true);
    expect(readFavorites(storage)).toEqual(["r-1"]);
    expect(toggleFavoriteId("r-1", storage)).toBe(false);
    expect(readFavorites(storage)).toEqual([]);

    // Corrupt storage JSON fails safely to [].
    storage.setItem("favorites", "{corrupt");
    expect(readFavorites(storage)).toEqual([]);
  });
});

describe("js/i18n.js, js/render.js, js/help-modal.js & js/submit-modal.js", () => {
  it("detects locale with path > storage > navigator precedence and translates tags", () => {
    const storage = createMemoryStorage();
    expect(detectLocale({ pathname: "/de/", storage, navigatorObj: { languages: ["fr"] } })).toBe("de");
    expect(storage.getItem("lang")).toBe("de");
    expect(detectLocale({ pathname: "/", storage, navigatorObj: { languages: ["fr"] } })).toBe("de");

    const emptyStorage = createMemoryStorage();
    expect(
      detectLocale({ pathname: "/", storage: emptyStorage, navigatorObj: { languages: ["zh-TW"] } }),
    ).toBe("zh-hk");

    const { t, getTranslatedTag } = createTranslator(
      {
        en: { ui_title: "EN Title", tag_universal: "UNIVERSAL", tag_fdm: "FDM" },
        de: { tag_universal: "UNIVERSELL" },
      },
      () => "de",
    );
    expect(t("ui_title")).toBe("EN Title");
    expect(getTranslatedTag("SM_2.0", "machine")).toBe("SM_2.0");
    expect(getTranslatedTag("UNIVERSAL", "machine")).toBe("UNIVERSELL");
  });

  it("renders cards without per-card click listeners and delegates clicks on #records-container", () => {
    const { doc } = createMockDocument();
    const container = doc.createElement("section");
    const countEl = doc.createElement("span");
    const { t, getTranslatedTag } = createTranslator(
      { en: { ui_item_found: "item found", ui_items_found: "items found" } },
      () => "en",
    );

    renderRecordsList({
      records: [
        {
          id: "card-1",
          title: "Card One",
          author_name: "Author",
          original_link: "https://example.com/1",
          date_added: "2026-03-10",
          tags: { machine_type: ["U1"] },
        },
      ],
      container,
      resultCountEl: countEl,
      favoritesSet: new Set(["card-1"]),
      t,
      getTranslatedTag,
      origin: "null",
      doc,
    });

    expect(countEl.textContent).toBe("1 item found");
    const card = container.childNodes[0];
    const h3 = card.childNodes[0].childNodes[0];
    const favBtn = h3.childNodes[0];
    const copyBtn = h3.childNodes[2];
    const copySvg = copyBtn.childNodes[0];

    // Zero per-card click listeners attached directly.
    expect(favBtn.listeners.get("click")).toBeUndefined();
    expect(copyBtn.listeners.get("click")).toBeUndefined();
    expect(favBtn.getAttribute("aria-pressed")).toBe("true");
    expect(copyBtn.dataset.link).toBe("https://awesome-sm-list.xyz/r/card-1/");

    // Single delegated listener catches clicks on both favorite button and nested SVG inside copy button.
    const onFav = vi.fn();
    const onCopy = vi.fn();
    const detach = attachCardDelegation({
      container,
      onToggleFavorite: onFav,
      onCopyLink: onCopy,
    });

    container.dispatchEvent({ type: "click", target: favBtn });
    container.dispatchEvent({ type: "click", target: copySvg });
    expect(onFav).toHaveBeenCalledWith(favBtn);
    expect(onCopy).toHaveBeenCalledWith(copyBtn);
    detach();
  });

  it("wires pull-only Quick Guide <dialog> open, close, and backdrop dismiss", () => {
    const { doc } = createMockDocument();
    const triggerBtn = doc.createElement("button");
    const closeBtn = doc.createElement("button");
    const doneBtn = doc.createElement("button");
    const dialogEl = doc.createElement("dialog");
    dialogEl.open = false;
    dialogEl.returnValue = "ok";
    dialogEl.showModal = vi.fn(() => {
      dialogEl.open = true;
    });
    dialogEl.close = vi.fn(() => {
      dialogEl.open = false;
      dialogEl.dispatchEvent({ type: "close" });
    });

    setupHelpModal({ triggerBtn, dialogEl, closeBtn, doneBtn });
    triggerBtn.dispatchEvent({ type: "click" });
    expect(dialogEl.showModal).toHaveBeenCalledTimes(1);
    expect(dialogEl.open).toBe(true);

    // Backdrop click (event.target === dialogEl) closes dialog and clears returnValue.
    dialogEl.dispatchEvent({ type: "click", target: dialogEl });
    expect(dialogEl.close).toHaveBeenCalledTimes(1);
    expect(dialogEl.returnValue).toBe("");

    // Also verify parseFreeTags helper.
    expect(parseFreeTags(" enclosure, , cooling , orcaslicer ")).toEqual([
      "enclosure",
      "cooling",
      "orcaslicer",
    ]);
  });
});
