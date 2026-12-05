import os
import subprocess

from helpers import ProjectCase, clean_env
from sayonce import project


class FindRootTest(ProjectCase):
    def test_sayonce_root_set_is_used_from_anywhere(self):
        other = os.path.join(self.tmp, "elsewhere", "deep")
        os.makedirs(other)
        env = clean_env(SAYONCE_ROOT=self.root)
        self.assertEqual(project.find_root(other, env), self.root)

    def test_sayonce_root_set_but_missing_falls_back_to_walk_up(self):
        os.makedirs(os.path.join(self.root, ".claude", "sayonce"))
        sub = os.path.join(self.root, "src", "api")
        os.makedirs(sub)
        env = clean_env(SAYONCE_ROOT=os.path.join(self.tmp, "gone"))
        self.assertEqual(project.find_root(sub, env), self.root)

    def test_unset_walks_up_from_a_subfolder(self):
        os.makedirs(os.path.join(self.root, ".claude", "sayonce"))
        sub = os.path.join(self.root, "src", "api")
        os.makedirs(sub)
        self.assertEqual(project.find_root(sub, clean_env()), self.root)

    def test_store_wins_over_git_top(self):
        self.git_init()
        inner = os.path.join(self.root, "packages", "web")
        os.makedirs(os.path.join(inner, ".claude", "sayonce"))
        start = os.path.join(inner, "src")
        os.makedirs(start)
        self.assertEqual(project.find_root(start, clean_env()), inner)

    def test_git_top_when_no_store(self):
        self.git_init()
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        self.assertEqual(project.find_root(sub, clean_env()), self.root)

    def test_no_git_no_store_uses_start(self):
        sub = os.path.join(self.root, "a")
        os.makedirs(sub)
        self.assertEqual(project.find_root(sub, clean_env()), sub)

    def test_cli_uses_sayonce_root_with_spaces(self):
        spaced = os.path.join(self.tmp, "my project")
        os.makedirs(spaced)
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        self.remember(cwd=elsewhere, env=clean_env(SAYONCE_ROOT=spaced))
        self.assertTrue(os.path.exists(os.path.join(spaced, ".claude", "sayonce", "rules", "sy-1.json")))
        self.assertFalse(os.path.exists(os.path.join(elsewhere, ".claude")))

    def test_cli_without_sayonce_root_walks_up(self):
        os.makedirs(os.path.join(self.root, ".claude", "sayonce"))
        sub = os.path.join(self.root, "src")
        os.makedirs(sub)
        self.remember(cwd=sub)
        self.assertTrue(self.exists(".claude/sayonce/rules/sy-1.json"))
        self.assertFalse(os.path.exists(os.path.join(sub, ".claude")))


class PathTest(ProjectCase):
    def test_rel(self):
        self.assertEqual(project.rel(os.path.join(self.root, "src", "a.py"), self.root), "src/a.py")
        self.assertEqual(project.rel("src/a.py", self.root), "src/a.py")
        self.assertIsNone(project.rel(os.path.join(self.tmp, "other.py"), self.root))
        self.assertEqual(project.rel(self.root, self.root), ".")

    def test_hook_root_prefers_project_dir(self):
        sub = os.path.join(self.root, "src")
        os.makedirs(sub)
        env = clean_env(CLAUDE_PROJECT_DIR=self.root)
        self.assertEqual(project.hook_root({"cwd": sub}, env), self.root)
        self.assertEqual(project.hook_root({"cwd": sub}, clean_env()), sub)

    def test_git_user_name(self):
        self.git_init(name="Dana")
        self.assertEqual(project.git_user_name(self.root), "Dana")

    def test_git_user_name_falls_back_to_user(self):
        env_home = os.path.join(self.tmp, "home")
        os.makedirs(env_home)
        out = subprocess.run(
            ["python3", "-c", "import sys; sys.path.insert(0, %r); from sayonce import project;"
             "print(project.git_user_name(%r))" % (os.path.dirname(os.path.dirname(project.__file__)), self.root)],
            env=clean_env(HOME=env_home, GIT_CONFIG_NOSYSTEM="1"), capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "user")
