const TOKEN = new URLSearchParams(location.search).get("k") || "";
let statoApp = {
  progetti: [],
  progetto: null,
  filtro: "dubbi",
  ricercaTimer: null,
  uploadTimer: null,
  dottoreTimer: null,
  esplosi: new Set(),
  ultimaVerifica: null,
  ultimaVerificaPid: "",
  pianoErsatztv: null,
  pianoErsatztvPid: "",
  haUndoErsatztv: false,
  ytmusicOk: false,
  hasYtmusicAuth: false,
};

const $ = (id) => document.getElementById(id);

function estraiNumeroDaTema(testo) {
  const s = String(testo || "");
  const patterns = [
    /\b(\d{1,3})\s*(?:migliori|canzoni|brani|video|videoclip|tracce|pezzi|hits)\b/i,
    /\b(?:top|prime|primi)\s*(\d{1,3})\b/i,
    /^\s*(\d{1,3})\b/,
  ];
  for (const re of patterns) {
    const m = s.match(re);
    if (m) {
      const n = Number(m[1]);
      if (n >= 5 && n <= 300) return n;
    }
  }
  return null;
}

function sincronizzaNumeroDaTema() {
  const n = estraiNumeroDaTema($("iaTema").value);
  if (n !== null) {
    $("iaNumero").value = String(n);
  }
}

function temaComposto() {
  const base = $("iaTema").value.trim();
  const chips = [...document.querySelectorAll("#iaChips .chip-mini.active")].map((c) => c.dataset.val);
  const extra = chips.filter((c) => !base.toLowerCase().includes(c.toLowerCase()));
  if (!base) return extra.join(", ");
  return extra.length ? `${base} (${extra.join(", ")})` : base;
}

function scaricaFileTesto(filename, contenuto, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([contenuto], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {
    URL.revokeObjectURL(a.href);
    a.remove();
  }, 1000);
}

async function apriInBrowserEsterno(url) {
  if (!url) return;
  try {
    await api("apri_url", { url });
  } catch (e) {
    toast(e.message);
  }
}

async function apriBloccoSuYtMusic(ids, btn) {
  if (!ids) return;
  const origText = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Apro YouTube Music…";
  }
  try {
    const res = await api("apri_blocco_ytmusic", { ids });
    if (res.diretto_ytmusic) {
      toast("Aperto su YouTube Music in Brave! Metti in pausa, spegni Riproduzione automatica e premi Salva.");
    } else {
      toast("Aperto in Brave (YouTube non ha fornito il redirect diretto: cambia www in music).");
    }
  } catch (e) {
    toast(e.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), 3200);
}

async function api(nome, body = {}) {
  const r = await fetch(`/api/${nome}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Token": TOKEN },
    body: JSON.stringify(body),
  });
  const dati = await r.json();
  if (!r.ok) throw new Error(dati.error || "Errore imprevisto.");
  return dati;
}

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function frameUrl(vid, n) {
  return `/frame/${encodeURIComponent(vid)}/${n}.jpg?k=${encodeURIComponent(TOKEN)}`;
}

function formatDurata(sec) {
  if (!sec) return "–";
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function labelStatoBrano(st) {
  return {
    da_cercare: "Da cercare",
    da_rivedere: "Da rivedere",
    approvato: "Approvato",
    scartato: "Scartato",
    errore: "Errore",
  }[st] || st;
}

function labelClasse(cl) {
  return {
    video: "Probabile video",
    audio_ok: "🎵 Audio studio",
    dubbio: "Dubbio",
    fermo: "Immagine ferma",
    sconosciuto: "Fotogrammi non letti",
    non_controllato: "Non controllato",
  }[cl] || cl;
}

function renderTopbar(initData) {
  if (initData.version) $("appVersion").textContent = `v${initData.version}`;
  const py = $("pillYtdlp");
  py.textContent = initData.ytdlp_ok ? "yt-dlp pronto" : "yt-dlp mancante";
  py.className = "pill " + (initData.ytdlp_ok ? "ok" : "warn");

  const pg = $("pillGemini");
  pg.textContent = initData.has_gemini_key ? "Gemini pronto" : "Gemini facoltativo";
  pg.className = "pill " + (initData.has_gemini_key ? "ok" : "");

  statoApp.ytmusicOk = !!initData.ytmusicapi_ok;
  statoApp.hasYtmusicAuth = !!initData.has_ytmusic_auth;
  const pm = $("pillYtmusic");
  if (!statoApp.ytmusicOk) {
    pm.textContent = "ytmusicapi mancante";
    pm.className = "pill warn";
  } else if (statoApp.hasYtmusicAuth) {
    pm.textContent = "YT Music collegato";
    pm.className = "pill ok";
  } else {
    pm.textContent = "YT Music facoltativo";
    pm.className = "pill";
  }

  const ytAuth = $("ytAuthStatus");
  ytAuth.textContent = statoApp.hasYtmusicAuth ? "Collegato" : "Non collegato";
  ytAuth.className = "pill " + (statoApp.hasYtmusicAuth ? "ok" : "");
  $("btnRimuoviYtAuth").classList.toggle("hidden", !statoApp.hasYtmusicAuth);

  $("geminiKeyStatus").textContent = initData.has_gemini_key
    ? "Chiave salvata sul tuo PC (pronta)."
    : "Nessuna chiave salvata: puoi comunque usare il prompt gratis qui accanto.";
  $("btnRimuoviChiave").classList.toggle("hidden", !initData.has_gemini_key);
  $("btnGeneraGemini").disabled = !initData.has_gemini_key;

  const pf = $("pillFfprobe");
  pf.textContent = initData.ffprobe_ok ? "ffprobe pronto" : "ffprobe mancante";
  pf.className = "pill " + (initData.ffprobe_ok ? "ok" : "warn");
  statoApp.haUndoErsatztv = !!initData.ha_undo_ersatztv;
  $("btnAnnullaErsatz").classList.toggle("hidden", !statoApp.haUndoErsatztv);

  if (initData.data_dir) {
    $("settingsDataDir").textContent = initData.data_dir;
  }
  const stLine = (ok, labelOk, labelKo) =>
    `<div>${ok ? "✅" : "⚠️"} <strong>${escapeHtml(ok ? labelOk : labelKo)}</strong></div>`;
  $("settingsStatusBox").innerHTML =
    stLine(initData.ytdlp_ok, "yt-dlp pronto", "yt-dlp mancante") +
    stLine(initData.ffprobe_ok, "ffprobe pronto", "ffprobe mancante") +
    stLine(initData.ytmusicapi_ok, "ytmusicapi pronto", "ytmusicapi mancante") +
    stLine(initData.has_gemini_key, "Chiave Gemini salvata", "Gemini non configurato (facoltativo)") +
    stLine(initData.has_ytmusic_auth, "Sessione YouTube Music collegata", "YouTube Music non collegato (facoltativo)");

  if (initData.preferenze) {
    applicaPreferenze(initData.preferenze, true);
  }
}

function applicaPreferenze(pref, aggiornaCampi = false) {
  const tema = pref?.tema_ui === "light" ? "light" : "dark";
  document.body.classList.toggle("theme-light", tema === "light");
  $("prefTemaSelect").value = tema;
  if (pref?.numero_default) {
    $("prefNumeroInput").value = String(pref.numero_default);
    if (aggiornaCampi && !$("iaTema").value) {
      $("iaNumero").value = String(pref.numero_default);
    }
  }
  if (pref?.privacy_default) {
    $("prefPrivacySelect").value = pref.privacy_default;
    if (aggiornaCampi) {
      $("ytUploadPrivacy").value = pref.privacy_default;
    }
  }
}

function renderSelectProgetti(progetti) {
  statoApp.progetti = progetti || [];
  const sel = $("projectSelect");
  const cur = statoApp.progetto?.id || "";
  sel.innerHTML = "";
  if (!statoApp.progetti.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Nessuna playlist";
    sel.appendChild(opt);
    $("btnDeleteProject").disabled = true;
    return;
  }
  $("btnDeleteProject").disabled = false;
  for (const p of statoApp.progetti) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.nome} (${p.approvati}/${p.totale})`;
    if (p.id === cur) opt.selected = true;
    sel.appendChild(opt);
  }
}

function renderProgetto() {
  const p = statoApp.progetto;
  const hasProj = !!p;
  $("emptyProjectBox").classList.toggle("hidden", hasProj);
  document.querySelectorAll(".tab-panel").forEach((el) => {
    const activeTab = document.querySelector(".tab.active")?.dataset.tab;
    el.classList.toggle("hidden", !hasProj || el.id !== `tab-${activeTab}`);
  });
  if (!p) {
    $("badgeDubbi").textContent = "";
    $("modalitaSelect").disabled = true;
    return;
  }
  if (p.tema && !$("iaTema").value) {
    $("iaTema").value = p.tema;
    sincronizzaNumeroDaTema();
  }

  const mod = p.modalita === "audio" ? "audio" : "video";
  $("modalitaSelect").value = mod;
  $("modalitaSelect").disabled = false;
  $("btnGeneraArtisti").textContent = mod === "audio" ? "🎤 Trova audio degli artisti" : "🎤 Trova videoclip degli artisti";
  $("btnApprovaProbabili").textContent =
    mod === "audio" ? "✓ Approva tutti i «🎵 Audio studio»" : "✓ Approva tutti i «Probabile video»";

  const brani = p.brani || [];
  const dubbi = brani.filter((b) => {
    if (b.stato === "errore") return true;
    if (b.stato !== "da_rivedere") return false;
    const c = (b.candidati || [])[b.scelto ?? 0];
    return !c || (c.classe !== "video" && c.classe !== "audio_ok");
  }).length;
  $("badgeDubbi").textContent = dubbi ? String(dubbi) : "";

  renderListaTab(brani);
  renderRicercaStats(brani);
  renderRevisione(brani);
  renderYoutubeTab(p);
  renderErsatztvTab(p);
}

function renderListaTab(brani) {
  $("countBraniLista").textContent = String(brani.length);
  const box = $("tabellaBraniLista");
  if (!brani.length) {
    box.innerHTML = `<p class="hint small">Nessun brano ancora in questa playlist.</p>`;
    return;
  }
  box.innerHTML = brani
    .map(
      (b, i) => `
      <div class="song-mini-row">
        <span>${i + 1}. <strong>${escapeHtml(b.artista)}</strong> — ${escapeHtml(b.titolo)} ${b.anno ? `<span class="muted">(${escapeHtml(b.anno)})</span>` : ""}</span>
        <div class="row">
          <span class="muted">${labelStatoBrano(b.stato)}</span>
          <button class="btn btn-ghost small" style="padding:2px 8px;" data-act="rimuovi-brano" data-bid="${escapeHtml(b.id)}" title="Rimuovi dalla lista">✕</button>
        </div>
      </div>`
    )
    .join("");
}

function renderRicercaStats(brani) {
  const counts = {
    Totale: brani.length,
    "Da cercare": brani.filter((b) => b.stato === "da_cercare").length,
    "Da rivedere": brani.filter((b) => b.stato === "da_rivedere").length,
    Approvati: brani.filter((b) => b.stato === "approvato").length,
    Scartati: brani.filter((b) => b.stato === "scartato").length,
    Errori: brani.filter((b) => b.stato === "errore").length,
  };
  $("statsRicerca").innerHTML = Object.entries(counts)
    .map(([k, v]) => `<div class="stat-box"><div class="lbl">${k}</div><div class="val">${v}</div></div>`)
    .join("");
}

function renderRicercaStato(st) {
  const attivo = !!st?.attivo;
  $("btnAvviaRicerca").disabled = attivo;
  $("btnRiprovaErrori").disabled = attivo;
  $("btnFermaRicerca").disabled = !attivo;
  const pct = st?.totale ? Math.round((st.fatti / st.totale) * 100) : 0;
  $("ricercaProgressFill").style.width = `${pct}%`;
  $("ricercaStatoTesto").textContent = attivo
    ? `Cerco (${st.fatti}/${st.totale}): ${st.corrente}`
    : st?.totale
      ? `Completati ${st.fatti} di ${st.totale}.`
      : "Pronto.";
  if (st?.log) $("ricercaLog").textContent = st.log.join("\n");
}

function renderRevisione(brani) {
  const filtro = statoApp.filtro;
  const ordPeso = (b) => {
    if (b.stato === "errore") return 0;
    const c = (b.candidati || [])[b.scelto ?? 0];
    if (b.stato === "da_rivedere") {
      if (!c || c.classe === "fermo") return 1;
      if (c.classe === "dubbio" || c.classe === "sconosciuto") return 2;
      return 3;
    }
    if (b.stato === "da_cercare") return 4;
    if (b.stato === "approvato") return 5;
    return 6;
  };

  let lista = brani.filter((b) => {
    if (filtro === "tutti") return true;
    if (filtro === "dubbi") return b.stato === "da_rivedere" || b.stato === "errore";
    return b.stato === filtro;
  });
  lista = [...lista].sort((a, b) => ordPeso(a) - ordPeso(b));

  const box = $("revisioneLista");
  if (!lista.length) {
    box.innerHTML = `<div class="card"><p class="hint">Nessun brano in questo filtro.</p></div>`;
    return;
  }

  box.innerHTML = lista
    .map((b) => {
      const cands = b.candidati || [];
      const idx = b.scelto ?? 0;
      const c = cands[idx] || null;
      const cl = c?.classe || "sconosciuto";
      const mov = c?.movimento != null ? `mov. ${c.movimento}` : "mov. –";
      const aperto = statoApp.esplosi.has(b.id);
      const motiviNeg = (c?.motivi || []).filter((m) =>
        /^(Short|Troppo |Parola da evitare|Titolo poco coerente|Canale - Topic \(solo audio\)|Versione |Videoclip \(può avere)/.test(m)
      );
      const motiviHtml = c && (c.motivi || []).length
        ? `<div class="hint small">${motiviNeg.length ? `<span style="color:#fbbf24">⚠ ${escapeHtml(motiviNeg.join(" · "))}</span> · ` : ""}${escapeHtml((c.motivi || []).filter((m) => !motiviNeg.includes(m)).join(" · "))}</div>`
        : "";
      return `
      <div class="rev-card" data-bid="${b.id}">
        <div class="rev-head">
          <div>
            <div class="rev-title">${escapeHtml(b.artista)} — ${escapeHtml(b.titolo)} ${b.anno ? `<span class="muted">(${escapeHtml(b.anno)})</span>` : ""}</div>
            <div class="hint small">${c ? `${escapeHtml(c.titolo)} · ${escapeHtml(c.canale || "Canale n/d")} · ${formatDurata(c.durata)} · punteggio ${c.punteggio}` : escapeHtml(b.errore || "Non ancora cercato")}</div>
            ${motiviHtml}
          </div>
          <div class="row">
            ${c ? `<span class="tag tag-${cl}">${labelClasse(cl)} (${mov})</span>` : ""}
            <span class="tag tag-sconosciuto">${labelStatoBrano(b.stato)}</span>
          </div>
        </div>
        ${
          c
            ? `<div class="frames-row">
                <img src="${frameUrl(c.id, 1)}" alt="Fotogramma 1" loading="lazy">
                <img src="${frameUrl(c.id, 2)}" alt="Fotogramma 2" loading="lazy">
                <img src="${frameUrl(c.id, 3)}" alt="Fotogramma 3" loading="lazy">
              </div>`
            : ""
        }
        <div class="row wrap">
          ${c ? `<button class="btn btn-ok" data-act="approva" data-bid="${b.id}">✓ Approva</button>` : ""}
          ${c ? `<button class="btn btn-secondary" data-act="apri-yt" data-url="${escapeHtml(c.url)}">▶ Apri su YouTube</button>` : ""}
          ${cands.length > 1 ? `<button class="btn btn-secondary" data-act="toggle-alt" data-bid="${b.id}">${aperto ? "Chiudi candidati" : `Altri candidati (${cands.length - 1})`}</button>` : ""}
          <button class="btn btn-secondary" data-act="manuale" data-bid="${b.id}">🔗 Link manuale</button>
          <button class="btn btn-ghost" data-act="scarta" data-bid="${b.id}">✕ Scarta</button>
        </div>
        ${
          aperto && cands.length > 1
            ? `<div class="cand-alt">
                ${cands
                  .map(
                    (alt, ai) => `
                  <div class="cand-item ${ai === idx ? "attivo" : ""}">
                    <div class="row-between wrap">
                      <div>
                        <strong>#${ai + 1} ${escapeHtml(alt.titolo)}</strong>
                        <div class="hint small">${escapeHtml(alt.canale || "Canale n/d")} · ${formatDurata(alt.durata)} · punteggio ${alt.punteggio} ${alt.movimento != null ? `· ${labelClasse(alt.classe)} (${alt.movimento})` : ""}</div>
                      </div>
                      <div class="row">
                        ${!alt.frame_ok ? `<button class="btn btn-ghost" data-act="carica-frame" data-bid="${b.id}" data-idx="${ai}">Mostra fotogrammi</button>` : ""}
                        <button class="btn btn-primary" data-act="scegli-cand" data-bid="${b.id}" data-idx="${ai}">Usa questo</button>
                      </div>
                    </div>
                    ${
                      alt.frame_ok
                        ? `<div class="frames-row">
                            <img src="${frameUrl(alt.id, 1)}" alt="1" loading="lazy">
                            <img src="${frameUrl(alt.id, 2)}" alt="2" loading="lazy">
                            <img src="${frameUrl(alt.id, 3)}" alt="3" loading="lazy">
                          </div>`
                        : ""
                    }
                  </div>`
                  )
                  .join("")}
              </div>`
            : ""
        }
      </div>`;
    })
    .join("");
}

function renderVerificaBox(p) {
  const box = $("ytVerificaBox");
  const v = statoApp.ultimaVerificaPid === p.id ? statoApp.ultimaVerifica : null;
  if (!v) {
    if (p.ultima_verifica) {
      const uv = p.ultima_verifica;
      box.innerHTML = `<div class="callout small">Ultima verifica (${escapeHtml(uv.verificato_il)}): <strong>${uv.presenti_count}</strong> presenti, <strong>${uv.mancanti_count}</strong> mancanti, <strong>${uv.doppioni_count}</strong> doppioni. Premi <strong>Verifica adesso</strong> per aggiornare in 2 secondi.</div>`;
    } else {
      box.innerHTML = "";
    }
    return;
  }

  const statoClass = v.allineata ? "ok" : "warn";
  const titoloEsito = v.allineata
    ? "Playlist allineata al 100%!"
    : `Trovati ${v.mancanti_count} mancanti e ${v.doppioni_count} doppioni`;
  const blocchiManc = (v.blocchi_mancanti || [])
    .map(
      (b) =>
        `<button class="btn btn-primary" data-act="apri-blocco-ytm" data-ids="${escapeHtml(b.ids.join(","))}">▶ Apri ${b.ids.length} mancanti su YouTube Music (blocco ${b.indice})</button>`
    )
    .join(" ");

  const listaManc = (v.mancanti || [])
    .slice(0, 15)
    .map((m) => `${escapeHtml(m.artista)} — ${escapeHtml(m.titolo)} (${escapeHtml(m.id)})`)
    .join("<br>");
  const extraManc = v.mancanti_count > 15 ? `<div class="hint small">…e altri ${v.mancanti_count - 15}</div>` : "";
  const listaDopp = (v.doppioni_youtube || [])
    .map((d) => `${escapeHtml(d.titolo || d.id)} (${d.occorrenze}x)`)
    .join("<br>");

  box.innerHTML = `
    <div class="callout">
      <div class="row-between wrap">
        <strong>${escapeHtml(titoloEsito)}</strong>
        <span class="pill ${statoClass}">${v.presenti_count}/${v.approvati_tot} presenti · ${v.youtube_tot} su YouTube (${escapeHtml(v.fonte)})</span>
      </div>
      ${blocchiManc ? `<div class="row wrap mt8">${blocchiManc}</div>` : ""}
      ${listaManc ? `<div class="mt8 small"><strong>Mancanti da aggiungere:</strong><br>${listaManc}${extraManc}</div>` : ""}
      ${listaDopp ? `<div class="mt8 small"><strong>Doppioni trovati su YouTube:</strong><br>${listaDopp}</div>` : ""}
    </div>`;
}

function renderUploadStato(st) {
  const attivo = !!st?.attivo;
  $("btnAvviaUpload").disabled = attivo;
  $("btnFermaUpload").disabled = !attivo;
  const tot = st?.totale || 0;
  const comp = st?.completati || 0;
  const pct = tot ? Math.round((comp / tot) * 100) : attivo ? 5 : 0;
  $("ytUploadProgressFill").style.width = `${pct}%`;
  if (st?.errore) {
    $("ytUploadStatoTesto").textContent = `Errore: ${st.errore}`;
  } else if (attivo) {
    $("ytUploadStatoTesto").textContent = st.corrente || `Carico (${comp}/${tot})…`;
  } else if (tot || st?.saltati) {
    $("ytUploadStatoTesto").textContent = `Completati ${comp}/${tot} (saltati ${st.saltati || 0} già presenti).`;
  } else {
    $("ytUploadStatoTesto").textContent = "Pronto.";
  }
  if (st?.log) $("ytUploadLog").textContent = st.log.join("\n");
}

function renderYoutubeTab(p) {
  const inp = $("ytPlaylistInput");
  if (document.activeElement !== inp) {
    inp.value = p.playlist_youtube_url || p.playlist_youtube_id || "";
  }
  $("btnApriPlaylistBrave").classList.toggle("hidden", !p.playlist_youtube_url);

  const titInp = $("ytUploadTitolo");
  if (document.activeElement !== titInp && !titInp.value) {
    titInp.value = p.nome || "";
  }

  renderVerificaBox(p);
  renderYoutubeBlocchi(p);
}

function renderErsatztvTab(p) {
  const inp = $("ersatztvCartellaInput");
  if (document.activeElement !== inp && p.cartella_ersatztv && !inp.value) {
    inp.value = p.cartella_ersatztv;
  }
  $("btnCopiaLinkPlaylistEt").disabled = !p.playlist_youtube_url;
  $("btnAnnullaErsatz").classList.toggle("hidden", !statoApp.haUndoErsatztv);

  const box = $("ersatztvAnteprimaBox");
  const azioni = $("ersatztvAzioniBox");
  const piano = statoApp.pianoErsatztvPid === p.id ? statoApp.pianoErsatztv : null;
  if (!piano) {
    box.innerHTML = `<p class="hint">Scegli una cartella sopra e premi <strong>Analizza e mostra anteprima</strong>.</p>`;
    azioni.classList.add("hidden");
    return;
  }

  azioni.classList.toggle("hidden", piano.totale_file === 0);
  const labelAbb = (a) =>
    ({
      id_youtube: "Abbinato (ID YouTube)",
      titolo: "Abbinato (titolo)",
      nome_file: "Da nome file",
      ambiguo: "⚠ Dubbio (non rinominato)",
      non_abbinato: "Non abbinato",
    }[a] || a);

  const righeHtml = (piano.voci || [])
    .map((v) => {
      const m = v.media || {};
      let mediaHtml = `<span class="muted">Non controllato</span>`;
      if (m.controllato) {
        if (m.ok) {
          const infoOk = piano.modalita === "audio" || !m.risoluzione
            ? `${m.bitrate_kbps ? m.bitrate_kbps + " kbps" : (m.audio_codec || "OK")} · ${formatDurata(m.durata_sec)}`
            : `${m.risoluzione || "?"} · ${formatDurata(m.durata_sec)}`;
          mediaHtml = `<span class="tag tag-video">OK · ${escapeHtml(infoOk)}</span>`;
        } else {
          mediaHtml = `<span class="tag tag-fermo">${escapeHtml(m.errore || "Problema media")}</span>`;
        }
      }
      const nfoBadge =
        v.abbinamento === "non_abbinato" || v.abbinamento === "ambiguo"
          ? "–"
          : v.nfo_esiste
            ? `<span class="muted">Esiste</span>`
            : `<span class="tag tag-video">Da creare</span>`;
      const warnRow = v.conflitto || v.ambiguo || m.ok === false;
      const nomeNuovoHtml = v.conflitto
        ? `<strong style="color:#fca5a5">${escapeHtml(v.nome_nuovo)}</strong><div class="hint small">${escapeHtml(v.motivo_conflitto)}</div>`
        : v.ambiguo
          ? `<strong style="color:#fbbf24">${escapeHtml(v.nome_nuovo)} (saltato)</strong><div class="hint small">${escapeHtml(v.motivo_ambiguo || v.motivo_conflitto)}</div>`
          : v.da_rinominare
            ? `<strong>${escapeHtml(v.nome_nuovo)}</strong>`
            : `<span class="muted">${escapeHtml(v.nome_nuovo)} (invariato)</span>`;

      return `
      <tr class="${warnRow ? "row-warn" : ""}">
        <td>${escapeHtml(v.nome_attuale)}<div class="hint small">${labelAbb(v.abbinamento)}</div></td>
        <td>${nomeNuovoHtml}</td>
        <td>${mediaHtml}</td>
        <td>${nfoBadge}</td>
      </tr>`;
    })
    .join("");

  const mancHtml = (piano.mancanti_da_scaricare || []).length
    ? `<div class="callout small mt12"><strong>Video approvati non trovati in cartella (${piano.mancanti_da_scaricare.length}):</strong><br>${piano.mancanti_da_scaricare
        .slice(0, 20)
        .map((x) => `${escapeHtml(x.artista)} — ${escapeHtml(x.titolo)}${x.id ? " (" + escapeHtml(x.id) + ")" : ""}`)
        .join("<br>")}${piano.mancanti_da_scaricare.length > 20 ? `<div class="hint small">…e altri ${piano.mancanti_da_scaricare.length - 20}</div>` : ""}</div>`
    : "";

  box.innerHTML = `
    <div class="callout">
      <div class="row-between wrap">
        <strong>${escapeHtml(piano.cartella)}</strong>
        <div class="row wrap">
          <span class="pill">${piano.totale_file} file</span>
          <span class="pill ok">${piano.abbinati} abbinati</span>
          <span class="pill">${piano.da_rinominare} da rinominare</span>
          ${piano.ambigui ? `<span class="pill warn">${piano.ambigui} dubbi</span>` : ""}
          <span class="pill ${piano.media_ko ? "warn" : "ok"}">${piano.media_ko} problemi audio/video</span>
          <span class="pill ${piano.conflitti ? "warn" : ""}">${piano.conflitti} conflitti</span>
        </div>
      </div>
      ${piano.conflitti ? `<div class="hint small mt8" style="color:#fca5a5">Ci sono conflitti di nome: nessuna rinomina verrà applicata finché non li risolvi.</div>` : ""}
    </div>
    ${
      piano.totale_file
        ? `<div class="table-wrap"><table class="et-table">
            <thead><tr><th>Nome attuale</th><th>Nome nuovo (ErsatzTV)</th><th>Controllo ffprobe</th><th>.nfo</th></tr></thead>
            <tbody>${righeHtml}</tbody>
          </table></div>`
        : `<p class="hint mt12">Nessun file video (.mp4, .mkv, .webm, .mov, .m4v) trovato in questa cartella.</p>`
    }
    ${mancHtml}
  `;
}

function renderYoutubeBlocchi(p) {
  const box = $("blocchiYoutubeBox");
  const approvati = (p.brani || []).filter((b) => b.stato === "approvato" && b.scelto != null && (b.candidati || [])[b.scelto]);
  if (!approvati.length) {
    box.innerHTML = `<p class="hint">Approva prima i video nella scheda <strong>3. Revisione visiva</strong>.</p>`;
    return;
  }
  const ids = approvati.map((b) => b.candidati[b.scelto].id);
  const blocchi = [];
  for (let i = 0; i < ids.length; i += 50) {
    blocchi.push(ids.slice(i, i + 50));
  }
  const salvati = new Set(p.blocchi_salvati || []);
  box.innerHTML = blocchi
    .map((chunk, idx) => {
      const key = String(idx + 1);
      const done = salvati.has(key);
      return `
      <div class="block-row ${done ? "done" : ""}">
        <div>
          <strong>Blocco ${idx + 1} (${chunk.length} video)</strong>
          <div class="hint small">${done ? "Segnato come salvato" : "Apre direttamente YouTube Music in Brave"}</div>
        </div>
        <div class="row wrap">
          <button class="btn btn-primary" data-act="apri-blocco-ytm" data-ids="${escapeHtml(chunk.join(","))}">Apri blocco ${idx + 1} su YouTube Music</button>
          <button class="btn btn-secondary" data-act="copia-ids" data-ids="${chunk.join(",")}">Copia ID</button>
          <button class="btn ${done ? "btn-ghost" : "btn-ok"}" data-act="segna-blocco" data-blocco="${key}" data-fatto="${done ? "0" : "1"}">${done ? "Riapri" : "✓ Segna salvato"}</button>
        </div>
      </div>`;
    })
    .join("");
}

async function apriProgetto(pid) {
  if (!pid) {
    statoApp.progetto = null;
    renderProgetto();
    return;
  }
  const res = await api("progetto_apri", { id: pid });
  statoApp.progetto = res.progetto;
  renderSelectProgetti(statoApp.progetti);
  renderProgetto();
}

function avviaPollingRicerca() {
  clearInterval(statoApp.ricercaTimer);
  statoApp.ricercaTimer = setInterval(async () => {
    try {
      const res = await api("ricerca_stato", { project_id: statoApp.progetto?.id || "" });
      renderRicercaStato(res.ricerca);
      if (res.progetto) {
        statoApp.progetto = res.progetto;
        renderProgetto();
      }
      if (!res.ricerca.attivo) {
        clearInterval(statoApp.ricercaTimer);
        statoApp.ricercaTimer = null;
        const init = await api("init");
        renderSelectProgetti(init.progetti);
      }
    } catch {}
  }, 1200);
}

function renderDottoreStato(st) {
  const attivo = !!st?.attivo;
  $("btnDottoreAvvia").disabled = attivo;
  $("btnDottoreFerma").disabled = !attivo;
  const tot = st?.totale || 0;
  const fatti = st?.fatti || 0;
  const pct = tot ? Math.round((fatti / tot) * 100) : attivo ? 5 : 0;
  $("ytDottoreProgressFill").style.width = `${pct}%`;

  if (st?.errore) {
    $("ytDottoreStatoTesto").textContent = `Errore: ${st.errore}`;
  } else if (attivo) {
    $("ytDottoreStatoTesto").textContent = tot
      ? `Analizzo (${fatti}/${tot}): ${st.corrente || ""}`
      : st.corrente || "Leggo la playlist…";
  } else if (st?.risultato) {
    $("ytDottoreStatoTesto").textContent = `Analisi completata su ${st.risultato.totale} video.`;
  } else {
    $("ytDottoreStatoTesto").textContent = "Pronto.";
  }

  const box = $("ytDottoreRisultato");
  const r = st?.risultato;
  if (!r) {
    box.innerHTML = "";
    return;
  }

  const labelDoc = (s) =>
    ({
      fermo_audio: "Immagine ferma / solo audio",
      dubbio: "Dubbio",
      doppione: "Doppione",
      non_disponibile: "Eliminato / privato",
    }[s] || s);

  const problemiHtml = (r.problemi || [])
    .slice(0, 40)
    .map(
      (d) => `
      <div class="doctor-item">
        <div class="row-between wrap">
          <div>
            <strong>#${d.pos} ${escapeHtml(d.titolo_raw)}</strong>
            <div class="hint small">${d.canale ? escapeHtml(d.canale) + " · " : ""}${d.movimento != null ? `mov. ${d.movimento}` : ""}</div>
          </div>
          <div class="row">
            <span class="tag ${d.stato_doc === "fermo_audio" || d.stato_doc === "non_disponibile" ? "tag-fermo" : "tag-dubbio"}">${labelDoc(d.stato_doc)}</span>
            ${d.id ? `<button class="btn btn-ghost small" data-act="apri-url" data-url="https://www.youtube.com/watch?v=${escapeHtml(d.id)}">▶ Apri</button>` : ""}
          </div>
        </div>
        ${
          d.frame_ok && d.id
            ? `<div class="frames-row">
                <img src="${frameUrl(d.id, 1)}" alt="1" loading="lazy">
                <img src="${frameUrl(d.id, 2)}" alt="2" loading="lazy">
                <img src="${frameUrl(d.id, 3)}" alt="3" loading="lazy">
              </div>`
            : ""
        }
      </div>`
    )
    .join("");

  box.innerHTML = `
    <div class="callout">
      <div class="row-between wrap">
        <strong>${escapeHtml(r.playlist_titolo || r.playlist_id)} (${r.totale} video)</strong>
        <div class="row wrap">
          <span class="pill ok">${r.ok_video} videoclip OK</span>
          <span class="pill ${r.fermi_audio ? "warn" : ""}">${r.fermi_audio} fermi</span>
          <span class="pill ${r.dubbi ? "warn" : ""}">${r.dubbi} dubbi</span>
          <span class="pill ${r.doppioni ? "warn" : ""}">${r.doppioni} doppioni</span>
          <span class="pill ${r.non_disponibili ? "warn" : ""}">${r.non_disponibili} spariti</span>
        </div>
      </div>
      <div class="row wrap mt12">
        <button class="btn btn-primary" data-act="dottore-ripara">✨ Crea progetto per riparare i video fermi/rotti</button>
      </div>
      <p class="hint small mt8">I ${r.ok_video} videoclip già buoni verranno segnati subito come Approvati; quelli fermi o dubbi verranno messi in coda per cercarne il videoclip ufficiale.</p>
    </div>
    ${problemiHtml}
    ${(r.problemi || []).length > 40 ? `<p class="hint small mt8">Mostrati i primi 40 problemi su ${r.problemi.length} (il progetto di riparazione li include tutti).</p>` : ""}
  `;
}

function avviaPollingDottore() {
  clearInterval(statoApp.dottoreTimer);
  statoApp.dottoreTimer = setInterval(async () => {
    try {
      const res = await api("dottore_stato");
      renderDottoreStato(res.dottore);
      if (!res.dottore?.attivo) {
        clearInterval(statoApp.dottoreTimer);
        statoApp.dottoreTimer = null;
      }
    } catch {}
  }, 1200);
}

function avviaPollingUpload() {
  clearInterval(statoApp.uploadTimer);
  statoApp.uploadTimer = setInterval(async () => {
    try {
      const pid = statoApp.progetto?.id || "";
      const res = await api("yt_carica_stato", { project_id: pid });
      renderUploadStato(res.upload);
      if (res.progetto) statoApp.progetto = res.progetto;
      if (res.upload?.verifica && pid) {
        statoApp.ultimaVerifica = res.upload.verifica;
        statoApp.ultimaVerificaPid = pid;
      }
      if (!res.upload?.attivo) {
        clearInterval(statoApp.uploadTimer);
        statoApp.uploadTimer = null;
        if (statoApp.progetto) renderProgetto();
      }
    } catch {}
  }, 1200);
}

async function avvia() {
  try {
    const dati = await api("init");
    renderTopbar(dati);
    renderSelectProgetti(dati.progetti);
    if (dati.progetti.length) {
      await apriProgetto(dati.progetti[0].id);
    } else {
      renderProgetto();
    }
    renderRicercaStato(dati.ricerca);
    if (dati.ricerca?.attivo) avviaPollingRicerca();
    renderUploadStato(dati.upload);
    if (dati.upload?.attivo) avviaPollingUpload();
    renderDottoreStato(dati.dottore);
    if (dati.dottore?.attivo) avviaPollingDottore();
    setInterval(() => api("ping").catch(() => {}), 5000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) api("ping").catch(() => {});
    });
  } catch (e) {
    toast(e.message);
  }
}

// Eventi schede
$("tabs").addEventListener("click", (e) => {
  const b = e.target.closest(".tab");
  if (!b) return;
  document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
  b.classList.add("active");
  renderProgetto();
});

$("projectSelect").addEventListener("change", (e) => apriProgetto(e.target.value));
$("modalitaSelect").addEventListener("change", async (e) => {
  const p = statoApp.progetto;
  if (!p) return;
  try {
    const res = await api("progetto_modalita", { project_id: p.id, modalita: e.target.value });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    toast(
      res.progetto.modalita === "audio"
        ? "Modalità Solo Musica attiva: preferisce audio studio (- Topic / Official Audio)."
        : "Modalità Videoclip attiva: cerca video ufficiali e scarta copertine ferme."
    );
  } catch (err) { toast(err.message); }
});
$("btnNewProject").addEventListener("click", () => {
  $("nuovaNomeInput").value = "";
  $("nuovaTemaInput").value = "";
  $("nuovaModalitaSelect").value = "video";
  $("modalNuova").classList.remove("hidden");
  $("nuovaNomeInput").focus();
});
$("btnAnnullaNuova").addEventListener("click", () => $("modalNuova").classList.add("hidden"));
$("btnConfermaNuova").addEventListener("click", async () => {
  try {
    const res = await api("progetto_crea", {
      nome: $("nuovaNomeInput").value,
      tema: $("nuovaTemaInput").value,
      modalita: $("nuovaModalitaSelect").value,
    });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    $("modalNuova").classList.add("hidden");
    toast("Playlist creata!");
  } catch (e) { toast(e.message); }
});

$("btnDeleteProject").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p || !confirm(`Eliminare la playlist "${p.nome}" da PlaylistStudio?`)) return;
  try {
    const res = await api("progetto_elimina", { id: p.id });
    statoApp.progetto = null;
    renderSelectProgetti(res.progetti);
    if (res.progetti.length) await apriProgetto(res.progetti[0].id);
    else renderProgetto();
    toast("Playlist eliminata.");
  } catch (e) { toast(e.message); }
});

$("iaTema").addEventListener("input", sincronizzaNumeroDaTema);

$("iaChips").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip-mini");
  if (!chip) return;
  chip.classList.toggle("active");
});

$("btnGeneraPrompt").addEventListener("click", async () => {
  try {
    const res = await api("prompt_ia", { tema: temaComposto(), numero: $("iaNumero").value });
    $("promptBox").value = res.prompt;
    await navigator.clipboard?.writeText(res.prompt).catch(() => {});
    toast("Prompt copiato! Incollalo a Claude, ChatGPT o Antigravity.");
  } catch (e) { toast(e.message); }
});

$("btnSalvaChiave").addEventListener("click", async () => {
  try {
    const res = await api("gemini_chiave", { chiave: $("geminiKeyInput").value });
    $("geminiKeyInput").value = "";
    const init = await api("init");
    renderTopbar(init);
    toast(res.has_gemini_key ? "Chiave Gemini salvata sul PC!" : "Chiave vuota.");
  } catch (e) { toast(e.message); }
});

$("btnRimuoviChiave").addEventListener("click", async () => {
  try {
    await api("gemini_chiave", { rimuovi: true });
    const init = await api("init");
    renderTopbar(init);
    toast("Chiave Gemini rimossa.");
  } catch (e) { toast(e.message); }
});

$("btnGeneraGemini").addEventListener("click", async () => {
  const btn = $("btnGeneraGemini");
  btn.disabled = true;
  btn.textContent = "Genero la lista…";
  try {
    const res = await api("gemini_genera", { tema: temaComposto(), numero: $("iaNumero").value });
    $("listaRaw").value = res.testo;
    toast("Lista generata! Controlla i doppioni e poi aggiungila.");
  } catch (e) { toast(e.message); }
  finally {
    btn.disabled = false;
    btn.textContent = "✨ Genera lista con Gemini";
  }
});

$("btnCaricaFile").addEventListener("click", () => $("fileListaInput").click());
$("fileListaInput").addEventListener("change", async (e) => {
  const f = e.target.files?.[0];
  if (!f) return;
  try {
    const testo = await f.text();
    const low = f.name.toLowerCase();
    if (low.endsWith(".m3u") || low.endsWith(".m3u8") || low.endsWith(".pls")) {
      const res = await api("parse_playlist_file", { nome: f.name, contenuto: testo });
      $("listaRaw").value = res.testo;
      toast(`File ${f.name} convertito! Controlla i doppioni e aggiungilo.`);
    } else {
      $("listaRaw").value = testo;
    }
  } catch (err) { toast(err.message); }
  e.target.value = "";
});

$("btnImportaUrl").addEventListener("click", async () => {
  const btn = $("btnImportaUrl");
  const url = $("urlImportInput").value.trim();
  if (!url) return toast("Incolla prima un link di Spotify, Deezer o YouTube.");
  btn.disabled = true;
  btn.textContent = "Importo…";
  try {
    const res = await api("importa_url", { url });
    $("listaRaw").value = res.testo;
    if (res.titolo && !$("iaTema").value) $("iaTema").value = res.titolo;
    toast(`Importati ${res.totale} brani da ${res.fonte}!${res.nota ? " " + res.nota : ""}`);
    $("btnAnteprimaLista").click();
  } catch (e) { toast(e.message); }
  finally {
    btn.disabled = false;
    btn.textContent = "🌐 Importa da link";
  }
});

$("btnEsportaCsv").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  try {
    const res = await api("esporta_csv", { project_id: p.id });
    scaricaFileTesto(res.filename, res.contenuto, "text/csv;charset=utf-8");
    toast(`Esportato ${res.filename}`);
  } catch (e) { toast(e.message); }
});

$("btnEsportaMancanti").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  try {
    const res = await api("esporta_mancanti", { project_id: p.id });
    scaricaFileTesto(res.filename, res.contenuto);
    toast(`Esportato ${res.filename}`);
  } catch (e) { toast(e.message); }
});

$("btnBackupEsporta").addEventListener("click", async () => {
  try {
    const res = await api("backup_esporta");
    scaricaFileTesto(
      res.filename,
      JSON.stringify(res.backup, null, 2),
      "application/json;charset=utf-8"
    );
    toast(`Backup salvato (${res.backup.progetti.length} playlist).`);
  } catch (e) { toast(e.message); }
});

$("btnBackupRipristina").addEventListener("click", () => $("fileBackupInput").click());
$("btnRipristinaEmpty").addEventListener("click", () => $("fileBackupInput").click());
$("fileBackupInput").addEventListener("change", async (e) => {
  const f = e.target.files?.[0];
  if (!f) return;
  try {
    const backup = JSON.parse(await f.text());
    const res = await api("backup_ripristina", { backup });
    const init = await api("init");
    renderSelectProgetti(init.progetti);
    if (!statoApp.progetto && init.progetti.length) await apriProgetto(init.progetti[0].id);
    toast(`Ripristinate ${res.importati} playlist (${res.rinominati} rinominate).`);
  } catch (err) { toast(err.message || "File backup non valido."); }
  e.target.value = "";
});

$("btnApriUnisci").addEventListener("click", () => {
  if ((statoApp.progetti || []).length < 2) {
    return toast("Servono almeno 2 playlist per unirle.");
  }
  const opts = statoApp.progetti
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.nome)} (${p.totale})</option>`)
    .join("");
  $("unisciSelectA").innerHTML = opts;
  $("unisciSelectB").innerHTML = opts;
  $("unisciSelectB").selectedIndex = 1;
  $("unisciNomeInput").value = "";
  $("modalUnisci").classList.remove("hidden");
});
$("btnAnnullaUnisci").addEventListener("click", () => $("modalUnisci").classList.add("hidden"));
$("btnConfermaUnisci").addEventListener("click", async () => {
  try {
    const res = await api("progetti_unisci", {
      project_a: $("unisciSelectA").value,
      project_b: $("unisciSelectB").value,
      nome: $("unisciNomeInput").value,
    });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    $("modalUnisci").classList.add("hidden");
    toast(`Creata playlist unita con ${res.totale} brani (${res.doppioni_saltati} doppioni saltati)!`);
  } catch (e) { toast(e.message); }
});

$("btnAnteprimaLista").addEventListener("click", async () => {
  try {
    const res = await api("lista_anteprima", { project_id: statoApp.progetto?.id, testo: $("listaRaw").value });
    const box = $("anteprimaListaBox");
    box.classList.remove("hidden");
    box.innerHTML = `
      <strong>Risultato controllo:</strong> ${res.brani.length} brani nuovi · ${res.doppioni.length} doppioni saltati · ${res.scartate.length} righe non capite
      ${res.doppioni.length ? `<div class="hint small mt8">Doppioni trovati: ${res.doppioni.map((d) => escapeHtml(`${d.artista} - ${d.titolo}`)).join(", ")}</div>` : ""}
      ${res.scartate.length ? `<div class="hint small mt8">Righe non capite: ${res.scartate.slice(0, 5).map((s) => `riga ${s.riga}`).join(", ")}</div>` : ""}
    `;
  } catch (e) { toast(e.message); }
});

$("btnImportaLista").addEventListener("click", async () => {
  try {
    const res = await api("lista_importa", {
      project_id: statoApp.progetto.id,
      testo: $("listaRaw").value,
      tema: $("iaTema").value,
    });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    $("listaRaw").value = "";
    $("anteprimaListaBox").classList.add("hidden");
    toast(`Aggiunti ${res.aggiunti} brani (${res.doppioni} doppioni saltati).`);
  } catch (e) { toast(e.message); }
});

$("btnAvviaRicerca").addEventListener("click", async () => {
  try {
    const res = await api("ricerca_avvia", { project_id: statoApp.progetto.id, solo_errori: false });
    renderRicercaStato(res.ricerca);
    avviaPollingRicerca();
  } catch (e) { toast(e.message); }
});
$("btnRiprovaErrori").addEventListener("click", async () => {
  try {
    const res = await api("ricerca_avvia", { project_id: statoApp.progetto.id, solo_errori: true });
    renderRicercaStato(res.ricerca);
    avviaPollingRicerca();
  } catch (e) { toast(e.message); }
});
$("btnFermaRicerca").addEventListener("click", async () => {
  try {
    const res = await api("ricerca_ferma");
    renderRicercaStato(res.ricerca);
  } catch (e) { toast(e.message); }
});

$("filtriRevisione").addEventListener("click", (e) => {
  const c = e.target.closest(".chip");
  if (!c) return;
  document.querySelectorAll("#filtriRevisione .chip").forEach((x) => x.classList.remove("active"));
  c.classList.add("active");
  statoApp.filtro = c.dataset.filtro;
  renderProgetto();
});

$("btnApprovaProbabili").addEventListener("click", async () => {
  try {
    const res = await api("approva_probabili", { project_id: statoApp.progetto.id });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    toast(`Approvati ${res.approvati_ora} video.`);
  } catch (e) { toast(e.message); }
});

$("revisioneLista").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const act = btn.dataset.act;
  const bid = btn.dataset.bid;
  const pid = statoApp.progetto.id;
  try {
    if (act === "apri-yt") {
      await apriInBrowserEsterno(btn.dataset.url);
    } else if (act === "toggle-alt") {
      if (statoApp.esplosi.has(bid)) statoApp.esplosi.delete(bid);
      else statoApp.esplosi.add(bid);
      renderProgetto();
    } else if (act === "approva") {
      const res = await api("brano_aggiorna", { project_id: pid, brano_id: bid, stato: "approvato" });
      statoApp.progetto = res.progetto;
      renderSelectProgetti(res.progetti);
      renderProgetto();
    } else if (act === "scarta") {
      const res = await api("brano_aggiorna", { project_id: pid, brano_id: bid, stato: "scartato" });
      statoApp.progetto = res.progetto;
      renderSelectProgetti(res.progetti);
      renderProgetto();
    } else if (act === "carica-frame") {
      btn.disabled = true;
      btn.textContent = "Carico…";
      const res = await api("candidato_frame", { project_id: pid, brano_id: bid, indice: Number(btn.dataset.idx) });
      statoApp.progetto = res.progetto;
      renderProgetto();
    } else if (act === "scegli-cand") {
      const res = await api("brano_aggiorna", { project_id: pid, brano_id: bid, scelto: Number(btn.dataset.idx), stato: "approvato" });
      statoApp.progetto = res.progetto;
      renderSelectProgetti(res.progetti);
      renderProgetto();
    } else if (act === "manuale") {
      const link = prompt("Incolla il link di YouTube oppure l'ID del video (11 caratteri):");
      if (!link) return;
      const res = await api("brano_manuale", { project_id: pid, brano_id: bid, url_o_id: link, approva: true });
      statoApp.progetto = res.progetto;
      renderSelectProgetti(res.progetti);
      renderProgetto();
      toast("Video manuale collegato e approvato!");
    }
  } catch (err) { toast(err.message); }
});

$("btnCollegaPlaylist").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  try {
    const res = await api("yt_collega", { project_id: p.id, url_o_id: $("ytPlaylistInput").value });
    statoApp.progetto = res.progetto;
    statoApp.ultimaVerifica = null;
    renderProgetto();
    toast(res.progetto.playlist_youtube_id ? "Playlist YouTube collegata!" : "Collegamento playlist rimosso.");
  } catch (e) { toast(e.message); }
});

$("btnVerificaPlaylist").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  const btn = $("btnVerificaPlaylist");
  btn.disabled = true;
  btn.textContent = "Controllo…";
  try {
    const res = await api("yt_verifica", { project_id: p.id, url_o_id: $("ytPlaylistInput").value });
    statoApp.progetto = res.progetto;
    statoApp.ultimaVerifica = res.verifica;
    statoApp.ultimaVerificaPid = p.id;
    renderProgetto();
    toast(res.verifica.allineata ? "Tutto allineato!" : "Verifica completata: guarda i dettagli qui sotto.");
  } catch (e) { toast(e.message); }
  finally {
    btn.disabled = false;
    btn.textContent = "🔍 Verifica adesso";
  }
});

$("btnApriPlaylistBrave").addEventListener("click", () => {
  const url = statoApp.progetto?.playlist_youtube_url;
  if (url) apriInBrowserEsterno(url);
});

$("ytVerificaBox").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  if (btn.dataset.act === "apri-blocco-ytm") {
    apriBloccoSuYtMusic(btn.dataset.ids, btn);
  } else if (btn.dataset.act === "apri-url") {
    apriInBrowserEsterno(btn.dataset.url);
  }
});

$("btnSalvaYtAuth").addEventListener("click", async () => {
  try {
    await api("yt_auth_salva", { headers_raw: $("ytHeadersInput").value });
    $("ytHeadersInput").value = "";
    $("ytAuthDetails").open = false;
    renderTopbar(await api("init"));
    toast("Accesso YouTube Music salvato sul tuo PC!");
  } catch (e) { toast(e.message); }
});

$("btnRimuoviYtAuth").addEventListener("click", async () => {
  try {
    await api("yt_auth_salva", { rimuovi: true });
    renderTopbar(await api("init"));
    toast("Accesso YouTube Music scollegato.");
  } catch (e) { toast(e.message); }
});

$("btnAvviaUpload").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  if (!statoApp.hasYtmusicAuth) {
    $("ytAuthDetails").open = true;
    return toast("Collega prima la sessione YouTube Music qui sopra.");
  }
  try {
    const res = await api("yt_carica_avvia", {
      project_id: p.id,
      titolo: $("ytUploadTitolo").value,
      descrizione: $("ytUploadDesc").value,
      privacy: $("ytUploadPrivacy").value,
    });
    renderUploadStato(res.upload);
    avviaPollingUpload();
  } catch (e) { toast(e.message); }
});

$("btnFermaUpload").addEventListener("click", async () => {
  try {
    const res = await api("yt_carica_ferma");
    renderUploadStato(res.upload);
  } catch (e) { toast(e.message); }
});

$("blocchiYoutubeBox").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  if (btn.dataset.act === "apri-blocco-ytm") {
    await apriBloccoSuYtMusic(btn.dataset.ids, btn);
  } else if (btn.dataset.act === "apri-url") {
    await apriInBrowserEsterno(btn.dataset.url);
  } else if (btn.dataset.act === "copia-ids") {
    await navigator.clipboard?.writeText(btn.dataset.ids).catch(() => {});
    toast("ID copiati!");
  } else if (btn.dataset.act === "segna-blocco") {
    const res = await api("blocco_salvato", {
      project_id: statoApp.progetto.id,
      blocco: btn.dataset.blocco,
      fatto: btn.dataset.fatto === "1",
    });
    statoApp.progetto = res.progetto;
    renderProgetto();
  }
});

$("btnDottoreAvvia").addEventListener("click", async () => {
  try {
    const res = await api("dottore_avvia", { url_o_id: $("ytDottoreInput").value });
    renderDottoreStato(res.dottore);
    avviaPollingDottore();
  } catch (e) { toast(e.message); }
});

$("btnDottoreFerma").addEventListener("click", async () => {
  try {
    const res = await api("dottore_ferma");
    renderDottoreStato(res.dottore);
  } catch (e) { toast(e.message); }
});

$("ytDottoreRisultato").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  if (btn.dataset.act === "apri-url") {
    await apriInBrowserEsterno(btn.dataset.url);
  } else if (btn.dataset.act === "dottore-ripara") {
    try {
      const res = await api("dottore_crea_progetto", {});
      statoApp.progetto = res.progetto;
      renderSelectProgetti(res.progetti);
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === "ricerca"));
      renderProgetto();
      toast(`Creato "${res.progetto.nome}": vai su Avvia ricerca per sostituire i video fermi!`);
    } catch (err) { toast(err.message); }
  }
});

$("btnCopiaListaApprovati").addEventListener("click", async () => {
  const approvati = (statoApp.progetto?.brani || []).filter((b) => b.stato === "approvato");
  if (!approvati.length) return toast("Nessun brano approvato ancora.");
  const testo = approvati.map((b) => `${b.artista} - ${b.titolo}${b.anno ? " - " + b.anno : ""}`).join("\n");
  await navigator.clipboard?.writeText(testo).catch(() => {});
  toast(`Copiati ${approvati.length} brani!`);
});

$("btnCopiaLinkPlaylistEt").addEventListener("click", async () => {
  const url = statoApp.progetto?.playlist_youtube_url;
  if (!url) return toast("Collega o crea prima la playlist nella scheda 4.");
  await navigator.clipboard?.writeText(url).catch(() => {});
  toast("Link playlist YouTube copiato! Incollalo in Scarica da YouTube.");
});

$("btnSfogliaCartella").addEventListener("click", async () => {
  try {
    const res = await api("ersatztv_sfoglia");
    if (res.cartella) {
      $("ersatztvCartellaInput").value = res.cartella;
      $("btnAnalizzaErsatz").click();
    }
  } catch (e) { toast(e.message); }
});

$("btnAnalizzaErsatz").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p) return;
  const btn = $("btnAnalizzaErsatz");
  btn.disabled = true;
  btn.textContent = "Analizzo…";
  try {
    const res = await api("ersatztv_anteprima", {
      project_id: p.id,
      cartella: $("ersatztvCartellaInput").value,
      verifica_media: $("chkVerificaFfprobe").checked,
    });
    statoApp.progetto = res.progetto;
    statoApp.pianoErsatztv = res.piano;
    statoApp.pianoErsatztvPid = p.id;
    statoApp.haUndoErsatztv = !!res.ha_undo_ersatztv;
    renderProgetto();
    toast(`Analizzati ${res.piano.totale_file} video.`);
  } catch (e) { toast(e.message); }
  finally {
    btn.disabled = false;
    btn.textContent = "🔍 Analizza e mostra anteprima";
  }
});

$("btnApplicaErsatz").addEventListener("click", async () => {
  const p = statoApp.progetto;
  const piano = statoApp.pianoErsatztv;
  if (!p || !piano) return;
  const msg =
    `Applicare le modifiche nella cartella?\n\n` +
    `- File da rinominare: ${$("chkRinominaFile").checked ? piano.da_rinominare : 0}\n` +
    `- File .nfo da creare: ${$("chkCreaNfo").checked ? piano.nfo_da_creare : 0}\n` +
    `Nessun video verrà eliminato.`;
  if (!confirm(msg)) return;
  try {
    const res = await api("ersatztv_applica", {
      project_id: p.id,
      cartella: $("ersatztvCartellaInput").value,
      esegui_rinomina: $("chkRinominaFile").checked,
      crea_nfo: $("chkCreaNfo").checked,
      sovrascrivi_nfo: $("chkSovrascriviNfo").checked,
      salva_registro_csv: $("chkSalvaCsvEt").checked,
    });
    statoApp.pianoErsatztv = res.piano;
    statoApp.pianoErsatztvPid = p.id;
    statoApp.haUndoErsatztv = !!res.ha_undo_ersatztv;
    renderProgetto();
    toast(`Fatto! Rinominati ${res.esito.rinominati} file, creati ${res.esito.nfo_creati} .nfo.`);
  } catch (e) {
    toast(e.message);
    try {
      const init = await api("init");
      statoApp.haUndoErsatztv = !!init.ha_undo_ersatztv;
      renderProgetto();
    } catch {}
  }
});

$("btnAnnullaErsatz").addEventListener("click", async () => {
  if (!confirm("Ripristinare i nomi originali dell'ultima rinomina?")) return;
  try {
    const res = await api("ersatztv_annulla", {
      project_id: statoApp.progetto?.id || "",
      cartella: $("ersatztvCartellaInput").value,
    });
    if (res.piano && statoApp.progetto) {
      statoApp.pianoErsatztv = res.piano;
      statoApp.pianoErsatztvPid = statoApp.progetto.id;
    }
    statoApp.haUndoErsatztv = !!res.ha_undo_ersatztv;
    renderProgetto();
    toast(`Ripristinati ${res.esito.ripristinati} nomi originali.`);
  } catch (e) { toast(e.message); }
});

$("btnGeneraArtisti").addEventListener("click", async () => {
  const btn = $("btnGeneraArtisti");
  const mod = statoApp.progetto?.modalita || $("modalitaSelect").value || "video";
  btn.disabled = true;
  btn.textContent = mod === "audio" ? "Cerco tracce audio…" : "Cerco i videoclip…";
  try {
    const res = await api("genera_da_artisti", {
      artisti: $("artistiInput").value,
      numero: $("artistiNumero").value,
      modalita: mod,
    });
    $("listaRaw").value = res.testo;
    toast(`Trovati ${res.totale} brani per ${res.artisti.length} artisti! Controlla e aggiungili.`);
    $("btnAnteprimaLista").click();
  } catch (e) { toast(e.message); }
  finally {
    btn.disabled = false;
    btn.textContent = mod === "audio" ? "🎤 Trova audio degli artisti" : "🎤 Trova videoclip degli artisti";
  }
});

$("btnMescolaBrani").addEventListener("click", async () => {
  const p = statoApp.progetto;
  if (!p || !(p.brani || []).length) return toast("Nessun brano da mescolare.");
  try {
    const res = await api("brani_mescola", { project_id: p.id });
    statoApp.progetto = res.progetto;
    renderProgetto();
    toast("Playlist mescolata evitando artisti uguali vicini!");
  } catch (e) { toast(e.message); }
});

$("btnApriImpostazioni").addEventListener("click", async () => {
  try {
    renderTopbar(await api("init"));
  } catch {}
  $("modalImpostazioni").classList.remove("hidden");
});
$("btnChiudiImpostazioni").addEventListener("click", () => $("modalImpostazioni").classList.add("hidden"));

$("prefTemaSelect").addEventListener("change", () => {
  document.body.classList.toggle("theme-light", $("prefTemaSelect").value === "light");
});

$("btnSalvaPreferenze").addEventListener("click", async () => {
  try {
    const res = await api("preferenze_salva", {
      tema_ui: $("prefTemaSelect").value,
      numero_default: Number($("prefNumeroInput").value || 50),
      privacy_default: $("prefPrivacySelect").value,
    });
    applicaPreferenze(res.preferenze, true);
    $("modalImpostazioni").classList.add("hidden");
    toast("Preferenze salvate!");
  } catch (e) { toast(e.message); }
});

$("tabellaBraniLista").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act='rimuovi-brano']");
  const p = statoApp.progetto;
  if (!btn || !p) return;
  try {
    const res = await api("brano_rimuovi", { project_id: p.id, brano_id: btn.dataset.bid });
    statoApp.progetto = res.progetto;
    renderSelectProgetti(res.progetti);
    renderProgetto();
    toast("Brano rimosso dalla lista.");
  } catch (err) { toast(err.message); }
});

$("btnCreaCollegamentoDesktop").addEventListener("click", async () => {
  try {
    const res = await api("crea_collegamento_desktop");
    toast(`Collegamento creato sul Desktop: ${res.percorso}`);
  } catch (e) { toast(e.message); }
});

$("btnApriCartellaDati").addEventListener("click", async () => {
  try {
    await api("apri_cartella_dati");
  } catch (e) { toast(e.message); }
});
$("btnSettingsBackup").addEventListener("click", () => $("btnBackupEsporta").click());
$("btnSettingsRipristina").addEventListener("click", () => $("fileBackupInput").click());

$("btnApriGuida").addEventListener("click", () => $("modalGuida").classList.remove("hidden"));
$("btnChiudiGuida").addEventListener("click", () => $("modalGuida").classList.add("hidden"));

document.querySelectorAll(".modal").forEach((m) => {
  m.addEventListener("click", (e) => {
    if (e.target === m) m.classList.add("hidden");
  });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.querySelectorAll(".modal").forEach((m) => m.classList.add("hidden"));
  }
});

avvia();
