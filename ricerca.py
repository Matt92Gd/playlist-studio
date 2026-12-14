"""Ricerca sequenziale su YouTube con yt-dlp, punteggio e controllo 3 fotogrammi Pillow."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageStat

from lista import normalizza_testo

NASCOSTO = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PAROLE_SCARTO = (
    "lyrics", "lyric", "testo", "karaoke", "cover", "sped up", "slowed",
    "nightcore", "reaction", "instrumental", "base musicale", "8d audio",
)
_PAROLE_AUDIO = ("official audio", "solo audio", "audio")
_PAROLE_CLIP = (
    "official video", "official music video", "videoclip ufficiale",
    "videoclip", "video ufficiale",
)
_PREFISSI_MOTIVI_NEGATIVI = (
    "Short",
    "Troppo corto",
    "Troppo lungo",
    "Parola da evitare",
    "Titolo poco coerente",
    "Canale - Topic (solo audio)",
    "Versione solo audio",
    "Versione ",
    "Videoclip (può avere intro parlati)",
)
_ID_PATTERNS = (
    re.compile(r"^[A-Za-z0-9_-]{11}$"),
    re.compile(r"[?&]v=([A-Za-z0-9_-]{11})"),
    re.compile(r"youtu\.be/([A-Za-z0-9_-]{11})"),
    re.compile(r"youtube\.com/(?:shorts|embed|live)/([A-Za-z0-9_-]{11})"),
)


def cerca_ytdlp() -> str | None:
    """Trova yt-dlp nel PC (PATH o WinGet)."""
    candidati = [
        shutil.which("yt-dlp"),
        shutil.which("yt-dlp.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\yt-dlp.exe"),
        r"C:\yt-dlp\yt-dlp.exe",
    ]
    for p in candidati:
        if p and os.path.exists(p):
            return p
    return None


def estrai_video_id(testo: str) -> str | None:
    s = (testo or "").strip()
    if not s:
        return None
    for pat in _ID_PATTERNS:
        m = pat.search(s)
        if m:
            return m.group(1) if m.groups() else m.group(0)
    return None


def _contiene_termine_intero(termine: str, testo: str) -> bool:
    if not termine or not testo:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(termine)}(?!\w)", testo, re.I))


def punteggio_candidato(
    artista: str,
    titolo: str,
    entry: dict,
    modalita: str = "video",
) -> tuple[int, list[str]]:
    """Valuta quanto un risultato yt-dlp assomiglia al videoclip o all'audio ufficiale cercato."""
    v_titolo = str(entry.get("title") or "")
    canale = str(entry.get("channel") or entry.get("uploader") or "")
    url = str(entry.get("url") or entry.get("webpage_url") or "")
    durata = float(entry.get("duration") or 0)

    t_low = v_titolo.lower()
    c_low = canale.lower()
    tit_low = (titolo or "").lower()
    art_low = (artista or "").lower()
    punti = 0
    motivi = []

    def _parola_trovata_estranea(termine: str) -> bool:
        return (
            _contiene_termine_intero(termine, t_low)
            and not _contiene_termine_intero(termine, tit_low)
            and not _contiene_termine_intero(termine, art_low)
        )

    if "/shorts/" in url.lower():
        punti -= 90
        motivi.append("Short")
    if durata:
        if durata < 60:
            punti -= 90
            motivi.append(f"Troppo corto ({int(durata)}s)")
        elif durata > 600:
            punti -= 60
            motivi.append(f"Troppo lungo ({int(durata // 60)} min)")
        elif 120 <= durata <= 420:
            punti += 15

    solo_audio = str(modalita or "").lower() == "audio"
    ha_clip = any(_contiene_termine_intero(p, t_low) for p in _PAROLE_CLIP)
    ha_audio_uff = (
        any(_contiene_termine_intero(p, t_low) for p in ("official audio", "solo audio"))
        or "provided to youtube" in str(entry.get("description") or "").lower()
    )

    if solo_audio:
        if c_low.endswith("- topic"):
            punti += 75
            motivi.append("Canale - Topic (master studio)")
        elif ha_audio_uff or _parola_trovata_estranea("audio"):
            punti += 40
            motivi.append("Audio ufficiale")

        scarto_trovato = [p for p in _PAROLE_SCARTO if _parola_trovata_estranea(p)]
        if scarto_trovato:
            punti -= 65
            motivi.append(f"Parola da evitare: {scarto_trovato[0]}")

        extra_pen = [
            p for p in ("live", "concert", "concerto", "remix", "acoustic", "acustica")
            if _parola_trovata_estranea(p)
        ]
        if extra_pen:
            punti -= 35
            motivi.append(f"Versione {extra_pen[0]}")

        if ha_clip:
            punti -= 15
            motivi.append("Videoclip (può avere intro parlati)")
    else:
        if c_low.endswith("- topic"):
            punti -= 80
            motivi.append("Canale - Topic (solo audio)")

        scarto_trovato = [p for p in _PAROLE_SCARTO if _parola_trovata_estranea(p)]
        if scarto_trovato:
            punti -= 55
            motivi.append(f"Parola da evitare: {scarto_trovato[0]}")

        if ha_clip:
            punti += 35
            motivi.append("Titolo videoclip")
        elif any(_parola_trovata_estranea(p) for p in _PAROLE_AUDIO):
            punti -= 50
            motivi.append("Versione solo audio")

    art_norm = normalizza_testo(artista, togli_feat=True)
    can_norm = normalizza_testo(canale)
    if "vevo" in c_low or (art_norm and art_norm in can_norm):
        punti += 20 if solo_audio else 30
        motivi.append("Canale ufficiale/artista")

    tit_norm = normalizza_testo(titolo, togli_feat=True)
    v_norm = normalizza_testo(v_titolo)
    if art_norm and all(_contiene_termine_intero(w, v_norm) for w in art_norm.split()[:2]):
        punti += 10
    if tit_norm and all(_contiene_termine_intero(w, v_norm) for w in tit_norm.split()[:3]):
        punti += 15
    elif tit_norm and not _contiene_termine_intero(tit_norm, v_norm):
        punti -= 25
        motivi.append("Titolo poco coerente")

    return punti, motivi


def motivi_negativi_candidato(cand: dict, modalita: str = "video") -> list[str]:
    """Estrae i motivi negativi di un candidato per bloccare l'approvazione automatica."""
    negativi: list[str] = []
    for m in cand.get("motivi") or []:
        ms = str(m or "")
        if any(ms.startswith(pref) for pref in _PREFISSI_MOTIVI_NEGATIVI):
            if ms not in negativi:
                negativi.append(ms)
    durata = float(cand.get("durata") or 0)
    if 0 < durata < 60 and not any(x.startswith("Troppo corto") for x in negativi):
        negativi.append(f"Troppo corto ({int(durata)}s)")
    elif durata > 600 and not any(x.startswith("Troppo lungo") for x in negativi):
        negativi.append(f"Troppo lungo ({int(durata // 60)} min)")
    return negativi


def approvabile_in_blocco(cand: dict, modalita: str = "video") -> tuple[bool, list[str]]:
    """Decide se un candidato può essere approvato da 'Approva tutti': movimento, punteggio alto e zero motivi negativi."""
    neg = motivi_negativi_candidato(cand, modalita=modalita)
    classe = cand.get("classe") or ""
    punteggio = cand.get("punteggio")
    punti = float(punteggio) if punteggio is not None else -999.0
    if str(modalita or "").lower() == "audio":
        ok = classe == "audio_ok" and punti >= 40 and not neg
    else:
        ok = classe == "video" and punti >= 30 and not neg
    return ok, neg


def calcola_movimento_immagini(percorsi: list[Path]) -> float | None:
    """Media minima delle differenze tra i 3 fotogrammi portati a 60x45 in bianco e nero."""
    imgs = []
    for p in percorsi:
        try:
            with Image.open(p) as im:
                imgs.append(im.convert("L").resize((60, 45), Image.Resampling.BILINEAR))
        except Exception:
            return None
    if len(imgs) < 2:
        return None
    diffs = []
    for i in range(len(imgs)):
        for j in range(i + 1, len(imgs)):
            diff = ImageChops.difference(imgs[i], imgs[j])
            diffs.append(ImageStat.Stat(diff).mean[0])
    return round(min(diffs), 2) if diffs else None


def classifica_movimento(valore: float | None) -> str:
    if valore is None:
        return "sconosciuto"
    if valore < 1.5:
        return "fermo"
    if valore <= 6.0:
        return "dubbio"
    return "video"


def analizza_fotogrammi(video_id: str, frame_dir: Path) -> dict:
    """Scarica 1.jpg, 2.jpg, 3.jpg nella cache e calcola il valore di movimento."""
    if not re.fullmatch(r"[\w-]{11}", video_id or ""):
        return {"movimento": None, "classe": "sconosciuto", "frame_ok": False}
    cart = frame_dir / video_id
    cart.mkdir(parents=True, exist_ok=True)
    percorsi = []
    for n in ("1", "2", "3"):
        dest = cart / f"{n}.jpg"
        if not dest.is_file() or dest.stat().st_size == 0:
            url = f"https://i.ytimg.com/vi/{video_id}/{n}.jpg"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "PlaylistStudio/0.1"})
                with urllib.request.urlopen(req, timeout=12) as resp:
                    dest.write_bytes(resp.read())
            except (urllib.error.URLError, TimeoutError, OSError):
                pass
        if dest.is_file() and dest.stat().st_size > 0:
            percorsi.append(dest)
    movimento = calcola_movimento_immagini(percorsi) if len(percorsi) == 3 else None
    return {
        "movimento": movimento,
        "classe": classifica_movimento(movimento),
        "frame_ok": len(percorsi) == 3,
    }


def _normalizza_candidato(
    artista: str,
    titolo: str,
    entry: dict,
    modalita: str = "video",
) -> dict | None:
    vid = estrai_video_id(str(entry.get("id") or entry.get("url") or ""))
    if not vid:
        return None
    punti, motivi = punteggio_candidato(artista, titolo, entry, modalita=modalita)
    return {
        "id": vid,
        "titolo": str(entry.get("title") or vid),
        "canale": str(entry.get("channel") or entry.get("uploader") or ""),
        "durata": int(entry.get("duration") or 0),
        "url": f"https://www.youtube.com/watch?v={vid}",
        "punteggio": punti,
        "motivi": motivi,
        "movimento": None,
        "classe": "non_controllato",
        "frame_ok": False,
    }


def cerca_su_youtube(
    artista: str,
    titolo: str,
    frame_dir: Path,
    ytdlp: str | None = None,
    modalita: str = "video",
) -> list[dict]:
    """Cerca con yt-dlp 6 candidati, ordina per punteggio e controlla i 3 fotogrammi."""
    exe = ytdlp or cerca_ytdlp()
    if not exe:
        raise RuntimeError("yt-dlp non trovato sul PC. Installalo o verifica che Scarica da YouTube sia presente.")
    solo_audio = str(modalita or "").lower() == "audio"
    suffisso_q = "official audio" if solo_audio else "official video"
    query = f"ytsearch6:{artista} {titolo} {suffisso_q}"
    cmd = [exe, "--ignore-config", "--encoding", "utf-8", "--flat-playlist", "-J", query]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=45,
        creationflags=NASCOSTO,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        err = (proc.stderr or "").strip().splitlines()
        msg = err[-1] if err else "ricerca YouTube non riuscita"
        raise RuntimeError(re.sub(r"^ERROR:\s*", "", msg)[:180])

    dati = json.loads(proc.stdout)
    candidati = []
    visti = set()
    for e in dati.get("entries") or []:
        if not isinstance(e, dict):
            continue
        cand = _normalizza_candidato(artista, titolo, e, modalita=modalita)
        if cand and cand["id"] not in visti:
            visti.add(cand["id"])
            candidati.append(cand)

    candidati.sort(key=lambda c: c["punteggio"], reverse=True)
    if not candidati:
        return []

    candidati[0].update(analizza_fotogrammi(candidati[0]["id"], frame_dir))
    if solo_audio:
        candidati[0]["classe"] = "audio_ok" if candidati[0]["punteggio"] >= 20 else "dubbio"
        return candidati

    # Modalità videoclip: se #1 e' fermo o dubbio prova automaticamente #2 e #3
    if candidati[0]["classe"] in ("fermo", "dubbio", "sconosciuto"):
        migliore_idx = 0
        for idx in range(1, min(3, len(candidati))):
            candidati[idx].update(analizza_fotogrammi(candidati[idx]["id"], frame_dir))
            if (
                candidati[idx]["classe"] == "video"
                and candidati[idx]["punteggio"] >= 0
                and candidati[migliore_idx]["classe"] != "video"
            ):
                migliore_idx = idx
        if migliore_idx != 0:
            scelto = candidati.pop(migliore_idx)
            candidati.insert(0, scelto)

    return candidati


def info_video_manuale(video_id: str, frame_dir: Path, ytdlp: str | None = None) -> dict:
    """Recupera titolo/canale/durata di un singolo video manuale e analizza i 3 fotogrammi."""
    exe = ytdlp or cerca_ytdlp()
    titolo, canale, durata = video_id, "", 0
    if exe:
        cmd = [
            exe, "--ignore-config", "--encoding", "utf-8", "--no-playlist", "-J",
            f"https://www.youtube.com/watch?v={video_id}",
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL, timeout=30, creationflags=NASCOSTO,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                d = json.loads(proc.stdout)
                titolo = str(d.get("title") or video_id)
                canale = str(d.get("channel") or d.get("uploader") or "")
                durata = int(d.get("duration") or 0)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass

    analisi = analizza_fotogrammi(video_id, frame_dir)
    return {
        "id": video_id,
        "titolo": titolo,
        "canale": canale,
        "durata": durata,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "punteggio": 100,
        "motivi": ["Scelto a mano"],
        **analisi,
    }


class MotoreRicerca:
    """Esegue la ricerca sequenziale in sottofondo salvando dopo ogni brano."""

    PAUSA_SECONDI = 1.5

    def __init__(
        self,
        carica_fn: Callable[[str], dict | None],
        salva_fn: Callable[[dict], dict],
        frame_dir_fn: Callable[[], Path],
        aggiorna_fn: Callable[[str, Callable[[dict], None]], dict] | None = None,
    ):
        self._carica = carica_fn
        self._salva = salva_fn
        self._frame_dir = frame_dir_fn
        self._aggiorna_ext = aggiorna_fn
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.attivo = False
        self.project_id = ""
        self.corrente = ""
        self.fatti = 0
        self.totale = 0
        self.log: list[str] = []

    def _aggiorna_progetto(self, project_id: str, fn: Callable[[dict], None]) -> dict:
        if self._aggiorna_ext is not None:
            return self._aggiorna_ext(project_id, fn)
        p = self._carica(project_id)
        if not p:
            raise RuntimeError("Progetto non trovato.")
        fn(p)
        return self._salva(p)

    def _aggiungi_log(self, riga: str) -> None:
        with self._lock:
            self.log.append(f"[{time.strftime('%H:%M:%S')}] {riga}")
            if len(self.log) > 200:
                self.log = self.log[-200:]

    def avvia(self, project_id: str, solo_errori: bool = False) -> bool:
        with self._lock:
            if self.attivo:
                return False
            self.attivo = True
            self.project_id = project_id
            self.corrente = "Preparo la ricerca…"
            self.fatti = 0
            self.totale = 0
            self.log = []
            self._stop.clear()
        self._thread = threading.Thread(target=self._esegui, args=(project_id, solo_errori), daemon=True)
        self._thread.start()
        return True

    def ferma(self) -> None:
        self._stop.set()
        self._aggiungi_log("Richiesta di arresto: finisco la canzone in corso e salvo…")

    def stato(self) -> dict:
        with self._lock:
            return {
                "attivo": self.attivo,
                "project_id": self.project_id,
                "corrente": self.corrente,
                "fatti": self.fatti,
                "totale": self.totale,
                "log": list(self.log[-40:]),
            }

    def _esegui(self, project_id: str, solo_errori: bool) -> None:
        try:
            proj = self._carica(project_id)
            if not proj:
                return
            modalita = proj.get("modalita") or "video"
            stati_target = ("errore",) if solo_errori else ("da_cercare", "errore")
            da_fare = [
                {
                    "id": b.get("id"),
                    "artista": b.get("artista", ""),
                    "titolo": b.get("titolo", ""),
                }
                for b in proj.get("brani") or []
                if b.get("stato") in stati_target
            ]
            with self._lock:
                self.totale = len(da_fare)
            self._aggiungi_log(f"Avvio ricerca ({'Solo Musica' if modalita == 'audio' else 'Videoclip'}) su {len(da_fare)} brani…")
            exe = cerca_ytdlp()
            fdir = self._frame_dir()

            for idx, item in enumerate(da_fare):
                if self._stop.is_set():
                    break
                bid = item["id"]
                etichetta = f"{item['artista']} - {item['titolo']}"

                # Verifica stato attuale su disco prima di interrogare la rete
                proj_attuale = self._carica(project_id)
                if not proj_attuale:
                    break
                modalita = proj_attuale.get("modalita") or modalita
                brano_att = next((b for b in proj_attuale.get("brani") or [] if b.get("id") == bid), None)
                if not brano_att or brano_att.get("stato") in ("approvato", "scartato"):
                    self._aggiungi_log(f"SALTATO {etichetta} (modificato dall'utente)")
                    with self._lock:
                        self.fatti = idx + 1
                    continue

                with self._lock:
                    self.corrente = etichetta

                nuovi_cands: list[dict] | None = None
                nuovo_stato = "errore"
                nuovo_errore = ""
                log_msg = ""

                try:
                    cands = cerca_su_youtube(item["artista"], item["titolo"], fdir, ytdlp=exe, modalita=modalita)
                    if cands:
                        nuovi_cands = cands
                        nuovo_stato = "da_rivedere"
                        c0 = cands[0]
                        log_msg = f"OK {etichetta} -> {c0['classe']} (mov. {c0['movimento']})"
                    else:
                        nuovo_stato = "errore"
                        nuovo_errore = "Nessun risultato trovato su YouTube"
                        log_msg = f"NESSUNO {etichetta}"
                except Exception as exc:
                    nuovo_stato = "errore"
                    nuovo_errore = str(exc)[:180]
                    log_msg = f"ERRORE {etichetta}: {nuovo_errore}"

                saltato_nel_frattempo = {"v": False}

                def _applica_singolo(proj_fresco: dict) -> None:
                    b_fresco = next((b for b in proj_fresco.get("brani") or [] if b.get("id") == bid), None)
                    if not b_fresco or b_fresco.get("stato") in ("approvato", "scartato"):
                        saltato_nel_frattempo["v"] = True
                        return
                    if nuovi_cands is not None:
                        b_fresco["candidati"] = nuovi_cands
                        b_fresco["scelto"] = 0
                        b_fresco["stato"] = "da_rivedere"
                        b_fresco["errore"] = ""
                    else:
                        b_fresco["stato"] = nuovo_stato
                        b_fresco["errore"] = nuovo_errore

                try:
                    self._aggiorna_progetto(project_id, _applica_singolo)
                except Exception:
                    break

                if saltato_nel_frattempo["v"]:
                    self._aggiungi_log(f"SALTATO {etichetta} (aggiornato dall'utente durante la ricerca)")
                else:
                    self._aggiungi_log(log_msg)

                with self._lock:
                    self.fatti = idx + 1
                if idx + 1 < len(da_fare) and not self._stop.is_set():
                    self._stop.wait(self.PAUSA_SECONDI)
            self._aggiungi_log("Ricerca terminata." if not self._stop.is_set() else "Ricerca fermata e salvata.")
        finally:
            with self._lock:
                self.attivo = False
                self.corrente = ""
