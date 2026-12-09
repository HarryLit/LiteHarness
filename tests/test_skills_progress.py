import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from langchain_core.messages import SystemMessage, HumanMessage

from liteharness.skills import SkillCatalog
from liteharness.progress import TaskPlan, TaskStep
from apps.api.storage import ThreadStore


class SkillTests(unittest.TestCase):
    def test_catalog_snapshot_and_input_injection(self):
        root = Path(__file__).resolve().parents[1]
        skills = SkillCatalog(root / "skills")
        self.assertEqual(len(skills.catalog()), 2)
        self.assertIn("完成检查", skills.tool().invoke({"skill_id": "research-library"}))
        original = [SystemMessage(content="base"), HumanMessage(content="task")]
        injected = skills.inject(original)
        self.assertEqual(len(original), 2)
        self.assertEqual(len(skills.inject(injected)), 3)
        self.assertNotIn("## 步骤", injected[1].text)
        # Rebuilt summary/old history inputs get the current catalog again.
        self.assertEqual(skills.inject([original[0]])[1].id, "liteharness-skills")
        with self.assertRaises(ValueError):
            skills.tool().invoke({"skill_id": "../secret"})

    def test_bad_skills_and_external_symlink_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            skills = root / "skills"
            for name, text in [("bad", "no metadata"), ("huge", "x" * 32769), ("empty", "---\nname: test\ndescription: test\n---\n")]:
                (skills / name).mkdir(parents=True)
                (skills / name / "SKILL.md").write_text(text, encoding="utf-8")
            catalog = SkillCatalog(skills)
            self.assertEqual(catalog.catalog(), [])
            self.assertEqual(len(catalog.errors), 3)
            outside = root / "outside"
            outside.mkdir()
            (outside / "SKILL.md").write_text("---\nname: secret\ndescription: secret\n---\nprivate", encoding="utf-8")
            try:
                (skills / "link").symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("此环境不支持创建软链接")
            self.assertNotIn("link", SkillCatalog(skills).entries)


class ProgressTests(unittest.TestCase):
    def test_validation_atomic_commit_and_terminal_seal(self):
        published = []
        plan = TaskPlan(lambda steps: published.append(steps))
        plan.update([TaskStep(id="a", title="检查", status="running")])
        with self.assertRaises(ValueError):
            plan.update([TaskStep(id="a", title="A", status="running"), TaskStep(id="b", title="B", status="running")])
        with self.assertRaises(ValueError):
            plan.update([TaskStep(id="a", title="A", status="done")] * 2)
        self.assertEqual(len(published), 1)
        plan.finish("已停止")
        self.assertEqual(plan.steps[0]["status"], "failed")
        self.assertEqual(plan.steps[0]["note"], "已停止")
        with self.assertRaises(ValueError):
            plan.update([TaskStep(id="a", title="A", status="done")])
        broken = TaskPlan(lambda steps: (_ for _ in ()).throw(OSError("database")))
        with self.assertRaises(OSError):
            broken.update([TaskStep(id="a", title="A", status="running")])
        self.assertEqual(broken.steps, [])

    def test_runs_isolated_restart_and_delete(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "threads.sqlite"
            store = ThreadStore(path)
            a, b = store.create()["id"], store.create()["id"]
            store.reserve(a, "run-a", "a", "message-a")
            store.reserve(b, "run-b", "b", "message-b")
            store.set_plan("run-a", [{"id": "a", "title": "A", "status": "running", "note": ""}])
            self.assertEqual(store.run("run-b")["plan"], [])
            store.close()
            store = ThreadStore(path)
            self.assertEqual(store.run("run-a")["plan"][0]["status"], "failed")
            self.assertEqual(store.runs_for_thread(a)["message-a"]["plan"], store.run("run-a")["plan"])
            store.delete(a)
            self.assertIsNone(store.run("run-a"))
            store.close()
