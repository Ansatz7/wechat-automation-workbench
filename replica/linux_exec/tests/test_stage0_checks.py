"""阶段 0 的静态红线检查；Git 信息不可用时明确跳过。"""

import ast
from pathlib import Path
import subprocess
import sys
import unittest


REPLICA = Path(__file__).resolve().parents[2]
EXEC = REPLICA / "linux_exec"


class Stage0Checks(unittest.TestCase):
    def imports(self):
        for path in sorted(EXEC.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        yield path, node.lineno, alias.name.split(".")[0]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    yield path, node.lineno, node.module.split(".")[0]

    def test_gi_only_in_atspi_reader(self):
        for path, line, module in self.imports():
            with self.subTest(path=path.relative_to(REPLICA), line=line):
                if module == "gi":
                    self.assertEqual(path, EXEC / "atspi_reader.py")

    def test_no_third_party_imports(self):
        # 仓库自己的包不是第三方；不导入模块，避免触发桌面或依赖加载。
        local = {"linux_exec", "post_moments_linux", "moments_panel"}
        allowed = set(sys.stdlib_module_names) | local | {"gi"}
        for path, line, module in self.imports():
            with self.subTest(path=path.relative_to(REPLICA), line=line, module=module):
                self.assertIn(module, allowed)

    def git(self, *args):
        try:
            result = subprocess.run(["git", *args], cwd=REPLICA,
                                    capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            self.skipTest("Git 命令不可用")
        if result.returncode:
            self.skipTest("非 Git 环境、没有 main 或 Git 命令失败")
        return result.stdout

    def base(self):
        base = self.git("merge-base", "HEAD", "main").strip()
        if not base:
            self.skipTest("main 没有共同祖先")
        return base

    def test_windows_files_unchanged_since_main(self):
        changed = set(self.git("diff", "--name-only", self.base() + "..HEAD").splitlines())
        protected = {"replica/post_moments.py", "replica/send_message.py",
                     "replica/wechat_desktop_lock.py", "replica/message_panel/driver.py"}
        self.assertFalse(changed & protected, sorted(changed & protected))

    def test_server_diff_only_post_script(self):
        path = "replica/moments_panel/server.py"
        base = self.base()
        before = self.git("show", base + ":" + path)
        after = self.git("show", "HEAD:" + path)
        def without_assignment(source):
            lines = source.splitlines(keepends=True)
            nodes = [node for node in ast.parse(source).body
                     if isinstance(node, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == "POST_SCRIPT" for t in node.targets)]
            self.assertEqual(len(nodes), 1)
            node = nodes[0]
            return "".join(lines[:node.lineno - 1] + lines[node.end_lineno:])
        # 精确比较其他源码（连注释和空白也保护），不只比较语义。
        self.assertEqual(without_assignment(before), without_assignment(after))


if __name__ == "__main__":
    unittest.main()
