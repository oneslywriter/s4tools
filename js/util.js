'use strict';
// Shared helpers: DOM builder, event bus, storage, toasts, icons.
window.S4 = window.S4 || {};
(function (S4) {
  S4.h = function (tag, attrs, ...kids) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k === 'html') el.innerHTML = v;
        else if (k === 'dataset') Object.assign(el.dataset, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    for (const kid of kids.flat(3)) {
      if (kid == null || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  };

  S4.clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  // keep a drag's pointer events on the element; a pointer that is already gone just doesn't get captured
  S4.capture = (el, id) => { try { el.setPointerCapture(id); } catch (e) { /* no such active pointer */ } };
  S4.pad3 = n => String(n).padStart(3, '0');
  S4.uid = () => Math.random().toString(36).slice(2, 10);
  S4.signed = v => (v > 0 ? '+' : '') + v;
  S4.debounce = (fn, ms) => {
    let t;
    return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  };

  // --- event bus ---
  const subs = {};
  S4.on = (ev, fn) => { (subs[ev] || (subs[ev] = new Set())).add(fn); return () => subs[ev].delete(fn); };
  S4.emit = (ev, ...a) => { if (subs[ev]) subs[ev].forEach(fn => { try { fn(...a); } catch (e) { console.error(e); } }); };

  // --- localStorage (namespaced, failure tolerant) ---
  S4.store = {
    get(k, d) {
      try { const v = localStorage.getItem('s4tools.' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; }
    },
    set(k, v) {
      try { localStorage.setItem('s4tools.' + k, JSON.stringify(v)); } catch (e) { console.warn('storage', e); }
    },
  };

  // --- toast ---
  let toastTimer;
  S4.toast = function (msg, kind) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.className = 'show' + (kind ? ' ' + kind : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = ''; }, kind === 'err' ? 6000 : 2600);
  };

  // --- download helper ---
  S4.download = function (blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.append(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  };

  // --- file picker helper ---
  S4.pickFiles = function (opts = {}) {
    return new Promise(resolve => {
      const inp = document.createElement('input');
      inp.type = 'file';
      if (opts.accept) inp.accept = opts.accept;
      if (opts.multiple) inp.multiple = true;
      if (opts.directory) { inp.webkitdirectory = true; inp.multiple = true; }
      inp.style.display = 'none';
      inp.addEventListener('change', () => { resolve([...inp.files]); inp.remove(); });
      inp.addEventListener('cancel', () => { resolve([]); inp.remove(); });
      document.body.append(inp);
      inp.click();
    });
  };

  // --- icons (inline SVG, stroke = currentColor) ---
  const I = {
    // four tracks, four colours
    logo: '<svg viewBox="0 0 18 18"><rect x="1" y="1" width="7" height="7" rx="2" fill="var(--t1)" stroke="none"/><rect x="10" y="1" width="7" height="7" rx="3.5" fill="var(--t2)" stroke="none"/><rect x="1" y="10" width="7" height="7" rx="3.5" fill="var(--t3)" stroke="none"/><rect x="10" y="10" width="7" height="7" rx="2" fill="var(--t4)" stroke="none"/></svg>',
    chev: '<svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
    play: '<svg viewBox="0 0 24 24"><path d="M8 5.5l11 6.5-11 6.5z" fill="currentColor" stroke="none"/></svg>',
    stop: '<svg viewBox="0 0 24 24"><rect x="6.5" y="6.5" width="11" height="11" rx="1.5" fill="currentColor" stroke="none"/></svg>',
    gear: '<svg viewBox="0 0 24 24"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
    reset: '<svg viewBox="0 0 24 24"><path d="M5 12a7 7 0 1 0 2.2-5.1"/><path d="M5 4v4h4"/></svg>',
    random: '<svg viewBox="0 0 24 24"><path d="M4 7h3l10 10h3M4 17h3l3-3M14 10l3-3h3M18 4l2 3-2 3M18 14l2 3-2 3"/></svg>',
    bypass: '<svg viewBox="0 0 24 24"><path d="M3 12h5M16 12h5M8 12l7-5"/></svg>',
    export: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19h14"/></svg>',
    x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    prev: '<svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg>',
    next: '<svg viewBox="0 0 24 24"><path d="M9 5l7 7-7 7"/></svg>',
    up: '<svg viewBox="0 0 24 24"><path d="M6 15l6-6 6 6"/></svg>',
    down: '<svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
    chain: '<svg viewBox="0 0 24 24"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>',
    lock: '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
    fold: '<svg viewBox="0 0 24 24"><path d="M6 12h12"/></svg>',
    plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
    expand: '<svg viewBox="0 0 24 24"><path d="M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6"/></svg>',
    folder: '<svg viewBox="0 0 24 24"><path d="M3 6.5h6.5l2 2H21V19H3z"/></svg>',
    wave: '<svg viewBox="0 0 24 24"><path d="M3 12h2l2-6 3 12 3-9 2 6 2-3h4"/></svg>',
    pads: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/></svg>',
    library: '<svg viewBox="0 0 24 24"><path d="M5 4v16M9.5 4v16M14 5l4.5 14.5"/></svg>',
    search: '<svg viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="5.5"/><path d="M15 15l5 5"/></svg>',
    drawer: '<svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M14.5 5v14"/></svg>',
    mon: '<svg viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z"/><path d="M15.5 9.5a3.5 3.5 0 0 1 0 5M18 7a7 7 0 0 1 0 10"/></svg>',
    learn: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.5" fill="currentColor" stroke="none"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>',
    // the S-4's own icons: glyphs of its display font (Torso Display, U+A001-A005 for the slots,
    // U+A03C-A03E for the materials), as /usr/bin/S4 uses them next to each slot's name
    s4material: '<svg viewBox="0 0 886 462"><path d="M30 167Q43 167 52 176Q61 185 61 197L61 265Q61 277 52 286Q43 295 30 295Q18 295 9 286Q0 277 0 265L0 197Q0 185 9 176Q18 167 30 167ZM194 61Q207 61 216 70Q225 78 225 91L225 371Q225 383 216 392Q207 401 194 401Q182 401 173 392Q164 383 164 371L164 91Q164 78 173 70Q182 61 194 61ZM360 128Q372 128 381 137Q390 146 390 158L390 304Q390 316 381 325Q372 334 360 334Q347 334 338 325Q329 316 329 304L329 158Q329 146 338 137Q347 128 360 128ZM525 0Q538 0 546 9Q555 18 555 31L555 431Q555 444 546 453Q538 462 525 462Q512 462 504 453Q495 444 495 431L495 31Q495 18 504 9Q512 0 525 0ZM690 79Q703 79 712 88Q721 97 721 110L721 352Q721 365 712 374Q703 383 690 383Q678 383 669 374Q660 365 660 352L660 110Q660 97 669 88Q678 79 690 79ZM856 167Q868 167 877 176Q886 185 886 197L886 265Q886 277 877 286Q868 295 856 295Q843 295 834 286Q825 277 825 265L825 197Q825 185 834 176Q843 167 856 167Z" fill="currentColor" stroke="none"/></svg>',
    s4granular: '<svg viewBox="0 0 877 426"><path d="M60 184L61 184Q86 184 104 202Q122 220 122 245Q122 270 104 288Q86 306 60 306Q35 306 18 288Q0 270 0 245Q0 220 18 202Q35 184 60 184ZM294 303Q319 303 337 321Q355 339 355 364Q355 390 337 408Q319 426 294 426Q268 426 250 408Q232 390 232 364Q232 339 250 321Q268 303 294 303ZM458 124Q483 124 500 142Q518 160 518 186Q518 211 500 228Q483 246 458 246Q432 246 414 228Q396 211 396 186Q396 160 414 142Q432 124 458 124ZM306 125Q306 150 288 168Q270 186 244 186Q219 186 201 168Q183 150 183 125Q183 100 201 82Q219 64 244 64Q270 64 288 82Q306 100 306 125ZM815 137Q841 137 859 155Q877 173 877 198Q877 224 859 242Q841 260 816 260Q790 260 772 242Q754 224 754 198Q754 173 772 155Q790 137 815 137ZM628 295L629 295Q654 295 672 312Q690 330 690 356Q690 381 672 399Q654 417 629 417Q604 417 586 399Q568 381 568 356Q568 330 586 312Q603 295 628 295ZM659 0L660 0Q685 0 703 18Q721 36 721 62Q721 87 703 104Q685 122 660 122Q634 122 616 104Q598 87 598 62Q598 36 616 18Q634 0 659 0Z" fill="currentColor" stroke="none"/></svg>',
    s4filter: '<svg viewBox="0 0 865 460"><path d="M859 408Q865 417 865 427Q865 441 856 450Q846 460 833 460Q816 460 806 447L752 374Q647 233 597 100Q592 89 588 79Q541 144 463 163Q401 179 283 183Q202 185 113 185L34 186L33 186Q20 186 10 176Q0 167 0 154Q0 140 10 130Q19 121 33 121L112 120Q224 120 281 118Q395 113 446 100Q501 87 535 41Q543 30 553 19Q568 0 592 0Q595 0 597 0Q623 4 634 27Q648 51 658 77Q705 201 804 335L859 408Z" fill="currentColor" stroke="none"/></svg>',
    s4color: '<svg viewBox="0 0 808 461"><path d="M602 1Q683 9 741 67Q799 125 808 207L602 1ZM745 233L774 262Q776 264 779 266Q782 269 788 275Q793 281 797 285Q801 289 801 289Q793 322 774 351L752 329L728 305L480 58L479 58L457 35Q486 16 519 7L546 34L575 63L745 233ZM551 395L585 429Q586 431 590 434Q593 437 599 443Q605 449 610 454Q614 458 614 458Q596 460 578 460Q549 460 521 454L447 379L445 378L433 366L431 364L428 361Q425 358 420 353Q416 348 406 338Q396 328 390 322Q383 315 383 315Q402 285 405 250L432 277L551 395ZM689 355L712 378Q713 379 716 382Q718 384 722 388Q727 393 730 396Q734 400 734 400Q710 422 681 436L658 413L633 388L470 225Q470 224 470 224Q470 221 469 219L469 225L433 188L382 136L360 115L352 106Q352 106 349 103Q302 63 240 63Q171 63 122 112Q72 161 72 230Q72 300 121 349Q170 398 239 398L240 398Q296 398 341 363L386 408Q322 461 240 461Q240 461 239 461Q235 461 231 461Q135 461 68 394Q0 326 0 230Q0 135 68 68Q135 0 231 0Q235 0 239 0Q239 0 240 0Q240 0 241 0Q327 0 391 58L412 78L418 85L430 97L689 355Z" fill="currentColor" stroke="none"/></svg>',
    s4space: '<svg viewBox="0 0 700 518"><path d="M699 124Q699 126 700 128Q700 375 700 375Q699 398 678 405L362 515L360 516Q355 518 350 518Q345 518 339 516Q21 405 21 405Q0 398 0 375Q0 360 0 334Q0 308 0 254Q0 200 0 164Q0 128 0 128L0 127Q0 121 2 116Q3 113 5 111Q11 101 22 98L341 1Q345 0 350 0Q354 0 359 1L676 98L677 98Q682 100 686 102Q692 106 695 112Q696 114 697 116Q698 120 699 124ZM64 172L64 353L318 442L318 261L64 172ZM134 130L350 206L566 130L350 64L134 130ZM636 353L636 172L382 261L382 442L636 353Z" fill="currentColor" stroke="none"/></svg>',
    s4DISC: '<svg viewBox="0 0 782 782"><path d="M354 391Q354 376 365 365Q376 354 391 354Q406 354 417 365Q428 376 428 391Q428 406 417 417Q406 428 391 428Q376 428 365 417Q354 406 354 391ZM391 0Q497 0 587 52Q677 105 730 195Q782 285 782 391Q782 497 730 587Q677 677 587 730Q497 782 391 782Q285 782 195 730Q105 677 52 587Q0 497 0 391Q0 285 52 195Q105 105 195 52Q285 0 391 0ZM391 524Q446 524 485 485Q524 446 524 391Q524 336 485 297Q446 258 391 258Q336 258 297 297Q258 336 258 391Q258 446 297 485Q336 524 391 524ZM532 271L643 162L621 140L510 249L532 271Z" fill="currentColor" stroke="none"/></svg>',
    s4TAPE: '<svg viewBox="0 0 782 782"><path d="M782 391Q782 482 742 562Q703 642 634 697L782 697L782 782L391 782Q285 782 195 730Q105 677 52 587Q0 497 0 391Q0 285 52 195Q105 105 195 52Q285 0 391 0Q497 0 587 52Q677 105 730 195Q782 285 782 391ZM493 418L466 466L662 579L689 531L493 418ZM120 579L316 466L289 418L93 531L120 579ZM364 289L418 289L418 62L364 62L364 289Z" fill="currentColor" stroke="none"/></svg>',
    s4POLY: '<svg viewBox="0 0 650 781"><path d="M272 0L382 0L382 468L425 468L425 781L229 781L229 468L272 468L272 0ZM508 0L650 0L650 781L465 781L465 468L508 468L508 0ZM189 468L189 781L0 781L0 0L146 0L146 468L189 468Z" fill="currentColor" stroke="none"/></svg>',
  };
  S4.icon = function (name, cls) {
    const s = document.createElement('span');
    s.className = 'ico' + (cls ? ' ' + cls : '');
    s.innerHTML = I[name] || '';
    return s;
  };
})(window.S4);
