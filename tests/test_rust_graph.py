"""Rust in the project graph: a hand-written reader on a fictional crate; nothing is compiled or run."""
from pathlib import Path
import shutil
import tempfile
import unittest

from eu_compliance_guard import graph as g, rust_graph as r

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/eval/graph-project-rust"


class TokenizerTests(unittest.TestCase):
    def test_comments_strings_chars_and_lifetimes_never_become_code(self):
        source = ('/* a /* nested */ fn hidden() {} */ // fn also_hidden()\n'
                  'fn real<\'a>(x: &\'a str) { let s = r#"fn fake() { "q" }"#; let c = \'}\'; let b = b"fn x"; '
                  'let e = \'\\n\'; let r#type = 1; }\n')
        idents = [value for kind, value, _ in r.tokenize(source) if kind == "ident"]
        self.assertNotIn("hidden", idents)
        self.assertNotIn("also_hidden", idents)
        self.assertNotIn("fake", idents)
        self.assertIn("type", idents)  # a raw identifier
        result = r.read_file("src/lib.rs", source)
        self.assertEqual([(item["qualname"], item["line"], item["end_line"]) for item in result["items"]], [("real", 2, 2)])

    def test_a_shift_in_an_array_length_does_not_hide_the_next_function(self):
        source = "#[cfg(test)] fn t() -> [u8; 1 << 3] { }\nfn a(x: Vec<[u8; 4 >> 1]>) -> Foo<{ N }> { }\nfn b() {}\n"
        self.assertEqual([item["qualname"] for item in r.read_file("src/lib.rs", source)["items"]], ["a", "b"])

    def test_items_uses_and_calls(self):
        source = ("use crate::db::{save_user, models::User as U, self};\nuse reqwest::Client;\n"
                  "impl<T> Store for Cache<T> where T: Clone { fn put(&self) { save_user(); Self::evict(); } }\n"
                  "impl Account { fn register(&self) { Client::new().post(\"u\").send(); Ok(()); helper::<u8>(); "
                  "println!(\"x\"); } }\n#[cfg(test)]\nmod tests { fn t() { register(); } }\n"
                  "macro_rules! m { () => { fn not_real() {} }; }\ntrait T { fn a(&self); fn b(&self) { self.a(); } }\n")
        result = r.read_file("src/lib.rs", source)
        self.assertEqual([item["qualname"] for item in result["items"]],
                         ["Cache.put", "Account.register", "T", "T.a", "T.b"])
        self.assertEqual(sorted(result["uses"]), [("Client", ["reqwest"], "Client"), ("U", ["crate", "db", "models"], "User"),
                                                  ("db", ["crate", "db"], ""), ("save_user", ["crate", "db"], "save_user")])
        self.assertEqual(result["calls"], [
            ("Cache.put", None, "save_user", 3), ("Cache.put", "Cache", "evict", 3),
            ("Account.register", "Client", "new", 4), ("Account.register", ".", "post", 4),
            ("Account.register", ".", "send", 4), ("Account.register", None, "helper", 4), ("T.b", ".", "a", 8)])

    def test_only_test_code_is_left_out(self):
        def items(source):
            return [item["qualname"] for item in r.read_file("src/lib.rs", source)["items"]]

        # A test-only import or a `not(test)` gate never hides the production item beside it.
        self.assertEqual(items("#[cfg(test)]\nuse mockall::automock;\n\npub fn send_email() {}\n"), ["send_email"])
        self.assertEqual(r.read_file("src/lib.rs", "#[cfg(test)]\nuse mockall::automock;\n")["uses"], [])
        self.assertEqual(items("#[cfg(not(test))]\nfn send_email() {}\n"), ["send_email"])
        self.assertEqual(items('#[cfg(feature = "test")]\nfn send_email() {}\n'), ["send_email"])
        # Test code stays out behind a visibility, a runtime's test attribute or its arguments.
        self.assertEqual(items("#[cfg(test)]\npub(crate) fn fake_user() {}\nfn real() {}\n"), ["real"])
        self.assertEqual(items("#[cfg(all(test, not(feature = \"slow\")))]\npub(in crate::a) mod helpers { fn f() {} }\n"), [])
        self.assertEqual(items("#[tokio::test]\nasync fn it_sends() {}\n#[tokio::test(flavor = \"multi_thread\")]\n"
                               "async fn it_waits() {}\n#[test]\n#[ignore]\nfn slow() {}\nfn real() {}\n"), ["real"])

    def test_a_cfg_hides_only_what_no_other_build_compiles(self):
        def items(source):
            return [item["qualname"] for item in r.read_file("src/lib.rs", source)["items"]]

        for predicate, kept in (("test", False), ("all(test, unix)", False), ("not(not(test))", False),
                                ("any(test, all(test, unix))", False), ("not(test)", True), ("not(any(test, debug))", True),
                                ('any(test, feature = "testing")', True), ("all(unix, not(test))", True),
                                ('all(not(test), feature = "test")', True), ("not(unix)", True)):
            self.assertEqual(items(f"#[cfg({predicate})]\nfn send_email() {{}}\nfn real() {{}}\n"),
                             ["send_email", "real"] if kept else ["real"], predicate)
        self.assertEqual(items("#[cfg_attr(test, derive(Debug))]\nstruct User;\n#[test = 1]\nfn odd() {}\n"), ["User", "odd"])
        self.assertEqual(items("#[rstest]\nfn case(#[case] x: u8) {}\nfn real() {}\n"), ["real"])
        self.assertEqual(items("#[cfg(test)]\nmacro_rules! m { () => {} }\nfn real() {}\n"), ["real"])
        for source in ("#", "#[", "#![", "#![cfg(", "#[cfg(not(", "#[cfg()]", "#[cfg]", "#[a::", "impl", "fn", "#[test] impl"):
            self.assertEqual(items(source), [], source)

    def test_an_inner_test_attribute_covers_its_whole_file_or_block(self):
        source = "#![cfg(test)]\nuse crate::db;\nfn first() {}\nfn second() {}\n"
        result = r.read_file("src/helpers.rs", source)
        self.assertEqual((result["items"], result["uses"]), ([], []))
        result = r.read_file("src/lib.rs", "mod helpers { #![cfg(test)] fn a() {} mod deep { fn b() {} } }\nfn real() {}\n")
        self.assertEqual([item["qualname"] for item in result["items"]], ["real"])
        result = r.read_file("src/lib.rs", "#![cfg(not(test))]\n#![allow(dead_code)]\nfn real() {}\n")
        self.assertEqual([item["qualname"] for item in result["items"]], ["real"])

    def test_an_array_length_does_not_end_an_item_header(self):
        result = r.read_file("src/lib.rs", "#[test]\nfn t(x: [u8; 4]) { fn inner() {} }\n"
                             "#[cfg(test)]\nimpl T for [u8; 4] { fn fake(&self) {} }\n"
                             "impl From<[u8; 4]> for Address { fn parse(&self) {} }\n")
        self.assertEqual([item["qualname"] for item in result["items"]], ["Address.parse"])

    def test_an_escaped_quote_char_does_not_swallow_the_code_after_it(self):
        source = "fn quote(c: char) -> bool { ['\\'','\"'].contains(&c) }\nfn send_email() {}\nfn label() -> &'static str { \"x\" }\n"
        self.assertEqual([item["qualname"] for item in r.read_file("src/lib.rs", source)["items"]],
                         ["quote", "send_email", "label"])

    def test_module_paths(self):
        self.assertEqual(r.module_path("app/src/lib.rs"), ("app", ()))
        self.assertEqual(r.module_path("app/src/main.rs"), ("app", ()))
        self.assertEqual(r.module_path("app/src/db/mod.rs"), ("app", ("db",)))
        self.assertEqual(r.module_path("app/src/db/models.rs"), ("app", ("db", "models")))
        self.assertEqual(r.module_path("app/src/bin/tool.rs"), ("app/src/bin/tool", ()))


class RustGraphTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="eucg-rust-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "crate"
        shutil.copytree(FIXTURE, self.root)

    def calls(self, graph):
        names = {node.id: f"{node.path}::{node.name}" for node in graph.nodes}
        return {(edge.provenance, names[edge.source], names[edge.target]) for edge in graph.edges if edge.kind == "calls"}

    def test_calls_resolve_through_use_and_mod_and_tests_are_left_out(self):
        graph = g.build_graph(self.root)
        self.assertEqual((graph.files, graph.parsed, graph.skipped), (8, 8, 0))
        self.assertEqual(self.calls(graph), {
            ("extracted", "src/analytics.rs::track", "src/analytics.rs::send_event"),
            ("extracted", "src/billing/mod.rs::Subscription.renew", "src/billing/plans.rs::price_for"),
            ("extracted", "src/coach.rs::plan_meals", "src/models.rs::load_member"),
            ("extracted", "src/coach.rs::plan_meals", "src/llm.rs::ask_model")})
        self.assertFalse([node for node in graph.nodes if node.path.startswith("tests/") and node.kind != "file"])
        self.assertFalse([node for node in graph.nodes if "plans" == node.name])  # the #[cfg(test)] module's test

    def test_a_module_declared_for_tests_only_is_left_out_with_its_files(self):
        (self.root / "src/fixtures").mkdir()
        (self.root / "src/fixtures.rs").write_text("pub mod people;\npub fn sample() {}\n")
        (self.root / "src/fixtures/people.rs").write_text("pub fn fake_email() {}\n")
        library = self.root / "src/lib.rs"
        library.write_text(library.read_text() + "\n#[cfg(test)]\nmod fixtures;\n")
        graph = g.build_graph(self.root)
        self.assertEqual({(node.path, node.kind) for node in graph.nodes if "fixtures" in node.path},
                         {("src/fixtures.rs", "file"), ("src/fixtures/people.rs", "file")})

    def test_data_and_external_crates_make_the_flows(self):
        graph = g.build_graph(self.root)
        by_name = {node.name: node for node in graph.nodes}
        self.assertEqual(by_name["plan_meals"].data, ["special_category"])
        self.assertIn("ai", by_name["ask_model"].concepts)  # through the imported async_openai crate
        self.assertIn("third_party", by_name["send_event"].concepts)  # through reqwest
        flows = {(f["hops"][0]["location"], f["hops"][-1]["location"], f["provenance"]) for f in g.flows(graph)}
        self.assertIn(("src/coach.rs:5", "src/llm.rs:4", "extracted"), flows)
        self.assertIn(("src/analytics.rs:4", "src/analytics.rs:8", "extracted"), flows)

    def test_a_name_defined_twice_still_resolves_to_one_node(self):
        (self.root / "src/platform.rs").write_text('#[cfg(unix)]\nfn open_db() {}\n#[cfg(windows)]\nfn open_db() {}\n'
                                                   'pub fn start() { open_db(); unique_helper(); }\n')
        (self.root / "src/helpers.rs").write_text("pub fn unique_helper() {}\n")
        calls = {(provenance, target) for provenance, source, target in self.calls(g.build_graph(self.root))
                 if source == "src/platform.rs::start"}
        self.assertEqual(calls, {("extracted", "src/platform.rs::open_db"), ("extracted", "src/helpers.rs::unique_helper")})

    def test_a_full_path_call_resolves_without_a_use(self):
        (self.root / "src/net.rs").write_text("pub fn send() {}\npub struct Mailer;\nimpl Mailer { pub fn new() {} }\n")
        (self.root / "src/other.rs").write_text("pub fn send() {}\n")
        (self.root / "src/billing/signup.rs").write_text(
            "pub fn signup() { crate::net::send(); crate::net::Mailer::new(); super::super::net::send(); }\n"
            "pub fn typed() { Vec::<u8>::new(); <u8 as Default>::default(); }\n")
        found = self.calls(g.build_graph(self.root))
        self.assertEqual({(provenance, target) for provenance, source, target in found
                          if source == "src/billing/signup.rs::signup"},
                         {("extracted", "src/net.rs::send"), ("extracted", "src/net.rs::Mailer.new")})
        # A type behind generics names no project code, even when one `new` exists in the project.
        self.assertFalse([target for _, source, target in found if source == "src/billing/signup.rs::typed"])

    def test_deterministic_and_separate_from_python(self):
        (self.root / "helper.py").write_text("def ask_model(prompt):\n    return prompt\n\n\ndef caller():\n    ask_model('x')\n")
        first = g.build_graph(self.root)
        self.assertEqual(g.build_graph(self.root).model_dump_json(), first.model_dump_json())
        for provenance, source, target in self.calls(first):
            self.assertEqual(source.split("::")[0].endswith(".py"), target.split("::")[0].endswith(".py"), (source, target))


if __name__ == "__main__":
    unittest.main()
