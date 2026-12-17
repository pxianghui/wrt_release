import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wrt_core" / "ci"))
from verify_ffmpeg_ipks import verify
from disable_ffmpeg_v4l2_filter import ensure_filter_disabled
from remove_ffmpeg_virtual_provides import remove_legacy_provides


def write_ipk(path: Path, package: str, depends: str = "",
              arch: str = "aarch64_cortex-a53", provides: str = "") -> None:
    control = (
        f"Package: {package}\n"
        "Version: 9.1-r2\n"
        f"Architecture: {arch}\n"
        f"Depends: {depends}\n"
        + (f"Provides: {provides}\n" if provides else "")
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


class FfmpegV4L2FilterTests(unittest.TestCase):
    def test_disables_optional_filter_when_feed_patch_is_present(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "Makefile"
            patch = root / "patches" / "140-vf-deinterlace-v4l2m2m.patch"
            patch.parent.mkdir()
            recipe.write_text(
                "FFMPEG_CONFIGURE:= --enable-shared\\n"
                "define Build/Configure\\n"
                "\\t( cd $(PKG_BUILD_DIR); $(FFMPEG_CONFIGURE) )\\n",
                encoding="utf-8",
            )
            patch.write_text(
                "OBJS-$(CONFIG_DEINTERLACE_V4L2M2M_FILTER) += vf_deinterlace_v4l2m2m.o\\n",
                encoding="utf-8",
            )

            self.assertTrue(ensure_filter_disabled(recipe, patch))
            content = recipe.read_text(encoding="utf-8")
            option_at = content.index("--disable-filter=deinterlace_v4l2m2m")
            configure_at = content.index("define Build/Configure")
            self.assertLess(option_at, configure_at)
            self.assertFalse(ensure_filter_disabled(recipe, patch))
            self.assertEqual(content.count("--disable-filter=deinterlace_v4l2m2m"), 1)

    def test_missing_feed_patch_is_a_noop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "Makefile"
            recipe.write_text("define Build/Configure\\n", encoding="utf-8")
            self.assertFalse(ensure_filter_disabled(recipe, root / "missing.patch"))
            self.assertNotIn(
                "--disable-filter=deinterlace_v4l2m2m",
                recipe.read_text(encoding="utf-8"),
            )

    def test_rejects_unrecognized_feed_patch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "Makefile"
            patch = root / "patch"
            recipe.write_text("define Build/Configure\\n", encoding="utf-8")
            patch.write_text("unrelated patch\\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "component marker"):
                ensure_filter_disabled(recipe, patch)

    def test_rejects_missing_or_ambiguous_configure_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "Makefile"
            patch = root / "patch"
            patch.write_text(
                "OBJS-$(CONFIG_DEINTERLACE_V4L2M2M_FILTER) += filter.o\\n",
                encoding="utf-8",
            )
            recipe.write_text("no configure block\\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unique"):
                ensure_filter_disabled(recipe, patch)


class FfmpegVirtualProvidesTests(unittest.TestCase):
    def test_removes_legacy_aliases_only_from_libffmpeg_block(self):
        with tempfile.TemporaryDirectory() as temp:
            recipe = Path(temp) / "Makefile"
            recipe.write_text(
                "define Package/libffmpeg\n"
                "  TITLE:=libraries\n"
                "  PROVIDES:=libffmpeg-mini libffmpeg-full libffmpeg-audio-dec\n"
                "endef\n"
                "define Package/ffmpeg\n"
                "  PROVIDES:=unrelated-name\n"
                "endef\n",
                encoding="utf-8",
            )
            self.assertTrue(remove_legacy_provides(recipe))
            result = recipe.read_text(encoding="utf-8")
            self.assertNotIn("PROVIDES:=libffmpeg-mini", result)
            self.assertIn("PROVIDES:=unrelated-name", result)
            self.assertFalse(remove_legacy_provides(recipe))

    def test_rejects_unexpected_alias(self):
        with tempfile.TemporaryDirectory() as temp:
            recipe = Path(temp) / "Makefile"
            recipe.write_text(
                "define Package/libffmpeg\n  PROVIDES:=unexpected-alias\nendef\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Unexpected"):
                remove_legacy_provides(recipe)


class FfmpegIpkVerifierTests(unittest.TestCase):
    def make_bundle(self, root: Path, bad_dependency: str = "",
                    wrong_arch: str = "", provides: str = "") -> None:
        write_ipk(root / "ffmpeg.ipk", "ffmpeg", "libffmpeg")
        write_ipk(root / "ffprobe.ipk", "ffprobe", "libffmpeg")
        write_ipk(root / "libffmpeg.ipk", "libffmpeg",
                  "libopus, lame-lib" + (", " + bad_dependency if bad_dependency else ""),
                  wrong_arch or "aarch64_cortex-a53", provides)
        write_ipk(root / "libopus.ipk", "libopus")
        write_ipk(root / "lame-lib.ipk", "lame-lib")

    def test_accepts_complete_bundle_without_alsa_or_kernel_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root)
            rows = verify(root, "aarch64_cortex-a53")
            self.assertEqual([row["file"].split(".")[0] for row in rows],
                             ["ffmpeg", "ffprobe", "libffmpeg", "libopus", "lame-lib"])

    def test_accepts_generic_default_variant_alias(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_bundle(root, provides="libffmpeg-any")
            rows = verify(root, "aarch64_cortex-a53")
            self.assertEqual(rows[2]["provides"], ["libffmpeg-any"])

    def test_rejects_conflicting_or_unknown_virtual_provides_aliases(self):
        for alias in ("libffmpeg-mini", "libffmpeg-full", "libffmpeg-audio-dec", "libffmpeg-custom"):
            with self.subTest(alias=alias), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.make_bundle(root, provides=alias)
                with self.assertRaisesRegex(ValueError, "conflicting virtual Provides aliases"):
                    verify(root, "aarch64_cortex-a53")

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
