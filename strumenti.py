"""Strumenti avanzati (stile TuneMyMusic Premium, 100% locali):
- Importazione da URL pubblico (Spotify, Deezer, YouTube)
- Parser file .m3u / .m3u8 / .pls
- Esportazione CSV / Report mancanti / Backup & Ripristino JSON
- Unione di due playlist senza doppioni
- Dottore per playlist YouTube esistenti (doppioni, video spariti, copertine ferme)
"""

from __future__ import annotations

import copy
import csv
import heapq
import io
import json
import random
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from lista import _estrai_da_riga, normalizza_chiave, normalizza_testo
from ricerca import NASCOSTO, analizza_fotogrammi, cerca_ytdlp, punteggio_candidato
from youtube_sync import _video_scelto_id, leggi_playlist_youtube

_IMPORT_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "open.spotify.com",
    "spotify.com",
    "deezer.com",
    "www.deezer.com",
}
_SPOTIFY_PL_RE = re.compile(r"/(?:intl-[a-z]{2}/)?(?:embed/)?playlist/([A-Za-z0-9]{10,40})")
_DEEZER_PL_RE = re.compile(r"/playlist/(\d{4,20})")
_TITOLI_NON_DISP = {
    "[deleted video]",
    "[private video]",
    "[unavailable video]",
    "deleted video",
    "private video",
}
_PULISCI_TITOLO_YT_RE = re.compile(
    r"\s*[\(\[](?:official\s*(?:music\s*)?video|videoclip(?:\s*ufficiale)?|"
    r"video\s*ufficiale|official\s*audio|audio|lyrics?|lyric\s*video|testo|"
    r"hd|4k|hq|remaster(?:ed)?(?:\s*\d{4})?)[\)\]]",
    re.I,
)
_PULISCI_CANALE_RE = re.compile(r"\s*(?:-\s*topic|vevo|official)\s*$", re.I)


def _valida_url_import(url: str) -> tuple[str, str]:
    testo = (url or "").strip()
    if not testo or any(ch in testo for ch in ("\r", "\n", "\x00", '"', "'")):
        raise ValueError("Indirizzo non valido.")
    parsed = urlparse(testo)
    if parsed.scheme != "https":
        raise ValueError("Sono consentiti solo link HTTPS.")
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("Formato host non consentito.")
    host = (parsed.hostname or "").lower()
    if host not in _IMPORT_HOSTS:
        raise ValueError(
            "Dominio non supportato. Usa un link pubblico di Spotify, Deezer, YouTube o YouTube Music."
        )
    return testo, host


def _separa_artista_titolo_yt(titolo_raw: str, canale_raw: str) -> tuple[str, str, str]:
    """Ricava (artista, titolo, anno) puliti da un titolo YouTube o canale."""
    titolo_clean = _PULISCI_TITOLO_YT_RE.sub("", titolo_raw or "").strip()
    parsed = _estrai_da_riga(titolo_clean)
    if parsed and parsed[0] and parsed[1]:
        return parsed
    canale_clean = _PULISCI_CANALE_RE.sub("", canale_raw or "").strip() or "Artista"
    return canale_clean, titolo_clean or titolo_raw.strip(), ""


def _importa_spotify(url: str) -> dict:
    m = _SPOTIFY_PL_RE.search(urlparse(url).path)
    if not m:
        raise ValueError("Link playlist Spotify non riconosciuto (es. https://open.spotify.com/playlist/...).")
    pl_id = m.group(1)
    embed_url = f"https://open.spotify.com/embed/playlist/{pl_id}"
    resp = requests.get(embed_url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    if resp.status_code != 200:
        raise RuntimeError(f"Spotify ha risposto con errore HTTP {resp.status_code} (la playlist è pubblica?).")

    m_json = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m_json:
        raise RuntimeError("Impossibile leggere i dati della playlist Spotify (forse è privata o editoriale bloccata).")
    dati = json.loads(m_json.group(1))
    entity = (
        (((dati.get("props") or {}).get("pageProps") or {}).get("state") or {}).get("data") or {}
    ).get("entity") or {}
    tracks = entity.get("trackList") or []
    if not tracks:
        raise RuntimeError("Nessun brano trovato nella playlist Spotify.")

    righe: list[str] = []
    for t in tracks:
        if not isinstance(t, dict):
            continue
        tit = str(t.get("title") or "").strip()
        art = str(t.get("subtitle") or "").replace("\xa0", " ").strip()
        # Se ci sono più artisti separati da virgola, teniamo tutto leggibile
        art = re.sub(r"\s*,\s*", ", ", art)
        if art and tit:
            righe.append(f"{art} - {tit}")
        elif tit:
            righe.append(tit)

    titolo_pl = str(entity.get("name") or entity.get("title") or "").strip()
    nota = "Spotify pubblico mostra fino a 100 brani per playlist senza login." if len(righe) >= 100 else ""
    return {
        "fonte": "Spotify",
        "titolo": titolo_pl,
        "totale": len(righe),
        "testo": "\n".join(righe),
        "nota": nota,
    }


def _importa_deezer(url: str) -> dict:
    m = _DEEZER_PL_RE.search(urlparse(url).path)
    if not m:
        raise ValueError("Link playlist Deezer non riconosciuto (es. https://www.deezer.com/playlist/...).")
    pl_id = m.group(1)
    api_url = f"https://api.deezer.com/playlist/{pl_id}"
    resp = requests.get(api_url, timeout=15)
    if resp.status_code != 200:
        raise RuntimeError(f"Deezer ha risposto con errore HTTP {resp.status_code}.")
    dati = resp.json()
    if isinstance(dati, dict) and dati.get("error"):
        msg = (dati.get("error") or {}).get("message") or "Playlist non accessibile."
        raise RuntimeError(f"Deezer: {msg}")

    tracks_box = dati.get("tracks") or {}
    items = list(tracks_box.get("data") or [])
    next_url = tracks_box.get("next")
    pagine = 0
    while next_url and len(items) < 500 and pagine < 10:
        pagine += 1
        r_next = requests.get(next_url, timeout=15)
        if r_next.status_code != 200:
            break
        d_next = r_next.json()
        items.extend(d_next.get("data") or [])
        next_url = d_next.get("next")

    righe: list[str] = []
    for t in items[:500]:
        if not isinstance(t, dict):
            continue
        tit = str(t.get("title") or "").strip()
        art = str((t.get("artist") or {}).get("name") or "").strip()
        if art and tit:
            righe.append(f"{art} - {tit}")

    if not righe:
        raise RuntimeError("Nessun brano trovato nella playlist Deezer.")
    return {
        "fonte": "Deezer",
        "titolo": str(dati.get("title") or "").strip(),
        "totale": len(righe),
        "testo": "\n".join(righe),
        "nota": "",
    }


def _importa_youtube(url: str, auth_path: Path | None) -> dict:
    yt_data = leggi_playlist_youtube(url, auth_path)
    righe: list[str] = []
    saltati = 0
    for t in yt_data.get("tracks") or []:
        tit_raw = str(t.get("title") or "").strip()
        if not tit_raw or tit_raw.lower() in _TITOLI_NON_DISP:
            saltati += 1
            continue
        art, tit, anno = _separa_artista_titolo_yt(tit_raw, str(t.get("channel") or ""))
        riga = f"{art} - {tit}" + (f" - {anno}" if anno else "")
        righe.append(riga)

    if not righe:
        raise RuntimeError("Nessun brano valido trovato nella playlist YouTube.")
    nota = f"Ignorati {saltati} video non disponibili." if saltati else ""
    return {
        "fonte": "YouTube",
        "titolo": yt_data.get("titolo") or "",
        "totale": len(righe),
        "testo": "\n".join(righe),
        "nota": nota,
    }


def importa_playlist_da_url(url: str, auth_path: Path | None = None) -> dict:
    """Importa i brani di una playlist pubblica Spotify, Deezer o YouTube."""
    url_ok, host = _valida_url_import(url)
    if "spotify.com" in host:
        return _importa_spotify(url_ok)
    if "deezer.com" in host:
        return _importa_deezer(url_ok)
    return _importa_youtube(url_ok, auth_path)


def _pulisci_nome_file_media(percorso: str) -> str:
    nome = Path(percorso.replace("\\", "/")).stem
    nome = re.sub(r"^\s*\d{1,3}\s*[-._)]\s*", "", nome)
    return nome.replace("_", " ").strip()


def parse_file_playlist(contenuto: str, nome_file: str = "") -> str:
    """Converte .m3u / .m3u8 / .pls in righe leggibili da parse_righe."""
    testo = (contenuto or "").lstrip("\ufeff")
    ext = Path(nome_file or "").suffix.lower()
    righe_raw = testo.splitlines()

    # Formato PLS
    if ext == ".pls" or any(r.strip().lower() == "[playlist]" for r in righe_raw[:5]):
        titoli: dict[int, str] = {}
        files: dict[int, str] = {}
        for r in righe_raw:
            m_t = re.match(r"^\s*Title(\d+)\s*=\s*(.+)$", r, re.I)
            if m_t:
                titoli[int(m_t.group(1))] = m_t.group(2).strip()
                continue
            m_f = re.match(r"^\s*File(\d+)\s*=\s*(.+)$", r, re.I)
            if m_f:
                files[int(m_f.group(1))] = m_f.group(2).strip()
        indici = sorted(set(titoli.keys()) | set(files.keys()))
        out: list[str] = []
        for idx in indici:
            val = titoli.get(idx) or _pulisci_nome_file_media(files.get(idx, ""))
            if val:
                out.append(val)
        return "\n".join(out)

    # Formato M3U / M3U8
    e_m3u = ext in (".m3u", ".m3u8") or any(
        r.strip().startswith(("#EXTM3U", "#EXTINF:")) for r in righe_raw[:15]
    )
    if not e_m3u:
        return contenuto

    out_m3u: list[str] = []
    ultimo_extinf = ""
    for r in righe_raw:
        s = r.strip()
        if not s:
            continue
        if s.upper().startswith("#EXTINF:"):
            _, _, resto = s.partition(",")
            ultimo_extinf = resto.strip()
            continue
        if s.startswith("#"):
            continue
        if ultimo_extinf:
            out_m3u.append(ultimo_extinf)
            ultimo_extinf = ""
        else:
            pulito = _pulisci_nome_file_media(s)
            if pulito:
                out_m3u.append(pulito)
    if ultimo_extinf:
        out_m3u.append(ultimo_extinf)
    return "\n".join(out_m3u)


def esporta_csv(progetto: dict) -> str:
    """Genera CSV con BOM UTF-8 e separatore ';' pronto per Excel."""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    w.writerow([
        "Posizione",
        "Artista",
        "Titolo",
        "Anno",
        "Stato",
        "Video_ID",
        "Link_YouTube",
        "Canale",
        "Durata_sec",
        "Movimento",
        "Classe",
    ])
    for i, b in enumerate(progetto.get("brani") or [], start=1):
        cands = b.get("candidati") or []
        idx = b.get("scelto")
        cand = cands[idx] if isinstance(idx, int) and 0 <= idx < len(cands) else {}
        vid = _video_scelto_id(b)
        link = cand.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        w.writerow([
            b.get("seq") or i,
            b.get("artista") or "",
            b.get("titolo") or "",
            b.get("anno") or "",
            b.get("stato") or "",
            vid,
            link,
            cand.get("canale") or "",
            cand.get("durata") or "",
            cand.get("movimento") if cand.get("movimento") is not None else "",
            cand.get("classe") or "",
        ])
    return buf.getvalue()


def esporta_report_mancanti(progetto: dict) -> str:
    """Prepara un elenco leggibile dei brani scartati, con errore o ancora da cercare."""
    nome = progetto.get("nome") or "Playlist"
    righe: list[str] = []
    for b in progetto.get("brani") or []:
        st = b.get("stato")
        if st in ("scartato", "errore", "da_cercare"):
            motivo = b.get("errore") or st
            base = f"{b.get('artista', '')} - {b.get('titolo', '')}"
            if b.get("anno"):
                base += f" - {b['anno']}"
            righe.append(f"{base}  [{motivo}]")

    if not righe:
        return f"Playlist: {nome}\nNessun brano mancante, scartato o in errore!"
    intestazione = (
        f"Playlist: {nome}\n"
        f"Brani non ancora risolti o scartati ({len(righe)}):\n"
        f"(Puoi copiarli qui sotto o passarli all'IA per chiedere alternative)\n\n"
    )
    return intestazione + "\n".join(righe) + "\n"


def crea_backup_json(progetti_folder: Path, version: str) -> dict:
    """Esporta tutte le playlist in un unico dizionario JSON (mai segreti o cookie)."""
    progetti: list[dict[str, Any]] = []
    if progetti_folder.is_dir():
        for p in sorted(progetti_folder.glob("*.json")):
            try:
                dati = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(dati, dict) and dati.get("id"):
                progetti.append(dati)
    return {
        "app": "PlaylistStudio",
        "version": version,
        "esportato_il": datetime.now().isoformat(timespec="seconds"),
        "progetti": progetti,
    }


def ripristina_backup_json(
    dati: dict,
    carica_fn: Callable[[str], dict | None],
    salva_fn: Callable[[dict], dict],
) -> dict:
    """Ripristina le playlist da un file di backup senza sovrascrivere progetti con lo stesso ID."""
    if not isinstance(dati, dict) or not isinstance(dati.get("progetti"), list):
        raise ValueError("File di backup non valido (manca l'elenco 'progetti').")

    importati = 0
    rinominati = 0
    saltati = 0

    for item in dati["progetti"]:
        if not isinstance(item, dict) or not item.get("nome"):
            saltati += 1
            continue
        proj = copy.deepcopy(item)
        raw_id = re.sub(r"[^a-zA-Z0-9_-]", "-", str(proj.get("id") or "playlist"))[:60].strip("-") or "playlist"
        pid = raw_id
        if carica_fn(pid) is not None:
            n = 1
            while carica_fn(f"{raw_id[:64]}_bak{n}") is not None:
                n += 1
            pid = f"{raw_id[:64]}_bak{n}"
            proj["nome"] = f"{proj['nome']} (ripristinata)"
            rinominati += 1
        proj["id"] = pid
        if not isinstance(proj.get("brani"), list):
            proj["brani"] = []
        salva_fn(proj)
        importati += 1

    return {"importati": importati, "rinominati": rinominati, "saltati": saltati}


def unisci_progetti(
    proj_a: dict,
    proj_b: dict,
    nome_nuovo: str,
    crea_fn: Callable[[str, str], dict],
    salva_fn: Callable[[dict], dict],
) -> dict:
    """Fonde due playlist in una nuova scartando doppioni per titolo normalizzato e per ID video."""
    titolo = (nome_nuovo or "").strip() or f"{proj_a.get('nome', 'A')} + {proj_b.get('nome', 'B')}"
    nuovo = crea_fn(titolo, proj_a.get("tema") or proj_b.get("tema") or "")

    visti_chiavi: set[str] = set()
    visti_ids: set[str] = set()
    brani_uniti: list[dict] = []
    saltati = 0
    seq = 1

    for src in (proj_a, proj_b):
        for b in src.get("brani") or []:
            chiave = b.get("chiave") or normalizza_chiave(b.get("artista", ""), b.get("titolo", ""))
            vid = _video_scelto_id(b)
            if (chiave and chiave in visti_chiavi) or (vid and vid in visti_ids):
                saltati += 1
                continue
            if chiave:
                visti_chiavi.add(chiave)
            if vid:
                visti_ids.add(vid)
            copia = copy.deepcopy(b)
            copia["id"] = f"b{seq}"
            copia["seq"] = seq
            brani_uniti.append(copia)
            seq += 1

    nuovo["brani"] = brani_uniti
    nuovo["next_seq"] = seq
    salvato = salva_fn(nuovo)
    return {"progetto": salvato, "totale": len(brani_uniti), "doppioni_saltati": saltati}


def crea_progetto_riparazione(
    risultato: dict,
    nome: str,
    crea_fn: Callable[[str, str], dict],
    salva_fn: Callable[[dict], dict],
) -> dict:
    """Crea un progetto dalla diagnosi del Dottore: videoclip OK già approvati, problemi pronti da cercare."""
    tracce = risultato.get("tracce") or []
    if not tracce:
        raise ValueError("Esegui prima l'analisi del Dottore su una playlist YouTube.")

    nome_pl = (nome or "").strip() or f"{risultato.get('playlist_titolo') or 'Playlist'} (riparata)"
    proj = crea_fn(nome_pl, f"Riparazione {risultato.get('playlist_id', '')}".strip())

    brani: list[dict] = []
    visti_chiavi: set[str] = set()
    seq = 1

    for t in tracce:
        stato_doc = t.get("stato_doc")
        if stato_doc == "doppione":
            continue
        art = t.get("artista") or ""
        tit = t.get("titolo") or ""
        anno = t.get("anno") or ""
        chiave = normalizza_chiave(art, tit) if (art and tit) else normalizza_testo(t.get("titolo_raw") or "")
        if chiave and chiave in visti_chiavi:
            continue
        if chiave:
            visti_chiavi.add(chiave)

        if stato_doc == "ok_video" and t.get("id"):
            vid = t["id"]
            brano = {
                "id": f"b{seq}",
                "seq": seq,
                "artista": art,
                "titolo": tit,
                "anno": anno,
                "chiave": chiave,
                "stato": "approvato",
                "errore": "",
                "scelto": 0,
                "candidati": [{
                    "id": vid,
                    "titolo": t.get("titolo_raw") or f"{art} - {tit}",
                    "canale": t.get("canale") or "",
                    "durata": int(t.get("durata") or 0),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "punteggio": 100,
                    "classe": "video",
                    "movimento": t.get("movimento"),
                    "frame_ok": bool(t.get("frame_ok")),
                }],
            }
        else:
            e_non_disp = stato_doc == "non_disponibile"
            brano = {
                "id": f"b{seq}",
                "seq": seq,
                "artista": art,
                "titolo": tit,
                "anno": anno,
                "chiave": chiave,
                "stato": "errore" if e_non_disp else "da_cercare",
                "errore": "Video eliminato o privato su YouTube: sostituiscilo o scartalo." if e_non_disp else "",
                "scelto": None,
                "candidati": [],
            }
        brani.append(brano)
        seq += 1

    proj["brani"] = brani
    proj["next_seq"] = seq
    return salva_fn(proj)


class MotoreDottore:
    """Analizza una playlist YouTube esistente per trovare doppioni, video spariti e copertine ferme."""

    def __init__(
        self,
        auth_path_fn: Callable[[], Path],
        frame_dir_fn: Callable[[], Path],
    ) -> None:
        self._auth_path_fn = auth_path_fn
        self._frame_dir_fn = frame_dir_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stato: dict[str, Any] = {
            "attivo": False,
            "totale": 0,
            "fatti": 0,
            "corrente": "",
            "errore": "",
            "risultato": None,
        }

    def stato(self) -> dict:
        with self._lock:
            return dict(self._stato)

    def ultimo_risultato(self) -> dict | None:
        with self._lock:
            return self._stato.get("risultato")

    def ferma(self) -> None:
        self._stop_event.set()

    def avvia(self, url_o_id: str) -> dict:
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("Un controllo del Dottore è già in corso.")
            self._stop_event.clear()
            self._stato = {
                "attivo": True,
                "totale": 0,
                "fatti": 0,
                "corrente": "Leggo la playlist YouTube…",
                "errore": "",
                "risultato": None,
            }
            self._thread = threading.Thread(target=self._worker, args=(url_o_id,), daemon=True)
            self._thread.start()
        return self.stato()

    def _worker(self, url_o_id: str) -> None:
        try:
            yt_data = leggi_playlist_youtube(url_o_id, self._auth_path_fn())
            tracks = yt_data.get("tracks") or []
            if not tracks:
                raise RuntimeError("La playlist non contiene video leggibili.")

            with self._lock:
                self._stato["totale"] = len(tracks)

            visti_ids: set[str] = set()
            visti_chiavi: set[str] = set()
            diagnosi: list[dict] = []
            counts = {
                "ok_video": 0,
                "fermi_audio": 0,
                "dubbi": 0,
                "doppioni": 0,
                "non_disponibili": 0,
            }

            fdir = self._frame_dir_fn()
            for idx, t in enumerate(tracks, start=1):
                if self._stop_event.is_set():
                    break
                vid = str(t.get("id") or "").strip()
                tit_raw = str(t.get("title") or "").strip()
                canale = str(t.get("channel") or "").strip()
                durata = int(t.get("duration") or 0)

                with self._lock:
                    self._stato["fatti"] = idx
                    self._stato["corrente"] = tit_raw or vid

                if not tit_raw or tit_raw.lower() in _TITOLI_NON_DISP:
                    counts["non_disponibili"] += 1
                    diagnosi.append({
                        "pos": idx,
                        "id": vid,
                        "titolo_raw": tit_raw or "(Video eliminato o privato)",
                        "artista": "",
                        "titolo": tit_raw or "(Video non disponibile)",
                        "anno": "",
                        "canale": canale,
                        "durata": durata,
                        "stato_doc": "non_disponibile",
                        "movimento": None,
                        "frame_ok": False,
                    })
                    continue

                art, tit, anno = _separa_artista_titolo_yt(tit_raw, canale)
                chiave = normalizza_chiave(art, tit) if (art and tit) else normalizza_testo(tit_raw)

                if vid in visti_ids or (chiave and chiave in visti_chiavi):
                    counts["doppioni"] += 1
                    diagnosi.append({
                        "pos": idx,
                        "id": vid,
                        "titolo_raw": tit_raw,
                        "artista": art,
                        "titolo": tit,
                        "anno": anno,
                        "canale": canale,
                        "durata": durata,
                        "stato_doc": "doppione",
                        "movimento": None,
                        "frame_ok": False,
                    })
                    continue

                visti_ids.add(vid)
                if chiave:
                    visti_chiavi.add(chiave)

                analisi = analizza_fotogrammi(vid, fdir)
                cl = analisi.get("classe")
                if cl == "video":
                    stato_doc = "ok_video"
                    counts["ok_video"] += 1
                elif cl == "fermo":
                    stato_doc = "fermo_audio"
                    counts["fermi_audio"] += 1
                else:
                    stato_doc = "dubbio"
                    counts["dubbi"] += 1

                diagnosi.append({
                    "pos": idx,
                    "id": vid,
                    "titolo_raw": tit_raw,
                    "artista": art,
                    "titolo": tit,
                    "anno": anno,
                    "canale": canale,
                    "durata": durata,
                    "stato_doc": stato_doc,
                    "movimento": analisi.get("movimento"),
                    "frame_ok": bool(analisi.get("frame_ok")),
                })
                time.sleep(0.15)

            problemi = [d for d in diagnosi if d["stato_doc"] != "ok_video"]
            risultato = {
                "playlist_id": yt_data.get("playlist_id", ""),
                "playlist_titolo": yt_data.get("titolo", ""),
                "fonte": yt_data.get("fonte", ""),
                "totale": len(diagnosi),
                **counts,
                "problemi": problemi,
                "tracce": diagnosi,
            }
            with self._lock:
                self._stato["risultato"] = risultato
        except Exception as exc:
            with self._lock:
                self._stato["errore"] = str(exc)
        finally:
            with self._lock:
                self._stato["attivo"] = False
                self._stato["corrente"] = ""


def mescola_intelligente_brani(brani: list[dict]) -> list[dict]:
    """Mescola i brani evitando di mettere due canzoni dello stesso artista di seguito."""
    if len(brani) <= 1:
        return [copy.deepcopy(b) for b in brani]

    gruppi: dict[str, list[dict]] = {}
    for idx, b in enumerate(brani):
        art = normalizza_testo(b.get("artista", ""), togli_feat=True) or f"__unk_{idx}"
        gruppi.setdefault(art, []).append(copy.deepcopy(b))

    for lst in gruppi.values():
        random.shuffle(lst)

    heap: list[tuple[int, float, str]] = [
        (-len(lst), random.random(), art) for art, lst in gruppi.items()
    ]
    heapq.heapify(heap)

    risultato: list[dict] = []
    ultimo_art = ""
    while heap:
        neg_cnt, _, art = heapq.heappop(heap)
        if art == ultimo_art and heap:
            neg_cnt2, _, art2 = heapq.heappop(heap)
            heapq.heappush(heap, (neg_cnt, random.random(), art))
            art, neg_cnt = art2, neg_cnt2

        scelto = gruppi[art].pop()
        risultato.append(scelto)
        ultimo_art = art
        if gruppi[art]:
            heapq.heappush(heap, (-(len(gruppi[art])), random.random(), art))

    for i, b in enumerate(risultato, start=1):
        b["seq"] = i
    return risultato


def genera_da_artisti(
    artisti_raw: str,
    numero: int = 30,
    modalita: str = "video",
) -> dict[str, Any]:
    """Genera una lista di videoclip o tracce audio ufficiali da artisti separati da virgola."""
    ytdlp = cerca_ytdlp()
    if not ytdlp:
        raise RuntimeError("yt-dlp non trovato sul PC.")

    artisti: list[str] = []
    visti_art: set[str] = set()
    for parte in re.split(r"[,;\r\n]+", artisti_raw or ""):
        nome = re.sub(r"\s+", " ", parte).strip()
        chiave = normalizza_testo(nome)
        if nome and chiave and chiave not in visti_art:
            visti_art.add(chiave)
            artisti.append(nome)
            if len(artisti) >= 20:
                break

    if not artisti:
        raise ValueError("Scrivi almeno un artista separato da virgola (es. 883, Giorgia, Vasco Rossi).")

    solo_audio = str(modalita or "").lower() == "audio"
    tot_target = max(5, min(150, int(numero or 30)))
    per_artista = max(4, min(18, (tot_target // len(artisti)) + 4))
    pool_per_artista: list[list[tuple[str, str]]] = []

    for idx_a, art in enumerate(artisti):
        suffisso = "official audio" if solo_audio else "official video"
        query = f"ytsearch{per_artista}:{art} {suffisso}"
        cmd = [ytdlp, "--flat-playlist", "-J", "--no-warnings", query]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=NASCOSTO,
        )
        trovati: list[tuple[str, str]] = []
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                dati = json.loads(proc.stdout)
                entries = dati.get("entries") or []
            except Exception:
                entries = []

            visti_vid: set[str] = set()
            visti_chiavi_local: set[str] = set()
            scored: list[tuple[int, str, str, str]] = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                vid = str(e.get("id") or "").strip()
                if not vid or vid in visti_vid:
                    continue
                punti, _ = punteggio_candidato(art, "", e, modalita=modalita)
                if punti < -10:
                    continue
                tit_raw = str(e.get("title") or "").strip()
                if not tit_raw:
                    continue
                a_clean, t_clean, anno = _separa_artista_titolo_yt(tit_raw, str(e.get("channel") or ""))
                if not t_clean:
                    continue
                ch = normalizza_chiave(a_clean, t_clean)
                if ch in visti_chiavi_local:
                    continue
                visti_vid.add(vid)
                visti_chiavi_local.add(ch)
                riga = f"{a_clean} - {t_clean}" + (f" - {anno}" if anno else "")
                scored.append((punti, vid, ch, riga))

            scored.sort(key=lambda x: x[0], reverse=True)
            trovati = [(vid, ch, riga) for _, vid, ch, riga in scored]
        pool_per_artista.append(trovati)
        if idx_a < len(artisti) - 1:
            time.sleep(0.4)

    # Interleaving round-robin tra gli artisti con deduplica globale
    righe_finali: list[str] = []
    visti_global_vid: set[str] = set()
    visti_global_ch: set[str] = set()
    indici = [0] * len(pool_per_artista)

    while len(righe_finali) < tot_target:
        progresso = False
        for i_pool, lista_p in enumerate(pool_per_artista):
            while indici[i_pool] < len(lista_p):
                vid, ch, riga = lista_p[indici[i_pool]]
                indici[i_pool] += 1
                if vid in visti_global_vid or ch in visti_global_ch:
                    continue
                visti_global_vid.add(vid)
                visti_global_ch.add(ch)
                righe_finali.append(riga)
                progresso = True
                break
            if len(righe_finali) >= tot_target:
                break
        if not progresso:
            break

    if not righe_finali:
        raise RuntimeError("Nessun videoclip trovato su YouTube per gli artisti indicati.")

    return {
        "artisti": artisti,
        "totale": len(righe_finali),
        "testo": "\n".join(righe_finali),
    }

