"""Fase 3 ErsatzTV: controllo ffprobe, anteprima/rinomina sicura, file .nfo e annullamento."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from archivio import read_json, write_json
from lista import _estrai_da_riga, normalizza_chiave, normalizza_testo, pulisci_prefisso_traccia
from ricerca import NASCOSTO
from youtube_sync import _video_scelto_id

_VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
_AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".flac", ".ogg", ".wav"}
_INVALID_WIN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RISERVATI_WIN = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_ID_BRACKET_RE = re.compile(r"[\[\(]([A-Za-z0-9_-]{11})[\]\)]")
_ID_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")


def cerca_ffprobe() -> str | None:
    """Trova ffprobe nel PC (PATH, WinGet o C:\\ffmpeg)."""
    candidati = [
        shutil.which("ffprobe"),
        shutil.which("ffprobe.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffprobe.exe"),
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"C:\yt-dlp\ffprobe.exe",
    ]
    for c in candidati:
        if c and Path(c).is_file():
            return str(Path(c))
    return None


def scegli_cartella_windows() -> str:
    """Apre la finestra nativa di Windows per scegliere una cartella."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    try:
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        scelta = filedialog.askdirectory(title="Scegli la cartella con i videoclip scaricati")
        return str(scelta or "").strip()
    finally:
        root.destroy()


def pulisci_nome_windows(testo: str) -> str:
    """Rimuove caratteri vietati da Windows e nomi riservati di sistema."""
    s = _INVALID_WIN_RE.sub(" ", testo or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        return "Brano"
    if s.upper() in _RISERVATI_WIN:
        return f"_{s}"
    return s


def verifica_video_ffprobe(
    percorso: Path,
    ffprobe_exe: str | None,
    solo_audio: bool = False,
) -> dict[str, Any]:
    """Verifica con ffprobe le tracce video/audio, risoluzione e bitrate."""
    if not ffprobe_exe:
        return {
            "controllato": False,
            "ha_video": True,
            "ha_audio": True,
            "video_codec": "",
            "audio_codec": "",
            "risoluzione": "",
            "bitrate_kbps": 0,
            "durata_sec": 0,
            "ok": None,
            "errore": "ffprobe non trovato sul PC.",
        }

    cmd = [
        ffprobe_exe,
        "-v", "error",
        "-show_entries", "stream=codec_type,codec_name,width,height,bit_rate",
        "-show_entries", "format=duration,bit_rate",
        "-of", "json",
        str(percorso),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=NASCOSTO,
        )
    except Exception as exc:
        return {
            "controllato": True,
            "ha_video": False,
            "ha_audio": False,
            "video_codec": "",
            "audio_codec": "",
            "risoluzione": "",
            "durata_sec": 0,
            "ok": False,
            "errore": str(exc),
        }

    if proc.returncode != 0 or not proc.stdout.strip():
        return {
            "controllato": True,
            "ha_video": False,
            "ha_audio": False,
            "video_codec": "",
            "audio_codec": "",
            "risoluzione": "",
            "durata_sec": 0,
            "ok": False,
            "errore": (proc.stderr or "Errore lettura file").strip()[:160],
        }

    try:
        dati = json.loads(proc.stdout)
    except Exception:
        return {
            "controllato": True,
            "ha_video": False,
            "ha_audio": False,
            "video_codec": "",
            "audio_codec": "",
            "risoluzione": "",
            "durata_sec": 0,
            "ok": False,
            "errore": "Risposta ffprobe non leggibile.",
        }

    streams = dati.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = dati.get("format") or {}
    durata = int(float(fmt.get("duration") or 0)) if fmt.get("duration") else 0
    raw_br = (a_stream or {}).get("bit_rate") or fmt.get("bit_rate") or 0
    bitrate_kbps = int(round(float(raw_br) / 1000)) if raw_br else 0

    ha_video = v_stream is not None
    ha_audio = a_stream is not None
    w = v_stream.get("width") if v_stream else None
    h = v_stream.get("height") if v_stream else None
    ris = f"{w}x{h}" if (w and h) else ""

    modalita_audio = solo_audio or (percorso.suffix.lower() in _AUDIO_EXTS)
    errore = ""
    if modalita_audio:
        if not ha_audio:
            errore = "Manca la traccia audio."
        ok = ha_audio
    else:
        if not ha_video and not ha_audio:
            errore = "File vuoto o danneggiato (né video né audio)."
        elif not ha_video:
            errore = "Manca la traccia video (solo audio)."
        elif not ha_audio:
            errore = "Manca l'audio (muto)."
        ok = ha_video and ha_audio

    return {
        "controllato": True,
        "ha_video": ha_video,
        "ha_audio": ha_audio,
        "video_codec": str((v_stream or {}).get("codec_name") or ""),
        "audio_codec": str((a_stream or {}).get("codec_name") or ""),
        "risoluzione": ris,
        "bitrate_kbps": bitrate_kbps,
        "durata_sec": durata,
        "ok": ok,
        "errore": errore,
    }


def genera_nfo_xml(artista: str, titolo: str, anno: str = "", tag_cartella: str = "") -> str:
    """Genera un file .nfo <musicvideo> compatibile con ErsatzTV."""
    art_clean = (artista or "").strip()
    tit_clean = (titolo or "").strip()
    root = ET.Element("musicvideo")
    el_tit = ET.SubElement(root, "title")
    el_tit.text = f"{art_clean} - {tit_clean}" if (art_clean and tit_clean) else (tit_clean or art_clean)
    el_art = ET.SubElement(root, "artist")
    el_art.text = art_clean
    anno_str = str(anno or "").strip()
    if re.fullmatch(r"(?:19|20)\d{2}", anno_str):
        el_anno = ET.SubElement(root, "year")
        el_anno.text = anno_str
    tag_clean = (tag_cartella or "").strip()
    if tag_clean:
        el_tag = ET.SubElement(root, "tag")
        el_tag.text = tag_clean
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n' + ET.tostring(
        root, encoding="unicode"
    ) + "\n"


def _valida_cartella(cartella: str) -> Path:
    testo = (cartella or "").strip()
    if not testo:
        raise ValueError("Inserisci o scegli il percorso della cartella con i video.")
    p = Path(testo).resolve()
    if not p.is_dir():
        raise ValueError(f"La cartella non esiste: {testo}")
    if p.parent == p:
        raise ValueError("Non puoi usare la radice di un disco intero (scegli una sottocartella).")
    return p


def _contiene_parole_intere(ago: str, pagliaio: str) -> bool:
    return bool(ago and pagliaio and re.search(rf"(?<!\w){re.escape(ago)}(?!\w)", pagliaio))


def _abbina_file_a_brano(
    file_path: Path,
    approvati: list[dict],
    by_id: dict[str, dict],
) -> tuple[dict | None, str, str, str, str, str]:
    """Abbina un file video a un brano approvato: ID YouTube > esatto > parziale più lungo."""
    stem = file_path.stem

    # 1. ID YouTube nel nome file (es. [tPv9ZfXmFWU] o (tPv9ZfXmFWU) o token isolato)
    for rx in (_ID_BRACKET_RE, _ID_TOKEN_RE):
        for m in rx.finditer(stem):
            vid = m.group(1)
            if vid in by_id:
                b = by_id[vid]
                return b, "id_youtube", b.get("artista", ""), b.get("titolo", ""), b.get("anno", ""), ""

    stem_pulito = pulisci_prefisso_traccia(stem)
    stem_norm = normalizza_testo(stem_pulito, togli_feat=True)
    parsed = _estrai_da_riga(stem)

    if stem_norm or parsed:
        # 2. Corrispondenza esatta
        chiave_p = normalizza_chiave(parsed[0], parsed[1]) if (parsed and parsed[0] and parsed[1]) else ""
        esatti: list[dict] = []
        for b in approvati:
            art_n = normalizza_testo(b.get("artista", ""), togli_feat=True)
            tit_n = normalizza_testo(b.get("titolo", ""), togli_feat=True)
            ch_b = normalizza_chiave(b.get("artista", ""), b.get("titolo", ""))
            match_esatto = bool(chiave_p and ch_b == chiave_p)
            if not match_esatto and stem_norm and art_n and tit_n:
                match_esatto = stem_norm in (f"{art_n} {tit_n}".strip(), f"{tit_n} {art_n}".strip())
            if not match_esatto and stem_norm:
                cands = b.get("candidati") or []
                idx = b.get("scelto")
                if isinstance(idx, int) and 0 <= idx < len(cands):
                    cand_tit = normalizza_testo((cands[idx] or {}).get("titolo", ""), togli_feat=True)
                    if cand_tit and len(cand_tit) >= 8 and cand_tit == stem_norm:
                        match_esatto = True
            if match_esatto:
                esatti.append(b)

        if len(esatti) == 1:
            b = esatti[0]
            return b, "titolo", b.get("artista", ""), b.get("titolo", ""), b.get("anno", ""), ""
        if len(esatti) > 1:
            nomi = " / ".join(f"{x.get('artista', '')} - {x.get('titolo', '')}" for x in esatti[:3])
            return None, "ambiguo", "", "", "", f"Corrispondenza dubbia tra più brani: {nomi}"

        # 3. Corrispondenza parziale a parole intere: vince il titolo più lungo
        parziali: list[tuple[tuple[int, int, int], dict, str]] = []
        for b in approvati:
            art_n = normalizza_testo(b.get("artista", ""), togli_feat=True)
            tit_n = normalizza_testo(b.get("titolo", ""), togli_feat=True)
            if art_n and tit_n and _contiene_parole_intere(art_n, stem_norm) and _contiene_parole_intere(tit_n, stem_norm):
                parziali.append(((len(tit_n), len(art_n), 1), b, tit_n))
                continue
            cands = b.get("candidati") or []
            idx = b.get("scelto")
            if isinstance(idx, int) and 0 <= idx < len(cands):
                cand_tit = normalizza_testo((cands[idx] or {}).get("titolo", ""), togli_feat=True)
                if cand_tit and len(cand_tit) >= 8 and _contiene_parole_intere(cand_tit, stem_norm):
                    parziali.append(((len(tit_n or cand_tit), len(art_n), 0), b, tit_n or cand_tit))

        if parziali:
            parziali.sort(key=lambda x: x[0], reverse=True)
            best_score, best_brano, best_tit = parziali[0]
            pari_top = [m for m in parziali if m[0][:2] == best_score[:2]]
            incompatibili = [
                m for m in parziali[1:]
                if not _contiene_parole_intere(m[2], best_tit)
            ]
            if len(pari_top) > 1 or incompatibili:
                coinvolti = [best_brano] + [m[1] for m in (pari_top[1:] or incompatibili)]
                nomi = " / ".join(f"{x.get('artista', '')} - {x.get('titolo', '')}" for x in coinvolti[:3])
                return None, "ambiguo", "", "", "", f"Abbinamento dubbio (non rinominato): {nomi}"
            return best_brano, "titolo", best_brano.get("artista", ""), best_brano.get("titolo", ""), best_brano.get("anno", ""), ""

    # 4. Nome già nel formato "Artista - Titolo (- Anno)"
    if parsed and parsed[0] and parsed[1]:
        art_p, tit_p, anno_p = parsed
        chiave_p = normalizza_chiave(art_p, tit_p)
        for b in approvati:
            ch_b = normalizza_chiave(b.get("artista", ""), b.get("titolo", ""))
            if ch_b == chiave_p:
                return b, "titolo", b.get("artista", ""), b.get("titolo", ""), b.get("anno", "") or anno_p, ""
        return None, "nome_file", art_p, tit_p, anno_p, ""

    return None, "non_abbinato", "", "", "", ""


def prepara_piano_ersatztv(
    progetto: dict,
    cartella: str,
    verifica_media: bool = True,
) -> dict[str, Any]:
    """Costruisce l'anteprima completa di rinomina, controllo ffprobe e file .nfo senza modificare nulla."""
    dir_path = _valida_cartella(cartella)
    ffprobe_exe = cerca_ffprobe() if verifica_media else None
    solo_audio = (progetto.get("modalita") or "video") == "audio"
    exts = (_AUDIO_EXTS | _VIDEO_EXTS) if solo_audio else _VIDEO_EXTS

    tutti_file = sorted(
        [p for p in dir_path.iterdir() if p.is_file()],
        key=lambda x: x.name.lower(),
    )
    esistenti_lower = {p.name.lower() for p in tutti_file}
    video_files = [p for p in tutti_file if p.suffix.lower() in exts]

    approvati = [b for b in (progetto.get("brani") or []) if b.get("stato") == "approvato"]
    by_id: dict[str, dict] = {}
    for b in approvati:
        vid = _video_scelto_id(b)
        if vid and vid not in by_id:
            by_id[vid] = b

    voci: list[dict[str, Any]] = []
    abbinati_brani_ids: set[str] = set()

    for vf in video_files:
        brano, abb, art, tit, anno, motivo_amb = _abbina_file_a_brano(vf, approvati, by_id)
        if brano and brano.get("id"):
            abbinati_brani_ids.add(brano["id"])

        if abb not in ("non_abbinato", "ambiguo") and art and tit:
            nuovo_stem = f"{pulisci_nome_windows(art)} - {pulisci_nome_windows(tit)}"
            nome_nuovo = f"{nuovo_stem}{vf.suffix.lower()}"
        else:
            nome_nuovo = vf.name

        da_rinominare = abb not in ("non_abbinato", "ambiguo") and nome_nuovo != vf.name
        media = verifica_video_ffprobe(vf, ffprobe_exe, solo_audio=solo_audio) if verifica_media else {
            "controllato": False, "ha_video": True, "ha_audio": True,
            "video_codec": "", "audio_codec": "", "risoluzione": "", "bitrate_kbps": 0, "durata_sec": 0,
            "ok": None, "errore": "",
        }
        nfo_target = dir_path / (Path(nome_nuovo).stem + ".nfo")

        voci.append({
            "nome_attuale": vf.name,
            "nome_nuovo": nome_nuovo,
            "estensione": vf.suffix.lower(),
            "abbinamento": abb,
            "artista": art,
            "titolo": tit,
            "anno": anno,
            "video_id": _video_scelto_id(brano) if brano else "",
            "da_rinominare": da_rinominare,
            "ambiguo": abb == "ambiguo",
            "motivo_ambiguo": motivo_amb,
            "conflitto": False,
            "motivo_conflitto": motivo_amb if abb == "ambiguo" else "",
            "nfo_esiste": nfo_target.is_file(),
            "media": media,
        })

    # Controllo collisioni case-insensitive tra nomi di destinazione e file su disco
    dest_counts = Counter(
        v["nome_nuovo"].lower()
        for v in voci
        if v["abbinamento"] not in ("non_abbinato", "ambiguo")
    )
    nomi_correnti_rinominati = {
        v["nome_attuale"].lower()
        for v in voci
        if v["da_rinominare"]
    }

    for v in voci:
        if v["abbinamento"] in ("non_abbinato", "ambiguo"):
            continue
        target_low = v["nome_nuovo"].lower()
        curr_low = v["nome_attuale"].lower()
        if dest_counts[target_low] > 1:
            v["conflitto"] = True
            v["motivo_conflitto"] = "Due file avrebbero lo stesso nome."
        elif v["da_rinominare"] and target_low != curr_low:
            if target_low in esistenti_lower and target_low not in nomi_correnti_rinominati:
                v["conflitto"] = True
                v["motivo_conflitto"] = "Esiste già un file con questo nome."

    mancanti = [
        {
            "seq": b.get("seq"),
            "artista": b.get("artista", ""),
            "titolo": b.get("titolo", ""),
            "anno": b.get("anno", ""),
            "id": _video_scelto_id(b),
        }
        for b in approvati
        if b.get("id") not in abbinati_brani_ids
    ]

    return {
        "cartella": str(dir_path),
        "modalita": "audio" if solo_audio else "video",
        "ffprobe_disponibile": bool(cerca_ffprobe()),
        "totale_file": len(voci),
        "abbinati": sum(1 for v in voci if v["abbinamento"] not in ("non_abbinato", "ambiguo")),
        "non_abbinati": sum(1 for v in voci if v["abbinamento"] == "non_abbinato"),
        "ambigui": sum(1 for v in voci if v["abbinamento"] == "ambiguo"),
        "da_rinominare": sum(1 for v in voci if v["da_rinominare"] and not v["conflitto"]),
        "conflitti": sum(1 for v in voci if v["conflitto"]),
        "media_ko": sum(1 for v in voci if v["media"].get("ok") is False),
        "nfo_da_creare": sum(1 for v in voci if v["abbinamento"] not in ("non_abbinato", "ambiguo") and not v["nfo_esiste"]),
        "mancanti_da_scaricare": mancanti,
        "voci": voci,
    }


def _rinomina_sicura_windows(src: Path, dst: Path) -> None:
    """Rinomina gestendo anche i cambi solo di maiuscole/minuscole su Windows."""
    if src == dst:
        return
    if src.name.lower() == dst.name.lower():
        tmp = src.with_name(f".__ps_tmp_{uuid.uuid4().hex[:8]}{src.suffix}")
        src.rename(tmp)
        tmp.rename(dst)
        return
    if dst.exists():
        raise FileExistsError(f"Esiste già {dst.name}")
    src.rename(dst)


def applica_piano_ersatztv(
    progetto: dict,
    cartella: str,
    undo_file: Path,
    esegui_rinomina: bool = True,
    crea_nfo: bool = False,
    sovrascrivi_nfo: bool = False,
    salva_registro_csv: bool = True,
) -> dict[str, Any]:
    """Applica rinomina sicura, file .nfo e registro CSV; salva registro undo prima e a ogni file."""
    piano = prepara_piano_ersatztv(progetto, cartella, verifica_media=False)
    dir_path = Path(piano["cartella"])

    if esegui_rinomina and piano["conflitti"] > 0:
        nomi_conf = sorted({v["nome_nuovo"] for v in piano["voci"] if v["conflitto"]})
        raise ValueError(
            "Conflitto di nomi rilevato (nessun file modificato): " + ", ".join(nomi_conf[:5])
        )

    rinominati: list[dict[str, str]] = []
    da_eseguire = [v for v in piano["voci"] if v["da_rinominare"] and not v["conflitto"]]
    if esegui_rinomina and da_eseguire:
        creato_il = datetime.now().isoformat(timespec="seconds")
        write_json(undo_file, {
            "cartella": str(dir_path),
            "creato_il": creato_il,
            "in_corso": True,
            "rinominati": [],
        })
        for v in da_eseguire:
            src = dir_path / v["nome_attuale"]
            dst = dir_path / v["nome_nuovo"]
            if not src.is_file():
                continue
            try:
                _rinomina_sicura_windows(src, dst)
            except OSError as exc:
                if rinominati:
                    write_json(undo_file, {
                        "cartella": str(dir_path),
                        "creato_il": creato_il,
                        "in_corso": False,
                        "incompleto": True,
                        "rinominati": rinominati,
                    })
                    raise RuntimeError(
                        f"Rinomina interrotta su '{v['nome_attuale']}': {exc}. "
                        f"File già cambiati: {len(rinominati)}. Usa 'Annulla ultima rinomina' per ripristinarli."
                    ) from exc
                undo_file.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Impossibile rinominare '{v['nome_attuale']}': {exc}. Nessun file è stato modificato."
                ) from exc

            rinominati.append({"vecchio": v["nome_attuale"], "nuovo": v["nome_nuovo"]})
            write_json(undo_file, {
                "cartella": str(dir_path),
                "creato_il": creato_il,
                "in_corso": True,
                "rinominati": rinominati,
            })

        if rinominati:
            write_json(undo_file, {
                "cartella": str(dir_path),
                "creato_il": creato_il,
                "in_corso": False,
                "rinominati": rinominati,
            })
        else:
            undo_file.unlink(missing_ok=True)

    nfo_creati = 0
    if crea_nfo:
        tag_cartella = dir_path.name
        for v in piano["voci"]:
            if v["abbinamento"] in ("non_abbinato", "ambiguo") or not v["artista"] or not v["titolo"]:
                continue
            nome_finale = v["nome_nuovo"] if esegui_rinomina else v["nome_attuale"]
            nfo_path = dir_path / (Path(nome_finale).stem + ".nfo")
            if nfo_path.exists() and not sovrascrivi_nfo:
                continue
            nfo_xml = genera_nfo_xml(v["artista"], v["titolo"], v["anno"], tag_cartella=tag_cartella)
            nfo_path.write_text(nfo_xml, encoding="utf-8")
            nfo_creati += 1

    csv_path_str = ""
    if salva_registro_csv:
        buf = io.StringIO()
        buf.write("\ufeff")
        w = csv.writer(buf, delimiter=";", lineterminator="\n")
        w.writerow(["File_originale", "File_finale", "Abbinamento", "Artista", "Titolo", "Anno", "Video_ID"])
        for v in piano["voci"]:
            finale = v["nome_nuovo"] if esegui_rinomina else v["nome_attuale"]
            w.writerow([
                v["nome_attuale"],
                finale,
                v["abbinamento"],
                v["artista"],
                v["titolo"],
                v["anno"],
                v["video_id"],
            ])
        csv_file = dir_path / "registro_ersatztv.csv"
        csv_file.write_text(buf.getvalue(), encoding="utf-8")
        csv_path_str = str(csv_file)

    return {
        "cartella": str(dir_path),
        "rinominati": len(rinominati),
        "nfo_creati": nfo_creati,
        "registro_csv": csv_path_str,
        "ha_undo": undo_file.is_file(),
    }


def annulla_ultima_rinomina(undo_file: Path) -> dict[str, Any]:
    """Ripristina i nomi originali dell'ultima rinomina applicata; conserva il registro se saltati > 0."""
    dati = read_json(undo_file, None)
    if not isinstance(dati, dict) or not dati.get("rinominati"):
        raise ValueError("Nessuna rinomina recente da annullare.")

    dir_path = _valida_cartella(str(dati.get("cartella") or ""))
    ripristinati = 0
    saltati = 0
    rimasti_reverse: list[dict[str, str]] = []

    for item in reversed(dati["rinominati"]):
        vecchio = str(item.get("vecchio") or "")
        nuovo = str(item.get("nuovo") or "")
        if not vecchio or not nuovo:
            saltati += 1
            rimasti_reverse.append(item)
            continue
        src = dir_path / nuovo
        dst = dir_path / vecchio
        if not src.is_file():
            saltati += 1
            rimasti_reverse.append(item)
            continue
        if dst.exists() and src.name.lower() != dst.name.lower():
            saltati += 1
            rimasti_reverse.append(item)
            continue
        try:
            _rinomina_sicura_windows(src, dst)
            ripristinati += 1
        except OSError:
            saltati += 1
            rimasti_reverse.append(item)

    if saltati > 0:
        write_json(undo_file, {
            "cartella": str(dir_path),
            "creato_il": dati.get("creato_il") or datetime.now().isoformat(timespec="seconds"),
            "rinominati": list(reversed(rimasti_reverse)),
        })
    elif undo_file.exists():
        undo_file.unlink(missing_ok=True)

    return {"ripristinati": ripristinati, "saltati": saltati, "ha_undo": undo_file.is_file()}
