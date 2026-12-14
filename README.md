<p align="center">
  <img src="ui/icon.png" alt="PlaylistStudio" width="84" />
</p>

<h1 align="center">PlaylistStudio</h1>

<p align="center">
  Applicazione desktop locale per Windows per creare, verificare e preparare playlist di <strong>videoclip veri</strong> o <strong>solo musica alta qualità</strong> per <strong>YouTube</strong> ed <strong>ErsatzTV</strong>.
</p>

![PlaylistStudio — Interfaccia Material Gradient](docs/screenshot.png)

## Avvio rapido

### Opzione 1 — Versione pronta (Windows `.exe`, consigliata)
Scarica `PlaylistStudio.exe` dalla sezione **Releases** di questa pagina e fai doppio clic per aprirlo (non serve installare Python).  
*(La prima volta Windows Defender SmartScreen può chiedere conferma perché l'app non ha una firma commerciale: clicca **Ulteriori informazioni → Esegui comunque**. Sul PC servono solo `yt-dlp` per cercare i video e facoltativamente `ffprobe` per il controllo nella Scheda 5).*

### Opzione 2 — Da sorgente Python
Fai doppio clic su `PlaylistStudio.bat`.
Si apre una finestra locale in stile Material Gradient (tema Scuro Studio o Chiaro Material) su `127.0.0.1` protetta da token di sessione, con icona dedicata (`ui/icon.png` e `ui/icon.ico`), menu **⚙ Impostazioni** e **❓ Guida** passo passo in alto. I link esterni verso YouTube si aprono nel tuo browser predefinito (es. Brave).

## Cosa fa in 5 schede

1. **1. Lista:**
   - **1A Gratis:** prepara il prompt esatto da copiare su Claude/ChatGPT/Antigravity (con quick-chip cliccabili e numero automatico dal tema).
   - **1B Gemini:** genera direttamente con la tua chiave API gratuita di Gemini (facoltativa).
   - **1C Da artisti (senza IA):** scrivi artisti separati da virgola e trova automaticamente i videoclip ufficiali alternati.
   - Importa anche da link pubblico (**Spotify**, **Deezer**, **YouTube**, **YouTube Music**) e da file `.txt`, `.csv`, `.m3u`, `.m3u8`, `.pls`.
   - Controllo automatico anti-doppioni, **🔀 Mescola intelligente** (evita due brani di fila dello stesso artista), esportazione CSV per Excel, report mancanti, unione tra due playlist, backup e ripristino completo in JSON.
2. **2. Ricerca & 3 fotogrammi:**
   - Cerca un brano alla volta con `yt-dlp`, scarta `- Topic`, lyrics, karaoke, cover e Shorts, scarica i 3 fotogrammi reali e calcola il movimento con Pillow per capire se è un videoclip vero o un'immagine ferma. Salva dopo ogni brano.
3. **3. Revisione visiva:**
   - Mostra prima i casi dubbi o fermi con i 3 fotogrammi affiancati, altri candidati su richiesta e link manuale 1-clic.
4. **4. YouTube & Verifica:**
   - **4A:** verifica in 2 secondi i video reali di una playlist YouTube rispetto a quelli approvati (presenti, mancanti, doppioni).
   - **4B:** caricamento automatico opzionale via `ytmusicapi` (incollando una volta sola *Copia come cURL* o i *Request Headers* da Brave).
   - **4C:** apertura diretta su YouTube Music in Brave a blocchi da 50 video.
   - **4D (Dottore):** analizza una playlist YouTube esistente per scovare doppioni, video spariti e tracce solo audio con copertina ferma, creando in 1 clic un progetto di riparazione.
- **Modalità `🎬 Videoclip` / `🎵 Solo Musica (Alta qualità)`:** scegli per ogni playlist se cercare videoclip ufficiali (scartando tracce solo audio) oppure musica studio (`- Topic` / `Official Audio`, scartando live, karaoke e intro parlati).
5. **5. ErsatzTV / Libreria:**
   - Scegli la cartella con i videoclip o i file audio scaricati (`.mp4`, `.mkv`, `.mp3`, `.m4a`, `.opus`, `.flac`).
   - Controlla ogni file con `ffprobe` (traccia video, audio, risoluzione o bitrate kbps, durata).
   - Mostra l'anteprima sicura `nome vecchio → Artista - Titolo.mp4` bloccando eventuali conflitti di nome.
   - Rinomina in sicurezza (con pulsante **Annulla ultima rinomina**), crea i file `.nfo` (`<musicvideo>`) per ErsatzTV e salva `registro_ersatztv.csv`.

## Requisiti sul PC

- Windows 10/11 con Python 3.13+ e pacchetti Python:
  ```powershell
  pip install -r requirements.txt
  ```
- `yt-dlp` e `ffprobe` (FFmpeg) installati sul PC

## Dati locali e sicurezza

Tutti i progetti, i fotogrammi in cache, la chiave Gemini (`segreti.json`), i cookie `ytmusic_browser.json` e il registro `undo_ersatztv.json` vengono salvati **fuori dalla cartella del progetto**, in `%LOCALAPPDATA%\PlaylistStudio`. Non committare mai segreti o file personali nella repo.

## Prove automatiche

```powershell
python -m unittest discover -s . -p "test_*.py" -v
```
