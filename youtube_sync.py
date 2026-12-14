"""Verifica playlist YouTube in 2 secondi e caricamento opzionale via ytmusicapi."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse, urlunparse

from ricerca import NASCOSTO, cerca_ytdlp

_PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,120}$")
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
_PRIVACY_VALIDE = {"PRIVATE", "UNLISTED", "PUBLIC"}
BATCH_UPLOAD = 20
PAUSA_BATCH_SEC = 1.5


def ytmusicapi_disponibile() -> bool:
    try:
        import ytmusicapi  # noqa: F401

        return True
    except ImportError:
        return False


def url_youtube_sicuro(url: str) -> str:
    """Verifica che l'URL sia un indirizzo HTTPS YouTube valido e sicuro per os.startfile."""
    testo = (url or "").strip()
    if not testo or any(ch in testo for ch in ("\r", "\n", "\x00", '"', "'")):
        raise ValueError("Indirizzo non valido.")
    parsed = urlparse(testo)
    if parsed.scheme != "https":
        raise ValueError("Sono consentiti solo link HTTPS.")
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("Formato host non consentito.")
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        raise ValueError("Sono consentiti solo indirizzi YouTube.")
    return testo


def risolvi_url_ytmusic(video_ids: list[str] | str) -> str:
    """Risolve il redirect 303 di watch_videos e restituisce direttamente l'URL music.youtube.com."""
    if isinstance(video_ids, str):
        raw_list = [part.strip() for part in video_ids.split(",")]
    else:
        raw_list = [str(part).strip() for part in (video_ids or [])]

    ids: list[str] = []
    seen: set[str] = set()
    for vid in raw_list:
        if _VIDEO_ID_RE.match(vid) and vid not in seen:
            seen.add(vid)
            ids.append(vid)
            if len(ids) >= 50:
                break

    if not ids:
        raise ValueError("Nessun ID video valido.")

    watch_url = f"https://www.youtube.com/watch_videos?video_ids={','.join(ids)}"
    try:
        import requests

        resp = requests.get(
            watch_url,
            allow_redirects=False,
            timeout=10,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        if 300 <= resp.status_code < 400:
            loc = (resp.headers.get("Location") or "").strip()
            if loc.startswith("/"):
                loc = "https://www.youtube.com" + loc
            if loc:
                parsed = urlparse(loc)
                host = (parsed.hostname or "").lower()
                if host in {"youtube.com", "www.youtube.com", "m.youtube.com"} and "list=" in parsed.query:
                    ytm_url = urlunparse(parsed._replace(netloc="music.youtube.com"))
                    return url_youtube_sicuro(ytm_url)
    except Exception:
        pass

    return watch_url


def estrai_playlist_id(testo: str) -> str:
    """Estrae un playlist_id valido da un link YouTube/YT Music o da un ID diretto."""
    val = (testo or "").strip()
    if not val:
        return ""
    if "://" in val or "youtube.com" in val or "list=" in val:
        if "://" not in val:
            val = "https://" + val
        parsed = urlparse(val)
        qs = parse_qs(parsed.query)
        cand = (qs.get("list") or [""])[0].strip()
    else:
        cand = val
    if _PLAYLIST_ID_RE.match(cand):
        return cand
    return ""


def _estrai_headers_da_curl(testo: str) -> list[str]:
    """Estrae gli header da un comando 'Copy as cURL' (bash o Windows cmd)."""
    cmd = testo.strip()
    if "^" in cmd:
        # Unescape Windows cmd.exe caret syntax prima di shlex
        cmd = re.sub(r"\^\r?\n", " ", cmd)
        cmd = re.sub(r"\^(.)", r"\1", cmd)
    cmd = re.sub(r"\\\r?\n", " ", cmd)

    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        return []

    righe: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        val = None
        if tok in ("-H", "--header") and i + 1 < len(tokens):
            val = tokens[i + 1]
            i += 2
        elif tok.startswith("--header="):
            val = tok.split("=", 1)[1]
            i += 1
        elif tok in ("-b", "--cookie") and i + 1 < len(tokens):
            val = "Cookie: " + tokens[i + 1]
            i += 2
        elif tok.startswith("--cookie="):
            val = "Cookie: " + tok.split("=", 1)[1]
            i += 1
        else:
            i += 1
            continue

        s = (val or "").strip()
        if s and not s.startswith(":") and ":" in s:
            righe.append(s)
    return righe


def _estrai_headers_da_fetch(testo: str) -> list[str]:
    """Estrae gli header da un blocco 'Copy as fetch' di Chrome/Brave DevTools."""
    m = re.search(r'"headers"\s*:\s*\{', testo)
    if not m:
        return []
    start = m.end() - 1
    depth = 0
    in_str = False
    esc = False
    end = -1
    for idx in range(start, len(testo)):
        ch = testo[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = idx + 1
                break
    if end == -1:
        return []
    try:
        obj = json.loads(testo[start:end])
    except Exception:
        return []
    if not isinstance(obj, dict):
        return []
    righe: list[str] = []
    for k, v in obj.items():
        ks = str(k).strip()
        if ks and not ks.startswith(":"):
            righe.append(f"{ks}: {v}")
    return righe


def _pulisci_headers_raw(headers_raw: str) -> str:
    """Accetta Request Headers grezzi, 'Copy as cURL' (bash/cmd) o 'Copy as fetch'."""
    testo = (headers_raw or "").strip()
    if not testo:
        return ""

    basso = testo.lstrip().lower()
    if basso.startswith(("curl ", "curl.exe ")):
        da_curl = _estrai_headers_da_curl(testo)
        if da_curl:
            return "\n".join(da_curl)

    if re.match(r"^(?:await\s+)?fetch\s*\(", basso):
        da_fetch = _estrai_headers_da_fetch(testo)
        if da_fetch:
            return "\n".join(da_fetch)

    righe = [r.rstrip("\r") for r in testo.splitlines() if r.strip()]
    # Supporta anche l'eventuale prima riga HTTP di DevTools (es. "POST /youtubei/..." o ":authority:")
    pulite: list[str] = []
    for r in righe:
        s = r.strip()
        if s.startswith(("POST ", "GET ", "OPTIONS ", "HTTP/")):
            continue
        if s.startswith(":"):
            continue
        if ":" in s:
            pulite.append(s)
    return "\n".join(pulite)


def salva_auth_ytmusic(auth_path: Path, headers_raw: str) -> None:
    """Converte gli header (o cURL/fetch) incollati dal browser in ytmusic_browser.json locale."""
    if not ytmusicapi_disponibile():
        raise RuntimeError("ytmusicapi non è installato in Python 3.13.")
    puliti = _pulisci_headers_raw(headers_raw)
    if not puliti or "cookie:" not in puliti.lower():
        raise ValueError(
            "Negli header incollati manca 'Cookie'. "
            "Incolla il risultato di 'Copia come cURL' (o tutti i Request Headers) da music.youtube.com."
        )

    import ytmusicapi

    auth_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = auth_path.with_suffix(".tmp.json")
    try:
        ytmusicapi.setup(filepath=str(tmp_path), headers_raw=puliti)
        # Controllo rapido che il file sia JSON valido e usabile da YTMusic
        dati = json.loads(tmp_path.read_text(encoding="utf-8"))
        if not isinstance(dati, dict) or not dati:
            raise ValueError("Header non riconosciuti da ytmusicapi.")
        ytmusicapi.YTMusic(str(tmp_path))
        tmp_path.replace(auth_path)
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise ValueError(f"Header non validi: {exc}") from exc


def _leggi_con_ytdlp(playlist_id: str) -> dict:
    ytdlp = cerca_ytdlp()
    if not ytdlp:
        raise RuntimeError("yt-dlp non trovato.")
    url = f"https://www.youtube.com/playlist?list={playlist_id}"
    cmd = [ytdlp, "--flat-playlist", "-J", "--no-warnings", url]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        creationflags=NASCOSTO,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(err[:220] or "Impossibile leggere la playlist con yt-dlp.")
    dati = json.loads(proc.stdout)
    entries = dati.get("entries") or []
    tracks = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        vid = str(e.get("id") or "").strip()
        if not vid:
            continue
        tracks.append({
            "id": vid,
            "title": str(e.get("title") or "").strip(),
            "channel": str(e.get("channel") or e.get("uploader") or "").strip(),
            "duration": int(e.get("duration") or 0) if e.get("duration") else 0,
        })
    return {
        "playlist_id": playlist_id,
        "titolo": str(dati.get("title") or "").strip(),
        "fonte": "yt-dlp",
        "tracks": tracks,
    }


def _leggi_con_ytmusicapi(playlist_id: str, auth_path: Path) -> dict:
    import ytmusicapi

    yt = ytmusicapi.YTMusic(str(auth_path))
    dati = yt.get_playlist(playlist_id, limit=None)
    tracks = []
    for t in dati.get("tracks") or []:
        if not isinstance(t, dict):
            continue
        vid = str(t.get("videoId") or "").strip()
        if not vid:
            continue
        artisti = [
            str(a.get("name") or "").strip()
            for a in (t.get("artists") or [])
            if isinstance(a, dict) and a.get("name")
        ]
        dur = t.get("duration_seconds")
        tracks.append({
            "id": vid,
            "title": str(t.get("title") or "").strip(),
            "channel": ", ".join(artisti),
            "duration": int(dur or 0) if dur else 0,
        })
    return {
        "playlist_id": playlist_id,
        "titolo": str(dati.get("title") or "").strip(),
        "fonte": "ytmusicapi",
        "tracks": tracks,
    }


def leggi_playlist_youtube(playlist_id: str, auth_path: Path | None = None) -> dict:
    """Legge gli ID presenti nella playlist YouTube (prima con yt-dlp, poi ytmusicapi se privata)."""
    pid = estrai_playlist_id(playlist_id)
    if not pid:
        raise ValueError("ID o link playlist YouTube non valido.")

    errore_ytdlp = None
    try:
        return _leggi_con_ytdlp(pid)
    except Exception as exc:
        errore_ytdlp = exc

    if auth_path and auth_path.exists() and ytmusicapi_disponibile():
        try:
            return _leggi_con_ytmusicapi(pid, auth_path)
        except Exception as exc2:
            raise RuntimeError(
                f"Lettura fallita (yt-dlp: {errore_ytdlp}; ytmusicapi: {exc2})"
            ) from exc2

    raise RuntimeError(
        f"Impossibile leggere la playlist ({errore_ytdlp}). "
        "Se è Privata, collegala come Non in elenco oppure collega ytmusicapi."
    )


def _video_scelto_id(brano: dict) -> str:
    """Restituisce l'ID YouTube del candidato scelto per il brano."""
    cands = brano.get("candidati") or []
    idx = brano.get("scelto")
    if isinstance(idx, int) and 0 <= idx < len(cands):
        vid = str((cands[idx] or {}).get("id") or "").strip()
        if vid:
            return vid
    return str((brano.get("video_scelto") or {}).get("id") or "").strip()


def confronta_playlist(progetto: dict, yt_data: dict) -> dict:
    """Confronta i brani approvati del progetto con le tracce reali lette su YouTube."""
    tracks = yt_data.get("tracks") or []
    yt_counts = Counter(t["id"] for t in tracks if t.get("id"))
    yt_titles: dict[str, str] = {}
    for t in tracks:
        tid = t.get("id")
        if tid and tid not in yt_titles:
            yt_titles[tid] = t.get("title", "")

    approvati_brani = [
        (b, _video_scelto_id(b))
        for b in (progetto.get("brani") or [])
        if b.get("stato") == "approvato"
    ]
    approvati_brani = [(b, vid) for b, vid in approvati_brani if vid]
    approvati_ids = {vid for _, vid in approvati_brani}

    presenti = []
    mancanti = []
    seen_approvati: set[str] = set()
    for b, vid in approvati_brani:
        if vid in seen_approvati:
            continue
        seen_approvati.add(vid)
        item = {
            "seq": b.get("seq"),
            "artista": b.get("artista", ""),
            "titolo": b.get("titolo", ""),
            "id": vid,
        }
        if vid in yt_counts:
            presenti.append(item)
        else:
            mancanti.append(item)

    doppioni_youtube = [
        {
            "id": vid,
            "titolo": yt_titles.get(vid, ""),
            "occorrenze": cnt,
        }
        for vid, cnt in yt_counts.items()
        if cnt > 1
    ]

    extra_youtube = []
    seen_extra: set[str] = set()
    for t in tracks:
        vid = t.get("id", "")
        if not vid or vid in approvati_ids or vid in seen_extra:
            continue
        seen_extra.add(vid)
        extra_youtube.append({"id": vid, "titolo": t.get("title", "")})

    mancanti_ids = [m["id"] for m in mancanti]
    blocchi_mancanti = []
    for i in range(0, len(mancanti_ids), 50):
        chunk = mancanti_ids[i : i + 50]
        blocchi_mancanti.append({
            "indice": len(blocchi_mancanti) + 1,
            "ids": chunk,
            "url": "https://www.youtube.com/watch_videos?video_ids=" + ",".join(chunk),
        })

    return {
        "playlist_id": yt_data.get("playlist_id", ""),
        "playlist_titolo": yt_data.get("titolo", ""),
        "fonte": yt_data.get("fonte", ""),
        "verificato_il": datetime.now().isoformat(timespec="seconds"),
        "approvati_tot": len(seen_approvati),
        "youtube_tot": len(tracks),
        "presenti_count": len(presenti),
        "mancanti_count": len(mancanti),
        "doppioni_count": len(doppioni_youtube),
        "extra_count": len(extra_youtube),
        "allineata": len(mancanti) == 0 and len(doppioni_youtube) == 0,
        "presenti": presenti,
        "mancanti": mancanti,
        "doppioni_youtube": doppioni_youtube,
        "extra_youtube": extra_youtube,
        "blocchi_mancanti": blocchi_mancanti,
    }


def _estrai_nuovo_playlist_id(risultato) -> str:
    if isinstance(risultato, str):
        return estrai_playlist_id(risultato) or risultato.strip()
    if isinstance(risultato, dict):
        for chiave in ("playlistId", "id", "browseId"):
            val = str(risultato.get(chiave) or "").strip()
            if val:
                return val.removeprefix("VL")
    return ""


class MotoreUpload:
    """Esegue in background il caricamento gentile su YouTube tramite ytmusicapi."""

    def __init__(
        self,
        carica_fn: Callable[[str], dict],
        salva_fn: Callable[[dict], dict],
        auth_path_fn: Callable[[], Path],
        aggiorna_fn: Callable[[str, Callable[[dict], None]], dict] | None = None,
    ) -> None:
        self._carica = carica_fn
        self._salva = salva_fn
        self._auth_path_fn = auth_path_fn
        self._aggiorna_ext = aggiorna_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stato = {
            "attivo": False,
            "project_id": "",
            "playlist_id": "",
            "totale": 0,
            "completati": 0,
            "saltati": 0,
            "corrente": "",
            "errore": "",
            "log": [],
            "verifica": None,
        }

    def stato(self) -> dict:
        with self._lock:
            return {
                **self._stato,
                "log": list(self._stato["log"]),
            }

    def _aggiungi_log(self, msg: str) -> None:
        with self._lock:
            log = self._stato["log"]
            log.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
            if len(log) > 80:
                self._stato["log"] = log[-80:]

    def avvia(
        self,
        project_id: str,
        titolo: str = "",
        descrizione: str = "",
        privacy: str = "UNLISTED",
    ) -> dict:
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("Un caricamento è già in corso.")
            if not ytmusicapi_disponibile():
                raise RuntimeError("ytmusicapi non è disponibile.")
            auth_path = self._auth_path_fn()
            if not auth_path.exists():
                raise RuntimeError("Collega prima i cookie/header di YouTube Music.")

            privacy_clean = (privacy or "UNLISTED").strip().upper()
            if privacy_clean not in _PRIVACY_VALIDE:
                privacy_clean = "UNLISTED"

            self._stop_event.clear()
            self._stato = {
                "attivo": True,
                "project_id": project_id,
                "playlist_id": "",
                "totale": 0,
                "completati": 0,
                "saltati": 0,
                "corrente": "Preparazione…",
                "errore": "",
                "log": [],
                "verifica": None,
            }
            self._thread = threading.Thread(
                target=self._worker,
                args=(project_id, titolo.strip(), descrizione.strip(), privacy_clean),
                daemon=True,
            )
            self._thread.start()
        return self.stato()

    def ferma(self) -> None:
        self._stop_event.set()

    def _aggiorna_progetto(self, project_id: str, fn: Callable[[dict], None]) -> dict:
        if self._aggiorna_ext is not None:
            return self._aggiorna_ext(project_id, fn)
        p = self._carica(project_id)
        if not p:
            raise RuntimeError("Progetto non trovato.")
        fn(p)
        return self._salva(p)

    def _worker(self, project_id: str, titolo: str, descrizione: str, privacy: str) -> None:
        try:
            import ytmusicapi

            auth_path = self._auth_path_fn()
            yt = ytmusicapi.YTMusic(str(auth_path))
            proj = self._carica(project_id)

            approvati_ids: list[str] = []
            seen: set[str] = set()
            for b in proj.get("brani") or []:
                if b.get("stato") != "approvato":
                    continue
                vid = _video_scelto_id(b)
                if vid and vid not in seen:
                    seen.add(vid)
                    approvati_ids.append(vid)

            if not approvati_ids:
                raise RuntimeError("Nessun brano approvato da caricare.")

            pid = estrai_playlist_id(proj.get("playlist_youtube_id") or "")
            esistenti: set[str] = set()

            if pid:
                with self._lock:
                    self._stato["playlist_id"] = pid
                    self._stato["corrente"] = "Rileggo la playlist esistente…"
                self._aggiungi_log(f"Rileggo la playlist {pid} prima di aggiungere…")
                try:
                    attuale = _leggi_con_ytmusicapi(pid, auth_path)
                except Exception:
                    attuale = leggi_playlist_youtube(pid, auth_path)
                esistenti = {t["id"] for t in attuale.get("tracks") or [] if t.get("id")}
                self._aggiungi_log(f"Trovati già {len(esistenti)} video nella playlist.")
            else:
                nome_pl = titolo or proj.get("nome") or "PlaylistStudio"
                with self._lock:
                    self._stato["corrente"] = f"Creo playlist '{nome_pl}' ({privacy})…"
                self._aggiungi_log(f"Creo nuova playlist '{nome_pl}' ({privacy})…")
                res = yt.create_playlist(
                    title=nome_pl,
                    description=descrizione,
                    privacy_status=privacy,
                )
                pid = _estrai_nuovo_playlist_id(res)
                if not pid:
                    raise RuntimeError(f"YouTube non ha restituito l'ID playlist: {res}")

                def _salva_nuova_pl(p: dict) -> None:
                    p["playlist_youtube_id"] = pid
                    p["playlist_youtube_url"] = f"https://www.youtube.com/playlist?list={pid}"

                self._aggiorna_progetto(project_id, _salva_nuova_pl)
                with self._lock:
                    self._stato["playlist_id"] = pid
                self._aggiungi_log(f"Creata playlist {pid}.")

            da_aggiungere = [vid for vid in approvati_ids if vid not in esistenti]
            saltati = len(approvati_ids) - len(da_aggiungere)

            with self._lock:
                self._stato["totale"] = len(da_aggiungere)
                self._stato["saltati"] = saltati

            if saltati:
                self._aggiungi_log(f"Saltati {saltati} video già presenti in playlist.")

            if not da_aggiungere:
                self._aggiungi_log("Tutti i video approvati sono già presenti in playlist.")
            else:
                blocchi = [
                    da_aggiungere[i : i + BATCH_UPLOAD]
                    for i in range(0, len(da_aggiungere), BATCH_UPLOAD)
                ]
                tot_blocchi = len(blocchi)
                for idx, chunk in enumerate(blocchi, start=1):
                    if self._stop_event.is_set():
                        self._aggiungi_log("Caricamento interrotto dall'utente.")
                        break
                    with self._lock:
                        self._stato["corrente"] = (
                            f"Invio blocco {idx}/{tot_blocchi} ({len(chunk)} video)…"
                        )
                    ris = yt.add_playlist_items(pid, videoIds=chunk, duplicates=False)
                    if isinstance(ris, dict) and str(ris.get("status", "")).upper() == "STATUS_FAILED":
                        raise RuntimeError(f"YouTube ha rifiutato il blocco {idx}: {ris}")
                    with self._lock:
                        self._stato["completati"] += len(chunk)
                    self._aggiungi_log(f"Blocco {idx}/{tot_blocchi}: aggiunti {len(chunk)} video.")
                    if idx < tot_blocchi and self._stop_event.wait(PAUSA_BATCH_SEC):
                        self._aggiungi_log("Caricamento interrotto dall'utente.")
                        break

            # Verifica finale automatica
            if not self._stop_event.is_set():
                with self._lock:
                    self._stato["corrente"] = "Verifica finale della playlist…"
                try:
                    yt_data = _leggi_con_ytmusicapi(pid, auth_path)
                except Exception:
                    yt_data = leggi_playlist_youtube(pid, auth_path)
                verifica_box: dict = {}

                def _salva_verifica(p: dict) -> None:
                    v = confronta_playlist(p, yt_data)
                    verifica_box["v"] = v
                    p["ultima_verifica"] = {
                        "verificato_il": v["verificato_il"],
                        "presenti_count": v["presenti_count"],
                        "mancanti_count": v["mancanti_count"],
                        "doppioni_count": v["doppioni_count"],
                        "allineata": v["allineata"],
                    }

                self._aggiorna_progetto(project_id, _salva_verifica)
                verifica = verifica_box["v"]
                with self._lock:
                    self._stato["verifica"] = verifica
                self._aggiungi_log(
                    f"Verifica completata: {verifica['presenti_count']}/{verifica['approvati_tot']} presenti, "
                    f"{verifica['mancanti_count']} mancanti, {verifica['doppioni_count']} doppioni."
                )
        except Exception as exc:
            with self._lock:
                self._stato["errore"] = str(exc)
            self._aggiungi_log(f"Errore: {exc}")
        finally:
            with self._lock:
                self._stato["attivo"] = False
                self._stato["corrente"] = ""
