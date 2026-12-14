"""Prove automatiche offline per PlaylistStudio (Fase 1)."""
from __future__ import annotations

import ast
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

import app as ps_app
import archivio
from lista import genera_prompt_ia, normalizza_chiave, parse_righe
from ricerca import (
    calcola_movimento_immagini,
    classifica_movimento,
    estrai_video_id,
    punteggio_candidato,
)
from youtube_sync import (
    _pulisci_headers_raw,
    confronta_playlist,
    estrai_playlist_id,
    risolvi_url_ytmusic,
    url_youtube_sicuro,
)
from strumenti import (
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
from ersatztv import (
    annulla_ultima_rinomina,
    applica_piano_ersatztv,
    genera_nfo_xml,
    prepara_piano_ersatztv,
    pulisci_nome_windows,
)


class TestListaEDoppioni(unittest.TestCase):
    def test_parse_righe_e_doppioni(self) -> None:
        raw = """
        # commento
        Artista;Titolo;Anno
        1. Giorgia - Girasole - 1999
        883 – Gli anni – 1995
        Giorgia feat. Pippo - Girasole (Official Video)
        Vasco Rossi;Sally;1996
        Laura Pausini,La solitudine,1993
        riga senza separatore
        """
        res = parse_righe(raw)
        self.assertEqual(len(res["brani"]), 4)
        self.assertEqual(res["brani"][0]["anno"], "1999")
        self.assertEqual(res["brani"][2]["artista"], "Vasco Rossi")
        self.assertEqual(len(res["doppioni"]), 1)
        self.assertEqual(res["doppioni"][0]["titolo"], "Girasole (Official Video)")
        self.assertEqual(len(res["scartate"]), 1)

        # Controllo anche contro brani gia' presenti
        res2 = parse_righe("883 - Gli Anni (Remastered) - 1995", esistenti=[normalizza_chiave("883", "Gli anni")])
        self.assertEqual(len(res2["brani"]), 0)
        self.assertEqual(len(res2["doppioni"]), 1)

    def test_prompt_ia(self) -> None:
        p = genera_prompt_ia("italiane 2020-2026", 100)
        self.assertIn("100 canzoni", p)
        self.assertIn("Artista - Titolo - Anno", p)


class TestRicercaEFotogrammi(unittest.TestCase):
    def test_estrai_video_id(self) -> None:
        self.assertEqual(estrai_video_id("dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(estrai_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123"), "dQw4w9WgXcQ")
        self.assertEqual(estrai_video_id("https://youtu.be/dQw4w9WgXcQ?t=10"), "dQw4w9WgXcQ")
        self.assertEqual(estrai_video_id("https://music.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(estrai_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertIsNone(estrai_video_id("non valido"))

    def test_punteggio_candidato(self) -> None:
        uff, _ = punteggio_candidato(
            "Giorgia",
            "Girasole",
            {"title": "Giorgia - Girasole (Official Video)", "channel": "GiorgiaVEVO", "duration": 230, "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"},
        )
        topic, _ = punteggio_candidato(
            "Giorgia",
            "Girasole",
            {"title": "Girasole", "channel": "Giorgia - Topic", "duration": 230, "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"},
        )
        lyrics, _ = punteggio_candidato(
            "Giorgia",
            "Girasole",
            {"title": "Giorgia - Girasole (Lyrics / Testo)", "channel": "TestiCanzoni", "duration": 230, "url": "https://www.youtube.com/watch?v=ccccccccccc"},
        )
        short, _ = punteggio_candidato(
            "Giorgia",
            "Girasole",
            {"title": "Giorgia - Girasole", "channel": "Altro", "duration": 35, "url": "https://www.youtube.com/shorts/ddddddddddd"},
        )
        self.assertGreater(uff, 50)
        self.assertLess(topic, 0)
        self.assertLess(lyrics, uff)
        self.assertLess(short, -50)

    def test_movimento_pillow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Immagini identiche -> fermo (0.0)
            f_uguali = []
            for i in range(3):
                fp = p / f"u{i}.jpg"
                Image.new("RGB", (120, 90), (40, 80, 120)).save(fp)
                f_uguali.append(fp)
            mov_u = calcola_movimento_immagini(f_uguali)
            self.assertEqual(mov_u, 0.0)
            self.assertEqual(classifica_movimento(mov_u), "fermo")

            # Immagini molto diverse -> video (> 6.0)
            f_div = []
            colori = [(10, 10, 10), (240, 240, 240), (120, 20, 220)]
            for i, col in enumerate(colori):
                fp = p / f"d{i}.jpg"
                im = Image.new("RGB", (120, 90), col)
                dr = ImageDraw.Draw(im)
                dr.rectangle((i * 30, 10, i * 30 + 35, 80), fill=(255 - col[0], 50, 50))
                im.save(fp)
                f_div.append(fp)
            mov_d = calcola_movimento_immagini(f_div)
            self.assertIsNotNone(mov_d)
            self.assertGreater(mov_d, 6.0)
            self.assertEqual(classifica_movimento(mov_d), "video")


class TestServerESicurezza(unittest.TestCase):
    def test_api_http_e_segreti_nascosti(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            token = "segreto-di-test"
            core = ps_app.Core()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), ps_app.make_handler(core, token))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. GET / senza token -> 403
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/")
                self.assertEqual(ctx.exception.code, 403)

                # 2. GET / con token -> 200
                with urllib.request.urlopen(f"{base}/?k={token}") as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("PlaylistStudio", r.read().decode("utf-8"))

                # 3. POST /api/init senza X-Token -> 403
                req_no = urllib.request.Request(f"{base}/api/init", data=b"{}", method="POST")
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(req_no)
                self.assertEqual(ctx2.exception.code, 403)

                def post(ep: str, body: dict) -> dict:
                    req = urllib.request.Request(
                        f"{base}/api/{ep}",
                        data=json.dumps(body).encode("utf-8"),
                        method="POST",
                        headers={"Content-Type": "application/json", "X-Token": token},
                    )
                    with urllib.request.urlopen(req) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                # 4. Salva chiave Gemini e verifica che /api/init NON la restituisca mai in chiaro
                finta_chiave = "TEST_FAKE_GEMINI_KEY_987654"
                res_k = post("gemini_chiave", {"chiave": finta_chiave})
                self.assertTrue(res_k["has_gemini_key"])
                self.assertTrue(archivio.segreti_file().is_file())

                init_data = post("init", {})
                self.assertTrue(init_data["has_gemini_key"])
                self.assertNotIn(finta_chiave, json.dumps(init_data))

                # 5. Crea progetto + importa lista + controllo doppioni
                crea = post("progetto_crea", {"nome": "Test 2020", "tema": "italiane 2020-2026"})
                pid = crea["progetto"]["id"]
                imp = post("lista_importa", {
                    "project_id": pid,
                    "testo": "Giorgia - Girasole - 1999\n883 - Gli anni - 1995\nGiorgia - Girasole - 1999",
                })
                self.assertEqual(imp["aggiunti"], 2)
                self.assertEqual(imp["doppioni"], 1)

                # 6. Rimozione chiave
                res_rm = post("gemini_chiave", {"rimuovi": True})
                self.assertFalse(res_rm["has_gemini_key"])

                # 7. Validazione URL per browser esterno
                for bad in ("http://www.youtube.com", "https://evil.example/watch?v=123", "calc.exe"):
                    with self.assertRaises(urllib.error.HTTPError) as ctx_u:
                        post("apri_url", {"url": bad})
                    self.assertEqual(ctx_u.exception.code, 400)

                # 8. Auth ytmusicapi locale non deve mai apparire in /api/init
                archivio.ytmusic_auth_file().write_text('{"Cookie": "SECRET_COOKIE_12345"}', encoding="utf-8")
                init_auth = post("init", {})
                self.assertTrue(init_auth["has_ytmusic_auth"])
                self.assertNotIn("SECRET_COOKIE_12345", json.dumps(init_auth))

                # 9. Collegamento e scollegamento playlist YouTube
                col = post("yt_collega", {"project_id": pid, "url_o_id": "https://music.youtube.com/playlist?list=PLAbCdEfGh123456"})
                self.assertEqual(col["progetto"]["playlist_youtube_id"], "PLAbCdEfGh123456")
                scol = post("yt_collega", {"project_id": pid, "url_o_id": ""})
                self.assertEqual(scol["progetto"]["playlist_youtube_id"], "")

                # 10. Heartbeat ping mantiene vivo il server quando Edge delega la finestra
                self.assertEqual(post("ping", {}), {"ok": True})
                self.assertTrue(core.client_connected)

                # 11. Icone app (PNG e ICO) servite correttamente e preferenze salvate
                with urllib.request.urlopen(f"{base}/icon.png") as r_png:
                    self.assertEqual(r_png.status, 200)
                    self.assertTrue(r_png.read().startswith(b"\x89PNG"))
                with urllib.request.urlopen(f"{base}/icon.ico") as r_ico:
                    self.assertEqual(r_ico.status, 200)
                pref_res = post("preferenze_salva", {"tema_ui": "light", "numero_default": 80, "privacy_default": "PRIVATE"})
                self.assertEqual(pref_res["preferenze"]["tema_ui"], "light")
                self.assertEqual(pref_res["preferenze"]["numero_default"], 80)
                self.assertEqual(pref_res["preferenze"]["privacy_default"], "PRIVATE")
            finally:
                srv.shutdown()
                srv.server_close()
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env


class TestYoutubeSync(unittest.TestCase):
    def test_estrai_playlist_id_e_url_sicuro(self) -> None:
        self.assertEqual(estrai_playlist_id("PLAbCdEfGh123456"), "PLAbCdEfGh123456")
        self.assertEqual(
            estrai_playlist_id("https://www.youtube.com/playlist?list=PLAbCdEfGh123456&si=xyz"),
            "PLAbCdEfGh123456",
        )
        self.assertEqual(estrai_playlist_id("https://youtube.com/watch?v=12345678901"), "")
        self.assertEqual(
            url_youtube_sicuro("https://www.youtube.com/watch_videos?video_ids=abc"),
            "https://www.youtube.com/watch_videos?video_ids=abc",
        )
        for bad in ("http://www.youtube.com", "https://youtube.com@evil.com", "https://example.com"):
            with self.assertRaises(ValueError):
                url_youtube_sicuro(bad)

    def test_confronta_playlist(self) -> None:
        proj = {
            "brani": [
                {"seq": 1, "artista": "Giorgia", "titolo": "Girasole", "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid11111111"}]},
                {"seq": 2, "artista": "883", "titolo": "Gli anni", "stato": "approvato", "scelto": 1, "candidati": [{"id": "vid00000000"}, {"id": "vid22222222"}]},
                {"seq": 3, "artista": "Vasco", "titolo": "Sally", "stato": "da_rivedere", "scelto": 0, "candidati": [{"id": "vid33333333"}]},
            ]
        }
        yt_data = {
            "playlist_id": "PL1234567890",
            "titolo": "Mia Playlist",
            "fonte": "yt-dlp",
            "tracks": [
                {"id": "vid11111111", "title": "Giorgia - Girasole"},
                {"id": "vid11111111", "title": "Giorgia - Girasole"},
                {"id": "vid99999999", "title": "Altro video"},
            ],
        }
        v = confronta_playlist(proj, yt_data)
        self.assertFalse(v["allineata"])
        self.assertEqual(v["approvati_tot"], 2)
        self.assertEqual(v["presenti_count"], 1)
        self.assertEqual(v["mancanti_count"], 1)
        self.assertEqual(v["mancanti"][0]["id"], "vid22222222")
        self.assertEqual(len(v["blocchi_mancanti"]), 1)
        self.assertEqual(v["doppioni_count"], 1)
        self.assertEqual(v["extra_count"], 1)

    def test_pulisci_headers_curl_e_fetch(self) -> None:
        curl_bash = """curl 'https://music.youtube.com/youtubei/v1/browse' \\
  -H 'accept: */*' \\
  -H ':authority: music.youtube.com' \\
  -H 'x-origin: https://music.youtube.com' \\
  -b 'SAPISID=abc123; SID=xyz'"""
        out_bash = _pulisci_headers_raw(curl_bash)
        self.assertIn("accept: */*", out_bash)
        self.assertIn("x-origin: https://music.youtube.com", out_bash)
        self.assertIn("Cookie: SAPISID=abc123; SID=xyz", out_bash)
        self.assertNotIn(":authority", out_bash)

        curl_cmd = (
            'curl "https://music.youtube.com/youtubei/v1/browse" ^\n'
            '  -H "accept: application/json" ^\n'
            '  -H "cookie: SID=cmd123^&foo=bar"'
        )
        out_cmd = _pulisci_headers_raw(curl_cmd)
        self.assertIn("accept: application/json", out_cmd)
        self.assertIn("cookie: SID=cmd123&foo=bar", out_cmd)

        fetch_txt = """fetch("https://music.youtube.com/youtubei/v1/browse", {
  "headers": {
    "accept": "*/*",
    ":method": "POST",
    "cookie": "SID=fetch999"
  },
  "method": "POST"
});"""
        out_fetch = _pulisci_headers_raw(fetch_txt)
        self.assertIn("accept: */*", out_fetch)
        self.assertIn("cookie: SID=fetch999", out_fetch)
        self.assertNotIn(":method", out_fetch)

    def test_risolvi_url_ytmusic_mock(self) -> None:
        fake_resp = mock.Mock(
            status_code=303,
            headers={"Location": "https://www.youtube.com/watch?v=tPv9ZfXmFWU&list=TLGGtest123"},
        )
        with mock.patch("requests.get", return_value=fake_resp):
            url = risolvi_url_ytmusic("tPv9ZfXmFWU,YykjpeuMNEk,nonvalido")
        self.assertEqual(url, "https://music.youtube.com/watch?v=tPv9ZfXmFWU&list=TLGGtest123")

        with mock.patch("requests.get", side_effect=RuntimeError("offline")):
            fallback = risolvi_url_ytmusic(["tPv9ZfXmFWU", "YykjpeuMNEk"])
        self.assertEqual(fallback, "https://www.youtube.com/watch_videos?video_ids=tPv9ZfXmFWU,YykjpeuMNEk")

        with self.assertRaises(ValueError):
            risolvi_url_ytmusic(["bad", ""])


class TestStrumentiPremium(unittest.TestCase):
    def test_parse_m3u8_e_pls(self) -> None:
        m3u = "#EXTM3U\n#EXTINF:210,Giorgia - Girasole\nC:\\Music\\track1.mp3\n02 - 883 - Gli anni.mp4\n"
        res_m3u = parse_file_playlist(m3u, "lista.m3u8")
        self.assertEqual(res_m3u, "Giorgia - Girasole\n883 - Gli anni")

        pls = "[playlist]\nFile1=song1.mp3\nTitle1=Vasco Rossi - Sally\nFile2=02 - Negramaro - Estate.mp3\n"
        res_pls = parse_file_playlist(pls, "radio.pls")
        self.assertEqual(res_pls, "Vasco Rossi - Sally\nNegramaro - Estate")

    def test_importa_url_mock_e_sicurezza(self) -> None:
        for bad in ("http://open.spotify.com/playlist/abc", "https://evil.example/playlist/123"):
            with self.assertRaises(ValueError):
                importa_playlist_da_url(bad)

        sp_json = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "name": "Top Italia",
                                "trackList": [
                                    {"title": "Girasole", "subtitle": "Giorgia"},
                                    {"title": "Gli anni", "subtitle": "883,\xa0Max Pezzali"},
                                ],
                            }
                        }
                    }
                }
            }
        }
        sp_html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(sp_json)}</script></html>'
        with mock.patch("requests.get", return_value=mock.Mock(status_code=200, text=sp_html)):
            res_sp = importa_playlist_da_url("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M")
        self.assertEqual(res_sp["fonte"], "Spotify")
        self.assertEqual(res_sp["totale"], 2)
        self.assertIn("Giorgia - Girasole", res_sp["testo"])
        self.assertIn("883, Max Pezzali - Gli anni", res_sp["testo"])

        dz_json = {
            "title": "Deezer Hit",
            "tracks": {"data": [{"title": "Estate", "artist": {"name": "Negramaro"}}]},
        }
        with mock.patch("requests.get", return_value=mock.Mock(status_code=200, json=lambda: dz_json)):
            res_dz = importa_playlist_da_url("https://www.deezer.com/it/playlist/908622995")
        self.assertEqual(res_dz["fonte"], "Deezer")
        self.assertEqual(res_dz["testo"], "Negramaro - Estate")

    def test_esportazioni_backup_unisci_e_riparazione(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            try:
                archivio.salva_chiave_gemini("TEST_FAKE_BACKUP_KEY_123")
                archivio.ytmusic_auth_file().write_text('{"Cookie":"SECRET_YT_999"}', encoding="utf-8")

                pa = archivio.crea_progetto("Lista A", "anni 90")
                pa["brani"] = [
                    {
                        "id": "b1", "seq": 1, "artista": "Giorgia", "titolo": "Girasole",
                        "anno": "1999", "chiave": "giorgia::girasole", "stato": "approvato",
                        "scelto": 0,
                        "candidati": [{"id": "vid11111111", "canale": "Giorgia", "durata": 240, "movimento": 22.1, "classe": "video"}],
                    },
                    {
                        "id": "b2", "seq": 2, "artista": "Pino", "titolo": "Vecchia",
                        "anno": "1995", "chiave": "pino::vecchia", "stato": "scartato",
                        "scelto": None, "candidati": [],
                    },
                ]
                archivio.salva_progetto(pa)

                pb = archivio.crea_progetto("Lista B", "anni 2000")
                pb["brani"] = [
                    {
                        "id": "b1", "seq": 1, "artista": "Giorgia", "titolo": "Girasole (Official)",
                        "anno": "1999", "chiave": "giorgia::girasole", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "vid11111111", "classe": "video"}],
                    },
                    {
                        "id": "b2", "seq": 2, "artista": "883", "titolo": "Gli anni",
                        "anno": "1995", "chiave": "883::gli anni", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "vid22222222", "classe": "video"}],
                    },
                ]
                archivio.salva_progetto(pb)

                csv_out = esporta_csv(pa)
                self.assertTrue(csv_out.startswith("\ufeffPosizione;Artista;Titolo;"))
                self.assertIn("https://www.youtube.com/watch?v=vid11111111", csv_out)

                rep = esporta_report_mancanti(pa)
                self.assertIn("Pino - Vecchia - 1995  [scartato]", rep)

                merged = unisci_progetti(pa, pb, "Unita A+B", archivio.crea_progetto, archivio.salva_progetto)
                self.assertEqual(merged["totale"], 3)
                self.assertEqual(merged["doppioni_saltati"], 1)

                bak = crea_backup_json(archivio.progetti_dir(), "0.3.0")
                bak_txt = json.dumps(bak)
                self.assertNotIn("TEST_FAKE_BACKUP_KEY_123", bak_txt)
                self.assertNotIn("SECRET_YT_999", bak_txt)
                self.assertEqual(len(bak["progetti"]), 3)

                rip = ripristina_backup_json(bak, archivio.carica_progetto, archivio.salva_progetto)
                self.assertEqual(rip["importati"], 3)
                self.assertEqual(rip["rinominati"], 3)

                diag = {
                    "playlist_id": "PLtest123456",
                    "playlist_titolo": "Vecchia YT",
                    "tracce": [
                        {"pos": 1, "id": "vid11111111", "titolo_raw": "Giorgia - Girasole", "artista": "Giorgia", "titolo": "Girasole", "anno": "", "canale": "Giorgia", "durata": 200, "stato_doc": "ok_video", "movimento": 25.0, "frame_ok": True},
                        {"pos": 2, "id": "vid11111111", "titolo_raw": "Giorgia - Girasole", "artista": "Giorgia", "titolo": "Girasole", "anno": "", "canale": "Giorgia", "durata": 200, "stato_doc": "doppione", "movimento": None, "frame_ok": False},
                        {"pos": 3, "id": "vid44444444", "titolo_raw": "883 - Nord Sud", "artista": "883", "titolo": "Nord Sud", "anno": "", "canale": "883 - Topic", "durata": 210, "stato_doc": "fermo_audio", "movimento": 0.2, "frame_ok": True},
                        {"pos": 4, "id": "vid55555555", "titolo_raw": "[Deleted video]", "artista": "", "titolo": "(Video non disponibile)", "anno": "", "canale": "", "durata": 0, "stato_doc": "non_disponibile", "movimento": None, "frame_ok": False},
                    ],
                }
                proj_rip = crea_progetto_riparazione(diag, "Riparata", archivio.crea_progetto, archivio.salva_progetto)
                self.assertEqual(len(proj_rip["brani"]), 3)
                self.assertEqual(proj_rip["brani"][0]["stato"], "approvato")
                self.assertEqual(proj_rip["brani"][1]["stato"], "da_cercare")
                self.assertEqual(proj_rip["brani"][2]["stato"], "errore")
            finally:
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env


class TestErsatzTV(unittest.TestCase):
    def test_pulisci_nome_e_nfo(self) -> None:
        self.assertEqual(pulisci_nome_windows('AC/DC: Back? *Live*. '), "AC DC Back Live")
        self.assertEqual(pulisci_nome_windows("CON"), "_CON")
        nfo = genera_nfo_xml("Giorgia & Friends", "Girasole <Live>", "1999", tag_cartella="MiaCartella")
        self.assertIn("<musicvideo>", nfo)
        self.assertIn("<artist>Giorgia &amp; Friends</artist>", nfo)
        self.assertIn("<title>Giorgia &amp; Friends - Girasole &lt;Live&gt;</title>", nfo)
        self.assertIn("<year>1999</year>", nfo)
        self.assertIn("<tag>MiaCartella</tag>", nfo)

    def test_prepara_applica_conflitti_e_annulla(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            media_dir = tmp_path / "media"
            media_dir.mkdir()
            undo_file = tmp_path / "undo_ersatztv.json"

            f1 = media_dir / "Diodato - Fai Rumore [tPv9ZfXmFWU].mp4"
            f2 = media_dir / "883 - Gli anni (Official Video).mp4"
            f3 = media_dir / "altro_clip_sconosciuto.mkv"
            for f in (f1, f2, f3):
                f.write_bytes(b"fake")

            proj = {
                "nome": "Test Ersatz",
                "brani": [
                    {
                        "id": "b1", "seq": 1, "artista": "Diodato", "titolo": "Fai rumore",
                        "anno": "2020", "chiave": "diodato::fai rumore", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "tPv9ZfXmFWU"}],
                    },
                    {
                        "id": "b2", "seq": 2, "artista": "883", "titolo": "Gli anni",
                        "anno": "1995", "chiave": "883::gli anni", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "vid22222222"}],
                    },
                    {
                        "id": "b3", "seq": 3, "artista": "Giorgia", "titolo": "Girasole",
                        "anno": "1999", "chiave": "giorgia::girasole", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "vid33333333"}],
                    },
                ],
            }

            def fake_ffprobe(path: Path, _exe, **_kwargs):
                if path.name.startswith("883"):
                    return {
                        "controllato": True, "ha_video": True, "ha_audio": False,
                        "video_codec": "h264", "audio_codec": "", "risoluzione": "1280x720",
                        "durata_sec": 220, "ok": False, "errore": "Manca l'audio (muto).",
                    }
                return {
                    "controllato": True, "ha_video": True, "ha_audio": True,
                    "video_codec": "h264", "audio_codec": "aac", "risoluzione": "1920x1080",
                    "durata_sec": 210, "ok": True, "errore": "",
                }

            with mock.patch("ersatztv.cerca_ffprobe", return_value="ffprobe.exe"), \
                 mock.patch("ersatztv.verifica_video_ffprobe", side_effect=fake_ffprobe):
                piano = prepara_piano_ersatztv(proj, str(media_dir), verifica_media=True)

            self.assertEqual(piano["totale_file"], 3)
            self.assertEqual(piano["abbinati"], 2)
            self.assertEqual(piano["non_abbinati"], 1)
            self.assertEqual(piano["conflitti"], 0)
            self.assertEqual(piano["media_ko"], 1)
            self.assertEqual(len(piano["mancanti_da_scaricare"]), 1)
            self.assertEqual(piano["mancanti_da_scaricare"][0]["titolo"], "Girasole")

            esito_def = applica_piano_ersatztv(proj, str(media_dir), undo_file)
            self.assertEqual(esito_def["rinominati"], 2)
            self.assertEqual(esito_def["nfo_creati"], 0)
            self.assertFalse((media_dir / "Diodato - Fai rumore.nfo").exists())
            annulla_ultima_rinomina(undo_file)

            esito = applica_piano_ersatztv(proj, str(media_dir), undo_file, crea_nfo=True)
            self.assertEqual(esito["rinominati"], 2)
            self.assertEqual(esito["nfo_creati"], 2)
            self.assertTrue((media_dir / "Diodato - Fai rumore.mp4").is_file())
            self.assertTrue((media_dir / "Diodato - Fai rumore.nfo").is_file())
            nfo_content = (media_dir / "Diodato - Fai rumore.nfo").read_text(encoding="utf-8")
            self.assertIn("<title>Diodato - Fai rumore</title>", nfo_content)
            self.assertIn("<tag>media</tag>", nfo_content)
            self.assertTrue((media_dir / "883 - Gli anni.mp4").is_file())
            self.assertTrue((media_dir / "registro_ersatztv.csv").is_file())
            self.assertTrue(f3.is_file())

            # Annulla ultima rinomina ripristina i nomi originali
            undo_res = annulla_ultima_rinomina(undo_file)
            self.assertEqual(undo_res["ripristinati"], 2)
            self.assertTrue(f1.is_file())
            self.assertTrue(f2.is_file())
            self.assertFalse(undo_file.is_file())

            # Conflitto di nome: due file che finirebbero su "Diodato - Fai rumore.mp4"
            dup = media_dir / "copia [tPv9ZfXmFWU].mp4"
            dup.write_bytes(b"dup")
            piano_conf = prepara_piano_ersatztv(proj, str(media_dir), verifica_media=False)
            self.assertEqual(piano_conf["conflitti"], 2)
            with self.assertRaises(ValueError):
                applica_piano_ersatztv(proj, str(media_dir), undo_file)
            self.assertTrue(f1.is_file())
            self.assertTrue(dup.is_file())

    def test_mescola_intelligente_e_genera_da_artisti(self) -> None:
        brani = [
            {"id": "b1", "seq": 1, "artista": "883", "titolo": "Gli anni"},
            {"id": "b2", "seq": 2, "artista": "883", "titolo": "Hanno ucciso l'uomo ragno"},
            {"id": "b3", "seq": 3, "artista": "Giorgia", "titolo": "Girasole"},
            {"id": "b4", "seq": 4, "artista": "Giorgia", "titolo": "Di sole e d'azzurro"},
            {"id": "b5", "seq": 5, "artista": "Vasco Rossi", "titolo": "Sally"},
            {"id": "b6", "seq": 6, "artista": "Vasco Rossi", "titolo": "Albachiara"},
        ]
        mescolati = mescola_intelligente_brani(brani)
        self.assertEqual(len(mescolati), 6)
        self.assertEqual([b["seq"] for b in mescolati], [1, 2, 3, 4, 5, 6])
        for i in range(len(mescolati) - 1):
            self.assertNotEqual(mescolati[i]["artista"], mescolati[i + 1]["artista"])

        fake_yt_883 = json.dumps({
            "entries": [
                {"id": "a1111111111", "title": "883 - Gli anni (Official Video)", "channel": "883VEVO", "duration": 250},
                {"id": "a2222222222", "title": "883 - Nord Sud (Lyrics)", "channel": "Random", "duration": 220},
                {"id": "a3333333333", "title": "883 - Come mai", "channel": "883 - Topic", "duration": 240},
            ]
        })
        fake_yt_giorgia = json.dumps({
            "entries": [
                {"id": "g1111111111", "title": "Giorgia - Girasole (Videoclip Ufficiale)", "channel": "GiorgiaVEVO", "duration": 230},
            ]
        })

        def fake_run(cmd, **_kwargs):
            q = cmd[-1]
            out = fake_yt_883 if "883" in q else fake_yt_giorgia
            return mock.Mock(returncode=0, stdout=out, stderr="")

        with mock.patch("strumenti.cerca_ytdlp", return_value="yt-dlp.exe"), \
             mock.patch("strumenti.subprocess.run", side_effect=fake_run):
            res = genera_da_artisti("883, Giorgia", numero=10)
        self.assertEqual(res["artisti"], ["883", "Giorgia"])
        self.assertEqual(res["totale"], 2)
        self.assertIn("883 - Gli anni", res["testo"])
        self.assertIn("Giorgia - Girasole", res["testo"])
        self.assertNotIn("Nord Sud", res["testo"])
        self.assertNotIn("Come mai", res["testo"])


class TestSoloMusicaELauncher(unittest.TestCase):
    def test_launcher_rinominato(self) -> None:
        base = Path(__file__).parent
        self.assertTrue((base / "PlaylistStudio.bat").is_file())
        self.assertFalse((base / "Avvia.bat").exists())
        self.assertTrue((base / "requirements.txt").is_file())
        self.assertTrue((base / ".github" / "workflows" / "ci.yml").is_file())

    def test_configurazione_exe_e_release(self) -> None:
        base = Path(__file__).parent
        spec = (base / "PlaylistStudio.spec").read_text(encoding="utf-8")
        rel = (base / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("ytmusicapi", spec)
        self.assertIn("ui/icon.ico", spec)
        self.assertIn("console=False", spec)
        self.assertIn("PlaylistStudio.spec", rel)
        self.assertIn("SHA256SUMS.txt", rel)
        self.assertTrue(ps_app.UI_DIR.is_dir())

    def test_punteggio_modalita_audio_vs_video(self) -> None:
        topic = {"title": "883 - Gli anni", "channel": "883 - Topic", "duration": 240}
        clip = {"title": "883 - Gli anni (Official Video)", "channel": "883VEVO", "duration": 240}
        karaoke = {"title": "883 - Gli anni (Karaoke)", "channel": "Random", "duration": 240}

        p_topic_audio, _ = punteggio_candidato("883", "Gli anni", topic, modalita="audio")
        p_clip_audio, _ = punteggio_candidato("883", "Gli anni", clip, modalita="audio")
        p_kar_audio, _ = punteggio_candidato("883", "Gli anni", karaoke, modalita="audio")
        p_topic_video, _ = punteggio_candidato("883", "Gli anni", topic, modalita="video")

        self.assertGreater(p_topic_audio, p_clip_audio)
        self.assertGreater(p_clip_audio, p_kar_audio)
        self.assertLess(p_topic_video, 0)

    def test_modalita_audio_api_e_libreria_ffprobe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            try:
                core = ps_app.Core()
                crea = core.api_progetto_crea({"nome": "Solo Audio", "modalita": "audio"})
                pid = crea["progetto"]["id"]
                self.assertEqual(crea["progetto"]["modalita"], "audio")

                # Switch modalità e verifica approvazione classe 'audio_ok'
                core.api_progetto_modalita({"project_id": pid, "modalita": "video"})
                sw = core.api_progetto_modalita({"project_id": pid, "modalita": "audio"})
                self.assertEqual(sw["progetto"]["modalita"], "audio")

                def _imposta_brano(p):
                    p["brani"] = [{
                        "id": "b1", "seq": 1, "artista": "883", "titolo": "Gli anni",
                        "anno": "1995", "chiave": "883::gli anni", "stato": "da_rivedere",
                        "scelto": 0,
                        "candidati": [{
                            "id": "a1111111111",
                            "classe": "audio_ok",
                            "punteggio": 85,
                            "motivi": ["Canale - Topic (master studio)"],
                        }],
                    }]

                core._aggiorna_progetto(pid, _imposta_brano)
                app_res = core.api_approva_probabili({"project_id": pid})
                self.assertEqual(app_res["approvati_ora"], 1)

                # Controllo libreria audio (.opus / .mp3) con ffprobe simulato
                audio_dir = Path(tmp) / "musica"
                audio_dir.mkdir()
                (audio_dir / "883 - Gli anni [a1111111111].opus").write_bytes(b"fakeopus")
                fake_audio_probe = {
                    "controllato": True, "ha_video": False, "ha_audio": True,
                    "video_codec": "", "audio_codec": "opus", "risoluzione": "",
                    "bitrate_kbps": 160, "durata_sec": 240, "ok": True, "errore": "",
                }
                with mock.patch("ersatztv.cerca_ffprobe", return_value="ffprobe.exe"), \
                     mock.patch("ersatztv.verifica_video_ffprobe", return_value=fake_audio_probe):
                    piano = prepara_piano_ersatztv(app_res["progetto"], str(audio_dir), verifica_media=True)
                self.assertEqual(piano["modalita"], "audio")
                self.assertEqual(piano["totale_file"], 1)
                self.assertEqual(piano["media_ko"], 0)
                self.assertEqual(piano["voci"][0]["media"]["bitrate_kbps"], 160)

                # Rimozione singolo brano e rinumerazione seq
                rem_p = core.api_progetto_crea({"nome": "Rimozione Test"})["progetto"]
                core.api_lista_importa({
                    "project_id": rem_p["id"],
                    "testo": "Giorgia - Girasole\n883 - Gli anni\nNegramaro - Estate",
                })
                rem_res = core.api_brano_rimuovi({"project_id": rem_p["id"], "brano_id": "b2"})
                self.assertEqual(len(rem_res["progetto"]["brani"]), 2)
                self.assertEqual([b["seq"] for b in rem_res["progetto"]["brani"]], [1, 2])
                self.assertEqual(rem_res["progetto"]["brani"][1]["artista"], "Negramaro")
            finally:
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env


class TestFixRevisioneClaude(unittest.TestCase):
    def test_difetto1_nfo_spento_default_e_tag_cartella(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            try:
                tmp_path = Path(tmp)
                media_dir = tmp_path / "Italiane 1995-2010"
                media_dir.mkdir()
                (media_dir / "Giorgia - Girasole [g1111111111].mp4").write_bytes(b"fake")
                undo_file = tmp_path / "undo_ersatztv.json"

                core = ps_app.Core()
                crea = core.api_progetto_crea({"nome": "Italiane 1995-2010"})
                pid = crea["progetto"]["id"]

                def _imposta(p):
                    p["brani"] = [{
                        "id": "b1", "seq": 1, "artista": "Giorgia", "titolo": "Girasole",
                        "anno": "1999", "chiave": "giorgia::girasole", "stato": "approvato",
                        "scelto": 0, "candidati": [{"id": "g1111111111", "classe": "video"}],
                    }]

                proj = core._aggiorna_progetto(pid, _imposta)

                # Default applica_piano_ersatztv: nessun .nfo creato
                esito_fn = applica_piano_ersatztv(proj, str(media_dir), undo_file)
                self.assertEqual(esito_fn["nfo_creati"], 0)
                self.assertFalse((media_dir / "Giorgia - Girasole.nfo").exists())

                # Ripristina nome originale per testare anche api_ersatztv_applica senza crea_nfo
                annulla_ultima_rinomina(undo_file)
                esito_api = core.api_ersatztv_applica({"project_id": pid, "cartella": str(media_dir)})
                self.assertEqual(esito_api["esito"]["nfo_creati"], 0)
                self.assertFalse((media_dir / "Giorgia - Girasole.nfo").exists())

                # Se abilitato esplicitamente crea_nfo=True: <title>Artista - Titolo</title> e <tag>NomeCartella</tag>
                annulla_ultima_rinomina(undo_file)
                esito_on = applica_piano_ersatztv(proj, str(media_dir), undo_file, crea_nfo=True)
                self.assertEqual(esito_on["nfo_creati"], 1)
                nfo_txt = (media_dir / "Giorgia - Girasole.nfo").read_text(encoding="utf-8")
                self.assertIn("<title>Giorgia - Girasole</title>", nfo_txt)
                self.assertIn("<artist>Giorgia</artist>", nfo_txt)
                self.assertIn("<year>1999</year>", nfo_txt)
                self.assertIn("<tag>Italiane 1995-2010</tag>", nfo_txt)

                # Verifica diretta genera_nfo_xml con tag_cartella
                xml_dir = genera_nfo_xml("883", "Gli anni", "1995", tag_cartella="Italiane 1995-2010")
                self.assertIn("<title>883 - Gli anni</title>", xml_dir)
                self.assertIn("<tag>Italiane 1995-2010</tag>", xml_dir)

                # UI: #chkCreaNfo spento di base e avviso visibile accanto
                html_txt = (Path(__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
                m_chk = next(
                    (line for line in html_txt.splitlines() if 'id="chkCreaNfo"' in line),
                    "",
                )
                self.assertTrue(m_chk)
                self.assertNotIn("checked", m_chk)
                self.assertIn("non serve", html_txt.lower())
            finally:
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env

    def test_difetto2_ricerca_e_upload_non_perdono_modifiche_concorrenti(self) -> None:
        from ricerca import MotoreRicerca
        from youtube_sync import MotoreUpload

        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            try:
                core = ps_app.Core()
                crea = core.api_progetto_crea({"nome": "Concorrenza Test"})
                pid = crea["progetto"]["id"]
                core.api_lista_importa({
                    "project_id": pid,
                    "testo": "Artista1 - Brano1\nArtista2 - Brano2\nArtista3 - Brano3\nArtista4 - Brano4",
                })

                # Pre-imposta un candidato finto su b2 così l'utente può approvarlo durante la ricerca
                def _prep_b2(p):
                    p["brani"][1]["candidati"] = [{"id": "b2222222222", "classe": "video", "punteggio": 80, "movimento": 20.0}]
                    p["brani"][1]["scelto"] = 0

                core._aggiorna_progetto(pid, _prep_b2)

                b1_in_volo = threading.Event()
                sblocca_b1 = threading.Event()
                b4_in_volo = threading.Event()
                sblocca_b4 = threading.Event()

                def fake_cerca(artista, titolo, _fdir, **_kwargs):
                    if titolo == "Brano1":
                        b1_in_volo.set()
                        sblocca_b1.wait(timeout=5)
                    elif titolo == "Brano4":
                        b4_in_volo.set()
                        sblocca_b4.wait(timeout=5)
                    return [{
                        "id": f"id_{titolo.lower()[:8]}".ljust(11, "x"),
                        "titolo": f"{artista} - {titolo} (Official Video)",
                        "canale": f"{artista}VEVO",
                        "durata": 210,
                        "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                        "punteggio": 80,
                        "motivi": ["Titolo videoclip"],
                        "movimento": 25.0,
                        "classe": "video",
                        "frame_ok": True,
                    }]

                with mock.patch("ricerca.cerca_su_youtube", side_effect=fake_cerca), \
                     mock.patch("ricerca.cerca_ytdlp", return_value="yt-dlp.exe"), \
                     mock.patch.object(MotoreRicerca, "PAUSA_SECONDI", 0):
                    self.assertTrue(core.motore.avvia(pid))
                    self.assertTrue(b1_in_volo.wait(timeout=5))
                    # Mentre b1 è in ricerca: approvo b2, scarto b3, aggiungo b5
                    core.api_brano_aggiorna({"project_id": pid, "brano_id": "b2", "stato": "approvato"})
                    core.api_brano_aggiorna({"project_id": pid, "brano_id": "b3", "stato": "scartato"})
                    core.api_lista_importa({"project_id": pid, "testo": "Artista5 - Brano5"})
                    sblocca_b1.set()

                    # Mentre b4 è in ricerca: l'utente approva proprio b4 in anticipo
                    self.assertTrue(b4_in_volo.wait(timeout=5))
                    core.api_brano_aggiorna({"project_id": pid, "brano_id": "b4", "stato": "approvato"})
                    sblocca_b4.set()

                    if core.motore._thread:
                        core.motore._thread.join(timeout=8)

                finale = archivio.carica_progetto(pid)
                self.assertIsNotNone(finale)
                by_id = {b["id"]: b for b in finale["brani"]}
                self.assertIn("b5", by_id)
                self.assertEqual(by_id["b2"]["stato"], "approvato")
                self.assertEqual(by_id["b3"]["stato"], "scartato")
                self.assertEqual(by_id["b4"]["stato"], "approvato")
                self.assertEqual(by_id["b1"]["stato"], "da_rivedere")

                # Test MotoreUpload concorrente
                crea_u = core.api_progetto_crea({"nome": "Upload Concorrente"})
                pid_u = crea_u["progetto"]["id"]
                core.api_lista_importa({"project_id": pid_u, "testo": "Giorgia - Girasole"})

                def _approva_u(p):
                    p["brani"][0]["stato"] = "approvato"
                    p["brani"][0]["scelto"] = 0
                    p["brani"][0]["candidati"] = [{"id": "vid11111111", "classe": "video"}]

                core._aggiorna_progetto(pid_u, _approva_u)
                archivio.ytmusic_auth_file().write_text('{"Cookie": "ok"}', encoding="utf-8")

                class FakeYTMusic:
                    def __init__(self, _path):
                        pass

                    def create_playlist(self, **_kwargs):
                        # Durante la chiamata di rete l'utente aggiunge un brano
                        core.api_lista_importa({"project_id": pid_u, "testo": "883 - Gli anni"})
                        return "PLnuova123456"

                    def add_playlist_items(self, _pid, videoIds=None, duplicates=False):
                        return {"status": "STATUS_SUCCEEDED"}

                fake_ytm_mod = mock.Mock(YTMusic=FakeYTMusic)
                fake_yt_read = {
                    "playlist_id": "PLnuova123456",
                    "titolo": "Upload Concorrente",
                    "fonte": "ytmusicapi",
                    "tracks": [{"id": "vid11111111", "title": "Giorgia - Girasole"}],
                }
                with mock.patch.dict("sys.modules", {"ytmusicapi": fake_ytm_mod}), \
                     mock.patch("youtube_sync.ytmusicapi_disponibile", return_value=True), \
                     mock.patch("youtube_sync._leggi_con_ytmusicapi", return_value=fake_yt_read), \
                     mock.patch("youtube_sync.PAUSA_BATCH_SEC", 0):
                    core.uploader.avvia(pid_u, titolo="Upload Concorrente")
                    if core.uploader._thread:
                        core.uploader._thread.join(timeout=8)

                finale_u = archivio.carica_progetto(pid_u)
                self.assertEqual(finale_u["playlist_youtube_id"], "PLnuova123456")
                self.assertEqual(len(finale_u["brani"]), 2)
                self.assertEqual(finale_u["brani"][1]["titolo"], "Gli anni")
                self.assertIn("ultima_verifica", finale_u)
            finally:
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env

    def test_difetto3_abbinamento_titolo_lungo_ambiguita_e_commerciale_e_prefissi(self) -> None:
        from lista import _estrai_da_riga

        # & equivalente a "e"
        self.assertEqual(
            normalizza_chiave("Paola & Chiara", "Vamos a bailar"),
            normalizza_chiave("Paola e Chiara", "Vamos a bailar"),
        )
        # Prefisso numerico iniziale "094 - " non letto come artista, mentre "883 - Gli anni" resta "883"
        self.assertEqual(_estrai_da_riga("094 - Vasco Rossi - Vivere"), ("Vasco Rossi", "Vivere", ""))
        self.assertIsNone(_estrai_da_riga("094 - Vivere"))
        self.assertEqual(_estrai_da_riga("883 - Gli anni - 1995"), ("883", "Gli anni", "1995"))

        with tempfile.TemporaryDirectory() as tmp:
            media_dir = Path(tmp) / "clip"
            media_dir.mkdir()

            files = [
                "Vasco Rossi - Vivere una favola (Official Video).mp4",
                "Paola & Chiara - Vamos a bailar.mp4",
                "094 - Vasco Rossi - Vivere.mp4",
                "883 - Gli anni (Official Video).mp4",
                "Artista X - Amore Cuore remix.mp4",
            ]
            for fn in files:
                (media_dir / fn).write_bytes(b"fake")

            proj = {
                "nome": "Test Match",
                "brani": [
                    {
                        "id": "b1", "seq": 1, "artista": "Vasco Rossi", "titolo": "Vivere",
                        "anno": "1993", "chiave": normalizza_chiave("Vasco Rossi", "Vivere"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_viv_111"}],
                    },
                    {
                        "id": "b2", "seq": 2, "artista": "Vasco Rossi", "titolo": "Vivere una favola",
                        "anno": "1987", "chiave": normalizza_chiave("Vasco Rossi", "Vivere una favola"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_fav_222"}],
                    },
                    {
                        "id": "b3", "seq": 3, "artista": "Paola e Chiara", "titolo": "Vamos a bailar",
                        "anno": "2000", "chiave": normalizza_chiave("Paola e Chiara", "Vamos a bailar"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_pao_333"}],
                    },
                    {
                        "id": "b4", "seq": 4, "artista": "883", "titolo": "Gli anni",
                        "anno": "1995", "chiave": normalizza_chiave("883", "Gli anni"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_883_444"}],
                    },
                    {
                        "id": "b5", "seq": 5, "artista": "Artista X", "titolo": "Amore",
                        "anno": "2001", "chiave": normalizza_chiave("Artista X", "Amore"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_ax1_555"}],
                    },
                    {
                        "id": "b6", "seq": 6, "artista": "Artista X", "titolo": "Cuore",
                        "anno": "2002", "chiave": normalizza_chiave("Artista X", "Cuore"),
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "vid_ax2_666"}],
                    },
                ],
            }

            piano = prepara_piano_ersatztv(proj, str(media_dir), verifica_media=False)
            by_name = {v["nome_attuale"]: v for v in piano["voci"]}

            # Titolo più lungo vince su "Vivere"
            self.assertEqual(
                by_name["Vasco Rossi - Vivere una favola (Official Video).mp4"]["nome_nuovo"],
                "Vasco Rossi - Vivere una favola.mp4",
            )
            # & = e
            self.assertEqual(
                by_name["Paola & Chiara - Vamos a bailar.mp4"]["nome_nuovo"],
                "Paola e Chiara - Vamos a bailar.mp4",
            )
            # 094 - tolto
            self.assertEqual(
                by_name["094 - Vasco Rossi - Vivere.mp4"]["nome_nuovo"],
                "Vasco Rossi - Vivere.mp4",
            )
            # 883 preservato
            self.assertEqual(
                by_name["883 - Gli anni (Official Video).mp4"]["nome_nuovo"],
                "883 - Gli anni.mp4",
            )
            # Caso dubbio segnalato e NON rinominato
            amb = by_name["Artista X - Amore Cuore remix.mp4"]
            self.assertEqual(amb["abbinamento"], "ambiguo")
            self.assertFalse(amb["da_rinominare"])
            self.assertTrue(amb.get("motivo_ambiguo") or amb.get("motivo_conflitto"))

    def test_difetto4_undo_incrementale_su_errore_e_conservato_se_saltati(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            media_dir = tmp_path / "media"
            media_dir.mkdir()
            undo_file = tmp_path / "undo_ersatztv.json"

            f1 = media_dir / "Giorgia - Girasole [g1111111111].mp4"
            f2 = media_dir / "883 - Gli anni [a2222222222].mp4"
            f1.write_bytes(b"uno")
            f2.write_bytes(b"due")

            proj = {
                "nome": "Test Undo Errore",
                "brani": [
                    {
                        "id": "b1", "seq": 1, "artista": "Giorgia", "titolo": "Girasole",
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "g1111111111"}],
                    },
                    {
                        "id": "b2", "seq": 2, "artista": "883", "titolo": "Gli anni",
                        "stato": "approvato", "scelto": 0, "candidati": [{"id": "a2222222222"}],
                    },
                ],
            }

            import ersatztv as mod_et
            orig_rinomina = mod_et._rinomina_sicura_windows
            chiamate = {"n": 0}

            def rinomina_con_blocco(src: Path, dst: Path) -> None:
                chiamate["n"] += 1
                if chiamate["n"] == 2:
                    raise PermissionError("File in uso da altro programma")
                orig_rinomina(src, dst)

            with mock.patch("ersatztv._rinomina_sicura_windows", side_effect=rinomina_con_blocco):
                with self.assertRaises(Exception) as ctx:
                    applica_piano_ersatztv(proj, str(media_dir), undo_file)

            self.assertIn("1", str(ctx.exception))
            self.assertTrue(undo_file.is_file())
            self.assertTrue((media_dir / "883 - Gli anni.mp4").is_file())

            # Ora annulla deve ripristinare il primo file
            res_undo = annulla_ultima_rinomina(undo_file)
            self.assertEqual(res_undo["ripristinati"], 1)
            self.assertEqual(res_undo["saltati"], 0)
            self.assertTrue(f2.is_file())
            self.assertFalse(undo_file.is_file())

            # Caso 2: annullamento con 1 file saltato -> undo_file NON va eliminato
            esito_ok = applica_piano_ersatztv(proj, str(media_dir), undo_file)
            self.assertEqual(esito_ok["rinominati"], 2)
            # Simula blocco sul ripristino di uno dei due file
            blocco = {"n": 0}

            def undo_con_blocco(src: Path, dst: Path) -> None:
                blocco["n"] += 1
                if blocco["n"] == 1:
                    raise PermissionError("Bloccato")
                orig_rinomina(src, dst)

            with mock.patch("ersatztv._rinomina_sicura_windows", side_effect=undo_con_blocco):
                res_part = annulla_ultima_rinomina(undo_file)
            self.assertEqual(res_part["ripristinati"], 1)
            self.assertEqual(res_part["saltati"], 1)
            self.assertTrue(undo_file.is_file())
            rimasti = json.loads(undo_file.read_text(encoding="utf-8"))["rinominati"]
            self.assertEqual(len(rimasti), 1)

    def test_difetto5_approva_tutti_rigoroso_e_parole_intere(self) -> None:
        # "testo" NON deve scattare dentro "Protesto"
        p_protesto, mot_protesto = punteggio_candidato(
            "Vasco Rossi",
            "Protesto",
            {"title": "Vasco Rossi - Protesto (Official Video)", "channel": "VascoVEVO", "duration": 220},
        )
        self.assertGreater(p_protesto, 50)
        self.assertFalse(any("testo" in m.lower() for m in mot_protesto))

        # Parola vietata che fa parte del titolo della canzone cercata non va penalizzata
        p_karaoke_tit, mot_karaoke_tit = punteggio_candidato(
            "Boomdabash",
            "Karaoke",
            {"title": "Boomdabash, Alessandra Amoroso - Karaoke (Official Video)", "channel": "BoomdabashVEVO", "duration": 180},
        )
        self.assertGreater(p_karaoke_tit, 50)
        self.assertFalse(any("parola da evitare" in m.lower() for m in mot_karaoke_tit))

        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("PLAYLIST_STUDIO_DATA")
            os.environ["PLAYLIST_STUDIO_DATA"] = tmp
            try:
                core = ps_app.Core()
                crea_v = core.api_progetto_crea({"nome": "Approva Rigoroso Video", "modalita": "video"})
                pid_v = crea_v["progetto"]["id"]

                def _popola_v(p):
                    p["brani"] = [
                        {
                            "id": "b1", "seq": 1, "artista": "Giorgia", "titolo": "Girasole",
                            "stato": "da_rivedere", "scelto": 0,
                            "candidati": [{
                                "id": "k1111111111", "classe": "video", "punteggio": -65,
                                "durata": 210, "motivi": ["Parola da evitare: karaoke", "Titolo poco coerente"],
                            }],
                        },
                        {
                            "id": "b2", "seq": 2, "artista": "883", "titolo": "Gli anni",
                            "stato": "da_rivedere", "scelto": 0,
                            "candidati": [{
                                "id": "l2222222222", "classe": "video", "punteggio": 10,
                                "durata": 210, "motivi": [],
                            }],
                        },
                        {
                            "id": "b3", "seq": 3, "artista": "Vasco", "titolo": "Sally",
                            "stato": "da_rivedere", "scelto": 0,
                            "candidati": [{
                                "id": "n3333333333", "classe": "video", "punteggio": 55,
                                "durata": 45, "motivi": ["Troppo corto (45s)", "Titolo videoclip"],
                            }],
                        },
                        {
                            "id": "b4", "seq": 4, "artista": "Negramaro", "titolo": "Estate",
                            "stato": "da_rivedere", "scelto": 0,
                            "candidati": [{
                                "id": "o4444444444", "classe": "video", "punteggio": 85,
                                "durata": 235, "motivi": ["Titolo videoclip", "Canale ufficiale/artista"],
                            }],
                        },
                    ]

                core._aggiorna_progetto(pid_v, _popola_v)
                res_v = core.api_approva_probabili({"project_id": pid_v})
                self.assertEqual(res_v["approvati_ora"], 1)
                st_v = {b["id"]: b["stato"] for b in res_v["progetto"]["brani"]}
                self.assertEqual(st_v["b1"], "da_rivedere")
                self.assertEqual(st_v["b2"], "da_rivedere")
                self.assertEqual(st_v["b3"], "da_rivedere")
                self.assertEqual(st_v["b4"], "approvato")
            finally:
                if old_env is None:
                    os.environ.pop("PLAYLIST_STUDIO_DATA", None)
                else:
                    os.environ["PLAYLIST_STUDIO_DATA"] = old_env

    def test_pulizia_nessun_metodo_duplicato_in_app(self) -> None:
        src = (Path(__file__).parent / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        core_cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Core")
        nomi = [n.name for n in core_cls.body if isinstance(n, ast.FunctionDef)]
        duplicati = sorted({nome for nome in nomi if nomi.count(nome) > 1})
        self.assertEqual(duplicati, [], f"Metodi duplicati in Core: {duplicati}")


if __name__ == "__main__":
    unittest.main()
