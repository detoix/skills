"""Run release tools in disposable projects. No credentials, models or published files."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

SKILL = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"A new episode"
        shutil.copytree(SKILL/"template", self.root)
        for module in ("pronunciation.py", "pronunciation_pl.py"):  # new_film.sh brings these from the tts skill
            shutil.copy(SKILL.parent / "tts/scripts" / module, self.root / "tools")
        self.cfg = json.loads((self.root/"film.json").read_text())
        self.cfg.update(slug="episode", title="Inside", language="en", lead=.2, tail_last=.4)
        self.cfg["release"].update(workers=2)
        self.cfg["music"].update(plan={"1":None}, opening_signal=False, outro=False)
        self.put("film.json", self.cfg)
        self.put("script.md", "# Inside\n\n## 1. Door\n(calm)Hello.")
        self.keep = ["raw/decor.bin", "film/plan/source.jpg", "research/rights.md",
                     "out/thumb.jpg", "out/unrelated.mp4", "audio/shorts/original.wav",
                     "audio/effects/original.wav", "audio/auto_001/lines.json"]
        self.discard = ["audio/auto_001/output_001.wav", "audio/takes/output_001_v2.wav",
                        "audio/review.wav","audio/review.json", "audio/asr_cache/test.json",
                        "work/prototype/notes.md", "work/pilots/opening.mp4", "out/review/try.wav",
                        "out/stills/s1.png", "out/.chunks/sample/000.part", "out/episode_v2.mp4",
                        "film/audio/mix_effects.wav", "film/short_test/lines/002.wav", "out/grid.png"]
        for name in self.keep+self.discard:
            self.put(name, "fixture")
        self.master = self.root/"out/episode_v1.mp4"

    def put(self, name, content):
        path = self.root/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(content if isinstance(content,str) else json.dumps(content))

    def make(self, *args, fail=False):
        env = dict(os.environ, FILM_PYTHON=sys.executable)
        env.pop("PUBLISHED", None)
        result = subprocess.run(["make",*args], cwd=self.root, text=True, capture_output=True, env=env)
        self.assertEqual(bool(result.returncode), fail, (result.stdout+result.stderr)[-1450:])
        return result.stderr if fail else result.stdout

    def fixture(self):
        self.put("out/episode_v1.mp4", "test")
        self.put("out/episode.en.srt", "caption")
        self.put("audio/takes/output_001.wav", "selected")
        command = """import release as r, json
from pathlib import Path
inputs=r.inputs('episode')
products={p:r.sha(p) for p in ['out/episode_v1.mp4','out/episode.en.srt']}
r.write(r.SOURCES,''.join(h+'  '+p+'\\n' for p,h in inputs.items()))
r.write(r.RECEIPT,json.dumps(dict(version=1,inputs=inputs,index=r.sha(r.SOURCES),music={},
           videos={'out/episode_v1.mp4':products['out/episode_v1.mp4']},products=products)))
"""
        subprocess.run([sys.executable,"-B","-c","import sys; sys.path.insert(0,'tools'); "+command],
                       cwd=self.root, check=True)

    def test_scoped_cleanup_and_repeat(self):
        self.fixture()
        self.make("clean-after-publication",fail=True)
        self.make("clean-after-publication","PUBLISHED=scheduled",fail=True)
        self.assertIn("work/pilots/opening.mp4",self.make("clean-plan"))
        for path in self.discard:
            self.assertTrue((self.root/path).exists())
        self.make("clean-after-publication","PUBLISHED=1")
        self.assertIn("0 files",self.make("clean-after-publication","PUBLISHED=1"))
        self.make("check-sources")
        for path in self.keep + ["out/episode.en.srt","audio/takes/output_001.wav"]:
            self.assertTrue((self.root/path).exists(), path)
        for path in self.discard + ["out/episode_v1.mp4"]:
            self.assertFalse((self.root/path).exists(), path)

    def test_bad_source_or_changed_movie_blocks_all_deletions(self):
        self.fixture()
        for name in ["script.md", "out/episode_v1.mp4","audio/takes/output_001.wav","sources.sha256"]:
            file = self.root/name
            original = file.read_bytes()
            file.write_bytes(b"changed")
            self.make("clean-after-publication", "PUBLISHED=1",fail=True)
            self.assertTrue((self.root/"audio/review.wav").exists())
            file.write_bytes(original)

    def test_no_links_and_no_unverified_cleanup(self):
        self.make("clean-after-publication","PUBLISHED=1",fail=True)
        self.fixture()
        outside=self.root.parent/"private"
        outside.mkdir()
        (outside/"important").write_text("keep")
        (self.root/"work/link").symlink_to(outside, target_is_directory=True)
        self.make("clean-after-publication","PUBLISHED=1",fail=True)
        self.assertTrue(self.master.exists())
        self.assertTrue((outside/"important").exists())

    def test_interrupted_chromium_profile_only_unlinks_owned_entries(self):
        self.fixture()
        target = self.root.parent / "outside"
        target.write_text("unchanged")
        for directory in ("work/aborted/profil-chromium", "out/.chrome-abc123"):
            location = self.root / directory
            location.mkdir(parents=True)
            (location/"SingletonCookie").symlink_to(target)
            (location/"SingletonSocket").symlink_to(target.parent/"missing")
        self.assertIn("SingletonCookie", self.make("clean-plan"))
        self.make("clean-after-publication", "PUBLISHED=1")
        self.assertEqual(target.read_text(), "unchanged")
        self.assertFalse((self.root/"out/.chrome-abc123").exists())

    def test_missing_stories(self):
        self.cfg["release"]["pairs"]=3
        self.put("film.json",self.cfg)
        self.make("exports", fail=True)
        self.assertFalse((self.root/"release.json").exists())

    def test_number_belongs_to_the_feature(self):
        for name in ("script", "srt", "chapters", "verify"):
            self.put(f"tools/{name}.py", "")
        self.put("tools/check_film.mjs", "")
        self.put("tools/delivery.py", """import json, sys
from pathlib import Path
Path("audio/music_manifest.json").write_text(json.dumps({"package": "", "sources_sha256": {}}))
Path(sys.argv[1]).write_text(Path("film/film.js").read_text())
""")
        self.put("tools/vertical.py", """from pathlib import Path
for name in ("test", "test_social"):
    Path(f"out/short_{name}.mp4").write_text(Path("film/shorts/shorts.js").read_text())
""")
        self.put("film/film.js", "feature")
        self.cfg["shorts"] = {"test": {"endings": {"youtube": {}, "social": {}}}}
        self.put("film.json", self.cfg)
        ready = "Release ready: out/episode_v1.mp4 out/short_test.mp4 out/short_test_social.mp4"
        self.assertEqual(self.make("exports").splitlines()[-1], ready)
        self.assertEqual(self.make("exports").splitlines(), [ready])
        # A new cut of a story keeps the number of the feature.
        self.put("film/shorts/shorts.js", "another story")
        log = self.make("exports").splitlines()
        self.assertEqual((log[0], log[-1]), ("Changed since the release: film/shorts/shorts.js", ready))
        self.assertEqual((self.root/"out/short_test.mp4").read_text(), "another story")
        # A new cut of the feature does not replace the released one.
        receipt = (self.root/"release.json").read_bytes()
        self.put("film/film.js", "another feature")
        self.assertIn("Release stopped: The feature changed.", self.make("exports", fail=True))
        self.assertEqual(self.master.read_text(), "feature")
        self.assertEqual((self.root/"release.json").read_bytes(), receipt)
        self.cfg["release"]["version"] = 2
        self.put("film.json", self.cfg)
        self.assertIn("Release ready: out/episode_v2.mp4", self.make("exports"))
        self.assertEqual((self.root/"out/episode_v2.mp4").read_text(), "another feature")
        self.cfg["release"]["version"] = 1
        self.put("film.json", self.cfg)
        self.assertIn("cannot go back", self.make("exports", fail=True))

    @unittest.skipUnless(os.environ.get("PAPER_RENDER_TESTS"), "needs local Chromium")
    def test_render_clean_rebuild(self):
        rng = np.random.default_rng(42)
        def record(name,text):
            path=self.root/name
            path.parent.mkdir(exist_ok=True,parents=True)
            sf.write(path,rng.normal(0,.05,48000),48000)
            return {"sha256":digest(path),"text":text,"direction":"calm"}
        rec=record("audio/takes/output_001.wav","Hello.")
        self.put("audio/provenance.json",{"takes":{"s1_01":rec}})
        self.put("tools/asr.py",'''from hashlib import sha256
MODEL = {"fixture": True}
def transcribe(paths, verbose=False):
    return [{"text":"Hello.", "words":[{"w":"Hello.","s":0.1,"e":0.9}],
             "path":str(p),"sha256":sha256(p.read_bytes()).hexdigest(),"cached":False} for p in paths], {}
''')
        endings={"youtube":{"text":"See more.","take":"audio/shorts/yt.wav","banner":"Watch"},
                 "social":{"text":"What happened?","take":"audio/shorts/social.wav"}}
        self.put("audio/shorts/provenance.json",{"takes":{k:record(x["take"],x["text"]) for k,x in endings.items()}})
        self.cfg.update(shorts_source="out/episode_v1.mp4",shorts={
            "test":{"title":"Door","parts":[["s1_01",None,None]],"cover":"cover.jpg","endings":endings}})
        self.cfg["release"].update(pairs=1, cover="out/thumb.jpg")
        self.put("film.json",self.cfg)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=1080x1920",
                        "-frames:v","1","-q:v","2","film/cover.jpg"],cwd=self.root,check=True)
        self.make("exports")
        self.assertNotIn("Release: ",self.make("exports"))
        state=json.loads((self.root/"release.json").read_text())
        self.assertEqual(len(state["videos"]),3)
        # Changing a single social ending must not render or renumber the other two movies.
        yt = self.root / "out/short_test.mp4"
        stamp = yt.stat().st_mtime_ns
        endings["social"]["text"] = "New last line."
        selected = json.loads((self.root/"audio/shorts/provenance.json").read_text())
        selected["takes"]["social"] = record(endings["social"]["take"], endings["social"]["text"])
        self.put("audio/shorts/provenance.json", selected)
        self.put("film.json", self.cfg)
        log = self.make("exports")
        for stage in ("video-feature", "audio-feature", "video-short-test"):
            self.assertIn(f"Reused {stage}\n", log)
        self.assertIn("Building video-short-test_social", log)
        self.assertEqual(stamp, yt.stat().st_mtime_ns)
        self.assertEqual(digest(yt), state["videos"]["out/short_test.mp4"])
        self.assertEqual(digest(self.master), state["videos"]["out/episode_v1.mp4"])
        self.cfg["release"]["version"] = 2
        self.cfg["shorts_source"] = "out/episode_v2.mp4"
        self.put("film.json", self.cfg)
        log = self.make("exports")
        self.assertEqual(log.count("Reused video-"), 3)
        self.assertNotIn("Building video-", log)
        # Simulate a missing receipt following a completed render.
        (self.root/"release.json").unlink()
        log = self.make("exports")
        self.assertEqual(log.count("Reused video-"), 3)
        self.assertEqual(log.count("Reused audio-"), 3)
        state=json.loads((self.root/"release.json").read_text())
        self.make("clean-after-publication","PUBLISHED=1")
        for p in state["videos"]:
            self.assertFalse((self.root/p).exists())
        for p in ("film/cover.jpg","out/short_test_thumb.jpg","audio/takes/output_001.wav",
                  "out/episode.en.srt","out/short_test_social.en.srt","audio/shorts/yt.wav"):
            self.assertTrue((self.root/p).exists())
        self.make("exports")
        again=json.loads((self.root/"release.json").read_text())
        self.assertEqual(state["inputs"],again["inputs"])
        self.assertEqual(set(state["videos"]),set(again["videos"]))
        for p in again["videos"]:
            self.assertEqual(digest(self.root/p),again["videos"][p])


if __name__=="__main__":
    unittest.main()
