"""Verified build inputs can change without editing the static catalog."""
import copy
import datetime as dt
import json
import unittest
from unittest.mock import patch

import test_directory
import test_github_rediscovery as fixtures

d, NOW = fixtures.d, fixtures.NOW
SHA = "a" * 40


class AutomaticCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clients = {c["id"]: c for c in d.load_clients()}

    def audit_core(self, cid, files, old=None, day=0):
        client = self.clients[cid]
        repo = client["github_repo"]
        prefix = f"https://raw.githubusercontent.com/{repo}/"
        requested = []

        def pin(url):
            _, path = url[len(prefix):].split("/", 1)
            return f"{prefix}{SHA}/{path}"

        def fetch(url):
            self.assertTrue(url.startswith(f"{prefix}{SHA}/"), url)
            path = url[len(prefix) + len(SHA) + 1:]
            requested.append(path)
            return files[path]
        record, issues, ok = d.audit_core_evidence(
            client, old or {}, NOW + dt.timedelta(days=day), fetch,
            repo, client["official_repo_id"], resolve_evidence_url=pin,
        )
        return record, issues, ok, requested

    def test_bettbox_follows_the_declared_local_module_at_the_same_commit(self):
        module = "github.com/metacubex/mihomo"
        files = {
            "core/go.mod": f"module core\nrequire (\n{module} v1.20.0 // shipped kernel\n)\n"
                           f"replace (\n{module} => ../engines/current\n)\n",
            "engines/current/go.mod": f"module {module}\n",
        }
        record, issues, ok, paths = self.audit_core("bettbox", files)
        self.assertTrue(ok, issues)
        self.assertEqual(paths, ["core/go.mod", "engines/current/go.mod"])
        self.assertEqual([r["url"].rsplit(SHA + "/", 1)[1] for r in record["evidence_snapshots"]], paths)
        files["engines/current/go.mod"] = "module other.example/engine\n"
        bad, _, ok, _ = self.audit_core("bettbox", files, {"core_evidence": record}, day=1)
        self.assertFalse(ok)
        self.assertEqual(bad["last_success_at"], record["last_success_at"])
        self.assertEqual(bad["observed_evidence"]["url"], record["evidence_snapshots"][1]["url"])

    def test_catalog_rejects_ambiguous_manifests_and_unbound_repositories(self):
        nyanpasu = self.clients["clash-nyanpasu"]
        bundle = nyanpasu["core_evidence"][0]
        foreign = self.clients["hiddify"]["core_evidence"][1]
        for original, entries in (
            (nyanpasu, [bundle, bundle]), (nyanpasu, [{**bundle, "patterns": ["Mihomo"]}]),
            (nyanpasu, [{**bundle, "tauri_bundle": {"cores": {"bin/a": "X", "bin/b": "X"}}}]),
            (self.clients["hiddify"], [{k: v for k, v in foreign.items() if k != "external_repo_id"}]),
            (self.clients["hiddify"], [{**foreign, "submodule_repo": {"repository": "bad", "id": True}}]),
        ):
            with self.subTest(entries=entries):
                client = {**original, "core_evidence": entries}
                with patch("client_directory.catalog.read_json", return_value={"version": 3, "clients": [client]}):
                    with self.assertRaises(ValueError):
                        d.load_clients()

    def test_go_comments_indirect_excludes_and_foreign_replacements_do_not_confirm_a_core(self):
        module = "github.com/metacubex/mihomo"
        dep = f"{module} v1.20.0"
        for contents in (
            f"exclude (\n\t{dep}\n)\n", f"// require {dep}\n", f"require {dep} // indirect\n",
            f"require {dep}\nreplace {module} => other.example/core v1.1.0\n",
            f"require {dep}\nreplace {module} => ../../outside\n",
            f'require "{module}" v1.20.0\nexclude {dep}\n',
            f'"require" {dep}\n', f"/*\nrequire {dep}\n*/\n",
        ):
            with self.subTest(contents=contents):
                _, _, ok, paths = self.audit_core("bettbox", {"core/go.mod": "module app\n" + contents})
                self.assertFalse(ok)
                self.assertEqual(paths, ["core/go.mod"])

    def test_hiddify_follows_pinned_submodule_and_rejects_identity_changes_during_reads(self):
        client = self.clients["hiddify"]
        app = client["github_repo"]
        parent, child = "hiddify/hiddify-core", "hiddify/hiddify-sing-box"
        child_sha = "b" * 40
        helper = test_directory.AuditTests()
        def observe(previous=None, fault=None):
            child_read = False
            link_url = f"https://api.github.com/repos/{parent}/contents/engines/box?ref={SHA}"
            def api(url, token=None):
                if url == link_url:
                    if fault == "missing":
                        return None
                    return {"type": "submodule", "path": "engines/box",
                            "submodule_git_url": "https://github.com/" + (app if fault == "changed_url" else child),
                            "sha": "main" if fault == "mutable" else child_sha}
                if url.endswith("/releases/latest"):
                    return helper.release(client_id=client["id"])
                if url.endswith("/commits/main"):
                    return {"sha": SHA}
                for repo, expected_id in ((app, client["official_repo_id"]), (parent, 679221314), (child, 640544278)):
                    if url == "https://api.github.com/repos/" + repo:
                        return helper.repo(client, full_name=repo, id=1 if repo == child and child_read and fault == "id" else expected_id)
                self.fail(url)

            def fetch(url):
                nonlocal child_read
                if url == f"https://raw.githubusercontent.com/{app}/{SHA}/Makefile":
                    return "CORE_URL=https://github.com/hiddify/hiddify-core/releases/download/v1"
                if url == f"https://raw.githubusercontent.com/{parent}/{SHA}/go.mod":
                    return "module wrapper\nrequire github.com/sagernet/sing-box v1.13.0\nreplace github.com/sagernet/sing-box => ./engines/box"
                if url == f"https://raw.githubusercontent.com/{child}/{child_sha}/go.mod":
                    child_read = True
                    return "module changed" if fault == "module" else "module github.com/sagernet/sing-box"
                self.fail(url)

            when = NOW + dt.timedelta(days=bool(previous))
            return d.audit_github(client, previous or {}, None, when, api, fetch)

        good, issues, ok = observe()
        self.assertTrue(ok, issues)
        last = good["core_evidence"]["evidence_snapshots"][-1]
        self.assertEqual(last["repo_id"], 640544278)
        self.assertIn(child_sha, last["url"])
        self.assertIn("/contents/engines/box?ref=" + SHA, last["gitlink_url"])
        for fault, state in (("changed_url", "mismatch"), ("mutable", "mismatch"), ("id", "identity_mismatch"),
                             ("missing", "missing"), ("module", "mismatch")):
            with self.subTest(fault=fault):
                record, _, ok = observe(good, fault)
                self.assertFalse(ok)
                core = record["core_evidence"]
                self.assertEqual(core["state"], state)
                self.assertEqual(core["evidence_snapshots"], good["core_evidence"]["evidence_snapshots"])
                self.assertEqual(core["last_success_at"], good["core_evidence"]["last_success_at"])
                self.assertEqual(record["release"]["observation_state"], "fresh")

    def test_nyanpasu_known_bundle_changes_publish_and_ambiguous_changes_keep_prior_evidence(self):
        client = self.clients["clash-nyanpasu"]
        name = "backend/tauri/tauri.conf.json"
        prior = {}
        stable = ["sidecar/mihomo", "sidecar/clash-rs", "sidecar/meow"]
        source = d.positive_record({}, d.iso(NOW), d.source_scope(client), state="ok",
                                   repo_id=client["official_repo_id"], full_name=client["github_repo"])
        for day, (bins, expected) in enumerate([
            (stable + ["sidecar/clash", "sidecar/nyanpasu-service"], "Mihomo / Clash Premium / Clash Rust / Meow"),
            (list(reversed(stable)) + ["sidecar/nyanpasu-cli"], "Mihomo / Clash Rust / Meow"),
            (["sidecar/mihomo", "sidecar/meow"], "Mihomo / Meow"),
        ]):
            record, issues, ok, _ = self.audit_core(client["id"], {name: json.dumps({"bundle": {"externalBin": bins}})}, prior, day)
            self.assertTrue(ok, issues)
            self.assertEqual(record["bundled_cores"], expected.split(" / "))
            prior = {"source": source, "core_evidence": record}
            text = d.render_readme([client], {"clients": {client["id"]: prior}}, NOW + dt.timedelta(days=day))
            self.assertIn(f"- 内核：多内核（{expected}）", text)
        for malformed in ({"comments": stable}, {"bundle": {"externalBin": [*stable, "sidecar/unreviewed"]}},
                          {"bundle": {"externalBin": [*stable, stable[0]]}}, {"bundle": {"externalBin": ["sidecar/mihomo"]}}):
            with self.subTest(manifest=malformed):
                record, _, ok, _ = self.audit_core(client["id"], {name: json.dumps(malformed)}, prior, day=3)
                self.assertFalse(ok)
                self.assertEqual(record["bundled_cores"], ["Mihomo", "Meow"])
                self.assertEqual(record["last_success_at"], prior["core_evidence"]["last_success_at"])
                self.assertTrue(record["observed_evidence"]["url"].endswith(name))
                text = d.render_readme([client], {"clients": {client["id"]: {**prior, "core_evidence": record}}}, NOW + dt.timedelta(days=3))
                self.assertIn("Mihomo / Meow）（上次成功核验）", text)
        duplicate_key = '{"bundle":{"externalBin":[],"externalBin":' + json.dumps(stable) + '}}'
        bad, _, ok, _ = self.audit_core(client["id"], {name: duplicate_key}, prior, day=3)
        self.assertFalse(ok)
        self.assertIn("duplicate field", bad["observed_reason"])
        changed = copy.deepcopy(client)
        changed["official_repo_id"] += 1
        text = d.render_readme([changed], {"clients": {client["id"]: prior}}, NOW + dt.timedelta(days=3))
        self.assertIn("- 内核：多内核（清单待核验）", text)
