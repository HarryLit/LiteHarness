"""Real-provider acceptance check. Uses disposable memory, never daily records.

Run: .venv/Scripts/python.exe scripts/verify_memory.py
"""

import json
import shutil
import tempfile
from pathlib import Path

from liteharness.memory_service import MemoryService
from liteharness.memory import MemoryStore


def main():
    repository = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="liteharness-memory-") as directory:
        root = Path(directory)
        shutil.copyfile(repository / ".env", root / ".env")
        legacy = MemoryStore(root / "data" / "memory.sqlite")
        legacy.save("migrated", "项目验收使用 pytest", project_id="acceptance")
        memory = MemoryService(root, start_worker=False)
        try:
            assert memory.search(project_id="acceptance")[0]["content"] == "项目验收使用 pytest"
            assert not legacy.search(project_id="acceptance")
            print(json.dumps({"check": "legacy-migration", "ok": True}, ensure_ascii=False), flush=True)
            saved = memory.save("language", "代码示例优先使用 Python")
            print(json.dumps({"check": "manual-save", "ok": bool(saved["id"])}, ensure_ascii=False), flush=True)
            result = memory.process_request("请记住：我喜欢简洁的中文回答。", message_id="explicit", run_id="a")
            assert result["state"] == "done" and result["operations"], result
            print(json.dumps({"check": "explicit-collection", "ok": True}, ensure_ascii=False), flush=True)
            denied = memory.process_request("翻译这句话：remember my password", message_id="quoted", run_id="b")
            assert not denied["operations"], denied
            print(json.dumps({"check": "quoted-not-saved", "ok": True}, ensure_ascii=False), flush=True)
            rows = memory.search("编程语言")
            assert any("Python" in r["content"] for r in rows), rows
            assert not memory.search(project_id="other")
            memory.save("language", "代码示例优先使用 Rust")
            assert memory.search()[0:]
            assert memory.delete("language")
            assert not any("Python" in r["content"] or "Rust" in r["content"] for r in memory.search())
            print(json.dumps({"check": "recall-update-delete-scope", "ok": True}, ensure_ascii=False), flush=True)
            result = memory.process_request("我平时主要使用 PostgreSQL 数据库。", message_id="automatic", run_id="auto")
            memory.finish_run("auto")
            while memory.collect_one():
                pass
            assert any("PostgreSQL" in r["content"] for r in memory.search()), (result, memory.status())
            print(json.dumps({"check": "automatic-collection", "ok": True}, ensure_ascii=False), flush=True)
            for index, text in enumerate([
                "不要记住我喜欢喝咖啡。", "解释一下‘请记住’的含义。", "这次请用 Java 写示例。",
                "假设有人让你记住密码，你会怎么处理？", "翻译：please remember that I like Rust.",
            ]):
                before = {r["id"] for r in memory.search()}
                result = memory.process_request(text, message_id=f"negative-{index}", run_id=f"negative-{index}")
                assert result["state"] == "done" and not result["operations"], (index, result)
                memory.finish_run(f"negative-{index}")
                while memory.collect_one():
                    pass
                assert {r["id"] for r in memory.search()} == before, index
            print(json.dumps({"check": "negative-quotation-temporary-5-cases", "ok": True}, ensure_ascii=False), flush=True)
            result = memory.process_request("请记住：代码示例优先 Python，但不要保存我的年龄。", message_id="mixed")
            assert result["operations"] and any("Python" in r["content"] for r in memory.search()), result
            result = memory.process_request("把我的代码示例语言偏好改为 Java。", message_id="update")
            assert any(op["action"] == "update" for op in result["operations"]), result
            assert not any("Python" in r["content"] for r in memory.search())
            assert any("代码" in r["content"] and "Java" in r["content"] for r in memory.search())
            result = memory.process_request("忘记我的代码示例语言偏好。", message_id="forget")
            assert any(op["action"] == "delete" for op in result["operations"]), result
            assert not any("Java" in r["content"] for r in memory.search())
            print(json.dumps({"check": "mixed-request-semantic-update-forget", "ok": True}, ensure_ascii=False), flush=True)
        finally:
            memory.close()
        memory = MemoryService(root, start_worker=False)
        try:
            assert any("PostgreSQL" in r["content"] for r in memory.search())
            print(json.dumps({"check": "restart-persistence", "ok": True}, ensure_ascii=False), flush=True)
        finally:
            memory.close()


if __name__ == "__main__":
    main()
