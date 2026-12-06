import os
import unittest

from helpers import ProjectCase, canaries
from sayonce import PLACEHOLDER
from sayonce.redact import Gate, SecretRefused, known_values, name_looks_secret


def gate(root=None, env=None):
    return Gate(root, env or {})


class PatternTest(unittest.TestCase):
    def test_every_canary_is_masked(self):
        g = gate()
        for name, text, fragment in canaries():
            clean, n = g.scrub("before %s after" % text)
            self.assertNotIn(fragment, clean, name)
            self.assertIn(PLACEHOLDER, clean, name)
            self.assertTrue(n >= 1, name)

    def test_scrub_is_idempotent(self):
        g = gate()
        for name, text, _ in canaries():
            once = g.scrub("x %s y" % text)[0]
            self.assertFalse(g.has_secret(once), name)

    def test_secret_names(self):
        for name in ("API_KEY", "dbPassword", "GITHUB_TOKEN", "client-secret", "AWS_SECRET_ACCESS_KEY",
                     "stripeApiKey", "DB_PASS"):
            self.assertTrue(name_looks_secret(name), name)
        for name in ("NODE_ENV", "monkey", "author", "PORT", "HOST", "KEYBOARD_LAYOUT_NAME", "PATH"):
            self.assertFalse(name_looks_secret(name), name)

    def test_non_secret_assignment_kept(self):
        g = gate()
        for text in ("NODE_ENV=production", "PORT=5432", "the API key: rotate it monthly",
                     "Why: the redesign rewrites it"):
            self.assertEqual(g.scrub(text)[0], text)

    def test_identifiers_paths_uuids_and_shas_kept(self):
        g = gate()
        for text in ("9be86383-ee26-46e7-aaf3-aaee4db86847",
                     "dea90b7f3c2e1d0a9b8c7d6e5f4a3b2c1d0e9f8a",
                     "src/components/UserProfileCard2Renderer.tsx",
                     "/private/tmp/claude-501/s/817169429301/scratchpad/project",
                     "test_user_profile_card_rendering_case_42"):
            self.assertEqual(g.scrub(text)[0], text, text)

    def test_refuse_when_mostly_secret(self):
        g = gate()
        token = canaries()[0][1]
        with self.assertRaises(SecretRefused):
            g.clean(token)
        self.assertIn(PLACEHOLDER, g.clean("Use the staging key %s only for the nightly import job" % token))


class KnownValueTest(ProjectCase):
    def test_env_file_values_masked(self):
        self.write(".env", 'export DB_PASSWORD="correcthorsebattery"\nSIGNING=\'wordy-value-77\'\n'
                           "PLAIN_SETTING=zq8Rk2mVx1 # trailing comment\n")
        g = Gate(self.root, {})
        for value in ("correcthorsebattery", "wordy-value-77", "zq8Rk2mVx1"):
            self.assertNotIn(value, g.scrub("value is %s here" % value)[0])

    def test_env_example_ignored_and_nested_found(self):
        self.write(".env.example", "API_KEY=exampleplaceholder\n")
        self.write("services/api/.env.local", "SERVICE_SECRET=nestedsecret99\n")
        self.write("a/b/c/.env", "TOO_DEEP=deepvalue12345\n")
        self.write("node_modules/x/.env", "IGNORED=nodemodvalue1\n")
        values = known_values(self.root, {})
        self.assertNotIn("exampleplaceholder", values)
        self.assertIn("nestedsecret99", values)
        self.assertNotIn("deepvalue12345", values)
        self.assertNotIn("nodemodvalue1", values)

    def test_common_values_skipped_for_plain_keys(self):
        self.write(".env", "\n".join([
            "NODE_ENV=development", "APP_ENV=production", "HOST=localhost", "BIND=127.0.0.1:8080",
            "PORT=5432", "TIMEOUT=300000", "DEBUG=true", "FEATURE_FLAG=disabled",
        ]) + "\n")
        self.assertEqual(known_values(self.root, {}), [])

    def test_common_values_still_masked_for_secret_keys(self):
        self.write(".env", "DB_PASSWORD=postgres\nAPI_TOKEN=production\nADMIN_PASSWORD=localhost\n"
                           "REDIS_PASS=123456\n")
        values = known_values(self.root, {})
        for value in ("postgres", "production", "localhost", "123456"):
            self.assertIn(value, values, value)

    def test_random_looking_value_under_plain_key_masked(self):
        self.write(".env", "CUSTOM_VALUE=Xk29vq7Lmz\nNODE_ENV=development\n")
        self.assertEqual(known_values(self.root, {}), ["Xk29vq7Lmz"])

    def test_readable_rule_with_common_values(self):
        self.write(".env", "NODE_ENV=development\nHOST=localhost\nDB_PASSWORD=hunter2hunter2\n")
        g = Gate(self.root, {})
        text = "Use the development database on localhost, never the shared one"
        self.assertEqual(g.scrub(text)[0], text)
        self.assertNotIn("hunter2hunter2", g.scrub("password is hunter2hunter2 ok")[0])

    def test_secret_named_environment_variables(self):
        env = {"MY_SERVICE_TOKEN": "envcanary-value-7781", "HOME_DIR_NAME": "notasecret1"}
        values = known_values(None, env)
        self.assertIn("envcanary-value-7781", values)
        self.assertNotIn("notasecret1", values)

    def test_short_values_ignored(self):
        self.write(".env", "API_KEY=abc12\n")
        self.assertNotIn("abc12", known_values(self.root, {}))


if __name__ == "__main__":
    unittest.main()


class PathSegmentTest(unittest.TestCase):
    """Phase 9b: a secret used as a file or folder name is caught; long real names are not."""

    def setUp(self):
        self.g = Gate(None, {})

    def test_secret_segment_in_a_path_is_masked(self):
        key = "Q7v9Lm2Kp4" + "Rt8Zx1Wb6N" + "c3Hd5Fg0Js2A"
        self.assertEqual(self.g.scrub("see src/a/%s/index.js here" % key)[0],
                         "see src/a/[secret removed]/index.js here")
        with self.assertRaises(SecretRefused):
            self.g.clean("tests/%s.js" % key)

    def test_long_identifiers_and_hashed_names_are_kept(self):
        for text in ("src/components/UserProfileCardContainerWithHooks2.tsx",
                     "getUserProfileCardContainerWithHooksV2",
                     "dist/main.0123456789abcdef0123456789abcdef.js",
                     "/Users/someone/projects/python/sayonce/solution"):
            self.assertEqual(self.g.scrub(text)[0], text)
