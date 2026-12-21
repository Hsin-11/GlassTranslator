from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_MODULE_SPEC = importlib.util.spec_from_file_location("glass_translator_build_pipeline", ROOT / "packaging" / "build.py")
if BUILD_MODULE_SPEC is None or BUILD_MODULE_SPEC.loader is None:
    raise RuntimeError("Could not load the release build module for contract tests.")
BUILD_MODULE = importlib.util.module_from_spec(BUILD_MODULE_SPEC)
BUILD_MODULE_SPEC.loader.exec_module(BUILD_MODULE)


class PackagingContractsTests(unittest.TestCase):
    def test_release_pipeline_has_one_authoritative_entrypoint(self) -> None:
        self.assertTrue((ROOT / "packaging" / "build_windows.bat").is_file())
        self.assertTrue((ROOT / "packaging" / "build.py").is_file())
        self.assertTrue((ROOT / "packaging" / "GlassTranslator.spec").is_file())
        self.assertFalse((ROOT / "scripts" / "build_windows_exe.bat").exists())
        self.assertFalse((ROOT / "GlassTranslator.spec").exists())

    def test_release_pipeline_is_windows_311_x64_only(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('sys.version_info[:2] != (3, 11)', build_script)
        self.assertIn('struct.calcsize("P") != 8', build_script)
        self.assertIn('sys.platform != "win32"', build_script)

    def test_build_uses_one_version_file_and_bundles_it(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        app = (ROOT / "glass_translator" / "app.py").read_text(encoding="utf-8")
        self.assertIn('VERSION_FILE = ROOT / "VERSION"', build_script)
        self.assertIn('VERSION_FILE = ROOT / "VERSION"', spec)
        self.assertIn('app.setApplicationVersion(application_version())', app)
        self.assertNotIn('app.setApplicationVersion("0.4.29")', app)

    def test_nllb_runtime_is_mandatory_for_full_release(self) -> None:
        requirements = (ROOT / "requirements-nllb.txt").read_text(encoding="utf-8")
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn("ctranslate2==4.9.3", requirements)
        self.assertIn('"ctranslate2": "ctranslate2"', build_script)
        self.assertIn('"nllb"', build_script)

    def test_nllb_source_installer_verifies_imports_and_has_no_broken_log_command(self) -> None:
        installer = (ROOT / "scripts" / "install_nllb_engine.bat").read_text(encoding="utf-8")
        self.assertIn("import ctranslate2, tokenizers", installer)
        self.assertIn("goto runtime_failed", installer)
        self.assertIn("NOTE: This script configures the source .venv only", installer)
        self.assertNotRegex(installer, r"(?m)^llb_worker\.log")
        self.assertIn(r"logs\nllb_worker.log", installer)

    def test_wgcapture_is_optional_and_mss_fallback_is_recorded(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn("MSS capture fallback", build_script)
        self.assertIn('"capture_backend"', build_script)
        self.assertIn("--require-wgcapture", build_script)

    def test_portable_launcher_works_from_source_and_package_roots(self) -> None:
        launcher = (ROOT / "scripts" / "run_portable_windows.bat").read_text(encoding="utf-8")
        self.assertIn('set "APP_EXE=%SCRIPT_DIR%GlassTranslator.exe"', launcher)
        self.assertIn('%SCRIPT_DIR%..\\dist\\GlassTranslator', launcher)
        self.assertIn('set "GLASSTRANSLATOR_PORTABLE=1"', launcher)
        self.assertIn('/D "%APP_DIR%"', launcher)

    def test_source_setup_prepares_the_local_ocr_model_bundle(self) -> None:
        setup = (ROOT / "scripts" / "setup_windows.bat").read_text(encoding="utf-8")
        model_script = ROOT / "packaging" / "prepare_ocr_models.py"
        runtime_models = (ROOT / "glass_translator" / "ocr" / "models.py").read_text(encoding="utf-8")
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertTrue(model_script.is_file())
        self.assertIn(r"packaging\prepare_ocr_models.py", setup)
        self.assertIn("if errorlevel 1 goto failed", setup)
        self.assertIn(r"build\ocr-models", setup)
        self.assertIn('return project_root / "build" / "ocr-models"', runtime_models)
        self.assertIn("PyYAML>=6.0,<7", requirements)
        self.assertNotIn("downloaded on first OCR start", setup)

    def test_build_script_help_does_not_require_windows_runtime_packages(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "packaging" / "build.py"), "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--require-wgcapture", result.stdout)
        self.assertIn("--skip-tests", result.stdout)

    def test_build_installer_is_optional_and_uses_version_argument(self) -> None:
        installer = (ROOT / "packaging" / "build_installer.bat").read_text(encoding="utf-8")
        iss = (ROOT / "packaging" / "installer" / "GlassTranslator.iss").read_text(encoding="utf-8")
        self.assertIn('/DAppVersion=%APP_VERSION%', installer)
        self.assertIn('AppVersion={#AppVersion}', iss)
        self.assertIn('ProjectRoot AddBackslash(SourcePath)', iss)

    def test_release_package_does_not_ship_source_tree_model_downloader(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertNotIn('"download_offline_model.py"', build_script)
        self.assertNotIn('"download_offline_model.bat"', build_script)

    def test_windows_executables_receive_version_resources(self) -> None:
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('version=str(MAIN_VERSION_INFO)', spec)
        self.assertIn('version=str(WORKER_VERSION_INFO)', spec)
        self.assertIn('write_windows_version_resources(version)', build_script)
        self.assertIn("ProductVersion", build_script)

    def test_network_user_agent_uses_the_central_application_version(self) -> None:
        version_module = (ROOT / "glass_translator" / "version.py").read_text(encoding="utf-8")
        router = (ROOT / "glass_translator" / "translation" / "router.py").read_text(encoding="utf-8")
        self.assertIn('USER_AGENT = f"GlassTranslator/{application_version()}"', version_module)
        self.assertNotIn('GlassTranslator/0.4.7', router)

    def test_release_contains_separate_console_subsystem_nllb_worker(self) -> None:
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        client = (ROOT / "glass_translator" / "translation" / "nllb_client.py").read_text(encoding="utf-8")
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('name="GlassTranslatorNLLBWorker"', spec)
        self.assertIn('console=True', spec)
        self.assertIn('worker_analysis = Analysis(', spec)
        self.assertIn('MERGE(', spec)
        self.assertTrue((ROOT / "packaging" / "nllb_worker_entry.py").is_file())
        self.assertIn('with_name("GlassTranslatorNLLBWorker.exe")', client)
        self.assertIn('check_nllb_worker_executable()', build_script)

    def test_release_zip_is_integrity_checked_before_checksum(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('archive.testzip()', build_script)
        self.assertIn('GlassTranslator/GlassTranslatorNLLBWorker.exe', build_script)


    def test_paddlex_dependency_metadata_is_collected_recursively(self) -> None:
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        self.assertIn('copy_metadata(metadata_name, recursive=True)', spec)
        self.assertIn('importlib.metadata.requires()', spec)


    def test_paddlex_ocr_core_code_and_distribution_metadata_are_collected(self) -> None:
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        for import_package in ("imagesize", "pyclipper", "pypdfium2", "bidi", "shapely"):
            self.assertIn(f'"{import_package}"', spec)
            self.assertIn(f'"{import_package}"', build_script)
        for distribution in (
            "imagesize",
            "opencv-contrib-python",
            "pyclipper",
            "pypdfium2",
            "python-bidi",
            "shapely",
        ):
            self.assertIn(f'"{distribution}"', spec)
        self.assertIn('for distribution_name in OCR_CORE_DISTRIBUTIONS:', spec)
        self.assertIn('copy_metadata(distribution_name)', spec)
        self.assertIn('"cv2": "opencv-contrib-python"', build_script)

    def test_frozen_ocr_smoke_test_checks_the_paddlex_ocr_core_extra(self) -> None:
        checks = (ROOT / "glass_translator" / "build_checks.py").read_text(encoding="utf-8")
        self.assertIn('EXTRAS.get("ocr-core")', checks)
        self.assertIn('is_dep_available(name)', checks)
        self.assertIn('Frozen PaddleX OCR-core distribution metadata is missing', checks)
        for module_name in ("imagesize", "cv2", "pyclipper", "pypdfium2", "bidi", "shapely"):
            self.assertIn(f'"{module_name}"', checks)

    def test_ocr_startup_failure_writes_full_chained_traceback(self) -> None:
        worker = (ROOT / "glass_translator" / "ocr" / "worker.py").read_text(encoding="utf-8")
        self.assertIn('ocr_startup.log', worker)
        self.assertIn('traceback.format_exc()', worker)
        self.assertIn('from glass_translator.config import BASE_DIR', worker)

    def test_installer_uses_validated_staging_output(self) -> None:
        installer = (ROOT / "packaging" / "build_installer.bat").read_text(encoding="utf-8")
        iss = (ROOT / "packaging" / "installer" / "GlassTranslator.iss").read_text(encoding="utf-8")
        self.assertIn('release\\staging\\GlassTranslator\\GlassTranslator.exe', installer)
        self.assertIn('release\\staging\\GlassTranslator\\*', iss)

    def test_installer_prepares_official_signed_vc_runtime_before_compilation(self) -> None:
        installer = (ROOT / "packaging" / "build_installer.bat").read_text(encoding="utf-8")
        iss = (ROOT / "packaging" / "installer" / "GlassTranslator.iss").read_text(encoding="utf-8")
        helper = (ROOT / "scripts" / "prepare_vcredist.ps1").read_text(encoding="utf-8")
        self.assertIn(r"%PROJECT_ROOT%\installer\prerequisites\vc_redist.x64.exe", installer)
        self.assertIn(r"scripts\prepare_vcredist.ps1", installer)
        self.assertIn("if errorlevel 1 goto failed", installer)
        self.assertIn("https://aka.ms/vc14/vc_redist.x64.exe", helper)
        self.assertIn("Get-AuthenticodeSignature", helper)
        self.assertIn("SignatureStatus]::Valid", helper)
        self.assertIn("Microsoft Corporation", helper)
        self.assertIn(r'"\installer\prerequisites\vc_redist.x64.exe"', iss)
        self.assertIn("ExtractTemporaryFile('vc_redist.x64.exe')", iss)

    def test_installer_keeps_build_environment_lock(self) -> None:
        installer_bat = (ROOT / "packaging" / "build_installer.bat").read_text(encoding="utf-8")
        iss = (ROOT / "packaging" / "installer" / "GlassTranslator.iss").read_text(encoding="utf-8")
        self.assertIn('BUILD_ENVIRONMENT.lock.txt', installer_bat)
        self.assertIn('Excludes: "Run_Portable.bat"', iss)
        self.assertNotIn('BUILD_ENVIRONMENT.lock.txt', iss.split('Excludes:', 1)[1].split('; Flags:', 1)[0])

    def test_spec_reports_required_collection_failures_and_tolerates_optional_wgcapture(self) -> None:
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        self.assertIn('Required PyInstaller collection failed for package:', spec)
        self.assertIn('Required PaddleX OCR-core metadata collection failed for:', spec)
        self.assertIn('Optional WGCapture collection failed', spec)

    def test_nllb_worker_failure_includes_process_diagnostics(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn(r'Stdout:\n{stdout or', build_script)
        self.assertIn(r'Stderr:\n{stderr or', build_script)

    def test_paddle_cpu_pin_is_constrained_during_dependency_resolution(self) -> None:
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('"-c",', build_script)
        self.assertIn('ROOT / "requirements-paddle-cpu.txt"', build_script)
        self.assertIn('paddle_version != "3.2.0"', build_script)

    def test_worker_self_check_loads_native_translation_libraries(self) -> None:
        worker = (ROOT / "glass_translator" / "translation" / "nllb_worker.py").read_text(encoding="utf-8")
        build_script = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
        self.assertIn('command == "self_check"', worker)
        self.assertIn('import ctranslate2', worker)
        self.assertIn('import tokenizers', worker)
        self.assertIn('native_check.get("ctranslate2")', build_script)
        self.assertIn('native_check.get("tokenizers")', build_script)

    def test_release_manifest_checks_hashes_and_complete_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            package_root = Path(temp_dir)
            (package_root / "subdir").mkdir()
            (package_root / "app.bin").write_bytes(b"application")
            (package_root / "subdir" / "runtime.dll").write_bytes(b"runtime")
            BUILD_MODULE._write_file_manifest(package_root)
            BUILD_MODULE.validate_file_manifest(package_root)

            (package_root / "subdir" / "runtime.dll").write_bytes(b"modified")
            with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                BUILD_MODULE.validate_file_manifest(package_root)

    def test_release_manifest_rejects_unlisted_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            package_root = Path(temp_dir)
            (package_root / "app.bin").write_bytes(b"application")
            BUILD_MODULE._write_file_manifest(package_root)
            (package_root / "late-added.dll").write_bytes(b"not in manifest")
            with self.assertRaisesRegex(RuntimeError, "coverage is incomplete"):
                BUILD_MODULE.validate_file_manifest(package_root)

    def test_installer_requires_both_executables_and_runtime_folder(self) -> None:
        installer = (ROOT / "packaging" / "build_installer.bat").read_text(encoding="utf-8")
        self.assertIn('GlassTranslatorNLLBWorker.exe', installer)
        self.assertIn('release\\staging\\GlassTranslator\\_internal', installer)
        self.assertIn('model_manifest.json', installer)

    def test_zip_is_published_only_after_integrity_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            stage_dir = root / "stage"
            release_dir = root / "release"
            stage_dir.mkdir()
            (stage_dir / "GlassTranslator.exe").write_bytes(b"main executable")
            (stage_dir / "GlassTranslatorNLLBWorker.exe").write_bytes(b"worker executable")
            (stage_dir / "BUILD_INFO.json").write_text("{}\n", encoding="utf-8")
            model_manifest = stage_dir / "_internal" / "models" / "ocr" / "model_manifest.json"
            model_manifest.parent.mkdir(parents=True)
            model_manifest.write_text('{"schema_version":1,"profiles":{}}\n', encoding="utf-8")
            BUILD_MODULE._write_file_manifest(stage_dir)
            original_release_dir = BUILD_MODULE.RELEASE_DIR
            try:
                BUILD_MODULE.RELEASE_DIR = release_dir
                archive_path, checksum_path = BUILD_MODULE.create_release_archive("0.4.30", stage_dir)
                self.assertTrue(archive_path.is_file())
                self.assertTrue(checksum_path.is_file())
                with __import__("zipfile").ZipFile(archive_path) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertIn("GlassTranslator/GlassTranslator.exe", archive.namelist())
                    self.assertIn("GlassTranslator/GlassTranslatorNLLBWorker.exe", archive.namelist())
                expected_hash = BUILD_MODULE.sha256_file(archive_path)
                self.assertTrue(checksum_path.read_text(encoding="ascii").startswith(expected_hash))
            finally:
                BUILD_MODULE.RELEASE_DIR = original_release_dir

    def test_spec_is_python_syntax_and_has_separate_analyses(self) -> None:
        spec_source = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        compile(spec_source, "GlassTranslator.spec", "exec")
        self.assertIn('worker_analysis = Analysis(', spec_source)
        self.assertIn('MERGE(', spec_source)
        self.assertIn('COLLECT(\n    exe,\n    worker_exe,', spec_source)

    def test_build_batch_supports_clean_recreation_of_build_environment(self) -> None:
        batch = (ROOT / "packaging" / "build_windows.bat").read_text(encoding="utf-8")
        self.assertIn('--recreate-env', batch)
        self.assertIn('rmdir /s /q ".venv-build"', batch)

    def test_windows_release_workflow_is_present(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "build-windows-release.yml").read_text(encoding="utf-8")
        self.assertIn("windows-2022", workflow)
        self.assertIn("packaging\\build_windows.bat", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)

    def test_yaml_parser_is_explicitly_installed_and_collected_for_release(self) -> None:
        requirements = (ROOT / "requirements-build-windows.txt").read_text(encoding="utf-8")
        spec = (ROOT / "packaging" / "GlassTranslator.spec").read_text(encoding="utf-8")
        self.assertIn("PyYAML>=6.0,<7", requirements)
        self.assertIn('"yaml"', spec)
        self.assertIn('"yaml": "PyYAML"', spec)



if __name__ == "__main__":
    unittest.main()
