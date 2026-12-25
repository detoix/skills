"""Illustration tools in a disposable project. The generators are stand-ins that only write files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
CODEX = '''#!{python}
import re, sys
from pathlib import Path
from PIL import Image
root, prompt = Path(sys.argv[sys.argv.index("-C") + 1]), next(a for a in sys.argv if "image_gen" in a)
refs = [Path(sys.argv[i + 1]).name for i, a in enumerate(sys.argv) if a == "-i"]
names = re.findall(r"(raw/\\S+\\.png):", prompt)
with (root / "orders.txt").open("a") as f:
    print(*names, "<-", *refs, file=f)
if "BROKE" in prompt:
    sys.exit("You've hit your usage limit")
for name in names:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", (800, 1200), (0, 0, 0, 0))
    im.paste((200, 90, 60, 255), (200, 100, 600, 1100))
    (im.convert("RGB").resize((1672, 941)) if "/plan/" in name else im).save(root / name)
'''
AGY = '''#!{python}
import re, sys
from pathlib import Path
from PIL import Image
name = re.search(r"Name the image file (\\w+)", sys.argv[2])[1]
folder = Path.home() / ".gemini/antigravity-cli/brain/1"
folder.mkdir(parents=True, exist_ok=True)
Image.new("RGB", (1344, 756), (40, 60, 90)).save(folder / (name + "_17.jpg"))
'''


class Images(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root = home / "film"
        shutil.copytree(SKILL / "template", self.root)
        for name, code in (("codex", CODEX), ("agy", AGY)):
            (home / name).write_text(code.format(python=sys.executable))
            (home / name).chmod(0o755)
        self.env = dict(os.environ, HOME=str(home), PATH=f"{home}:{os.environ['PATH']}")

    def run_tool(self, name, *args, code=0):
        r = subprocess.run([sys.executable, "-B", f"tools/{name}.py", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def assets(self, text):
        (self.root / "prompts/assets.txt").write_text(text)

    def test_orders_only_missing_images_once_their_references_exist(self):
        self.assets("# crew cutout\n! The same sailor.\nstands | a sailor | 0.7\nrows | the sailor rowing\n"
                    "# face cutout stands\nhead | his head\n# deck backdrop\ndawn | an empty deck\n")
        self.assertIn("0/2  stands rows", self.run_tool("illustrate"))
        self.assertFalse((self.root / "orders.txt").exists())
        (self.root / "raw").mkdir(exist_ok=True)
        Image.new("RGB", (9, 9)).save(self.root / "raw/rows.png")
        out = self.run_tool("illustrate", "--order")
        self.assertIn("rows has no transparent background", out)
        orders = (self.root / "orders.txt").read_text().splitlines()
        self.assertCountEqual(orders, ["raw/stands.png <-", "raw/plan/dawn.png <-", "raw/head.png <- stands.png"])
        self.assertGreater(orders.index("raw/head.png <- stands.png"), orders.index("raw/stands.png <-"))
        self.run_tool("illustrate", "--order")
        self.assertEqual(len((self.root / "orders.txt").read_text().splitlines()), 3)

    def test_stops_at_a_usage_limit_and_reports_what_waits(self):
        self.assets("# a cutout\n! BROKE\none | x\n# b cutout\ntwo | y\n# c cutout one\nthree | z\n")
        out = self.run_tool("illustrate", "--order", "--jobs", "1", code=3)
        self.assertIn("one did not arrive", out)
        self.assertIn("b: not ordered", out)
        self.assertIn("c: waits for one", out)
        self.assertEqual((self.root / "orders.txt").read_text(), "raw/one.png <-\n")

    def test_backdrops_from_antigravity_and_mistakes_in_the_list(self):
        self.assets("# sea backdrop\nnight_sea | a calm sea\n# crew cutout\nrows | a sailor\n")
        self.assertIn("for backdrops", self.run_tool("illustrate", "--order", "--agy", code=2))
        self.run_tool("illustrate", "--order", "--agy", "sea")
        self.assertEqual(Image.open(self.root / "raw/plan/night_sea.jpg").size, (1344, 756))
        for text, problem in (("one | x\n", "line 1"), ("# a poster\n", "_poster.txt"), ("# a cutout\none | x\none | y\n", "line 3")):
            self.assets(text)
            self.assertIn(problem, self.run_tool("illustrate", code=1))

    def test_prepares_cutouts_backdrops_and_photographs_once(self):
        cfg = json.loads((self.root / "film.json").read_text())
        cfg.update(photos={"bust": {"file": "research/bust.png", "crop": [0.5, 0, 0.5, 1]}}, plates={"deck": {"crop": [0, 0.1, 1, 0.5]}})
        (self.root / "film.json").write_text(json.dumps(cfg))
        for folder in ("raw/plan", "research"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        figure = Image.new("RGBA", (900, 1800), (0, 0, 0, 0))
        figure.paste((90, 40, 30, 255), (100, 100, 500, 1700))
        figure.save(self.root / "raw/guard.png")
        Image.new("RGB", (1000, 600), (80, 90, 99)).save(self.root / "raw/plan/deck.jpg")
        Image.new("RGB", (400, 300), "white").save(self.root / "research/bust.png")
        self.run_tool("prep_images")
        size = lambda name: Image.open(self.root / "film" / name).size
        self.assertEqual(size("fig/guard.png"), (281, 1100))
        self.assertEqual(size("plan/deck.jpg"), (2508, 752))
        self.assertEqual(size("photo/bust.jpg"), (200, 300))
        self.assertIn("up to date", self.run_tool("prep_images"))
        self.assertEqual(self.run_tool("prep_images", "deck").split()[0], "plan/deck.jpg")
        self.assertIn("nobody", self.run_tool("prep_images", "nobody", code=1))
        self.run_tool("raw_sheet", "guard", "deck", "--cell", "300", "--out", "out/two.png")
        self.assertEqual(Image.open(self.root / "out/two.png").size, (600, 324))

    @unittest.skipUnless(os.environ.get("PAPER_RENDER_TESTS"), "requires Chromium")
    def test_covers_and_a_sheet_of_moments(self):
        cfg = json.loads((self.root / "film.json").read_text())
        cfg["shorts"] = {"letter": {"title": "Who wrote it?", "cover": "shorts/letter.jpg"}}
        (self.root / "film.json").write_text(json.dumps(cfg))
        (self.root / "film/timeline.json").write_text(json.dumps({"duration": 4, "lines": [
            {"id": "s1_01", "scene": 1, "start": 0.4, "end": 3, "words": []}]}))
        self.run_tool("covers")
        self.assertEqual(Image.open(self.root / "out/thumb.jpg").size, (1280, 720))
        self.assertEqual(Image.open(self.root / "film/shorts/letter.jpg").size, (1080, 1920))
        self.run_tool("sheet", "0.5,1,2", "--cols", "2", "--width", "960")
        self.assertEqual(Image.open(self.root / "out/sheet.png").size, (960, 540))


if __name__ == "__main__":
    unittest.main()
