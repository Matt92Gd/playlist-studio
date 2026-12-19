"""PlaylistStudio - server locale sicuro e finestra web per preparare playlist videoclip e file ErsatzTV."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from archivio import (
    carica_progetto,
    crea_progetto,
    data_dir,
    elenca_progetti,
    elimina_progetto,
    frame_dir,
    ha_auth_ytmusic,
    ha_chiave_gemini,
    leggi_chiave_gemini,
    leggi_preferenze,
    progetti_dir,
    read_json,
    rimuovi_auth_ytmusic,
    rimuovi_chiave_gemini,
    salva_chiave_gemini,
    salva_preferenze,
    salva_progetto,
    write_json,
    ytmusic_auth_file,
)
from ersatztv import (
    annulla_ultima_rinomina,
    applica_piano_ersatztv,
    cerca_ffprobe,
    prepara_piano_ersatztv,
    scegli_cartella_windows,
)
from lista import genera_lista_gemini, genera_prompt_ia, parse_righe
from ricerca import (
    NASCOSTO,
    MotoreRicerca,
    analizza_fotogrammi,
    approvabile_in_blocco,
    cerca_ytdlp,
    estrai_video_id,
    info_video_manuale,
)
from strumenti import (
    MotoreDottore,
    crea_backup_json,
    crea_progetto_riparazione,
    esporta_csv,
    esporta_report_mancanti,
    genera_da_artisti,
    importa_playlist_da_url,
    mescola_intelligente_brani,
    parse_file_playlist,
    ripristina_backup_json,
    unisci_progetti,
)
from youtube_sync import (
    MotoreUpload,
    confronta_playlist,
    estrai_playlist_id,
    leggi_playlist_youtube,
    risolvi_url_ytmusic,
    salva_auth_ytmusic,
    url_youtube_sicuro,
    ytmusicapi_disponibile,
)

VERSION = "1.2.4"
APP_NAME = "PlaylistStudio"
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UI_DIR = RESOURCE_DIR / "ui"


class ErroreUtente(Exception):
    """Errore leggibile da mostrare direttamente nella finestra."""


class Core:
    """Logica dell'app condivisa dalle API HTTP."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ping_lock = threading.Lock()
        self.last_seen = time.monotonic()
        self.client_connected = False
        self.motore = MotoreRicerca(
            carica_progetto,
            salva_progetto,
            frame_dir,
            aggiorna_fn=self._aggiorna_progetto,
        )
        self.uploader = MotoreUpload(
            carica_progetto,
            salva_progetto,
            ytmusic_auth_file,
            aggiorna_fn=self._aggiorna_progetto,
        )
        self.dottore = MotoreDottore(ytmusic_auth_file, frame_dir)

    def touch(self) -> None:
        with self._ping_lock:
            self.last_seen = time.monotonic()
            self.client_connected = True

    def api_ping(self, _) -> dict:
        self.touch()
        return {"ok": True}

    def _carica_o_errore(self, pid: str) -> dict:
        proj = carica_progetto(pid)
        if not proj:
            raise ErroreUtente("Progetto non trovato.")
        return proj

    def _aggiorna_progetto(self, pid: str, fn) -> dict:
        with self._lock:
            proj = self._carica_o_errore(pid)
            fn(proj)
            return salva_progetto(proj)

    def api_init(self, _) -> dict:
        return {
            "version": VERSION,
            "ytdlp_ok": bool(cerca_ytdlp()),
            "has_gemini_key": ha_chiave_gemini(),
            "ytmusicapi_ok": ytmusicapi_disponibile(),
            "has_ytmusic_auth": ha_auth_ytmusic(),
            "ffprobe_ok": bool(cerca_ffprobe()),
            "ha_undo_ersatztv": (data_dir() / "undo_ersatztv.json").is_file(),
            "preferenze": leggi_preferenze(),
            "data_dir": str(data_dir()),
            "progetti": elenca_progetti(),
            "ricerca": self.motore.stato(),
            "upload": self.uploader.stato(),
            "dottore": self.dottore.stato(),
        }

    def api_progetto_crea(self, q: dict) -> dict:
        proj = crea_progetto(
            q.get("nome", ""),
            q.get("tema", ""),
            modalita=str(q.get("modalita") or "video"),
        )
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_progetto_modalita(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        mod = "audio" if str(q.get("modalita") or "").lower() == "audio" else "video"

        def _applica(proj: dict) -> None:
            proj["modalita"] = mod

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_progetto_apri(self, q: dict) -> dict:
        proj = self._carica_o_errore(q.get("id", ""))
        return {"progetto": proj}

    def api_progetto_elimina(self, q: dict) -> dict:
        pid = q.get("id", "")
        st = self.motore.stato()
        if st["attivo"] and st["project_id"] == pid:
            raise ErroreUtente("Ferma prima la ricerca in corso su questa playlist.")
        elimina_progetto(pid)
        return {"progetti": elenca_progetti()}

    def api_prompt_ia(self, q: dict) -> dict:
        prompt = genera_prompt_ia(q.get("tema", ""), int(q.get("numero") or 50))
        return {"prompt": prompt}

    def api_gemini_chiave(self, q: dict) -> dict:
        if q.get("rimuovi"):
            rimuovi_chiave_gemini()
        else:
            salva_chiave_gemini(q.get("chiave", ""))
        return {"has_gemini_key": ha_chiave_gemini()}

    def api_gemini_genera(self, q: dict) -> dict:
        chiave = leggi_chiave_gemini()
        if not chiave:
            raise ErroreUtente("Salva prima la tua chiave API gratuita di Gemini nel riquadro impostazioni.")
        testo = genera_lista_gemini(chiave, q.get("tema", ""), int(q.get("numero") or 50))
        return {"testo": testo}

    def api_lista_anteprima(self, q: dict) -> dict:
        esistenti = []
        if q.get("project_id"):
            proj = self._carica_o_errore(q["project_id"])
            esistenti = [b.get("chiave", "") for b in proj.get("brani") or []]
        return parse_righe(q.get("testo", ""), esistenti=esistenti)

    def api_lista_importa(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        testo = q.get("testo", "")
        esito = {}

        def _applica(proj: dict) -> None:
            esistenti = [b.get("chiave", "") for b in proj.get("brani") or []]
            parsed = parse_righe(testo, esistenti=esistenti)
            seq = int(proj.get("next_seq") or (len(proj.get("brani") or []) + 1))
            for b in parsed["brani"]:
                proj["brani"].append({
                    "id": f"b{seq}",
                    "artista": b["artista"],
                    "titolo": b["titolo"],
                    "anno": b["anno"],
                    "chiave": b["chiave"],
                    "stato": "da_cercare",
                    "scelto": None,
                    "candidati": [],
                    "errore": "",
                    "manuale": False,
                })
                seq += 1
            proj["next_seq"] = seq
            if q.get("tema") and not proj.get("tema"):
                proj["tema"] = str(q["tema"]).strip()
            esito["aggiunti"] = len(parsed["brani"])
            esito["doppioni"] = len(parsed["doppioni"])
            esito["scartate"] = len(parsed["scartate"])

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti(), **esito}

    def api_ricerca_avvia(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        self._carica_o_errore(pid)
        avviata = self.motore.avvia(pid, solo_errori=bool(q.get("solo_errori")))
        if not avviata:
            raise ErroreUtente("C'è già una ricerca in corso. Fermala prima di avviarne un'altra.")
        return {"ricerca": self.motore.stato()}

    def api_ricerca_ferma(self, _) -> dict:
        self.motore.ferma()
        return {"ricerca": self.motore.stato()}

    def api_ricerca_stato(self, q: dict) -> dict:
        st = self.motore.stato()
        proj = carica_progetto(q["project_id"]) if q.get("project_id") else None
        return {"ricerca": st, "progetto": proj}

    def api_brano_aggiorna(self, q: dict) -> dict:
        pid, bid = q.get("project_id", ""), q.get("brano_id", "")

        def _applica(proj: dict) -> None:
            for b in proj.get("brani") or []:
                if b["id"] != bid:
                    continue
                if "scelto" in q and q["scelto"] is not None:
                    idx = int(q["scelto"])
                    if 0 <= idx < len(b.get("candidati") or []):
                        b["scelto"] = idx
                if q.get("stato") in ("da_cercare", "da_rivedere", "approvato", "scartato"):
                    b["stato"] = q["stato"]
                    if q["stato"] == "da_cercare":
                        b["errore"] = ""
                return
            raise ErroreUtente("Brano non trovato.")

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_candidato_frame(self, q: dict) -> dict:
        pid, bid, idx = q.get("project_id", ""), q.get("brano_id", ""), int(q.get("indice", 0))
        proj = self._carica_o_errore(pid)
        brano = next((b for b in proj.get("brani") or [] if b["id"] == bid), None)
        if not brano or not (0 <= idx < len(brano.get("candidati") or [])):
            raise ErroreUtente("Candidato non trovato.")
        cand = brano["candidati"][idx]
        if cand.get("classe") in (None, "non_controllato") or not cand.get("frame_ok"):
            analisi = analizza_fotogrammi(cand["id"], frame_dir())

            def _salva_cand(p: dict) -> None:
                for b in p.get("brani") or []:
                    if b["id"] == bid and 0 <= idx < len(b.get("candidati") or []):
                        b["candidati"][idx].update(analisi)
                        break

            proj = self._aggiorna_progetto(pid, _salva_cand)
        return {"progetto": proj}

    def api_brano_manuale(self, q: dict) -> dict:
        pid, bid = q.get("project_id", ""), q.get("brano_id", "")
        vid = estrai_video_id(q.get("url_o_id", ""))
        if not vid:
            raise ErroreUtente("Incolla un link YouTube valido oppure un ID di 11 caratteri.")
        cand = info_video_manuale(vid, frame_dir())

        def _applica(proj: dict) -> None:
            for b in proj.get("brani") or []:
                if b["id"] == bid:
                    cands = [c for c in b.get("candidati") or [] if c["id"] != vid]
                    cands.insert(0, cand)
                    b["candidati"] = cands
                    b["scelto"] = 0
                    b["stato"] = "approvato" if q.get("approva") else "da_rivedere"
                    b["errore"] = ""
                    b["manuale"] = True
                    return
            raise ErroreUtente("Brano non trovato.")

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_approva_probabili(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        approvati = {"n": 0}

        def _applica(proj: dict) -> None:
            modalita = proj.get("modalita") or "video"
            for b in proj.get("brani") or []:
                if b.get("stato") != "da_rivedere":
                    continue
                idx = b.get("scelto")
                cands = b.get("candidati") or []
                if idx is not None and 0 <= idx < len(cands):
                    ok, _ = approvabile_in_blocco(cands[idx], modalita=modalita)
                    if ok:
                        b["stato"] = "approvato"
                        approvati["n"] += 1

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti(), "approvati_ora": approvati["n"]}

    def api_blocco_salvato(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        blocco = str(q.get("blocco", ""))
        fatto = bool(q.get("fatto", True))

        def _applica(proj: dict) -> None:
            salvati = set(proj.get("blocchi_salvati") or [])
            if fatto:
                salvati.add(blocco)
            else:
                salvati.discard(blocco)
            proj["blocchi_salvati"] = sorted(salvati)

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj}

    def _apri_url_esterna(self, url: str) -> None:
        if hasattr(os, "startfile"):
            os.startfile(url)
        else:
            webbrowser.open(url)

    def api_apri_url(self, q: dict) -> dict:
        try:
            url = url_youtube_sicuro(q.get("url", ""))
        except ValueError as exc:
            raise ErroreUtente(str(exc)) from exc
        self._apri_url_esterna(url)
        return {"aperto": url}

    def api_apri_blocco_ytmusic(self, q: dict) -> dict:
        try:
            url = url_youtube_sicuro(risolvi_url_ytmusic(q.get("ids") or ""))
        except ValueError as exc:
            raise ErroreUtente(str(exc)) from exc
        self._apri_url_esterna(url)
        return {
            "aperto": url,
            "diretto_ytmusic": url.startswith("https://music.youtube.com/"),
        }

    def api_yt_collega(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        raw = str(q.get("url_o_id") or "").strip()
        if raw:
            pl_id = estrai_playlist_id(raw)
            if not pl_id:
                raise ErroreUtente("Incolla un link playlist YouTube valido o un ID playlist (es. PL...).")
        else:
            pl_id = ""

        def _applica(proj: dict) -> None:
            proj["playlist_youtube_id"] = pl_id
            proj["playlist_youtube_url"] = (
                f"https://www.youtube.com/playlist?list={pl_id}" if pl_id else ""
            )
            if not pl_id:
                proj.pop("ultima_verifica", None)

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj}

    def api_yt_verifica(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        raw = str(q.get("url_o_id") or "").strip()
        proj = self._carica_o_errore(pid)

        if raw:
            pl_id = estrai_playlist_id(raw)
            if not pl_id:
                raise ErroreUtente("Link o ID playlist YouTube non valido.")
        else:
            pl_id = estrai_playlist_id(proj.get("playlist_youtube_id") or "")
            if not pl_id:
                raise ErroreUtente("Collega prima una playlist YouTube (link o ID).")

        try:
            yt_data = leggi_playlist_youtube(pl_id, ytmusic_auth_file())
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc

        verifica = confronta_playlist(proj, yt_data)

        def _applica(p: dict) -> None:
            p["playlist_youtube_id"] = pl_id
            p["playlist_youtube_url"] = f"https://www.youtube.com/playlist?list={pl_id}"
            p["ultima_verifica"] = {
                "verificato_il": verifica["verificato_il"],
                "presenti_count": verifica["presenti_count"],
                "mancanti_count": verifica["mancanti_count"],
                "doppioni_count": verifica["doppioni_count"],
                "allineata": verifica["allineata"],
            }

        proj_agg = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj_agg, "verifica": verifica}

    def api_yt_auth_salva(self, q: dict) -> dict:
        if q.get("rimuovi"):
            rimuovi_auth_ytmusic()
            return {"has_ytmusic_auth": False}
        try:
            salva_auth_ytmusic(ytmusic_auth_file(), str(q.get("headers_raw") or ""))
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        return {"has_ytmusic_auth": ha_auth_ytmusic()}

    def api_yt_carica_avvia(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        self._carica_o_errore(pid)
        try:
            st = self.uploader.avvia(
                pid,
                titolo=str(q.get("titolo") or ""),
                descrizione=str(q.get("descrizione") or ""),
                privacy=str(q.get("privacy") or "UNLISTED"),
            )
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        return {"upload": st}

    def api_yt_carica_ferma(self, _) -> dict:
        self.uploader.ferma()
        return {"upload": self.uploader.stato()}

    def api_yt_carica_stato(self, q: dict) -> dict:
        pid = str(q.get("project_id") or "").strip()
        st = self.uploader.stato()
        res = {"upload": st}
        if pid:
            proj = carica_progetto(pid)
            if proj:
                res["progetto"] = proj
        return res

    def api_importa_url(self, q: dict) -> dict:
        try:
            return importa_playlist_da_url(str(q.get("url") or ""), ytmusic_auth_file())
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc

    def api_parse_playlist_file(self, q: dict) -> dict:
        testo = parse_file_playlist(str(q.get("contenuto") or ""), str(q.get("nome") or ""))
        return {"testo": testo}

    def api_esporta_csv(self, q: dict) -> dict:
        proj = self._carica_o_errore(q.get("project_id", ""))
        nome = re.sub(r"[^a-zA-Z0-9_-]+", "_", proj.get("nome") or "playlist").strip("_") or "playlist"
        return {"filename": f"{nome}.csv", "contenuto": esporta_csv(proj)}

    def api_esporta_mancanti(self, q: dict) -> dict:
        proj = self._carica_o_errore(q.get("project_id", ""))
        nome = re.sub(r"[^a-zA-Z0-9_-]+", "_", proj.get("nome") or "playlist").strip("_") or "playlist"
        return {"filename": f"{nome}_mancanti.txt", "contenuto": esporta_report_mancanti(proj)}

    def api_backup_esporta(self, _) -> dict:
        dati = crea_backup_json(progetti_dir(), VERSION)
        return {
            "filename": f"PlaylistStudio_backup_{dati['esportato_il'][:10]}.json",
            "backup": dati,
        }

    def api_backup_ripristina(self, q: dict) -> dict:
        try:
            esito = ripristina_backup_json(q.get("backup") or {}, carica_progetto, salva_progetto)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        return {**esito, "progetti": elenca_progetti()}

    def api_progetti_unisci(self, q: dict) -> dict:
        pid_a = str(q.get("project_a") or "")
        pid_b = str(q.get("project_b") or "")
        if not pid_a or not pid_b or pid_a == pid_b:
            raise ErroreUtente("Scegli due playlist diverse da unire.")
        pa = self._carica_o_errore(pid_a)
        pb = self._carica_o_errore(pid_b)
        esito = unisci_progetti(pa, pb, str(q.get("nome") or ""), crea_progetto, salva_progetto)
        return {**esito, "progetti": elenca_progetti()}

    def api_dottore_avvia(self, q: dict) -> dict:
        raw = str(q.get("url_o_id") or "").strip()
        if not estrai_playlist_id(raw):
            raise ErroreUtente("Incolla un link playlist YouTube valido o un ID (es. PL...).")
        try:
            st = self.dottore.avvia(raw)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        return {"dottore": st}

    def api_dottore_ferma(self, _) -> dict:
        self.dottore.ferma()
        return {"dottore": self.dottore.stato()}

    def api_dottore_stato(self, _) -> dict:
        return {"dottore": self.dottore.stato()}

    def api_dottore_crea_progetto(self, q: dict) -> dict:
        ris = self.dottore.ultimo_risultato()
        if not ris:
            raise ErroreUtente("Esegui prima l'analisi del Dottore su una playlist.")
        proj = crea_progetto_riparazione(ris, str(q.get("nome") or ""), crea_progetto, salva_progetto)
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_ersatztv_sfoglia(self, _) -> dict:
        try:
            cartella = scegli_cartella_windows()
        except Exception as exc:
            raise ErroreUtente(f"Impossibile aprire il selettore cartella: {exc}") from exc
        return {"cartella": cartella}

    def api_ersatztv_anteprima(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        cartella = str(q.get("cartella") or "").strip()
        verifica_media = bool(q.get("verifica_media", True))
        proj = self._carica_o_errore(pid)
        try:
            piano = prepara_piano_ersatztv(proj, cartella, verifica_media=verifica_media)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc

        def _applica(p: dict) -> None:
            p["cartella_ersatztv"] = piano["cartella"]

        proj_agg = self._aggiorna_progetto(pid, _applica)
        return {
            "progetto": proj_agg,
            "piano": piano,
            "ha_undo_ersatztv": (data_dir() / "undo_ersatztv.json").is_file(),
        }

    def api_ersatztv_applica(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        cartella = str(q.get("cartella") or "").strip()
        proj = self._carica_o_errore(pid)
        undo_file = data_dir() / "undo_ersatztv.json"
        try:
            esito = applica_piano_ersatztv(
                proj,
                cartella,
                undo_file,
                esegui_rinomina=bool(q.get("esegui_rinomina", True)),
                crea_nfo=bool(q.get("crea_nfo", False)),
                sovrascrivi_nfo=bool(q.get("sovrascrivi_nfo", False)),
                salva_registro_csv=bool(q.get("salva_registro_csv", True)),
            )
            piano = prepara_piano_ersatztv(proj, esito["cartella"], verifica_media=False)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        return {
            "esito": esito,
            "piano": piano,
            "ha_undo_ersatztv": undo_file.is_file(),
        }

    def api_preferenze_salva(self, q: dict) -> dict:
        return {"preferenze": salva_preferenze(q or {})}

    def api_apri_cartella_dati(self, _) -> dict:
        cart = data_dir()
        cart.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(cart))
        return {"data_dir": str(cart)}

    def api_brani_mescola(self, q: dict) -> dict:
        pid = q.get("project_id", "")

        def _applica(proj: dict) -> None:
            proj["brani"] = mescola_intelligente_brani(proj.get("brani") or [])

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj}

    def api_genera_da_artisti(self, q: dict) -> dict:
        artisti = str(q.get("artisti") or "").strip()
        numero = int(q.get("numero") or 30)
        modalita = str(q.get("modalita") or "video")
        try:
            return genera_da_artisti(artisti, numero, modalita=modalita)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc

    def api_brano_rimuovi(self, q: dict) -> dict:
        pid = q.get("project_id", "")
        bid = str(q.get("brano_id") or "").strip()
        st = self.motore.stato()
        if st["attivo"] and st["project_id"] == pid:
            raise ErroreUtente("Ferma prima la ricerca in corso su questa playlist.")

        def _applica(proj: dict) -> None:
            prima = proj.get("brani") or []
            dopo = [b for b in prima if b.get("id") != bid]
            if len(dopo) == len(prima):
                raise ErroreUtente("Brano non trovato.")
            for idx, b in enumerate(dopo, start=1):
                b["seq"] = idx
            proj["brani"] = dopo

        proj = self._aggiorna_progetto(pid, _applica)
        return {"progetto": proj, "progetti": elenca_progetti()}

    def api_crea_collegamento_desktop(self, _) -> dict:
        if getattr(sys, "frozen", False):
            target_path = Path(sys.executable).resolve()
            workdir = target_path.parent
            icon_location = f"{target_path},0"
            win_style = "1"
        else:
            workdir = Path(__file__).resolve().parent
            target_path = workdir / "PlaylistStudio.bat"
            if not target_path.is_file():
                raise ErroreUtente("PlaylistStudio.bat non trovato.")
            icon_ico = (UI_DIR / "icon.ico").resolve()
            icon_location = str(icon_ico) if icon_ico.is_file() else ""
            win_style = "7"

        env = os.environ.copy()
        env["PS_TARGET_PATH"] = str(target_path)
        env["PS_WORKDIR"] = str(workdir)
        env["PS_ICON_PATH"] = icon_location
        env["PS_WINSTYLE"] = win_style
        ps_script = (
            "$desk = [Environment]::GetFolderPath('Desktop');"
            "$lnkPath = Join-Path $desk 'PlaylistStudio.lnk';"
            "$ws = New-Object -ComObject WScript.Shell;"
            "$sc = $ws.CreateShortcut($lnkPath);"
            "$sc.TargetPath = $env:PS_TARGET_PATH;"
            "$sc.WorkingDirectory = $env:PS_WORKDIR;"
            "if ($env:PS_ICON_PATH) { $sc.IconLocation = $env:PS_ICON_PATH };"
            "$sc.WindowStyle = [int]$env:PS_WINSTYLE;"
            "$sc.Description = 'Avvia PlaylistStudio';"
            "$sc.Save();"
            "Write-Output $lnkPath"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=15,
            creationflags=NASCOSTO,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            err = (proc.stderr or "Errore creazione collegamento").strip()
            raise ErroreUtente(err[:180])
        return {"percorso": proc.stdout.strip().splitlines()[-1]}

    def api_ersatztv_annulla(self, q: dict) -> dict:
        undo_file = data_dir() / "undo_ersatztv.json"
        try:
            esito = annulla_ultima_rinomina(undo_file)
        except Exception as exc:
            raise ErroreUtente(str(exc)) from exc
        pid = str(q.get("project_id") or "").strip()
        cartella = str(q.get("cartella") or "").strip()
        piano = None
        if pid and cartella:
            proj = carica_progetto(pid)
            if proj:
                try:
                    piano = prepara_piano_ersatztv(proj, cartella, verifica_media=False)
                except Exception:
                    piano = None
        return {
            "esito": esito,
            "piano": piano,
            "ha_undo_ersatztv": undo_file.is_file(),
        }


def make_handler(core: Core, token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict, code: int = 200) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _allowed(self, sent: str | None) -> bool:
            host_ok = self.headers.get("Host", "") == f"127.0.0.1:{self.server.server_address[1]}"
            return host_ok and secrets.compare_digest(sent or "", token)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            params = dict(urllib.parse.parse_qsl(query))
            if path.startswith("/frame/"):
                if not self._allowed(params.get("k")):
                    return self._send(403, b"", "text/plain")
                core.touch()
                m = re.fullmatch(r"/frame/([\w-]{11})/([123])\.jpg", path)
                if not m:
                    return self._send(404, b"", "text/plain")
                img = frame_dir() / m.group(1) / f"{m.group(2)}.jpg"
                if not img.is_file():
                    return self._send(404, b"", "image/jpeg")
                return self._send(200, img.read_bytes(), "image/jpeg")

            if path == "/":
                if not self._allowed(params.get("k")):
                    return self._send(403, "Apri l'app da PlaylistStudio.bat.".encode("utf-8"), "text/plain; charset=utf-8")
                core.touch()
                path = "/index.html"

            f = (UI_DIR / path.lstrip("/")).resolve()
            if UI_DIR.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript"
            elif f.suffix == ".ico":
                ctype = "image/x-icon"
            elif f.suffix == ".png":
                ctype = "image/png"
            extra = "; charset=utf-8" if f.suffix in (".html", ".js", ".css", ".svg") else ""
            self._send(200, f.read_bytes(), ctype + extra)

        def do_POST(self):
            if not self._allowed(self.headers.get("X-Token")):
                return self._send(403, b"", "text/plain")
            core.touch()
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b"{}"
            fn = getattr(core, "api_" + self.path.rsplit("/", 1)[-1], None)
            if fn is None:
                return self._json({"error": "Richiesta sconosciuta."}, 404)
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
                self._json(fn(payload))
            except ErroreUtente as exc:
                self._json({"error": str(exc)}, 400)
            except Exception as exc:
                self._json({"error": str(exc) or type(exc).__name__}, 500)

    return Handler


def find_browser() -> str | None:
    roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for r in roots:
            if r and (Path(r) / rel).exists():
                return str(Path(r) / rel)
    return shutil.which("msedge") or shutil.which("chrome")


def open_window(url: str):
    exe = find_browser()
    if not exe:
        webbrowser.open(url)
        return None
    prof = data_dir() / "finestra"
    prof.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([
        exe,
        f"--app={url}",
        f"--user-data-dir={prof}",
        "--window-size=1320,880",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
        "--disable-background-mode",
    ])


def main() -> None:
    server_only = "--server" in sys.argv
    core = Core()
    token = secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(core, token))
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?k={token}"
    lock_file = data_dir() / "aperta.json"
    try:
        write_json(lock_file, {"port": port, "token": token})
    except OSError:
        pass

    window = None
    t0 = time.monotonic()
    if server_only:
        if sys.stdout is not None:
            print(url, flush=True)
    else:
        window = open_window(url)

    try:
        if server_only:
            while True:
                time.sleep(0.5)
        else:
            if window is not None:
                window.wait()
            # Se Edge ha passato la finestra a un processo già aperto e si è chiuso subito
            # (o se abbiamo aperto il browser di sistema), restiamo vivi finché il client invia ping.
            if window is None or (time.monotonic() - t0) < 8.0:
                grace_until = time.monotonic() + 30.0
                while True:
                    time.sleep(1.0)
                    attivo = bool(
                        core.motore.stato().get("attivo")
                        or core.uploader.stato().get("attivo")
                        or core.dottore.stato().get("attivo")
                    )
                    if attivo:
                        continue
                    now = time.monotonic()
                    if core.client_connected:
                        if (now - core.last_seen) > 180.0:
                            break
                    elif now > grace_until:
                        break
    except KeyboardInterrupt:
        pass
    finally:
        core.motore.ferma()
        core.uploader.ferma()
        core.dottore.ferma()
        lock_file.unlink(missing_ok=True)
        httpd.shutdown()


if __name__ == "__main__":
    main()
