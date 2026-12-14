import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wrt_core" / "ci"))
from verify_ffmpeg_ipks import verify


def write_ipk(path: Path, package: str, depends: str = "",
              arch: str = "aarch64_cortex-a53") -> None:
    control = (
        f"Package: {package}\n"
        "Version: 9.1-r2\n"
        f"Architecture: {arch}\n"
        f"Depends: {depends}\n"
    ).encode()
    control_buffer = io.BytesIO()
    with tarfile.open(fileobj=control_buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("./control")
        info.size = len(control)
        archive.addfile(info, io.BytesIO(control))
    outer = path.open("wb")
    with outer:
        with tarfile.open(fileobj=outer, mode="w") as archive:
            data = b"2.0\n"
            info = tarfile.TarInfo("./debian-binary")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
            payload = control_buffer.getvalue()
            info = tarfile.TarInfo("./control.tar.gz")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
            info = tarfile.TarInfo("./data.tar.gz")
            info.size = 0
            archive.addfile(info, io.BytesIO(b""))


class FfmpegIpkVerifierTests(unittest.TestCase):
    def make_bundle(self, root: Path, bad_dependency: str = "",
                    wrong_arch: str = "") -> None:
        write_ipk(root / "ffmpeg.ipk", "ffmpeg", "libffmpeg")
        write_ipk(root / "ffprobe.ipk", "ffprobe", "libffmpeg")
        write_ipk(root / "libffmpeg.ipk", "libffmpeg",
                  "libopus, lame-lib" + (", " + bad_dependency if bad_dependency else ""),
                  wrong_arch or "aarch64_cortex-a53")
        write_ipk(root / "libopus.ipk", "libopus")
        write_ipk(root / "lame-lib.ipk", "lame-lib")

    def test_accepts_complete_bundle_without_alsa_or_kernel_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root)
            rows = verify(root, "aarch64_cortex-a53")
            self.assertEqual([row["file"].split(".")[0] for row in rows],
                             ["ffmpeg", "ffprobe", "libffmpeg", "libopus", "lame-lib"])

    def test_rejects_alsa_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root, bad_dependency="alsa-lib")
            with self.assertRaisesRegex(ValueError, "forbidden direct dependencies"):
                verify(root, "aarch64_cortex-a53")

    def test_rejects_kernel_module_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root, bad_dependency="kmod-sound-core")
            with self.assertRaisesRegex(ValueError, "forbidden direct dependencies"):
                verify(root, "aarch64_cortex-a53")

    def test_rejects_wrong_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root, wrong_arch="aarch64_generic")
            with self.assertRaisesRegex(ValueError, "Architecture"):
                verify(root, "aarch64_cortex-a53")

    def test_rejects_missing_package(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root)
            (root / "lame-lib.ipk").unlink()
            with self.assertRaisesRegex(ValueError, "missing required IPKs"):
                verify(root, "aarch64_cortex-a53")


if __name__ == "__main__":
    unittest.main()
