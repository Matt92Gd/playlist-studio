# AGENTS.md — Regole per chi lavora su PlaylistStudio

1. **Lingua e utente:** Mattia non è un programmatore. Spiega sempre modifiche e risultati in italiano semplice.
2. **Dati e segreti mai nella repo:**
   - Chiavi API (`segreti.json`), cookie YouTube Music (`ytmusic_browser.json`), progetti, fotogrammi in cache e log `undo_ersatztv.json` devono restare **solo** in `%LOCALAPPDATA%\PlaylistStudio` (`archivio.data_dir()`).
   - Nessun endpoint HTTP (`/api/init`, backup JSON, ecc.) deve mai esporre chiavi o cookie.
3. **Sicurezza URL e file:**
   - Ogni link esterno aperto sul PC deve passare dalla allowlist HTTPS (`url_youtube_sicuro` o `_valida_url_import`).
   - Le rinomine ErsatzTV devono sempre avere anteprima, controllo conflitti case-insensitive, zero sovrascritture silenziose, nessuna cancellazione automatica di video e log per annullamento.
4. **Prove isolate e nessuna azione distruttiva:**
   - Nei test automatici usa sempre `PLAYLIST_STUDIO_DATA` in una cartella temporanea (`tempfile.TemporaryDirectory`) e `unittest.mock` al posto di rete/YouTube/cartelle reali di Mattia.
   - Non creare repository GitHub, non fare `git push`, non pubblicare release e non modificare playlist YouTube o cartelle media reali senza l'ok esplicito di Mattia.
5. **Avvio e verifica prima di rispondere:** esegui l'app da `PlaylistStudio.bat`; nei test esegui sempre `ast.parse` su tutti i `.py` e `unittest` con Python 3.13 dopo le modifiche.
