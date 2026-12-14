"""Packaging and no-network boundaries; not a live HA acceptance test."""
import ast
import json
import re
import struct
import zlib
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/energy_ledger"


class ContractTests(unittest.TestCase):
    def test_local_brand_pngs_are_valid_and_sized_for_both_themes(self):
        for filename, size in (("icon.png", 256), ("icon@2x.png", 512),
                               ("dark_icon.png", 256), ("dark_icon@2x.png", 512)):
            data = (COMPONENT / "brand" / filename).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertLess(len(data), 100_000)
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))
            self.assertEqual(data[25], 6)  # RGBA supports transparent corners.
            cursor = 8
            kinds = []
            while cursor < len(data):
                length = struct.unpack(">I", data[cursor:cursor + 4])[0]
                kind = data[cursor + 4:cursor + 8]
                payload = data[cursor + 8:cursor + 8 + length]
                crc = struct.unpack(">I", data[cursor + 8 + length:cursor + 12 + length])[0]
                self.assertEqual(zlib.crc32(kind + payload) & 0xffffffff, crc)
                kinds.append(kind)
                cursor += length + 12
            self.assertEqual(cursor, len(data))
            self.assertEqual((kinds[0], kinds[-1]), (b"IHDR", b"IEND"))
            self.assertIn(b"IDAT", kinds)

    def test_manifest_requires_local_recorder_only(self):
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        self.assertEqual(manifest["domain"], "energy_ledger")
        self.assertEqual(manifest["requirements"], [])
        self.assertEqual(manifest["dependencies"], ["recorder", "file_upload"])
        self.assertNotIn("after_dependencies", manifest)
        self.assertFalse((COMPONENT / "panel.py").exists())
        self.assertFalse(list(COMPONENT.rglob("*.js")))
        self.assertNotIn("async_register_command", (COMPONENT / "__init__.py").read_text())
        self.assertTrue(manifest["config_flow"])

    def test_manifest_follows_hassfest_conventions(self):
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        keys = list(manifest)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]))
        self.assertEqual(manifest["iot_class"], "calculated")
        self.assertIs(manifest["single_config_entry"], True)
        self.assertIn("version", manifest)
        for path in [COMPONENT / "strings.json", *(COMPONENT / "translations").glob("*.json")]:
            strings = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("single_instance_allowed", strings["config"]["abort"])

    def test_translations_have_same_structure_and_placeholders(self):
        def shape(value):
            if isinstance(value, dict):
                return {k: shape(v) for k, v in value.items()}
            import re
            return sorted(re.findall(r"\{([^}]+)\}", value))
        original = json.loads((COMPONENT / "strings.json").read_text())
        for path in (COMPONENT / "translations").glob("*.json"):
            self.assertEqual(shape(json.loads(path.read_text(encoding="utf-8"))), shape(original))

    def test_all_flow_steps_have_translations(self):
        tree = ast.parse((COMPONENT / "config_flow.py").read_text())
        steps = {node.name.removeprefix("async_step_") for node in ast.walk(tree)
                 if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("async_step_")}
        strings = json.loads((COMPONENT / "strings.json").read_text())
        translated = set(strings["config"]["step"]) | set(strings["options"]["step"])
        self.assertEqual(steps, translated)

    def test_setup_errors_and_repairs_are_translated(self):
        source = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        errors = set(re.findall(r'ConfigEntryError\(translation_domain=DOMAIN, translation_key="([a-z_]+)"',
                                source))
        self.assertEqual(errors, {"corrupt_storage"})
        repairs = (COMPONENT / "repairs.py").read_text(encoding="utf-8")
        aborts = set(re.findall(r'"(ledger_not_empty|orphan_unavailable|not_loaded|write_unverified)"', repairs))
        for path in (COMPONENT / "strings.json", *(COMPONENT / "translations").glob("*.json")):
            strings = json.loads(path.read_text(encoding="utf-8"))
            for key in set(re.findall(r'translation_key="([a-z_]+)"', source)):
                with self.subTest(path=path.name, key=key):
                    issue = strings["issues"][key]
                    if key in errors:
                        self.assertIn("{path}", strings["exceptions"][key]["message"])
                        self.assertIn("{path}", issue["description"])
                    else:
                        # hassfest: a fixable issue has a fix flow instead of a description.
                        self.assertNotIn("description", issue)
                        self.assertIn("{path}", issue["fix_flow"]["step"]["confirm"]["description"])
                        self.assertEqual(set(issue["fix_flow"]["abort"]), aborts)

    def test_english_source_and_translation_are_identical(self):
        read = lambda p: json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(read(COMPONENT / "strings.json"),
                         read(COMPONENT / "translations/en.json"))

    def test_bilingual_guides_link_and_warn_about_monthly_accounting(self):
        english = (ROOT / "README.md").read_text(encoding="utf-8")
        turkish = (ROOT / "README.tr.md").read_text(encoding="utf-8")
        self.assertIn("(README.tr.md)", english)
        self.assertIn("(README.md)", turkish)
        for guide in (english, turkish):
            for value in ("energy_ledger:gas_consumption", "energy_ledger:gas_cost",
                          ".storage", "sparse" if guide == english else "seyrek"):
                self.assertIn(value, guide)
        self.assertIn("not measured daily usage", english)
        self.assertIn("gerçek günlük kullanım değil", turkish)

    def test_no_network_or_direct_database_imports(self):
        forbidden = {"requests", "aiohttp", "httpx", "socket", "urllib", "sqlite3", "sqlalchemy"}
        for path in COMPONENT.glob("*.py"):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                self.assertFalse(forbidden.intersection(name.split(".")[0] for name in names), path.name)

    def test_summary_does_not_create_duplicate_live_statistics(self):
        tree = ast.parse((COMPONENT / "sensor.py").read_text())
        assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)]
        self.assertFalse(any(isinstance(target, ast.Attribute) and target.attr == "_attr_state_class"
                             for node in assignments for target in node.targets))

    def test_summary_attributes_do_not_expose_bill_rows(self):
        source = (COMPONENT / "sensor.py").read_text(encoding="utf-8")
        self.assertNotIn('"bills":', source)
        self.assertIn('"bill_count":', source)
        self.assertIn('"latest_month":', source)

    def test_projection_migration_only_clears_owned_series(self):
        source = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        self.assertIn("async_clear_statistics", source)
        self.assertIn("PROJECTION_VERSION", source)
        self.assertNotIn("recorder/clear_statistics", source)
        constants = (COMPONENT / "const.py").read_text(encoding="utf-8")
        self.assertRegex(constants, r"PROJECTION_VERSION\s*=\s*3")

    def test_storage_and_ci_updates_are_versioned_and_immutable(self):
        init = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        constants = (COMPONENT / "const.py").read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn("atomic_writes=True", init)
        self.assertIn("private=True", init)
        self.assertIn("migrate_storage_data", init)
        self.assertRegex(constants, r"STORAGE_VERSION\s*=\s*2")
        self.assertRegex(constants, r"STORAGE_MINOR_VERSION\s*=\s*1")
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("contents: read", workflow)
        for line in (line.strip() for line in workflow.splitlines()
                     if line.strip().startswith("- uses:")):
            reference = line.split("@", 1)[1].split()[0]
            self.assertRegex(reference, r"^[0-9a-f]{40}$")

    def test_ci_validates_with_hassfest_and_hacs(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn("home-assistant/actions/hassfest@", workflow)
        self.assertIn("hacs/action@", workflow)
        self.assertIn("category: integration", workflow)

    def test_ci_runs_home_assistant_smoke_tests_with_pinned_harness(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertRegex(workflow, r"pytest-homeassistant-custom-component==\d+\.\d+\.\d+")
        self.assertIn("working-directory: tests_ha", workflow)
        smoke = (ROOT / "tests_ha" / "test_smoke.py").read_text(encoding="utf-8")
        self.assertIn("single_instance_allowed", smoke)
        self.assertIn('"next_step_id": "record"', smoke)

    def test_ci_also_runs_smoke_tests_against_newest_home_assistant_without_blocking(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        latest = workflow.split("\n  smoke-latest:\n", 1)[1]
        self.assertIn("continue-on-error: true", latest)
        self.assertIn("pip install --upgrade pytest-homeassistant-custom-component\n", latest)
        self.assertNotIn("pytest-homeassistant-custom-component==", latest)
        self.assertIn("working-directory: tests_ha", latest)

    def test_dependabot_updates_pinned_actions_weekly_in_one_group(self):
        config = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
        self.assertIn("package-ecosystem: github-actions", config)
        self.assertIn("interval: weekly", config)
        self.assertIn("default-days: 5", config)
        self.assertRegex(config, r"groups:\n\s+github-actions:\n\s+patterns:\n\s+- \"\*\"")


if __name__ == "__main__":
    unittest.main()
