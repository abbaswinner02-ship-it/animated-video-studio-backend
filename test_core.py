import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import captions_from_words, timestamp, j2v_create_movie

class CoreTests(unittest.TestCase):
    def test_timestamp_format(self):
        self.assertEqual(timestamp(1.234), "00:00:01,234")
        self.assertEqual(timestamp(1.234, True), "00:00:01.234")

    def test_word_timed_srt_and_vtt(self):
        words=[
            {"type":"word","text":"Hello","start":0.0,"end":0.4},
            {"type":"spacing","text":" "},
            {"type":"word","text":"world!","start":0.45,"end":0.9},
        ]
        srt,vtt=captions_from_words(words)
        self.assertIn("00:00:00,000 --> 00:00:00,900",srt)
        self.assertIn("Hello world!",srt)
        self.assertTrue(vtt.startswith("WEBVTT\n\n"))
        self.assertIn("00:00:00.000 --> 00:00:00.900",vtt)

    def test_j2v_movie_rejects_over_60s(self):
        with self.assertRaises(Exception):
            j2v_create_movie(["https://example.com/a.mp4"],[61],"https://example.com/a.mp3","",None,"test")

if __name__ == "__main__": unittest.main()
