"""Gestione sicura dei progetti, cache fotogrammi e segreti locali."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    """Cartella dati fuori dalla repo (isolabile nei test con PLAYLIST_STUDIO_DATA)."""
    custom = os.environ.get("PLAYLIST_STUDIO_DATA")
    if custom:
        return Path(custom)
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "PlaylistStudio"


def progetti_dir() -> Path:
    return data_dir() / "progetti"


def frame_dir() -> Path:
    return data_dir() / "cache_frame"


def segreti_file() -> Path:
    return data_dir() / "segreti.json"


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    """Scrittura atomica tramite file temporaneo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _slug_sicuro(nome: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (nome or "").lower()).strip("-")
    return s[:48] or "playlist"


def percorso_progetto(pid: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", pid or ""):
        raise ValueError("Identificativo progetto non valido.")
    return progetti_dir() / f"{pid}.json"


def elenca_progetti() -> list[dict[str, Any]]:
    cart = progetti_dir()
    if not cart.is_dir():
        return []
    out = []
    for p in cart.glob("*.json"):
        dati = read_json(p, None)
        if not isinstance(dati, dict) or not dati.get("id"):
            continue
        brani = dati.get("brani") or []
        out.append({
            "id": dati["id"],
            "nome": dati.get("nome") or dati["id"],
            "tema": dati.get("tema") or "",
            "modalita": dati.get("modalita") or "video",
            "aggiornato_il": dati.get("aggiornato_il") or 0,
            "totale": len(brani),
            "approvati": sum(1 for b in brani if b.get("stato") == "approvato"),
            "da_rivedere": sum(1 for b in brani if b.get("stato") == "da_rivedere"),
            "da_cercare": sum(1 for b in brani if b.get("stato") in ("da_cercare", "errore")),
            "scartati": sum(1 for b in brani if b.get("stato") == "scartato"),
        })
    out.sort(key=lambda x: x["aggiornato_il"], reverse=True)
    return out


def carica_progetto(pid: str) -> dict[str, Any] | None:
    dati = read_json(percorso_progetto(pid), None)
    return dati if isinstance(dati, dict) else None


def salva_progetto(proj: dict[str, Any]) -> dict[str, Any]:
    proj["aggiornato_il"] = time.time()
    write_json(percorso_progetto(proj["id"]), proj)
    return proj


def crea_progetto(nome: str, tema: str = "", modalita: str = "video") -> dict[str, Any]:
    nome = (nome or "").strip() or "Nuova playlist"
    base = _slug_sicuro(nome)
    pid = f"{base}-{int(time.time())}"
    mod = "audio" if str(modalita or "").lower() == "audio" else "video"
    proj = {
        "id": pid,
        "nome": nome,
        "tema": (tema or "").strip(),
        "modalita": mod,
        "creato_il": time.time(),
        "aggiornato_il": time.time(),
        "next_seq": 1,
        "playlist_youtube_id": "",
        "playlist_youtube_url": "",
        "blocchi_salvati": [],
        "brani": [],
    }
    return salva_progetto(proj)


def elimina_progetto(pid: str) -> bool:
    p = percorso_progetto(pid)
    if p.is_file():
        p.unlink()
        return True
    return False


def leggi_chiave_gemini() -> str:
    dati = read_json(segreti_file(), {})
    if isinstance(dati, dict):
        return str(dati.get("gemini_api_key") or "").strip()
    return ""


def ha_chiave_gemini() -> bool:
    return bool(leggi_chiave_gemini())


def salva_chiave_gemini(chiave: str) -> bool:
    chiave = (chiave or "").strip()
    if not chiave:
        return rimuovi_chiave_gemini()
    dati = read_json(segreti_file(), {})
    if not isinstance(dati, dict):
        dati = {}
    dati["gemini_api_key"] = chiave
    write_json(segreti_file(), dati)
    return True


def rimuovi_chiave_gemini() -> bool:
    f = segreti_file()
    dati = read_json(f, {})
    if isinstance(dati, dict) and "gemini_api_key" in dati:
        dati.pop("gemini_api_key", None)
        if dati:
            write_json(f, dati)
        elif f.exists():
            f.unlink()
    return False


def ytmusic_auth_file() -> Path:
    return data_dir() / "ytmusic_browser.json"


def ha_auth_ytmusic() -> bool:
    f = ytmusic_auth_file()
    return f.exists() and f.stat().st_size > 20


def rimuovi_auth_ytmusic() -> bool:
    f = ytmusic_auth_file()
    if f.exists():
        f.unlink()
    return False


def preferenze_file() -> Path:
    return data_dir() / "preferenze.json"


def leggi_preferenze() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "tema_ui": "dark",
        "privacy_default": "UNLISTED",
        "numero_default": 50,
    }
    dati = read_json(preferenze_file(), {})
    if not isinstance(dati, dict):
        return defaults
    tema = str(dati.get("tema_ui") or "dark").lower()
    if tema not in ("dark", "light"):
        tema = "dark"
    priv = str(dati.get("privacy_default") or "UNLISTED").upper()
    if priv not in ("UNLISTED", "PRIVATE", "PUBLIC"):
        priv = "UNLISTED"
    try:
        num = max(5, min(300, int(dati.get("numero_default") or 50)))
    except Exception:
        num = 50
    return {
        "tema_ui": tema,
        "privacy_default": priv,
        "numero_default": num,
    }


def salva_preferenze(nuove: dict[str, Any]) -> dict[str, Any]:
    attuali = leggi_preferenze()
    if isinstance(nuove, dict):
        if nuove.get("tema_ui") in ("dark", "light"):
            attuali["tema_ui"] = nuove["tema_ui"]
        if str(nuove.get("privacy_default") or "").upper() in ("UNLISTED", "PRIVATE", "PUBLIC"):
            attuali["privacy_default"] = str(nuove["privacy_default"]).upper()
        if "numero_default" in nuove and nuove["numero_default"] is not None:
            try:
                attuali["numero_default"] = max(5, min(300, int(nuove["numero_default"])))
            except Exception:
                pass
    write_json(preferenze_file(), attuali)
    return attuali


