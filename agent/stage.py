"""Render 3D frames of a skit in a headless browser. Uses the Chrome or Edge already on the PC."""
import base64
import os

from . import config

FOLDER = config.ROOT / "stage"


class Stage:
    def __init__(self, shots: list[dict], loud: list[float], width: int = 1080, height: int = 1920):
        from playwright.sync_api import sync_playwright
        self.play = sync_playwright().start()
        args = ["--ignore-gpu-blocklist", "--enable-unsafe-swiftshader", "--allow-file-access-from-files"]
        path = os.getenv("BROWSER_PATH")
        options = [{"executable_path": path}] if path else [{"channel": "chrome"}, {"channel": "msedge"}, {}]
        errors = []
        for option in options:
            try:
                self.browser = self.play.chromium.launch(args=args, **option)
                break
            except Exception as e:
                errors.append(str(e).splitlines()[0])
        else:
            self.play.stop()
            raise RuntimeError(f"No browser could be started. Install Chrome or Edge. {errors}")
        self.page = self.browser.new_page(viewport={"width": 540, "height": 960})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.set_content("<body style='margin:0'></body>")
        self.page.add_script_tag(path=str(FOLDER / "stage.bundle.js"))
        fonts = [[family, "data:font/ttf;base64," + base64.b64encode((config.FONTS / file).read_bytes()).decode(), weight]
                 for family, file, weight in (("Inter", "InterDisplay-Black.otf", "800 900"), ("JetBrains Mono", "JetBrainsMono-Bold.ttf", "700"))]
        self.page.evaluate("c => setup(c)", {"width": width, "height": height, "shots": shots, "loud": loud, "fonts": fonts})

    def frame(self, t: float, n: int) -> bytes:
        """One JPEG."""
        url = self.page.evaluate("([t, n]) => renderAt(t, n)", [t, n])
        if self.errors:
            raise RuntimeError(f"3D scene error: {self.errors[0]}")
        return base64.b64decode(url.split(",", 1)[1])

    def close(self) -> None:
        self.browser.close()
        self.play.stop()
