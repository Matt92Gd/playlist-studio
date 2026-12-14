<p align="center">
  <img src="ui/icon.png" width="96" alt="Icona di PlaylistStudio">
</p>

<h1 align="center">PlaylistStudio</h1>

<p align="center">
  <strong>Crea, verifica e prepara playlist per YouTube ed ErsatzTV su Windows</strong><br>
  Dalla lista testuale al videoclip vero (o solo musica ad alta qualità), controllando i 3 fotogrammi reali prima di salvare.
</p>

<p align="center">
  <a href="https://github.com/Matt92Gd/playlist-studio/releases/latest">
    <img src="https://img.shields.io/badge/Release-v1.2.3-6366f1?style=flat-square" alt="Release v1.2.3">
  </a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-0ea5e9?style=flat-square" alt="Windows 10/11">
  <img src="https://img.shields.io/badge/Python-3.13%2B-3776ab?style=flat-square" alt="Python 3.13+">
  <img src="https://img.shields.io/badge/Modalit%C3%A0-Videoclip%20%2F%20Audio-8b5cf6?style=flat-square" alt="Modalità Videoclip o Audio">
  <img src="https://img.shields.io/badge/Prove%20offline-26%20superate-22c55e?style=flat-square" alt="26 prove offline superate">
</p>

<p align="center">
  <a href="https://github.com/Matt92Gd/playlist-studio/releases/latest"><strong>Scarica PlaylistStudio.exe</strong></a>
  &nbsp;·&nbsp;
  <a href="#-anteprima">Anteprima</a>
  &nbsp;·&nbsp;
  <a href="#-funzioni-principali">Funzioni</a>
  &nbsp;·&nbsp;
  <a href="#-installazione-rapida">Installazione</a>
  &nbsp;·&nbsp;
  <a href="#-dati-e-privacy">Dati e privacy</a>
</p>

---

## 📸 Anteprima

<p align="center">
  <img src="docs/screenshot-lista.png" width="100%" alt="Scheda Lista di PlaylistStudio con tema, generazione prompt e importazione brani">
</p>
<p align="center">
  <sub><b>Creazione e gestione lista</b> — Prompt pronto per IA, generazione con Gemini o per artisti, importazione da link e controllo anti-doppioni.</sub>
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshot-revisione.png" width="100%" alt="Scheda Revisione visiva con 3 fotogrammi affiancati e punteggio movimento">
      <br>
      <sub><b>Revisione visiva sui 3 fotogrammi</b> — Scova copertine ferme, karaoke e falsi clip confrontando i fotogrammi reali.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshot-ersatztv.png" width="100%" alt="Scheda ErsatzTV e Libreria con controllo ffprobe e anteprima rinomina sicura">
      <br>
      <sub><b>Verifica e rinomina per ErsatzTV</b> — Controllo <code>ffprobe</code>, abbinamento sicuro senza sovrascritture e annullamento rinomina.</sub>
    </td>
  </tr>
</table>

---

## 📥 Installazione rapida

1. Apri la pagina **[Releases](https://github.com/Matt92Gd/playlist-studio/releases/latest)** e scarica **`PlaylistStudio.exe`**.
2. Fai **doppio clic** per avviare l'app in finestra locale Material Gradient (tema Scuro Studio o Chiaro Material), senza dover installare Python.

> [!NOTE]
> - **Requisiti sul PC:** Windows 10 o 11 con **`yt-dlp`** nel `PATH` (oppure dalla cartella strumenti di *Scarica da YouTube*); **`ffprobe`** (FFmpeg) è facoltativo e serve solo per verificare i file nella Scheda 5.
> - **Avviso di Windows:** l'eseguibile non ha una firma digitale commerciale, quindi al primo avvio Windows SmartScreen può chiedere conferma (*Ulteriori informazioni → Esegui comunque*).
> - **Avvio da sorgente:** se preferisci usare Python, installa le dipendenze e fai doppio clic su `PlaylistStudio.bat`.

---

## ✨ Funzioni principali

### 📝 Lista e importazione (Scheda 1)
- **Tre modi per creare la lista:** **1A Gratis** prepara il prompt esatto da copiare su Claude/ChatGPT/Antigravity (con chip rapidi e conteggio automatico); **1B Gemini** usa una tua chiave gratuita di Google AI Studio; **1C Da artisti** trova in automatico i brani degli artisti indicati alternandoli.
- **Importazione da link o file:** importa playlist pubbliche da **Spotify**, **Deezer**, **YouTube** o **YouTube Music**, oppure carica file `.txt`, `.csv`, `.m3u`, `.m3u8` e `.pls`.
- **Ordine senza doppioni:** controllo anti-doppioni su titolo e artista, **Mescola intelligente** (evita due brani uguali o dello stesso artista vicini), unione tra playlist, export CSV, report mancanti e backup/ripristino in JSON.

### 🎞️ Ricerca videoclip veri e modalità Solo Musica (Schede 2–3)
- **Scelta per singola playlist:** usa **Videoclip** per scartare canali `- Topic`, lyrics, karaoke, cover e Shorts, oppure passa a **Solo Musica (Alta qualità)** per preferire versioni studio ed evitare live o intro parlati.
- **Analisi dei 3 fotogrammi:** scarica un brano alla volta con `yt-dlp`, salva dopo ogni ricerca e confronta con Pillow i 3 fotogrammi di YouTube per distinguere un video vero da un'immagine ferma.
- **Revisione visiva in un clic:** mette in cima i casi dubbi o fermi con i motivi visibili, ti fa provare altri candidati o incollare un link manuale, e consente di approvare in blocco solo i risultati davvero affidabili.

### 📺 YouTube, verifica e Dottore (Scheda 4)
- **Verifica playlist in 2 secondi (4A):** confronta i video approvati con la playlist reale su YouTube segnalando presenti, mancanti e doppioni.
- **Caricamento automatico o a blocchi da 50 (4B–4C):** carica con `ytmusicapi` (incollando una sola volta *Copia come cURL* o *Request Headers* da Brave) oppure apre direttamente **YouTube Music** nel browser a blocchi da 50 video.
- **Dottore playlist esistenti (4D):** scansiona una vecchia playlist su YouTube per trovare video rimossi, doppioni e tracce con copertina ferma, creando con un clic un progetto di riparazione.

### 📁 Preparazione file per ErsatzTV e Libreria (Scheda 5)
- **Controllo qualità con `ffprobe`:** verifica tracce video/audio, risoluzione o bitrate e durata su `.mp4`, `.mkv`, `.mp3`, `.m4a`, `.opus` e `.flac`.
- **Rinomina sicura con annullamento:** abbina per ID YouTube, poi titolo esatto e parziale a parole intere (scegliendo il titolo più lungo ed evitando ambiguità), mostra l'anteprima prima di toccare i file e mantiene **Annulla ultima rinomina** aggiornato passo dopo passo.
- **File `.nfo` facoltativi:** la creazione dei `.nfo` (`<musicvideo>`) è spenta di base (per librerie ErsatzTV basate sui tag delle cartelle non serve); se attivata include `<title>Artista - Titolo</title>` e il `<tag>` della cartella.

---

## 🔒 Dati e privacy

- **Tutto resta sul tuo PC:** progetti, cache dei fotogrammi, preferenze, chiave Gemini (`segreti.json`), cookie `ytmusic_browser.json` e registro `undo_ersatztv.json` vengono salvati fuori dalla repository, in `%LOCALAPPDATA%\PlaylistStudio`.
- **Finestra locale protetta:** l'interfaccia gira solo in locale su `127.0.0.1` protetta da token di sessione; i collegamenti esterni verso YouTube si aprono nel browser predefinito.
- **Servizi contattati:** solo YouTube (`yt-dlp` e anteprime `i.ytimg.com`), eventuali link pubblici incollati per l'importazione, e — solo se configurati da te — Google Gemini API e YouTube Music.

---

## 🔧 Sviluppo, prove e build

### Avvio da sorgente e prove automatiche
Richiede **Python 3.13+** con i pacchetti di `requirements.txt`, `yt-dlp` e facoltativamente `ffprobe`:

```powershell
pip install -r requirements.txt
python app.py
```

Per eseguire le **prove automatiche offline** (lista/doppioni, ricerca/fotogrammi, blocco approvazione, ErsatzTV/`.nfo`/undo, API locali e sicurezza):

```powershell
python -m unittest discover -s . -p "test_*.py" -v
```

### Creare `PlaylistStudio.exe` e Release su GitHub
- **Sul PC:** compila l'eseguibile singolo con PyInstaller:
  ```powershell
  python -m PyInstaller --clean --noconfirm PlaylistStudio.spec
  ```
- **Su GitHub Actions:** [`.github/workflows/release.yml`](.github/workflows/release.yml) esegue i test offline, compila `PlaylistStudio.exe`, fa lo smoke test reale avviando `--server`, genera `SHA256SUMS.txt` e pubblica la Release su ogni tag `v*`.

<details>
<summary><strong>Struttura dei file nella repository</strong></summary>

| File | Contenuto |
| --- | --- |
| `app.py` | Server locale sicuro su `127.0.0.1`, API interne e finestra app |
| `archivio.py` | Gestione progetti, cache fotogrammi e segreti in `%LOCALAPPDATA%` |
| `lista.py` | Prompt IA, generazione con Gemini, parsing liste e anti-doppioni |
| `ricerca.py` | Ricerca sequenziale con `yt-dlp`, punteggio e analisi 3 fotogrammi Pillow |
| `strumenti.py` | Import da link/file, mescola intelligente, unione, export e Dottore playlist |
| `youtube_sync.py` | Verifica playlist YouTube, blocchi YouTube Music e upload `ytmusicapi` |
| `ersatztv.py` | Verifica `ffprobe`, abbinamento titoli, rinomina con undo e `.nfo` |
| `PlaylistStudio.bat`, `PlaylistStudio.spec` | Avvio rapido su Windows e build eseguibile PyInstaller |
| `test_playlist_studio.py` | Prove automatiche offline (directory dati isolata) |
| `ui/` | Interfaccia HTML/CSS/JS Material Gradient e icone |

</details>

---

## Note e licenza

Usa PlaylistStudio nel rispetto delle leggi applicabili e delle condizioni d'uso delle piattaforme consultate. Il progetto non è collegato, approvato o sponsorizzato da YouTube, Google, Spotify, Deezer o ErsatzTV.

Tutti i diritti sul codice sono riservati (nessuna licenza di ridistribuzione commerciale concessa senza autorizzazione).
