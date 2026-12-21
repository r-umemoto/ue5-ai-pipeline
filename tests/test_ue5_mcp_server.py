import ast
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


def _load_mcp_server_module():
    """Load adapters/ue5/ue5_mcp_server.py with a lightweight stub for mcp if not installed."""
    repo_root = Path(__file__).resolve().parent.parent
    mod_path = repo_root / "adapters" / "ue5" / "ue5_mcp_server.py"

    class _DummyMCPServer:
        def __init__(self, name: str):
            self.name = name

        def tool(self):
            def _decorator(fn):
                return fn
            return _decorator

        def run(self):
            pass

    injected = {}
    if "mcp" not in sys.modules:
        mcp_pkg = types.ModuleType("mcp")
        mcp_server_pkg = types.ModuleType("mcp.server")
        mcp_server_mod = types.ModuleType("mcp.server.mcpserver")
        mcp_server_mod.MCPServer = _DummyMCPServer
        injected = {
            "mcp": mcp_pkg,
            "mcp.server": mcp_server_pkg,
            "mcp.server.mcpserver": mcp_server_mod,
        }

    with mock.patch.dict(sys.modules, injected):
        spec = importlib.util.spec_from_file_location("test_ue5_mcp_server_mod", str(mod_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class TestUe5McpServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_mcp_server_module()

    def test_capture_viewport_code_escapes_quotes_and_injection(self):
        malicious_dir = "C:/Users/O'Connor/shots'); __import__('os').system('calc'); #"
        malicious_name = "shot's \"test\"\\n.png"
        code = self.mod._build_capture_viewport_code(
            out_dir=malicious_dir,
            out_name=malicious_name,
            camera_location="10, 20, 30",
            camera_rotation="0, 90, 0",
            width=640,
            height=480,
        )
        # Must parse as valid Python with no syntax error or injected call node
        tree = ast.parse(code)
        call_names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                call_names.append(node.func.id)
        self.assertNotIn("__import__", call_names)

        # Ensure the string literals inside export_render_target match exact values
        export_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "export_render_target"
        ]
        self.assertEqual(len(export_calls), 1)
        args = export_calls[0].args
        self.assertEqual(ast.literal_eval(args[2]), malicious_dir)
        self.assertEqual(ast.literal_eval(args[3]), malicious_name)

    def test_discover_ue_install_dirs_dynamic_descending(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "Epic Games"
            for name in ("UE_5.5", "UE_5.10", "UE_5.7", "UE_6.0", "NotUE_9.9", "Launcher"):
                (base / name).mkdir(parents=True, exist_ok=True)
            discovered = self.mod._discover_ue_install_dirs([base])
            names = [p.name for p in discovered]
            self.assertEqual(names, ["UE_6.0", "UE_5.10", "UE_5.7", "UE_5.5"])

    def test_find_ue_remote_execution_picks_newest_valid(self):
        rel = Path("Engine/Plugins/Experimental/PythonScriptPlugin/Content/Python/remote_execution.py")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "Epic Games"
            (base / "UE_5.6" / rel.parent).mkdir(parents=True, exist_ok=True)
            (base / "UE_5.6" / rel).write_text("# 5.6\n", encoding="utf-8")
            (base / "UE_5.8" / rel.parent).mkdir(parents=True, exist_ok=True)
            (base / "UE_5.8" / rel).write_text("# 5.8\n", encoding="utf-8")
            (base / "UE_5.9").mkdir(parents=True, exist_ok=True)  # missing remote_execution.py

            with mock.patch.dict(os.environ, {"UE_ROOT": ""}, clear=False):
                found = self.mod._find_ue_remote_execution_py([base])
                self.assertEqual(found, base / "UE_5.8" / rel)


if __name__ == "__main__":
    unittest.main()
