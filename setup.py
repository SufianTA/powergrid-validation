"""Bundle the pinned reviewer under a private path, leaving the release untouched."""
from pathlib import Path
from setuptools import setup
from setuptools.command.build_py import build_py


class BundleReviewer(build_py):
    def run(self):
        super().run()
        source = Path("attribution")
        root = Path(self.build_lib) / "gridterm" / "reviewer"
        for src in [source / "LICENSE", *source.rglob("*.py")]:
            dst = root / src.relative_to(source)
            dst.parent.mkdir(parents=True, exist_ok=True)
            self.copy_file(str(src), str(dst))


setup(cmdclass={"build_py": BundleReviewer})
