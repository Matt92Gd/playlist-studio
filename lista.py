"""Parsing lista brani, controllo doppioni per titolo e generazione lista con IA."""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import urllib.error
import urllib.request
from typing import Iterable

_SUFFISSI_RE = re.compile(
    r"\s*[\(\[](?:official\s*(?:music\s*)?video|videoclip(?:\s*ufficiale)?|"
    r"video\s*ufficiale|audio|official\s*audio|lyric\s*video|lyrics|testo|"
    r"radio\s*edit|remaster(?:ed)?(?:\s*\d{4})?|live|hd|4k|hq|"
    r"(?:19|20)\d{2})[\)\]]",
    re.I,
)
_FEAT_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.I)
_PREFISSO_NUM_RE = re.compile(r"^\s*(?:\d{1,4}[\.\)\-:]\s+|[-•*]\s+)")
_ANNO_RE = re.compile(r"^(?:19|20)\d{2}$")
_ANNO_PAREN_RE = re.compile(r"\s*[\(\[]?((?:19|20)\d{2})[\)\]]?\s*$")


def _senza_accenti(testo: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", testo or "")
        if not unicodedata.combining(c)
    )


def normalizza_testo(testo: str, togli_feat: bool = False) -> str:
    s = _SUFFISSI_RE.sub("", testo or "")
    if togli_feat:
        s = _FEAT_RE.sub("", s)
    s = _senza_accenti(s).lower().replace("&", " e ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalizza_chiave(artista: str, titolo: str) -> str:
    a = normalizza_testo(artista, togli_feat=True)
    t = normalizza_testo(titolo, togli_feat=True)
    return f"{a}::{t}"


def _pulisci_campo(valore: str) -> str:
    return re.sub(r"\s+", " ", (valore or "").strip().strip('"').strip("'"))


def pulisci_prefisso_traccia(testo: str) -> str:
    """Rimuove numeri traccia iniziali (es. '094 - ') preservando band numeriche come '883 - Gli anni'."""
    raw = _PREFISSO_NUM_RE.sub("", (testo or "").strip()).strip()
    if not raw:
        return ""
    norm_dash = re.sub(r"\s+[–—]\s+", " - ", raw)
    if " - " in norm_dash:
        parti = [_pulisci_campo(x) for x in norm_dash.split(" - ")]
        if len(parti) >= 2 and re.fullmatch(r"\d{1,4}", parti[0]):
            e_traccia_su_tre = len(parti) >= 3 and not (len(parti) == 3 and _ANNO_RE.match(parti[-1]))
            e_numero_con_zero = bool(re.fullmatch(r"0\d{1,3}", parti[0]))
            if e_traccia_su_tre or e_numero_con_zero:
                return " - ".join(parti[1:]).strip()
    return raw


def _e_intestazione_csv(parti: list[str]) -> bool:
    return (
        len(parti) >= 2
        and parti[0].lower() in ("artista", "artist")
        and parti[1].lower() in ("titolo", "title", "canzone")
    )


def _estrai_da_riga(riga: str) -> tuple[str, str, str] | None:
    raw = pulisci_prefisso_traccia(riga)
    if not raw:
        return None

    # CSV esplicito con ; oppure tab
    for sep in (";", "\t"):
        if sep in raw:
            parti = [_pulisci_campo(x) for x in next(csv.reader([raw], delimiter=sep))]
            parti = [p for p in parti if p]
            if len(parti) >= 2:
                if _e_intestazione_csv(parti):
                    return ("", "", "")
                anno = parti[2] if len(parti) >= 3 and _ANNO_RE.match(parti[2]) else ""
                return parti[0], parti[1], anno

    # Separatore standard: Artista - Titolo (- Anno) anche con trattini lunghi
    norm_dash = re.sub(r"\s+[–—]\s+", " - ", raw)
    if " - " in norm_dash:
        parti = [_pulisci_campo(x) for x in norm_dash.split(" - ")]
        if len(parti) >= 3 and _ANNO_RE.match(parti[-1]):
            anno = parti[-1]
            artista = parti[0]
            titolo = " - ".join(parti[1:-1])
        else:
            artista = parti[0]
            titolo = " - ".join(parti[1:])
            anno = ""
            m_anno = _ANNO_PAREN_RE.search(titolo)
            if m_anno:
                anno = m_anno.group(1)
                titolo = _pulisci_campo(titolo[:m_anno.start()])
        if artista and titolo:
            return artista, titolo, anno

    # Fallback CSV con virgola solo se non c'era il trattino
    if "," in raw:
        parti = [_pulisci_campo(x) for x in next(csv.reader(io.StringIO(raw), delimiter=","))]
        parti = [p for p in parti if p]
        if len(parti) in (2, 3):
            if _e_intestazione_csv(parti):
                return ("", "", "")
            anno = parti[2] if len(parti) == 3 and _ANNO_RE.match(parti[2]) else ""
            return parti[0], parti[1], anno

    return None


def parse_righe(testo: str, esistenti: Iterable[str] = ()) -> dict:
    """Analizza una lista grezza separando brani validi, doppioni e righe non capite."""
    visti = set(esistenti)
    brani = []
    doppioni = []
    scartate = []

    for idx, riga in enumerate((testo or "").splitlines(), 1):
        pulita = riga.strip()
        if not pulita or pulita.startswith("#"):
            continue
        parsed = _estrai_da_riga(pulita)
        if parsed == ("", "", ""):
            continue
        if not parsed:
            scartate.append({"riga": idx, "testo": pulita})
            continue
        artista, titolo, anno = parsed
        chiave = normalizza_chiave(artista, titolo)
        if not chiave or "::" not in chiave or chiave.startswith("::") or chiave.endswith("::"):
            scartate.append({"riga": idx, "testo": pulita})
            continue
        if chiave in visti:
            doppioni.append({"riga": idx, "artista": artista, "titolo": titolo, "anno": anno, "chiave": chiave})
            continue
        visti.add(chiave)
        brani.append({"artista": artista, "titolo": titolo, "anno": anno, "chiave": chiave})

    return {"brani": brani, "doppioni": doppioni, "scartate": scartate}


def genera_prompt_ia(tema: str, numero: int = 50) -> str:
    """Prompt pronto da copiare per Claude, ChatGPT o Antigravity."""
    tema_pulito = (tema or "").strip() or "videoclip musicali"
    n = max(5, min(300, int(numero or 50)))
    return (
        f"Preparami una lista di esattamente {n} canzoni per questa playlist: {tema_pulito}.\n\n"
        "Regole obbligatorie di formato:\n"
        "1. Scrivi UNA canzone per riga nel formato esatto: Artista - Titolo - Anno\n"
        "2. Nessun numero davanti alle righe, nessun elenco puntato, nessuna introduzione o commento finale.\n"
        "3. Nessun doppione: controlla che artista + titolo non si ripetano mai, nemmeno in versioni diverse.\n"
        "4. Privilegia canzoni che abbiano un videoclip ufficiale vero su YouTube (evita solo audio o intere raccolte).\n"
        "5. Se non sei sicuro dell'anno esatto, scrivi l'anno di uscita del singolo."
    )


def genera_lista_gemini(api_key: str, tema: str, numero: int = 50, modello: str = "gemini-2.5-flash") -> str:
    """Genera la lista tramite API Gemini usando header x-goog-api-key (mai nella URL)."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Inserisci prima la tua chiave API gratuita di Gemini.")
    prompt = genera_prompt_ia(tema, numero)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modello}:generateContent"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": key,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            dati = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise RuntimeError("La chiave Gemini non è valida o non è autorizzata. Controllala nelle impostazioni qui sotto.") from None
        if exc.code == 429:
            raise RuntimeError("Hai raggiunto il limite gratuito di richieste Gemini. Riprova tra qualche minuto oppure usa il prompt gratis con Claude/ChatGPT.") from None
        raise RuntimeError(f"Gemini ha risposto con un errore temporaneo (codice {exc.code}). Riprova tra poco.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("Non riesco a collegarmi a Gemini: controlla la connessione Internet e riprova.") from None

    parti = []
    for cand in dati.get("candidates") or []:
        contenuto = cand.get("content") or {}
        for part in contenuto.get("parts") or []:
            if part.get("text"):
                parti.append(part["text"])
    testo = "\n".join(parti).strip()
    if not testo:
        raise RuntimeError("Gemini non ha restituito nessuna canzone per questa richiesta. Prova a riformulare il tema.")
    return testo
