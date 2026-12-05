import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
APPLIER = ROOT / "native/apply_skill_pack.py"
PACKS_JSON = ROOT / "profiles/customer-skill-packs.json"
APPS_CATALOG = ROOT / "profiles/apps-catalog.json"
HELPERS_PS1 = ROOT / "windows-installer/wizard-helpers.ps1"
WIN_PS = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"


class CustomerSkillPacksTests(unittest.TestCase):
    def test_customer_skill_packs_exclude_all_internal_alt_skills(self):
        data = json.loads(PACKS_JSON.read_text(encoding="utf-8-sig"))
        excluded = set(data.get("internal_exclude") or [])
        self.assertIn("finance-nhuan-nhi-report-bot", excluded)
        self.assertIn("quan-ly-cong-viec-team-alt", excluded)
        self.assertIn("quan-ly-tai-khoan-cong-nghe", excluded)
        self.assertIn("partner-token-billing", excluded)
        self.assertIn("member-vps-manager-telegram", excluded)

        for pack in data.get("packs") or []:
            skills = set(pack.get("skills") or [])
            overlap = skills.intersection(excluded)
            self.assertEqual(overlap, set(), f"Pack {pack.get('id')} leaked internal skills: {overlap}")
            for sk in skills:
                self.assertTrue((ROOT / "native/skills" / sk / "SKILL.md").is_file(), f"Missing SKILL.md for {sk}")

    def test_apply_skill_pack_syncs_three_targets_and_status_reflects_state(self):
        with tempfile.TemporaryDirectory(prefix="emtroly-skillpack-") as td:
            fake_home = Path(td)
            oc_root = fake_home / "openclaw"
            oc_root.mkdir(parents=True)
            (oc_root / "openclaw.json").write_text("{}", encoding="utf-8")

            st0 = subprocess.run(
                ["python", str(APPLIER), "status", "--pack", "skill-pack-office-data", "--openclaw-root", str(oc_root), "--home", str(fake_home), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            doc0 = json.loads(st0.stdout)
            self.assertFalse(doc0["packs"][0]["installed"])

            res = subprocess.run(
                ["python", str(APPLIER), "apply", "--pack", "skill-pack-office-data", "--openclaw-root", str(oc_root), "--home", str(fake_home), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            applied = json.loads(res.stdout)
            self.assertTrue(applied["ok"])
            self.assertGreaterEqual(applied["skill_count"], 10)
            for sk in applied["skills"]:
                self.assertTrue((oc_root / "workspace/skills" / sk / "SKILL.md").is_file())
                self.assertTrue((fake_home / ".codex/skills" / sk / "SKILL.md").is_file())
                self.assertTrue((fake_home / ".agents/skills" / sk / "SKILL.md").is_file())

            st1 = subprocess.run(
                ["python", str(APPLIER), "status", "--pack", "skill-pack-office-data", "--openclaw-root", str(oc_root), "--home", str(fake_home), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            doc1 = json.loads(st1.stdout)
            self.assertTrue(doc1["packs"][0]["installed"])

    def test_prune_bundle_removes_internal_skills_while_keeping_customer_and_module_skills(self):
        with tempfile.TemporaryDirectory(prefix="emtroly-prune-") as td:
            bundle = Path(td) / "skills"
            for sample in ("finance-nhuan-nhi-report-bot", "quan-ly-tai-khoan-cong-nghe", "openclaw-docx-reader", "xuong-video-ai-pro"):
                sk_dir = bundle / sample
                sk_dir.mkdir(parents=True)
                (sk_dir / "SKILL.md").write_text(f"# {sample}\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    "python",
                    str(APPLIER),
                    "prune-bundle",
                    "--bundle-skills-dir",
                    str(bundle),
                    "--catalog-file",
                    str(PACKS_JSON),
                    "--module-skills-file",
                    str(ROOT / "native/module-skills.json"),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("pruned_internal_skills=2", proc.stdout)
            self.assertFalse((bundle / "finance-nhuan-nhi-report-bot").exists())
            self.assertFalse((bundle / "quan-ly-tai-khoan-cong-nghe").exists())
            self.assertTrue((bundle / "openclaw-docx-reader/SKILL.md").is_file())
            self.assertTrue((bundle / "xuong-video-ai-pro/SKILL.md").is_file())

    @unittest.skipUnless(os.name == "nt" and WIN_PS.is_file(), "Requires Windows PowerShell")
    def test_powershell_catalog_and_one_click_skill_pack_helper(self):
        with tempfile.TemporaryDirectory(prefix="emtroly-ps-skill-") as td:
            fake_home = Path(td)
            oc_root = fake_home / "openclaw"
            oc_root.mkdir(parents=True)
            (oc_root / "openclaw.json").write_text("{}", encoding="utf-8")
            script = (
                f'. "{HELPERS_PS1}"\n'
                "$ErrorActionPreference = 'Stop'\n"
                f"$cat = Get-EmTroLyAppCatalog -PayloadRoot '{ROOT}'\n"
                "$skillCat = @($cat.Categories | Where-Object { $_.id -eq 'skills' })\n"
                "if ($skillCat.Count -ne 1) { throw 'missing-skills-category' }\n"
                "$skillApps = @($cat.Apps | Where-Object { $_.Category -eq 'skills' -and $_.ActionType -eq 'skill-pack' })\n"
                "if ($skillApps.Count -lt 6) { throw 'missing-skill-pack-cards' }\n"
                f"$res = Invoke-EmTroLySkillPack -PackId 'skill-pack-all-customer' -PayloadRoot '{ROOT}' -OpenClawRoot '{oc_root}' -HomeOverride '{fake_home}'\n"
                "if (-not $res.Ok -or $res.SkillCount -lt 90) { throw 'apply-all-failed' }\n"
                f"$isDone = Test-EmTroLySkillPackInstalled -PackId 'skill-pack-all-customer' -PayloadRoot '{ROOT}' -InstalledState ([pscustomobject]@{{ Root = '{oc_root}' }})\n"
                "if (-not $isDone) { throw 'installed-detection-failed' }\n"
                "Write-Output ('PS_SKILL_PACK_OK=' + $res.SkillCount)\n"
            )
            proc = subprocess.run(
                [str(WIN_PS), "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("PS_SKILL_PACK_OK=93", proc.stdout)


if __name__ == "__main__":
    unittest.main()
